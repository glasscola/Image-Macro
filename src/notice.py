"""P1-02 quiet notifications.

A small note in a corner of the screen that never takes the keyboard focus
and is left out of screen capture, so the macro never sees it and the user's
typing never goes to it. At most three are shown; the same words within two
seconds are merged into one note ("x2").

The stacking, merging and placement are plain functions and a plain class
(NoticeStack, stack_positions) that are tested without a display. The window
part (Notices) uses Tk and, on Windows, ctypes."""
import sys
import time

LIMIT = 3                 # notes shown at once
MERGE_SECONDS = 2.0       # the same words within this time are merged
MARGIN, GAP = 16, 8       # from the work area's edge; between two notes
PLACES = ('bottom-right', 'bottom-left', 'bottom-center', 'top-right', 'top-left', 'top-center')
LEVELS = ('info', 'done', 'error')

# Win32 numbers
GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000008, 0x00000080, 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x11
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = -1
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0010, 0x0040
MONITOR_DEFAULTTONEAREST = 2
GA_ROOT = 2
BEEPS = {'info': 0x40, 'done': 0x40, 'error': 0x10}   # MB_ICONASTERISK, MB_ICONHAND


# ---- pure logic -----------------------------------------------------------

def label(item):
    """The words shown: '저장했어요' or '저장했어요 ×3'."""
    return item['text'] if item['count'] < 2 else f"{item['text']} ×{item['count']}"


class NoticeStack:
    """The notes on screen, oldest first. No Tk."""

    def __init__(self, limit=LIMIT, merge_seconds=MERGE_SECONDS):
        self.limit = max(1, int(limit))
        self.merge_seconds = float(merge_seconds)
        self.items = []
        self.serial = 0

    def add(self, text, level, now):
        """Returns (how, item, dropped): how is 'merged' or 'added'; dropped
        are the older notes pushed out by the limit."""
        text = str(text)
        level = level if level in LEVELS else 'info'
        for item in self.items:
            if item['text'] == text and now - item['at'] <= self.merge_seconds:
                item['count'] += 1
                item['at'] = now
                if level == 'error':        # a merged error stays an error
                    item['level'] = 'error'
                return 'merged', item, []
        self.serial += 1
        item = dict(id=self.serial, text=text, level=level, count=1, at=now, first=now)
        self.items.append(item)
        dropped = []
        while len(self.items) > self.limit:
            dropped.append(self.items.pop(0))
        return 'added', item, dropped

    def remove(self, item_id):
        before = len(self.items)
        self.items = [i for i in self.items if i['id'] != item_id]
        return len(self.items) != before

    def clear(self):
        gone, self.items = self.items, []
        return gone

    def newest_first(self):
        return list(reversed(self.items))


def stack_positions(work, sizes, place='bottom-right', margin=MARGIN, gap=GAP):
    """Top-left corners for notes of the given sizes (newest first; the newest
    is nearest the corner). work = (left, top, right, bottom)."""
    left, top, right, bottom = (int(v) for v in work)
    place = place if place in PLACES else 'bottom-right'
    vertical, horizontal = place.split('-')
    out = []
    edge = bottom - margin if vertical == 'bottom' else top + margin
    for w, h in sizes:
        w, h = int(w), int(h)
        if horizontal == 'right':
            x = right - margin - w
        elif horizontal == 'left':
            x = left + margin
        else:
            x = left + (right - left - w) // 2
        x = max(left, min(x, right - w))
        if vertical == 'bottom':
            y = edge - h
            edge = y - gap
        else:
            y = edge
            edge = y + h + gap
        out.append((x, y))
    return out


def colours(level):
    """(background, text, border) for a level, from ui_theme when it loads."""
    try:
        import ui_theme as t
        table = {'info': (t.WHITE, t.INK, t.EDGE), 'done': (t.GREEN_BG, t.GREEN, t.GREEN),
                 'error': (t.RED_BG, t.RED, t.RED)}
    except Exception:
        table = {'info': ('#FFFFFF', '#14161F', '#C6CAD8'), 'done': ('#E9F8EE', '#1E9E4A', '#1E9E4A'),
                 'error': ('#FDECEE', '#C92A3B', '#C92A3B')}
    return table.get(level, table['info'])


