"""Only one Image Macro per Windows session.

Two copies would share the F7/F9/F10 keys and could send input at the same
time. A second start brings the open window to the front instead; a project
file it was asked to open is handed over through a small file the first copy
picks up.
"""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path

ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5        # it is there, started as administrator
NAME = 'Local\\ImageMacro.SingleInstance'
_handle = None

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
user32 = ctypes.windll.user32


def handoff_file():
    base = os.environ.get('LOCALAPPDATA') or str(Path.home())
    folder = Path(base) / 'ImageMacro'
    folder.mkdir(parents=True, exist_ok=True)
    return folder / 'open-request.txt'


def acquire(name=NAME):
    """True when this is the only running copy (keep the process alive to hold it)."""
    global _handle
    handle = kernel32.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    already = error == ERROR_ALREADY_EXISTS
    if not handle:
        return error != ERROR_ACCESS_DENIED  # cannot tell: never block starting
    if already:
        kernel32.CloseHandle(handle)
        return False
    _handle = handle
    return True


def bring_forward(title_prefix='Image Macro'):
    """Show the window of the running copy."""
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _):
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buffer, 256)
        kind = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, kind, 64)
        # Tk's top-level class: a note or browser tab named "Image Macro..." is not us.
        if (buffer.value.startswith(title_prefix) and kind.value == 'TkTopLevel'
                and user32.GetWindow(hwnd, 4) == 0):
            found.append(hwnd)
        return True
    user32.EnumWindows(proc(visit), 0)
    for hwnd in found:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
    return bool(found)


SHOW = 'show'


def request_open(path=None):
    """Ask the running copy to show itself, and open path if one is given."""
    try:
        handoff_file().write_text(str(Path(path).resolve()) if path else '', encoding='utf-8')
    except OSError:
        pass


def take_request():
    """None (nothing asked), SHOW (show the window) or a project Path."""
    try:
        target = handoff_file()
        if not target.is_file():
            return None
        text = target.read_text(encoding='utf-8').strip()
        target.unlink()
        return Path(text) if text else SHOW
    except OSError:
        return None
