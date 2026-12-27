"""Remember the window an image was captured from and find it again.

Coordinates are physical desktop pixels, like the rest of the capture code.
"""
import ctypes
import os
from ctypes import wintypes

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
kernel32 = ctypes.windll.kernel32

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def rect_of(hwnd):
    rect = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS,
                                    ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
    width, height = rect.right-rect.left, rect.bottom-rect.top
    return (rect.left, rect.top, width, height) if width > 0 and height > 0 else None


def _cloaked(hwnd):
    value = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    return value.value != 0


def _text(hwnd, getter, size=512):
    buffer = ctypes.create_unicode_buffer(size)
    getter(hwnd, buffer, size)
    return buffer.value


def _pid(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe(pid):
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ''
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return os.path.basename(buffer.value).lower()
        return ''
    finally:
        kernel32.CloseHandle(handle)


def _windows():
    """Visible top-level windows, front to back."""
    found = []

    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd) and not _cloaked(hwnd):
            rect = rect_of(hwnd)
            if rect:
                found.append((hwnd, rect))
        return True
    user32.EnumWindows(EnumProc(visit), 0)
    return found


def describe(hwnd):
    pid = _pid(hwnd)
    return dict(title=_text(hwnd, user32.GetWindowTextW), cls=_text(hwnd, user32.GetClassNameW, 256),
                exe=_exe(pid))


def handle_at(x, y):
    """Handle of the front-most window of another program at the point."""
    own = os.getpid()
    for hwnd, (left, top, width, height) in _windows():
        if left <= x < left+width and top <= y < top+height and _pid(hwnd) != own:
            spec = describe(hwnd)
            if spec['exe'] or spec['cls']:
                return hwnd
    return None


def front_rect():
    """Where the front-most window of another program is, or None."""
    own = os.getpid()
    for hwnd, rect in _windows():
        if _pid(hwnd) != own and _text(hwnd, user32.GetWindowTextW) \
                and _text(hwnd, user32.GetClassNameW, 256) not in ('Progman', 'WorkerW', 'Shell_TrayWnd'):
            return rect
    return None


def window_at(x, y):
    """The front-most window of another program that contains the point."""
    hwnd = handle_at(x, y)
    return describe(hwnd) if hwnd else None


def _candidates(spec):
    """[(same title too?, (handle, rect))] of the windows of the same program and class."""
    candidates = []
    if not spec:
        return candidates
    for hwnd, rect in _windows():
        if _text(hwnd, user32.GetClassNameW, 256) != spec.get('cls'):
            continue
        if spec.get('exe') and _exe(_pid(hwnd)) != spec['exe']:
            continue
        candidates.append((_text(hwnd, user32.GetWindowTextW) == spec.get('title'), (hwnd, rect)))
    return candidates


def _match(spec):
    """(handle, rect) of the remembered window, or None.

    Same program and window class are required; an exact title is preferred,
    otherwise the front-most matching window is used."""
    candidates = _candidates(spec)
    if not candidates:
        return None
    return next((item for exact, item in candidates if exact), candidates[0][1])


def sure(spec):
    """(handle, rect) only when it cannot be another window: the only one of
    its title, or the only one of its program and class. None otherwise."""
    candidates = _candidates(spec)
    named = [item for exact, item in candidates if exact]
    found = named or [item for _, item in candidates]
    return found[0] if len(found) == 1 else None


def window_rect(spec):
    """Current, unclipped rectangle of the remembered window, or None."""
    found = _match(spec)
    return found[1] if found else None


def window_handle(spec):
    found = _match(spec)
    return found[0] if found else None


def clip(rect, desktop_rect):
    if rect is None:
        return None
    dx, dy, dw, dh = desktop_rect
    left, top = max(rect[0], dx), max(rect[1], dy)
    right, bottom = min(rect[0]+rect[2], dx+dw), min(rect[1]+rect[3], dy+dh)
    if right-left < 2 or bottom-top < 2:
        return None
    return (left, top, right-left, bottom-top)


def find_window(spec, desktop_rect):
    """Current rectangle of the remembered window, clipped to the desktop."""
    return clip(window_rect(spec), desktop_rect)


def label(spec):
    if not spec:
        return ''
    name = spec.get('title') or spec.get('exe') or spec.get('cls')
    return name if len(name) <= 24 else name[:23]+'…'
