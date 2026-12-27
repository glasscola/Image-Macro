"""Build the release: one starter exe that holds the folder build.

    python release/build_release.py [--desktop]

1. PyInstaller folder build (ImageMacro.spec) -> dist/Image Macro/
2. That folder as build/payload.zip
3. release/Launcher.cs compiled with the C# compiler that ships with Windows
   (.NET Framework 4.x, nothing to install) -> dist/ImageMacro-<version>-Windows-x64.exe
4. --desktop: that exe replaces "Image Macro.exe" on the user's desktop
"""
import hashlib, os, re, shutil, subprocess, sys, zipfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
version = re.search(r"APP_VERSION='(v[\d.]+)'", (root / 'src' / 'app.py').read_text(encoding='utf-8')).group(1)
csc = Path(r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe')
build, dist = root / 'build', root / 'dist'

number = int(re.match(r'v(\d+)', version).group(1))
build.mkdir(exist_ok=True)
# File details shown in Properties (an exe without them looks more suspicious to antivirus).
(build / 'version_info.txt').write_text(f'''VSVersionInfo(
  ffi=FixedFileInfo(filevers=({number}, 0, 0, 0), prodvers=({number}, 0, 0, 0), mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('041204B0', [
          StringStruct('CompanyName', 'glasscola'),
          StringStruct('FileDescription', 'Image Macro'),
          StringStruct('FileVersion', '{version}'),
          StringStruct('InternalName', 'Image Macro'),
          StringStruct('LegalCopyright', 'glasscola'),
          StringStruct('OriginalFilename', 'Image Macro.exe'),
          StringStruct('ProductName', 'Image Macro'),
          StringStruct('ProductVersion', '{version}')])]),
        VarFileInfo([VarStruct('Translation', [0x0412, 1200])])])
''', encoding='utf-8')

if '--no-pyinstaller' not in sys.argv:
    shutil.rmtree(dist / 'Image Macro', ignore_errors=True)
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--log-level', 'ERROR', 'ImageMacro.spec'],
                   cwd=root, check=True)
folder = dist / 'Image Macro'
assert (folder / 'Image Macro.exe').is_file(), 'folder build missing'

build.mkdir(exist_ok=True)
payload = build / 'payload.zip'
with zipfile.ZipFile(payload, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for path in sorted(folder.rglob('*')):
        if path.is_file():
            z.write(path, path.relative_to(folder).as_posix())

# Another build of the same version is unpacked anew (its own folder).
number_of_build = hashlib.sha256(payload.read_bytes()).hexdigest()[:8]
source = build / 'Launcher.cs'
source.write_text((root / 'release' / 'Launcher.cs').read_text(encoding='utf-8').replace('@VERSION@', version).replace('@NUMBER@', str(number))
                  .replace('@BUILD@', number_of_build),
                  encoding='utf-8')
out = dist / f'ImageMacro-{version}-Windows-x64.exe'
subprocess.run([str(csc), '/nologo', '/target:winexe', '/optimize+', '/codepage:65001',
                f'/win32icon:{root / "src" / "image-macro.ico"}',
                f'/win32manifest:{root / "release" / "launcher.manifest"}',
                f'/resource:{payload},payload.zip',
                '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll',
                '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll',
                f'/out:{out}', str(source)], check=True)
print(out, out.stat().st_size, number_of_build)

if '--desktop' in sys.argv:
    import ctypes
    path = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, path)      # CSIDL_DESKTOPDIRECTORY
    place = Path(path.value) / 'Image Macro.exe'
    shutil.copy2(out, place.with_suffix('.new'))
    os.replace(place.with_suffix('.new'), place)
    print(place)
