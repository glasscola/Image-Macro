"""What changes on the screen changes in one go.

Seen frame by frame (videos of the user guide, 12-26): when a run ended, a
piece of 일시정지 stood for .15 s, then 미리보기 stood there twice for .05 s;
and a window that came back was black for .05 s. Windows moves the pixels of a
moved button at once, but Tk draws the rest some ms or a whole redraw later."""
import ctypes
import tkinter as tk
from contextlib import contextmanager
from ctypes import wintypes as win

REDRAW = 0x000B             # WM_SETREDRAW
AGAIN = 0x0001 | 0x0020 | 0x0080        # invalidate, do not erase, the children too
NOW = 0x0080 | 0x0100 | 0x0200          # what waits to be painted, the children too, at once
CLOAK = 13                  # DWMWA_CLOAK
PAINTED = 60                # ms: the window that comes back has drawn itself

user = ctypes.WinDLL('user32')
user.SendMessageW.argtypes = win.HWND, win.UINT, win.WPARAM, win.LPARAM
user.RedrawWindow.argtypes = win.HWND, ctypes.c_void_p, win.HRGN, win.UINT
user.GetAncestor.argtypes, user.GetAncestor.restype = (win.HWND, win.UINT), win.HWND
user.GetKeyState.restype = user.GetAsyncKeyState.restype = ctypes.c_short
user.WindowFromPoint.argtypes, user.WindowFromPoint.restype = (win.POINT,), win.HWND
user.GetWindowThreadProcessId.argtypes = win.HWND, ctypes.c_void_p
user.ScreenToClient.argtypes = win.HWND, ctypes.c_void_p
user.PostMessageW.argtypes = win.HWND, win.UINT, win.WPARAM, win.LPARAM


def _draw(w):
    """Every part draws itself at the next idle moment: told its own ground again, Tk does so."""
    for part in w.winfo_children():
        if part.winfo_ismapped() and not isinstance(part, tk.Toplevel):
            _draw(part)
    try:
        w.tk.call(w._w, 'configure', '-background', w.tk.call(w._w, 'cget', '-background'))
    except tk.TclError:         # a ttk part has no ground of its own: Windows asks it to draw
        pass


_held = []                  # the windows on hold now, by their path


@contextmanager
def held(part):
    """What is done in the window of this part meanwhile is seen at its end, all of it together. Always the whole
    window: what is around a frame on hold draws its own ground over it (all white for .05 s, 12-26). Inside a
    window that is on hold already, the outer one shows it."""
    window = part.winfo_toplevel()
    path = str(window)
    if path in _held or not window.winfo_viewable():
        yield
        return
    _held.append(path)
    handle = window.winfo_id()
    # What Windows still wants painted, before: the frame around it erased the place of a window on hold (white, 12-26).
    user.RedrawWindow(user.GetAncestor(handle, 2), None, None, NOW)
    user.SendMessageW(handle, REDRAW, 0, 0)
    try:
        yield
        window.update_idletasks()       # the new places, and all else that waits to be drawn
    finally:
        _held.remove(path)
        if window.winfo_exists():       # what waited may have closed it
            user.SendMessageW(handle, REDRAW, 1, 0)
            user.RedrawWindow(handle, None, None, AGAIN)
    if window.winfo_exists():
        _draw(window)
        # All of it takes 14 ms and the screen is shown every 17: begun right after one, the next has it whole.
        ctypes.windll.dwmapi.DwmFlush()
        window.update_idletasks()


class LetGo:
    """Tk is told that the mouse was let go when it did not hear of it itself.

    While a page changes, the window on hold is not there for Windows, and a mouse let go right then was not heard of
    now and then (1 of 40 fresh starts, 12-27): Tk went on with a pressed button and took no notice of the next press,
    so '+ 첫 노드 만들기' opened nothing. Seen by the two answers of Windows: what this window heard, what is so."""
    LOOKS = 5                   # turns of App.poll: longer than any message waits

    def __init__(self):
        self.seen = 0

    def turn(self):
        heard = user.GetKeyState(1) < 0
        # Either button: with the buttons exchanged for the left hand, Windows names the one that is held the other way.
        if not heard or user.GetAsyncKeyState(1) < 0 or user.GetAsyncKeyState(2) < 0:
            self.seen = 0
            return False
        self.seen += 1
        if self.seen < self.LOOKS:
            return False
        self.seen = 0
        keys = (ctypes.c_ubyte * 256)()
        if user.GetKeyboardState(keys):
            keys[1] &= 0x7F
            user.SetKeyboardState(keys)         # of this thread only: nothing is pressed or let go anywhere
        at = win.POINT()
        user.GetCursorPos(ctypes.byref(at))
        under = user.WindowFromPoint(at)
        if under and user.GetWindowThreadProcessId(under, None) == ctypes.windll.kernel32.GetCurrentThreadId():
            user.ScreenToClient(under, ctypes.byref(at))
            user.PostMessageW(under, 0x0200, 0, (at.y & 0xFFFF) << 16 | at.x & 0xFFFF)      # Tk looks again now
        return True


def come_back(window, show):
    """show() makes the window visible again; it is seen once it has drawn itself."""
    handle = None
    try:
        handle = win.HWND(user.GetAncestor(window.winfo_id(), 2))
        _cloak(handle, 1)
    except (AttributeError, OSError):
        handle = None
    try:
        show()
    finally:
        if handle is not None:
            window.after(PAINTED, lambda: _seen(window, handle))


def _finish(window):
    """All parts are drawn, and Windows has what was drawn (it hands it on a little later: one more picture without it)."""
    user.RedrawWindow(user.GetAncestor(window.winfo_id(), 2), None, None, NOW)
    _draw(window)
    window.update_idletasks()
    ctypes.windll.gdi32.GdiFlush()
    ctypes.windll.dwmapi.DwmFlush()


def drawn_first(window):
    """A new window is seen once what is put into it now has drawn itself (gray boxes without words for .05 s, 12-26)."""
    def seen():
        if window.winfo_exists():
            try:
                _finish(window)
            finally:
                window.attributes('-alpha', 1.)
    window.attributes('-alpha', 0.)
    window.after_idle(lambda: window.after(PAINTED, seen))
    return window


def _seen(window, handle):
    try:
        _finish(window)             # a page opened meanwhile: the rest still waited to be drawn, white for .2 s (12-26)
    finally:
        _cloak(handle, 0)           # whatever happened: never a program that cannot be seen


def _cloak(handle, on):
    ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, CLOAK, ctypes.byref(ctypes.c_int(on)), 4)
