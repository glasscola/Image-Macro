"""Collects the full licence texts of everything the EXE carries into
docs/licenses/LICENSE_TEXTS.txt, which goes into the EXE's folder beside
THIRD_PARTY_NOTICES.md. Run it when a component changes.
    python release/licence_texts.py <site-packages> <conda folder>"""
import glob
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
site, conda = Path(sys.argv[1]), Path(sys.argv[2])
one = lambda pattern: sorted(glob.glob(pattern, recursive=True))[-1:]
pkgs = lambda name, file: one(f'{conda}/pkgs/{name}/info/licenses/{file}')

PARTS = [
    ('Python', [str(conda / 'LICENSE_PYTHON.txt')]),
    ('Tcl/Tk', one(f'{conda}/Library/lib/tk8.6/license.terms')),
    ('NumPy', [str(site / 'numpy-2.5.2.dist-info/licenses/LICENSE.txt'), *sorted(glob.glob(f'{site}/numpy-2.5.2.dist-info/licenses/numpy/**/*', recursive=True))]),
    ('OpenCV (opencv-python)', [str(site / 'cv2/LICENSE.txt'), str(site / 'cv2/LICENSE-3RD-PARTY.txt')]),
    ('Pillow', one(f'{site}/pillow-*.dist-info/licenses/LICENSE')),
    ('comtypes', one(f'{site}/comtypes-*.dist-info/licenses/LICENSE.txt')),
    ('tkinterdnd2', one(f'{site}/tkinterdnd2-*.dist-info/licenses/LICENSE')),
    ('winrt (pywinrt)', one(f'{site}/winrt_runtime-*.dist-info/licenses/LICENSE')),
    ('PyInstaller (bootloader)', one(f'{site}/pyinstaller-*.dist-info/licenses/COPYING.txt')),
    ('OpenSSL', pkgs('openssl-3*', 'LICENSE.txt')),
    ('bzip2', pkgs('bzip2-*', 'LICENSE')),
    ('Expat', pkgs('libexpat-*', 'COPYING')),
    ('libffi', pkgs('libffi-*', 'LICENSE')),
    ('mpdecimal (libmpdec)', pkgs('libmpdec-*', 'COPYRIGHT.txt')),
    ('XZ Utils (liblzma)', pkgs('xz-*', 'COPYING')),
    ('zlib', pkgs('zlib-*', 'LICENSE')),
    ('Zstandard', pkgs('zstd-*', 'LICENSE')),
    ('Microsoft Visual C++ runtime', pkgs('vc14_runtime-*', 'LICENSE.TXT')),
    ('Microsoft Universal C runtime', pkgs('ucrt-*', 'LICENSE.txt')),
]


def tkdnd():
    """Its licence stands at the head of its files."""
    text = (site / 'tkinterdnd2/tkdnd/win-x64/tkdnd.tcl').read_text(encoding='utf-8', errors='replace')
    return '\n'.join(line.lstrip('#').strip() for line in text.splitlines()[:60] if line.startswith('#'))


def apache():
    """PaddleOCR's two models: the Apache licence, version 2.0."""
    text = next(p for p in glob.glob(f'{site}/archspec/json/LICENSE-APACHE'))
    return 'Copyright (c) PaddlePaddle Authors. All Rights Reserved.\n\n' + Path(text).read_text(encoding='utf-8')


out = ['Full licence texts of the components inside Image Macro. The list with names and origins: THIRD_PARTY_NOTICES.md\n']
bar = '=' * 78
for name, files in PARTS:
    files = [Path(f) for f in files if Path(f).is_file()]
    if not files:
        sys.exit(f'no licence text: {name}')
    for file in files:
        out.append(f'{bar}\n{name} · {file.name}\n{bar}\n{file.read_text(encoding="utf-8", errors="replace").strip()}\n')
out.append(f'{bar}\ntkdnd\n{bar}\n{tkdnd()}\n')
out.append(f'{bar}\nPP-OCRv5_mobile_det, korean_PP-OCRv5_mobile_rec (PaddleOCR)\n{bar}\n{apache().strip()}\n')
target = ROOT / 'docs' / 'licenses' / 'LICENSE_TEXTS.txt'
target.write_text('\n'.join(out), encoding='utf-8', newline='\n')
print(target, len(out) - 1, 'texts', target.stat().st_size // 1024, 'KB')
