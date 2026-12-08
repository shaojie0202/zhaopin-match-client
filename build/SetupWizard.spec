# -*- mode: python ; coding: utf-8 -*-
"""安装器打包配置：把应用产物作为 payload 打进单个 Setup.exe"""
import os

PROJECT_ROOT = r"F:\WORKBUDDY\2026-12-03-19-56-41\local-ai-recruit-platform"
APP_DIST = os.path.join(PROJECT_ROOT, "build", "dist", "LocalAIRecruit")

a = Analysis(
    [os.path.join(PROJECT_ROOT, "build", "setup_wizard.py")],
    pathex=[PROJECT_ROOT],
    binaries=[],
    # 整个应用产物打入 payload 目录
    datas=[(APP_DIST, "payload")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,                # payload 一并打入单文件
    [],
    name="LocalAIRecruitSetup",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # GUI 安装向导，无控制台
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
