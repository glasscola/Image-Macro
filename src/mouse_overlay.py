"""v69: whose mouse a run uses (내 마우스로 / 노드마다 따로) and the nodes' mice on screen.

In '노드마다 따로' every node has its own mouse (node_mouse.NodeMouse). Nothing of it
is a real pointer, so this draws one per node: a small arrow with the node's
number. The windows let every click through, never take the focus and are left
out of screen captures; when Windows cannot leave one out it is not shown at
all (the search would see it on top of a picture).
"""
import ctypes
import tkinter as tk
from ctypes import wintypes as win

import ui_theme as t
from screen_ui import exclude

CLEAR = '#010203'
COLORS = ('#2563EB', '#DB2777', '#059669', '#D97706', '#7C3AED', '#0891B2', '#DC2626', '#4D7C0F')
AWAY = 2            # px between the clicked point and the arrow's tip
CLICKED_MS = 220
MOST = 64           # arrows at once (more nodes than this act unseen)
WORDS = {'auto': '내 마우스로', 'manual': '노드마다 따로'}
_GWL_EXSTYLE = -20
_THROUGH = 0x80000 | 0x20 | 0x8000000 | 0x80       # layered, transparent, no activate, tool window

user32 = ctypes.WinDLL('user32')
user32.GetAncestor.argtypes, user32.GetAncestor.restype = [win.HWND, win.UINT], win.HWND
user32.GetWindowLongPtrW.argtypes, user32.GetWindowLongPtrW.restype = [win.HWND, ctypes.c_int], ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [win.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t


def color_of(label):
    """The colour of a node's mouse by its number ('3', in the second of several works '2-3'): the same in the node view."""
    number = str(label).rpartition('-')[2]
    return COLORS[(int(number) - 1) % len(COLORS)] if number.isdigit() else COLORS[0]


class Mark:
    """One node's arrow."""

    def __init__(self, app, label, color):
        p = t.px
        self.top = top = tk.Toplevel(app)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes('-topmost', True)
        top.attributes('-transparentcolor', CLEAR)
        wide = p(26 + 8 * len(label))
        self.canvas = c = tk.Canvas(top, width=wide, height=p(34), bg=CLEAR, highlightthickness=0)
        c.pack()
        c.create_polygon([p(v) for v in (0, 0, 0, 17, 4, 13, 7, 20, 10, 19, 7, 12, 13, 12)],
                         fill=color, outline='#FFFFFF', width=1)
        self.badge = c.create_rectangle(p(10), p(16), wide - 1, p(33), fill=color, outline='#FFFFFF', width=1)
        c.create_text((p(10) + wide) // 2, p(25), text=label, fill='#FFFFFF', font=t.font(12, True))
        self.color, self.job = color, None
        top.update_idletasks()
        hwnd = user32.GetAncestor(top.winfo_id(), 2)
        user32.SetWindowLongPtrW(hwnd, _GWL_EXSTYLE, user32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE) | _THROUGH)
        self.hidden = not exclude(top)

    def move(self, x, y, what):
        if self.hidden:
            return
        self.top.geometry(f'+{x + AWAY}+{y + AWAY}')
        if self.top.state() == 'withdrawn':
            self.top.deiconify()
        if what in ('click', 'text', 'key', 'scroll'):
            self.canvas.itemconfigure(self.badge, fill='#111827')
            if self.job is not None:
                self.top.after_cancel(self.job)
            self.job = self.top.after(CLICKED_MS, self.rest)

    def rest(self):
        self.job = None
        self.canvas.itemconfigure(self.badge, fill=self.color)


class Mice:
    """The arrows of the run going on."""

    def __init__(self, app):
        self.app, self.marks = app, {}
        self.broken = False         # drawing failed: no arrows for the rest of this run

    def show(self, label, x, y, what):
        if self.broken or self.app.runner is None:
            return
        mark = self.marks.get(label)
        if mark is None:
            if len(self.marks) >= MOST:
                return
            mark = self.marks[label] = Mark(self.app, label or '·', color_of(label))
        mark.move(int(x), int(y), what)

    def clear(self):
        for mark in self.marks.values():
            mark.top.destroy()
        self.marks.clear()
        self.broken = False


def event(app, value):
    """A node's mouse moved or acted. Never lets a drawing problem end a run."""
    try:
        app.mice.show(*value)
    except (OSError, tk.TclError, ValueError):
        app.mice.broken = True


def label(app):
    return '내 마우스로 클릭' if app.settings['mouse_mode'] == 'auto' else '내 마우스와 따로 클릭'


def told(mode, nodes):
    """What that means for the nodes there are, beside the choice in the node view."""
    if mode == 'manual':
        return '내 마우스는 그대로 쓸 수 있어요' if nodes < 2 else f'노드 {nodes}개가 마우스를 하나씩 가져서 동시에 클릭해요. 내 마우스는 그대로 쓸 수 있어요'
    return '실행하는 동안 내 마우스가 움직여요' if nodes < 2 else f'노드 {nodes}개가 내 마우스를 차례대로 써요. 실행하는 동안 마우스가 움직여요'


def entries(app):
    mode = app.settings['mouse_mode']
    return [('내 마우스로 클릭 · 실행하는 동안 마우스가 움직여요', lambda: choose(app, 'auto'), True, mode == 'auto'),
            ('내 마우스와 따로 클릭 · 내 마우스는 그대로 쓸 수 있어요', lambda: choose(app, 'manual'), True, mode == 'manual')]


def choose(app, mode):
    app.settings['mouse_mode'] = mode
    app.save_settings()
    app.mouse_button.set(text=label(app))
    app.say('이제 내 마우스를 쓰지 않고 클릭해요. 드래그할 때만 내 마우스를 잠깐 빌렸다가 제자리에 돌려놓아요.'
            if mode == 'manual' else '이제 내 마우스로 클릭해요. 실행하는 동안 마우스가 움직여요.')


def menu(app):
    if app.runner:
        app.refuse('실행 중에는 바꿀 수 없어요. 정지한 뒤 고르세요.')
        return
    app.popup_menu(app.mouse_button, entries(app))
