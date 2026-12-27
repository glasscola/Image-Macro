"""Remove temporary folders a one-file Image Macro.exe left behind.

The one-file exe unpacks itself into %TEMP%\\_MEIxxxx and removes that folder
when it ends. If its starter process is killed (Task Manager, taskkill /f),
the folder stays. The next start removes such folders (at start and once more MIN_AGE later,
so a folder left just before this start goes too):
  - only folders that hold Image Macro's own files (the icon and tkinterdnd2),
  - never the folder this program runs from,
  - only folders older than MIN_AGE (a start in progress is never touched),
  - only folders not in use: the folder is renamed first, and Windows refuses
    to rename a folder whose files are open, so a running copy keeps its files.
A renamed folder (<name>-imagemacro-old) whose removal was cut short (the
program closed meanwhile) is finished at the next clean. (12-22: the plain
'-old' of earlier versions is a name another program may use too: such a
folder goes only with this program's files in it, or empty.)
"""
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

MARKERS = ('image-macro.ico', 'tkinterdnd2')
MIN_AGE = 60.0
PARKED = '-imagemacro-old'
LEGACY_PARKED = '-old'


def ours(folder):
    return all((folder / name).exists() for name in MARKERS)


def clean(temp=None, own=None, now=None):
    """Remove left-over unpack folders; returns the names removed."""
    base = Path(temp or tempfile.gettempdir())
    own = Path(own or getattr(sys, '_MEIPASS', '') or '.').resolve()
    now = time.time() if now is None else now
    removed = []
    try:
        candidates = [d for d in base.glob('_MEI*') if d.is_dir()]
    except OSError:
        return removed
    for folder in candidates:
        if folder.name.endswith(PARKED):
            shutil.rmtree(folder, ignore_errors=True)  # only clean() makes these names
            if not folder.exists():
                removed.append(folder.name)
            continue
        if folder.name.endswith(LEGACY_PARKED):
            # Another program's _MEI…-old folder is never ours to remove.
            try:
                if not ours(folder) and any(folder.iterdir()):
                    continue
            except OSError:
                continue
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                removed.append(folder.name)
            continue
        try:
            if folder.resolve() == own or not ours(folder):
                continue
            if now - folder.stat().st_mtime < MIN_AGE:
                continue
            parked = folder.with_name(folder.name + PARKED)
            folder.rename(parked)  # fails while any file in it is open
        except OSError:
            continue
        shutil.rmtree(parked, ignore_errors=True)
        removed.append(folder.name)
    return removed


def clean_later():
    """Run clean() in the background when this is the one-file exe."""
    if not getattr(sys, 'frozen', False):
        return  # (also in the folder build: it removes what the v64 one-file exe left)

    def work():
        clean()
        time.sleep(MIN_AGE + 10)
        clean()
    threading.Thread(target=work, daemon=True).start()
