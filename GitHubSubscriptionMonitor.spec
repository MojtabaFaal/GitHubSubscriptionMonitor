# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs

hidden = []
for package in ("PIL", "pystray", "openpyxl", "reportlab", "docx", "yaml", "arabic_reshaper", "bidi", "tomli_w"):
    try:
        hidden += collect_submodules(package)
    except Exception:
        pass

binaries = []
datas = [("app.ico", "."), ("internet_check_urls.json", "."), ("LICENSE", "."), ("LICENSE_FA.txt", "."), ("THIRD_PARTY_NOTICES.txt", ".")]
for package in ("reportlab", "pystray"):
    try:
        datas += collect_data_files(package)
        binaries += collect_dynamic_libs(package)
    except Exception:
        pass

analysis = Analysis(
    ["GitHubSubscriptionMonitor.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden + ["PIL.Image", "PIL.ImageDraw", "PIL.ImageFont", "PIL.ImageTk", "tomli_w"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "numpy.tests"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="GitHubSubscriptionMonitor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="app.ico",
    version="version_info.txt",
)
