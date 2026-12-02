# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs

block_cipher = None
spec_dir = Path(SPECPATH).resolve()
project_dir = spec_dir.parent.parent  # packaging/pyinstaller -> project
app_dir = project_dir

hiddenimports = []
hiddenimports += collect_submodules('PySide6')
hiddenimports += collect_submodules('mutagen')
hiddenimports += collect_submodules('services')
hiddenimports += collect_submodules('ui')
hiddenimports += collect_submodules('core')

datas = []
datas += [(str(app_dir / 'assets'), 'assets')]
# include eq dsp source and compiled lib if present
eq_c = app_dir / 'services' / 'eq_dsp.c'
if eq_c.exists():
    datas += [(str(eq_c), 'services')]
eq_so = app_dir / 'services' / '_eq_dsp.so'
binaries = []
if eq_so.exists():
    binaries += [(str(eq_so), 'services')]

# Collect Qt/PySide6 binaries/data (hooks usually do this, but be explicit)
binaries += collect_dynamic_libs('PySide6')
datas += collect_data_files('PySide6', includes=['**/*'])

a = Analysis(
    [str(app_dir / 'main.py')],
    pathex=[str(app_dir)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'pytest', 'unittest'],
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
    name='isai',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(app_dir / 'assets' / 'icons' / 'hicolor' / '256x256' / 'apps' / 'isai.png'),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='isai',
)
