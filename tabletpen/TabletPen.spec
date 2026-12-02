# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['pystray._win32', 'websocket', 'games', 'steamlib', 'controllers', 'tv', 'pcinfo', 'backup', 'audio']
hiddenimports += collect_submodules('winrt')
hiddenimports += collect_submodules('bleak')


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[('D:/WORKSPACE/0022_ciao/platform-tools/adb.exe', 'adb'), ('D:/WORKSPACE/0022_ciao/platform-tools/AdbWinApi.dll', 'adb'), ('D:/WORKSPACE/0022_ciao/platform-tools/AdbWinUsbApi.dll', 'adb')],
    datas=[('D:/WORKSPACE/0022_ciao/tabletpen/icon.png', '.')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='TabletPen',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['D:/WORKSPACE/0022_ciao/tabletpen/icon.ico'],
)
