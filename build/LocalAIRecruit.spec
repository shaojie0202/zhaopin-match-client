# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：把 FastAPI 后端打成自包含 exe。

用法：pyinstaller build/LocalAIRecruit.spec --distpath build/dist --workpath build/work
"""
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

# 需要一并打入的数据文件（前端构建产物）
# 注意：spec 在 build/ 目录执行，路径相对于 spec 所在目录的上级
import os
# spec 执行上下文无 __file__/SPEC_FILE，使用绝对路径（项目固定位置）
PROJECT_ROOT = r"F:\WORKBUDDY\2026-12-03-19-56-41\local-ai-recruit-platform"
datas = [
    (os.path.join(PROJECT_ROOT, 'frontend', 'dist'), 'frontend/dist'),
]

# --- OCR 随包分发（对外交付必需：HR 收到扫描版 PDF 时不应被要求装 pip 包） ---
# rapidocr 除了 models/*.onnx，还依赖包根目录下的 config.yaml，
# 只拷 models 会在运行时报 "config.yaml does not exist"。
# 这里用 collect_data_files 把整个包的数据文件按原结构收进来，
# 保证「包目录/config.yaml」「包目录/models/*.onnx」都能被自动找到。
try:
    import rapidocr_onnxruntime as _rapid
    _rapid_root = os.path.dirname(os.path.abspath(_rapid.__file__))
    _models_dir = os.path.join(_rapid_root, 'models')
    if os.path.isdir(_models_dir):
        datas.append((_models_dir, os.path.join('rapidocr_onnxruntime', 'models')))
    _cfg = os.path.join(_rapid_root, 'config.yaml')
    if os.path.isfile(_cfg):
        datas.append((_cfg, 'rapidocr_onnxruntime'))
    # 子包（ch_ppocr_v3_det / rec / cls）里的配置与字典也一并收，
    # collect_data_files 会按原目录结构落到 _internal 下，路径才对得上
    try:
        datas += collect_data_files('rapidocr_onnxruntime')
    except Exception:
        pass
    print('[spec] OCR 模型与配置已纳入打包:', _rapid_root)
except Exception as _e:  # 未安装 OCR 时不阻断打包
    print('[spec] 警告：未找到 rapidocr_onnxruntime，OCR 将不可用:', _e)

# 隐式导入：SQLAlchemy 方言、sklearn、pdfplumber 等动态加载的模块
hiddenimports = [
    'sqlalchemy.dialects.sqlite',
    'sklearn.feature_extraction.text',
    'sklearn.metrics.pairwise',
    'pdfplumber',
    'fitz',
    'openpyxl',
    'uvicorn.logging',
    'uvicorn.loops.auto',
    'uvicorn.protocols.http.auto',
    'uvicorn.protocols.websockets.auto',
    'uvicorn.lifespan.on',
    # OCR：rapidocr 内部按模块名动态导入，需显式收集
    'rapidocr_onnxruntime',
    'rapidocr_onnxruntime.ch_ppocr_v3_det',
    'rapidocr_onnxruntime.ch_ppocr_v3_rec',
    'rapidocr_onnxruntime.ch_ppocr_v2_cls',
    'onnxruntime',
    'onnxruntime.capi._pybind_state',
]

a = Analysis(
    ['launcher.py'],
    pathex=[PROJECT_ROOT, os.path.join(PROJECT_ROOT, 'backend')],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # matplotlib/torch 等无关重包排除。
    # opencv 不用 excludes 排除：cv2 是二进制扩展而非 Python 模块，
    # 排除靠下面的 binaries 过滤器处理（完整版 127MB → headless 47MB）。
    excludes=['matplotlib', 'torch', 'tensorflow', 'pytest'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LocalAIRecruit',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,          # 保留控制台显示启动日志
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='LocalAIRecruit',
)
