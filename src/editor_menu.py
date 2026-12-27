"""Menus drawn like the rest of the editor: under a button (open_editor_menu)
or at a place on the screen (open_menu_at). The grey menus of Windows are not
used anywhere (12-24)."""
import ctypes
import os
import tkinter as tk

import ui_theme as t
from at_once import drawn_first
from desktop import monitors
from screen_ui import user


class Popup:
    """A window without a frame that closes on Esc, a click elsewhere, when the
    window under it moves, changes its size or is made small, and when another
    program comes to the front (12-24: Windows handles the title bar itself, so
    Tk hears of no click there and the list stayed behind on the screen).
    Put things into .panel, then show() it."""
    serial = 0

    def __init__(self, app, anchor=None):
        self.app, self.anchor = app, anchor
        self.owner = anchor.winfo_toplevel() if anchor is not None else app
        # Read now: a panel that is drawn anew meanwhile takes the button away (12-24).
        self.under = (anchor.winfo_rootx(), anchor.winfo_rooty(), anchor.winfo_height()) if anchor is not None else None
        self.before = app.grab_current()
        self.window = w = drawn_first(tk.Toplevel(self.owner))
        w.withdraw()
        w.transient(self.owner)
        w.overrideredirect(True)
        edge = tk.Frame(w, bg=t.EDGE, padx=1, pady=1)
        edge.pack(fill='both', expand=True)
        self.panel = tk.Frame(edge, bg=t.WHITE, padx=t.px(5), pady=t.px(5))
        self.panel.pack(fill='both', expand=True)
        self.choices, self.job, self.away = [], None, 0
        app.last_menu = w
        w.bind('<ButtonPress-1>', self.outside)
        w.bind('<ButtonPress-3>', self.outside)
        w.bind('<Escape>', lambda _: self.dismiss())

    def follow(self):
        """Watch the window it belongs to. A tag of its own: taking a bound function
        off a widget would take the window's other functions with it."""
        Popup.serial += 1
        self.tag, self.kept = f'Popup{Popup.serial}', self.owner.bindtags()
        self.place, self.ours = self.owner_place(), in_front()
        self.owner.bindtags((*self.kept, self.tag))
        for event in ('<Configure>', '<Unmap>'):
            self.owner.bind_class(self.tag, event, lambda _: self.look())
        self.job = self.window.after(150, self.look, True)

    def owner_place(self):
        o = self.owner
        return o.winfo_rootx(), o.winfo_rooty(), o.winfo_width(), o.winfo_height(), o.winfo_viewable()

    def look(self, again=False):
        """Close when the owner moved or another program is in front."""
        try:
            if not self.window.winfo_exists():
                return
            front = in_front()
            self.away = self.away + again if self.ours and not front else 0
            if self.away > 1:                     # seen twice: while windows change places another one, or none, is in front for a moment
                self.dismiss(back=False)          # its keys belong to that program now
            elif self.owner_place() != self.place:
                self.dismiss()
            else:
                self.ours = front or self.away > 0
                if again:
                    self.job = self.window.after(150, self.look, True)
        except tk.TclError:
            pass                                  # the program is being closed

    def unfollow(self):
        if self.job is not None:
            self.window.after_cancel(self.job)
            self.job = None
            if self.owner.winfo_exists():
                self.owner.bindtags(self.kept)
                for event in ('<Configure>', '<Unmap>'):
                    self.owner.unbind_class(self.tag, event)

    def dismiss(self, back=True):
        w = self.window
        if not w.winfo_exists():
            return
        self.unfollow()
        w.grab_release()
        if back and w.focus_get() is not None:      # handed over while this window still has the keys:
            to = next((q for q in (self.anchor, self.owner) if q is not None and q.winfo_exists() and q.winfo_viewable()), self.owner)
            to.focus_force()             # afterwards nothing has them
        w.destroy()
        if self.before is not None and self.before.winfo_exists():
            self.before.grab_set()

    def invoke(self, command):
        self.dismiss()
        command()

    def turn_into(self, command):
        """command opens another one in the place of this: it goes when that one stands there.
        (Closed first, there was nothing for a moment, 12-26.)"""
        w = self.window
        self.unfollow()
        w.grab_release()
        if self.before is not None and self.before.winfo_exists():
            self.before.grab_set()
        try:
            command()
        finally:
            self.give_way(self.app.last_menu)

    def give_way(self, other):
        if other is not self.window and other.winfo_exists() and float(other.attributes('-alpha')) < 1:
            self.window.after(10, self.give_way, other)
        else:
            self.window.destroy()

    def outside(self, event):
        w = self.window
        if not (w.winfo_rootx() <= event.x_root < w.winfo_rootx() + w.winfo_width()
                and w.winfo_rooty() <= event.y_root < w.winfo_rooty() + w.winfo_height()):
            self.dismiss()

    def move_focus(self, delta):
        if self.choices:
            now = self.window.focus_get()
            index = self.choices.index(now) if now in self.choices else -1 if delta > 0 else 0
            self.choices[(index + delta) % len(self.choices)].focus_set()
        return 'break'

    def keys(self, **steps):
        """keys(Up=-1, Down=1): what the arrow keys move by."""
        for key, d in steps.items():
            self.window.bind(f'<{key}>', lambda _, d=d: self.move_focus(d))

    def show(self, x=None, y=None, above=False, middle=False):
        """At (x, y) on the screen, or under the anchor; whole on its screen.
        above: y is where it ends. middle: x is its middle."""
        w = self.window
        w.update_idletasks()
        width, height = w.winfo_reqwidth(), w.winfo_reqheight()
        top_of = None
        if x is None:
            x, top_of, tall = self.under
            y = top_of + tall + 4
        x, y = int(x), int(y)
        left, top, wide, high = screen_at(x, y if top_of is None else top_of)
        if above:
            y -= height
        if middle:
            x = max(self.owner.winfo_rootx(), x - width // 2)
        right = self.owner.winfo_rootx() + self.owner.winfo_width()
        if top_of is not None and width <= self.owner.winfo_width():
            x = min(x, right - width)           # inside its own window when it can be
        x = max(left, min(x, left + wide - width))
        if y + height > top + high:
            y = top_of - height - 4 if top_of is not None else top + high - height
        y = max(top, y)
        w.deiconify()
        w.update_idletasks()
        user.SetWindowPos(user.GetAncestor(w.winfo_id(), 2), 0, x, y, width, height, 0x0014)
        w.grab_set()
        (self.choices[0] if self.choices else w).focus_set()
        self.follow()
        return w


def in_front():
    """A window of this program is the one in front."""
    pid = ctypes.c_ulong()
    user.GetWindowThreadProcessId(ctypes.c_void_p(user.GetForegroundWindow()), ctypes.byref(pid))
    return pid.value == os.getpid()


def screen_at(x, y):
    """The rectangle of the monitor a point is on (the first one otherwise)."""
    rects = [m['rect'] for m in monitors()]
    return next((r for r in rects if r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]), rects[0] if rects else (0, 0, 1280, 720))