# ---- Windows helpers ------------------------------------------------------

_user = None


def user32():
    """A private user32 handle with its own argtypes (not the shared
    ctypes.windll.user32, which other modules configure). None off Windows."""
    global _user
    if _user is None and sys.platform == 'win32':
        try:
            import ctypes
            from ctypes import wintypes as w
            u = ctypes.WinDLL('user32', use_last_error=True)
            u.GetParent.argtypes = [w.HWND]; u.GetParent.restype = w.HWND
            u.GetAncestor.argtypes = [w.HWND, w.UINT]; u.GetAncestor.restype = w.HWND
            u.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]; u.GetWindowLongW.restype = ctypes.c_long
            u.SetWindowLongW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_long]; u.SetWindowLongW.restype = ctypes.c_long
            u.SetWindowDisplayAffinity.argtypes = [w.HWND, w.DWORD]; u.SetWindowDisplayAffinity.restype = w.BOOL
            u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]; u.ShowWindow.restype = w.BOOL
            u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
            u.SetWindowPos.restype = w.BOOL
            u.GetForegroundWindow.argtypes = []; u.GetForegroundWindow.restype = w.HWND
            u.SetForegroundWindow.argtypes = [w.HWND]; u.SetForegroundWindow.restype = w.BOOL
            u.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]; u.MonitorFromWindow.restype = w.HMONITOR
            u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.c_void_p]; u.GetMonitorInfoW.restype = w.BOOL
            _user = u
        except Exception:
            _user = False
    return _user or None


def top_hwnd(widget):
    """The outer (wrapper) window of a Tk toplevel, or None."""
    u = user32()
    if u is None:
        return None
    try:
        inner = widget.winfo_id()
        return u.GetParent(inner) or u.GetAncestor(inner, GA_ROOT) or None
    except Exception:
        return None


def work_area(root):
    """(left, top, right, bottom) of the work area of the monitor holding the
    root window; the root's screen size when that cannot be read."""
    u = user32()
    if u is not None:
        try:
            import ctypes
            from ctypes import wintypes as w

            class MONITORINFO(ctypes.Structure):
                _fields_ = [('cbSize', w.DWORD), ('rcMonitor', w.RECT), ('rcWork', w.RECT), ('dwFlags', w.DWORD)]

            hwnd = top_hwnd(root)
            monitor = u.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) if hwnd else None
            if monitor:
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if u.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    r = info.rcWork
                    if r.right > r.left and r.bottom > r.top:
                        return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    try:
        return 0, 0, int(root.winfo_screenwidth()), int(root.winfo_screenheight())
    except Exception:
        return 0, 0, 1920, 1080


