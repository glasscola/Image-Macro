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
# One file: the release is a single Image Macro.exe (unpacked to a temporary
# folder at start and removed again when the program ends).
exe = EXE(pyz, analysis.scripts, analysis.binaries, analysis.datas, [], name='Image Macro',
          console=False, upx=False, icon=icon)
