"""Write a file so that a crash or a power cut leaves either the old file or
the new one, never an empty or half-written one (12-22, T72).

Writing a temporary file and renaming it over the old one is not enough on
its own: Windows may record the rename before the new file's data reaches
the disk, and after a power cut the project is then empty. The data is
flushed to the disk first (os.fsync), then the name is swapped.
"""
import os
from pathlib import Path


def remove(path):
    """Gone, also when it is marked read only; one that is held stays."""
    path = Path(path)
    for step in (path.unlink, lambda: path.chmod(0o600), path.unlink):
        try:
            step()
        except FileNotFoundError:
            return
        except OSError:
            pass


def over(path, place):
    """path takes the name `place`, also when what is there is marked read only."""
    try:
        os.replace(path, place)
    except PermissionError:
        Path(place).chmod(0o600)
        os.replace(path, place)


def write_text(path, text, encoding='utf-8', before_swap=None, after_swap=None):
    """before_swap() runs once the new data is safely on the disk, just
    before the name is swapped (what is there is copied there), after_swap()
    only when it was swapped (the project's backups are turned there: a file
    another program holds loses none of them, T132)."""
    path = Path(path)
    temp = path.with_name(path.name + '.tmp')
    try:
        with open(temp, 'w', encoding=encoding) as f:     # same line ends as before
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if before_swap is not None:
            before_swap()
        os.replace(temp, path)
    except BaseException:
        remove(temp)
        raise
    if after_swap is not None:
        after_swap()
