# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

source = Path(SPECPATH) / 'src'
icon = str(source / 'image-macro.ico')
datas = [(icon, '.')] + collect_data_files('tkinterdnd2')
# Windows OCR (text_ocr.py) imports these lazily; list them for the bundle.
ocr = ['winrt.windows.media.ocr', 'winrt.windows.graphics.imaging', 'winrt.windows.storage.streams',
       'winrt.windows.globalization', 'winrt.windows.foundation', 'winrt.windows.foundation.collections']
analysis = Analysis(
    [str(source / 'app.py')],
    datas=datas,
    hiddenimports=ocr,
    excludes=['matplotlib', 'scipy', 'pandas', 'torch'],
)
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name='Image Macro',
          console=False, upx=False, icon=icon)
collection = COLLECT(exe, analysis.binaries, analysis.datas, upx=False, name='Image Macro')
