"""A press on the main window while a window of the program stands over it.

Windows swallows it: nothing moved, and the X seemed to be stuck (12-27, found
with 프로그램 설정 open). The X now closes the program as always, the small
window first; any other press shows which window has to be closed before."""
import ctypes
import tkinter as tk
from ctypes import wintypes as win

from at_once import user

BUTTONS = 5                 # DWMWA_CAPTION_BUTTON_BOUNDS
TOP = 2                     # GetAncestor: the window itself


class Flash(ctypes.Structure):
    _fields_ = [('size', win.UINT), ('window', win.HWND), ('what', win.DWORD), ('times', win.UINT), ('ms', win.DWORD)]


def flash(window):
    """Its title blinks twice, as a window of Windows does."""
    row = Flash(ctypes.sizeof(Flash), user.GetAncestor(window.winfo_id(), TOP), 1, 4, 70)
    user.FlashWindowEx(ctypes.byref(row))


def part_under(at, app):
    """'close', 'inside', or None when another window is there."""
    handle = user.GetAncestor(app.winfo_id(), TOP)
    if user.GetAncestor(user.WindowFromPoint(at), TOP) != handle:
        return None
    box, all_of = win.RECT(), win.RECT()        # the three buttons, from the left edge of the window; the X is the last one
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(win.HWND(handle), BUTTONS, ctypes.byref(box), ctypes.sizeof(box)) \
            or not user.GetWindowRect(win.HWND(handle), ctypes.byref(all_of)):
        return 'inside'
    x, y = at.x - all_of.left, at.y - all_of.top
    return 'close' if box.right - (box.right - box.left) / 3 <= x < box.right and box.top <= y < box.bottom else 'inside'


class Behind:
    def __init__(self, app):
        self.app, self.down, self.on_close = app, False, False
        self.told = ''
        self.before = None                      # what stood over it at the last look

    def over(self):
        """The window that holds the clicks, or None."""
        try:
            held = self.app.grab_current()
            window = held.winfo_toplevel() if held is not None else None
            return window if window is not None and window is not self.app and window.winfo_viewable() else None
        except (tk.TclError, KeyError, AttributeError):
            return None

    def turn(self):
        """Called from App.poll."""
        key = user.GetAsyncKeyState(2 if user.GetSystemMetrics(23) else 1)
        down = key < 0
        # Windows holds this thread while a button of the title bar is pressed: a short click there is over before it is
        # seen. The last bit tells of it.
        pressed = not self.down and (down or bool(key & 1))
        let_go = (self.down or pressed) and not down
        self.down = down
        if pressed:
            self.on_close = False
        window, before = self.over(), self.before
        self.before = window
        if window is None and self.told:            # it is closed: that word is done with
            if self.app.status.cget('text') == self.told:
                self.app.say('준비')
            self.told = ''
        if not (pressed or let_go and self.on_close) or window is None or window is not before or not self.app.winfo_viewable():
            return                              # (not before: this very click opened it)
        at = win.POINT()
        user.GetCursorPos(ctypes.byref(at))
        part = part_under(at, self.app)
        if pressed:
            self.on_close = part == 'close'
            if part == 'inside' and not window.overrideredirect():      # a menu goes by itself
                self.show(window)
        if let_go and self.on_close and part == 'close':
            self.on_close = False
            self.close(window)

    def show(self, window):
        window.lift()
        flash(window)
        title = window.title()
        self.told = f'‘{title}’ 창을 먼저 닫아 주세요.' if title else '열려 있는 창을 먼저 닫아 주세요.'
        self.app.refuse(self.told)

    def close(self, window, windows=6):
        if getattr(window, 'question', False) or not windows:  # it asks whether to close, or what goes: answered first
            self.show(window)
            return
        call = window.protocol('WM_DELETE_WINDOW')
        if call:
            window.tk.call(call)
        elif window.winfo_exists():
            window.destroy()
        # Later: what waited for that window goes on first. One more may stand behind it.
        self.app.after(60, self.go_on, windows - 1)

    def go_on(self, windows):
        window = self.over()
        if window is not None:
            self.close(window, windows)
        else:
            self.app.close()
