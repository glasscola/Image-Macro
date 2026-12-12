"""Windows that run with more rights than Image Macro.

Windows silently drops mouse and keyboard input sent to a program started
"as administrator" (or any higher-integrity program, such as Task Manager)
from a normal program: the click "succeeds" but nothing happens. This module
tells, before the input is sent, whether the window under a point (or the
window with keyboard focus) is such a program, so the run can say why instead
of clicking into nothing.

The check compares integrity levels, which is what Windows itself uses. A
process that opens but whose token cannot be read is treated as higher; one
that cannot be opened at all (a system process) is left alone.
Results are kept for two seconds per window.
"""
import ctypes
import time
from ctypes import wintypes as win

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_INTEGRITY_LEVEL = 25
TOKEN_ELEVATION = 20
KEEP = 2.0

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)

kernel32.OpenProcess.restype = win.HANDLE
kernel32.OpenProcess.argtypes = [win.DWORD, win.BOOL, win.DWORD]
kernel32.GetCurrentProcess.restype = win.HANDLE
kernel32.CloseHandle.argtypes = [win.HANDLE]
advapi32.OpenProcessToken.argtypes = [win.HANDLE, win.DWORD, ctypes.POINTER(win.HANDLE)]
advapi32.GetTokenInformation.argtypes = [win.HANDLE, ctypes.c_int, ctypes.c_void_p, win.DWORD,
                                         ctypes.POINTER(win.DWORD)]
advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
advapi32.GetSidSubAuthority.restype = ctypes.POINTER(win.DWORD)
advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, win.DWORD]
user32.WindowFromPoint.argtypes = [win.POINT]
user32.WindowFromPoint.restype = win.HWND
user32.GetAncestor.argtypes = [win.HWND, win.UINT]
user32.GetAncestor.restype = win.HWND
user32.GetWindowThreadProcessId.argtypes = [win.HWND, ctypes.POINTER(win.DWORD)]
user32.GetForegroundWindow.restype = win.HWND

_cache = {}
_own = None


def _token_level(process):
    """Integrity level (an RID such as 0x2000 medium, 0x3000 high) or None."""
    token = win.HANDLE()
    if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        size = win.DWORD()
        advapi32.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, None, 0, ctypes.byref(size))
        if not size.value:
            return None
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, buffer, size, ctypes.byref(size)):
            return None
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        count = advapi32.GetSidSubAuthorityCount(sid)[0]
        return advapi32.GetSidSubAuthority(sid, count - 1)[0]
    finally:
        kernel32.CloseHandle(token)


def own_level():
    global _own
    if _own is None:
        _own = _token_level(kernel32.GetCurrentProcess()) or 0x2000
    return _own


def _process_level(pid):
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return 0  # cannot tell (a system process): do not block
    try:
        return _token_level(process)
    finally:
        kernel32.CloseHandle(process)


def higher(hwnd):
    """True when the top-level window belongs to a program with more rights."""
    if not hwnd:
        return False
    root = user32.GetAncestor(hwnd, 2) or hwnd
    now = time.monotonic()
    kept = _cache.get(root)
    if kept and now - kept[0] < KEEP:
        return kept[1]
    pid = win.DWORD()
    user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
    if not pid.value:
        result = False
    else:
        level = _process_level(pid.value)
        # Unreadable token: a protected or higher program (input is dropped too).
        result = level is None or level > own_level()
    if len(_cache) > 256:
        _cache.clear()
    _cache[root] = (now, result)
    return result


def higher_at(x, y):
    return higher(user32.WindowFromPoint(win.POINT(int(x), int(y))))


def higher_focus():
    return higher(user32.GetForegroundWindow())
