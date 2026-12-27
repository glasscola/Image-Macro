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
# Paid-release licence rules (docs/licenses/LICENSES.md): input and tray are own
# Win32 code (win_input.py, win_tray.py); the LGPL packages pynput and pystray
# must never be bundled, nor pyautogui's GPL helpers (MouseInfo, PyMsgBox), which
# the app does not use. Licence notices ship next to the program.
datas += [(str(Path(SPECPATH) / 'docs' / 'licenses' / name), 'licenses') for name in ('THIRD_PARTY_NOTICES.md', 'LICENSE_TEXTS.txt')]
# 배경 지우기 and reading words (cutout_net.py, word_reader.py): small networks run
# by OpenCV. Licences: docs/licenses/LICENSES.md, MODEL_HISTORY.md.
datas += [(str(path), 'models') for path in sorted((source / 'models').glob('*.*'))]
analysis = Analysis(
    [str(source / 'app.py')],
    datas=datas,
    hiddenimports=ocr,
    excludes=['matplotlib', 'scipy', 'pandas', 'torch', 'pynput', 'pystray',
              'pyautogui', 'mouseinfo', 'pymsgbox',
              'psutil', 'yaml'],        # not used by the app; other packages only ask whether they are there
)
# OpenCV's FFmpeg DLL (LGPL-2.1) is only for video files, which the app never opens.
analysis.binaries = [b for b in analysis.binaries if 'opencv_videoio_ffmpeg' not in b[0].lower()]
pyz = PYZ(analysis.pure)
# Folder build. release/build_release.py packs it into one starter exe that
# unpacks it once to %LOCALAPPDATA%\ImageMacro\app\<version>.
version_file = Path(SPECPATH) / 'build' / 'version_info.txt'  # written by release/build_release.py
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name='Image Macro',
          console=False, upx=False, icon=icon,
          version=str(version_file) if version_file.is_file() else None)
collection = COLLECT(exe, analysis.binaries, analysis.datas, upx=False, name='Image Macro')
