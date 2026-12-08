# -*- mode: python ; coding: utf-8 -*-
"""V2.0 纯客户端打包配置：pywebview 桌面窗口 + FastAPI 后端，无浏览器。

用法：pyinstaller build/DesktopClient.spec --distpath build/desktop --workpath build/desktop_work
"""
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PROJECT_ROOT = r"F:\WORKBUDDY\2026-12-03-19-56-41\local-ai-recruit-platform"

# 前端构建产物 + OCR 模型资源
datas = [
    (os.path.join(PROJECT_ROOT, 'frontend', 'dist'), 'frontend/dist'),
]
# V2.5：RapidOCR 的模型/配置随包携带，否则扫描版 PDF 识别失败
# 注意：rapidocr 除了 models/*.onnx 还依赖包根目录的 config.yaml，
# collect_data_files 会把整个包的数据文件按原结构收进来，两者都要在。
try:
    datas += collect_data_files('rapidocr_onnxruntime')
except Exception:
    pass

hiddenimports = [
    'sqlalchemy.dialects.sqlite',
    'sklearn.feature_extraction.text',
    'sklearn.metrics.pairwise',
    'pdfplumber',
    'fitz',
    'pymupdf',
    # V2.5 扫描版 PDF OCR 依赖
    'rapidocr_onnxruntime',
] + collect_submodules('rapidocr_onnxruntime') + [
    'onnxruntime',
    'cv2',
    'PIL',
    'openpyxl',
    'uvicorn.logging',
    'uvicorn.loops.auto',
    'uvicorn.protocols.http.auto',
    'uvicorn.protocols.websockets.auto',
    'uvicorn.lifespan.on',
    # pywebview Windows 后端
    'webview.platforms.winforms',
    'pythonnet',
    'clr',
]

a = Analysis(
    ['desktop_launcher.py'],
    pathex=[PROJECT_ROOT, os.path.join(PROJECT_ROOT, 'backend'), os.path.join(PROJECT_ROOT, 'build')],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'torch', 'tensorflow', 'pytest'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LocalAIRecruitDesktop',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # 纯客户端：无控制台黑窗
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
    name='LocalAIRecruitDesktop',
)
