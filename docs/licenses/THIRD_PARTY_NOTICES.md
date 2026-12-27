# Third-party notices (Image Macro v69)

2026-12-27. The full licence text of each component is in LICENSE_TEXTS.txt beside
this file (made by release/licence_texts.py). Grades and obligations: LICENSES.md.

Not shipped since 2026-12-22 (no LGPL component in the build): pynput and pystray
were replaced by the app's own Win32 code (src/win_input.py, src/win_tray.py), and
the build leaves out OpenCV's FFmpeg DLL (opencv_videoio_ffmpeg; the app reads no
video). ImageMacro.spec excludes all three.

| Component | Version | Licence | Copyright / origin | Licence text |
|---|---|---|---|---|
| Python | 3.14 | PSF License | Python Software Foundation | https://docs.python.org/3/license.html |
| Tcl/Tk | bundled with Python | Tcl/Tk License (BSD-style) | Regents of the University of California, Sun Microsystems, and others | https://www.tcl.tk/software/tcltk/license.html |
| NumPy | 2.5.2 | BSD-3-Clause (+ 0BSD, MIT, Zlib, CC0-1.0 parts); bundled OpenBLAS (BSD-3-Clause) | NumPy Developers | numpy/LICENSE.txt in the wheel |
| OpenCV (opencv-python) | 5.0.0.93 | Apache-2.0 | OpenCV team | cv2/LICENSE.txt, cv2/LICENSE-3RD-PARTY.txt |
| Pillow | 12.3.0 | MIT-CMU (HPND); bundled libjpeg-turbo, zlib, libpng, FreeType (FTL) | Jeffrey A. Clark and contributors | PIL LICENSE in the wheel |
| comtypes | 1.5.0 | MIT | Thomas Heller and contributors | https://github.com/enthought/comtypes |
| tkinterdnd2 / tkdnd | 0.7.0 / 2.10.3 | MIT / BSD-style | pmgagne, Eliav2 / Georgios Petasis | https://github.com/Eliav2/tkinterdnd2 |
| winrt (pywinrt) runtime and Windows.* projections | 4.2.1 | MIT | Microsoft, pywinrt contributors | https://github.com/pywinrt/pywinrt |
| OpenSSL (libcrypto, libssl, with Python) | 3.5 | Apache-2.0 | The OpenSSL Project Authors | https://www.openssl.org/source/license.html |
| bzip2, Expat, libffi, mpdecimal, liblzma (XZ Utils), zlib, Zstandard (with Python) | as built into Python 3.14 | bzip2, MIT, MIT, BSD-2-Clause, 0BSD, Zlib, BSD-3-Clause | their authors | LICENSE_TEXTS.txt |
| Microsoft Visual C++ and Universal C runtime (with Python) | 14.44 / 10.0.22621 | Microsoft redistributable terms | Microsoft | LICENSE_TEXTS.txt |
| PP-OCRv5_mobile_det (models/words_find.onnx) and korean_PP-OCRv5_mobile_rec with its dictionary (models/words_read.onnx, words.txt) | 2025 | Apache-2.0 | PaddlePaddle Authors (PaddleOCR); ONNX conversion of the second: monkt/paddleocr-onnx | https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE |
| PyInstaller bootloader | 6.22.3 | GPL-2.0-or-later with bootloader exception | PyInstaller Development Team | https://pyinstaller.org/en/stable/license.html |

The cut-out network (models/cutout.onnx) is the app's own, trained on CC0, MIT, Apache-2.0
and OFL sources only (DATA_SOURCES.md, MODEL_HISTORY.md); none of those files is shipped.