def make_quiet(hwnd):
    """Never activated, not in the task bar, left out of screen capture.
    Returns True when the capture exclusion was accepted."""
    u = user32()
    if u is None or not hwnd:
        return False
    try:
        style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
        want = style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
        if want != style:
            u.SetWindowLongW(hwnd, GWL_EXSTYLE, want)
    except Exception:
        pass
    try:
        return bool(u.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


# ---- the window part --------------------------------------------------------

class Notices:
    """Quiet notes for a Tk root. show() returns True when a note is shown
    (or merged into one on screen), False when notes are switched off."""

    def __init__(self, root, enabled=True, sound=False, place='bottom-right', seconds=4,
                 clock=time.monotonic):
        self.root = root
        self.enabled = bool(enabled)
        self.sound = bool(sound)
        self.place = place if place in PLACES else 'bottom-right'
        self.seconds = max(.5, float(seconds))
        self.clock = clock
        self.stack = NoticeStack()
        self.slots = []           # reused Toplevels: [window, frame, text label, hwnd]
        self.timers = {}          # item id -> after id
        self.excluded = None      # True/False after the first window: capture exclusion accepted

    # -- public --
    def show(self, text, level='info'):
        if not self.enabled or not str(text).strip():
            return False
        how, item, dropped = self.stack.add(text, level, self.clock())
        for old in dropped:
            self._cancel(old['id'])
        self._cancel(item['id'])
        try:
            self.timers[item['id']] = self.root.after(int(self.seconds * 1000), self._expire, item['id'])
        except Exception:
            pass
        if self.sound:
            self._beep(item['level'])
        self._render()
        return True

    def close_all(self):
        for item in self.stack.clear():
            self._cancel(item['id'])
        self._render()

    def set_enabled(self, value):
        self.enabled = bool(value)
        if not self.enabled:
            self.close_all()

    def destroy(self):
        self.close_all()
        for slot in self.slots:
            try:
                slot[0].destroy()
            except Exception:
                pass
        self.slots = []

    # -- inside --
    def _cancel(self, item_id):
        after = self.timers.pop(item_id, None)
        if after is not None:
            try:
                self.root.after_cancel(after)
            except Exception:
                pass

    def _expire(self, item_id):
        self.timers.pop(item_id, None)
        if self.stack.remove(item_id):
            self._render()

    def _beep(self, level):
        try:
            import winsound
            winsound.MessageBeep(BEEPS.get(level, 0x40))
        except Exception:
            pass

    def _slot(self, index):
        while len(self.slots) <= index:
            self.slots.append(self._new_window())
        return self.slots[index]

    def _new_window(self):
        """A note window made once and reused. It is first mapped fully
        transparent and off screen, made quiet, then hidden; after that it is
        only shown with SetWindowPos/ShowWindow without activation."""
        import tkinter as tk
        try:
            import ui_theme
            font = ui_theme.font(13)
            pad = ui_theme.px(14), ui_theme.px(8)
        except Exception:
            font, pad = ('맑은 고딕', -13), (14, 8)
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes('-topmost', True)
        try:
            win.attributes('-alpha', 0.0)
        except tk.TclError:
            pass
        win.geometry('1x1+-32000+-32000')
        frame = tk.Frame(win, highlightthickness=1, bd=0)
        frame.pack(fill='both', expand=True)
        text = tk.Label(frame, justify='center', anchor='center', font=font,
                        padx=pad[0], pady=pad[1], wraplength=420)
        text.pack(fill='both', expand=True)
        u = user32()
        before = u.GetForegroundWindow() if u is not None else None
        win.deiconify()
        win.update_idletasks()
        hwnd = top_hwnd(win)
        excluded = make_quiet(hwnd)
        self.excluded = excluded if self.excluded is None else (self.excluded and excluded)
        if u is not None and hwnd:
            # Mapping a Tk window can activate it once; give the focus straight back.
            if before and u.GetForegroundWindow() == hwnd:
                u.SetForegroundWindow(before)
            u.ShowWindow(hwnd, SW_HIDE)
        else:
            win.withdraw()
        try:
            win.attributes('-alpha', 0.96)
        except tk.TclError:
            pass
        return [win, frame, text, hwnd]

    def _render(self):
        items = self.stack.newest_first()
        try:
            shown = []
            for index, item in enumerate(items):
                win, frame, text, hwnd = self._slot(index)
                back, ink, edge = colours(item['level'])
                frame.configure(bg=back, highlightbackground=edge, highlightcolor=edge)
                text.configure(text=label(item), bg=back, fg=ink)
                win.update_idletasks()
                shown.append((win, hwnd, win.winfo_reqwidth(), win.winfo_reqheight()))
            places = stack_positions(work_area(self.root), [(w, h) for _, _, w, h in shown], self.place)
            u = user32()
            for (win, hwnd, w, h), (x, y) in zip(shown, places):
                if u is not None and hwnd:
                    # Tk keeps its own idea of the geometry and would move the
                    # window back on the next idle round; tell it the same place.
                    # (The window is still mapped for Tk, so this never maps or
                    # activates it.)
                    win.geometry(f'{w}x{h}+{x}+{y}')
                    win.update_idletasks()
                    make_quiet(hwnd)          # Tk may rewrite the style; set it again
                    u.SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
                    u.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                else:
                    win.geometry(f'{w}x{h}+{x}+{y}')
                    win.deiconify()
            for win, frame, text, hwnd in self.slots[len(items):]:
                if u is not None and hwnd:
                    u.ShowWindow(hwnd, SW_HIDE)
                else:
                    win.withdraw()
        except Exception:
            # A note must never break the run; the main window's status line still says it.
            pass
