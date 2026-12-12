# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

source = Path(SPECPATH) / 'src'
icon = str(source / 'image-macro.ico')
datas = [(icon, '.')] + collect_data_files('tkinterdnd2')
# Windows OCR (text_ocr.py) imports these lazily; list them for the bundle.
ocr = ['winrt.windows.media.ocr', 'winrt.windows.graphics.imaging', 'winrt.windows.storage.streams',
       'winrt.windows.globalization', 'winrt.windows.foundation', 'winrt.windows.foundation.collections']
# UI Automation (ui_target.py): comtypes and its generated wrapper modules.
ocr += ['comtypes', 'comtypes.client', 'comtypes.gen.UIAutomationClient', 'comtypes.gen.stdole',
        'comtypes.gen._944DE083_8FB8_45CF_BCB7_C477ACB2F897_0_1_0',
        'comtypes.gen._00020430_0000_0000_C000_000000000046_0_2_0']
# Tray icon (app_extras.py).
ocr += ['pystray', 'pystray._win32']
analysis = Analysis(
    [str(source / 'app.py')],
    datas=datas,
    hiddenimports=ocr,
    excludes=['matplotlib', 'scipy', 'pandas', 'torch'],
)
pyz = PYZ(analysis.pure)
# Folder build. release/build_release.py packs it into one starter exe that
# unpacks it once to %LOCALAPPDATA%\ImageMacro\app\<version>.
version_file = Path(SPECPATH) / 'build' / 'version_info.txt'  # written by release/build_release.py
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name='Image Macro',
          console=False, upx=False, icon=icon,
          version=str(version_file) if version_file.is_file() else None)
collection = COLLECT(exe, analysis.binaries, analysis.datas, upx=False, name='Image Macro')