def fill(popup, entries, least=0):
    """Lines of a menu: (label, command, enabled, chosen), or None for a thin line."""
    lines = [e for e in entries if e is not None]
    tall = len(lines) > 14
    wide = max([t.text_width(e[0], t.px(14)) for e in lines] or [0]) / t.SCALE[0] + 48
    for entry in entries:
        if entry is None:
            tk.Frame(popup.panel, bg=t.LINE, height=1).pack(fill='x', padx=t.px(6), pady=t.px(4))
            continue
        label, command, enabled, chosen = entry
        b = t.Btn(popup.panel, label, lambda action=command: popup.invoke(action), 'row_on' if chosen else 'row', bold=chosen,
                  width=max(wide, least), height=28 if tall else 34, anchor='w', size=14, pad=10, state='normal' if enabled else 'disabled')
        b.pack(fill='x')
        if enabled:
            popup.choices.append(b)
    popup.keys(Up=-1, Down=1)


def open_editor_menu(app, anchor, entries):
    """A menu under a button. Returns the window."""
    popup = Popup(app, anchor)
    fill(popup, entries, anchor.winfo_width() / t.SCALE[0] - 12)
    return popup.show()


def open_menu_at(app, x, y, entries):
    """The same menu at a place on the screen (a right click). Returns the window."""
    popup = Popup(app)
    fill(popup, entries, 150)
    return popup.show(x, y)
