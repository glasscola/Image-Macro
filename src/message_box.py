"""Messages and questions in the program's own look, called like
tkinter.messagebox. While the window they belong to cannot be seen (it is
folded away during a capture, or not made yet) Windows' own box is used."""
import tkinter as tk
from tkinter import messagebox as native

import ui_theme as t
from at_once import drawn_first

WIDE = 380


def _place(win, over):
    """Over the middle of its window, whole on the screen that window is on."""
    from desktop import monitors
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    x = over.winfo_rootx() + (over.winfo_width() - w) // 2
    y = over.winfo_rooty() + max(t.px(40), (over.winfo_height() - h) // 3)
    try:
        cx, cy = over.winfo_rootx() + over.winfo_width() // 2, over.winfo_rooty() + over.winfo_height() // 2
        a, b, c, d = next(m['rect'] for m in monitors() if m['rect'][0] <= cx < m['rect'][0] + m['rect'][2]
                          and m['rect'][1] <= cy < m['rect'][1] + m['rect'][3])
        x, y = max(a, min(x, a + c - w)), max(b, min(y, b + d - h - t.px(60)))
    except (StopIteration, OSError, RuntimeError):
        pass
    win.geometry(f'+{x}+{y}')


def _show(title, text, over, choices, closed):
    """choices: [(words, value, look)], the last one is what Enter does.
    closed: the value of Esc and the X."""
    said = [closed]
    before = over.grab_current()
    focus = over.focus_get()
    win = drawn_first(tk.Toplevel(over))
    win.question = True
    win.withdraw()
    win.title(title)
    win.configure(bg=t.WHITE)
    win.resizable(False, False)
    win.transient(over)

    def end(value):
        said[0] = value
        win.destroy()
    tk.Label(win, text=title, bg=t.WHITE, fg=t.INK, font=t.font(16, True), anchor='w', justify='left',
             wraplength=t.px(WIDE)).pack(fill='x', padx=t.px(22), pady=(t.px(20), t.px(8)))
    tk.Label(win, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14), anchor='w', justify='left',
             wraplength=t.px(WIDE)).pack(fill='x', padx=t.px(22))
    foot = tk.Frame(win, bg=t.WHITE)
    foot.pack(fill='x', padx=t.px(22), pady=(t.px(20), t.px(18)))
    for n, (words, value, look) in enumerate(reversed(choices)):
        b = t.Btn(foot, words, lambda v=value: end(v), look, height=38, size=14, pad=18)
        b.pack(side='right', padx=(t.px(8), 0))
        if not n:
            first = b
    tk.Frame(win, bg=t.WHITE, width=t.px(WIDE + 44)).pack()
    win.protocol('WM_DELETE_WINDOW', lambda: end(closed))
    win.bind('<Escape>', lambda _: end(closed))
    _place(win, over)
    win.deiconify()
    t.dress(win)
    win.lift()
    win.wait_visibility()
    win.grab_set()
    first.focus_set()
    over.wait_window(win)
    for step in (lambda: before is not None and before.winfo_exists() and before.grab_set(),
                 lambda: focus is not None and focus.winfo_exists() and focus.focus_set()):
        try:
            step()
        except tk.TclError:
            pass
    return said[0]


def _over(parent):
    """The window to stand over, or None when it cannot be seen."""
    try:
        over = (parent or tk._default_root).winfo_toplevel()
        return over if over.winfo_viewable() else None
    except (AttributeError, tk.TclError):
        return None


def _tell(kind, title, text, parent):
    over = _over(parent)
    if over is None:
        return getattr(native, kind)(title, text, parent=parent)
    _show(title, text, over, [('확인', 'ok', 'primary')], 'ok')
    return 'ok'


def showinfo(title, text, parent=None):
    return _tell('showinfo', title, text, parent)


def showwarning(title, text, parent=None):
    return _tell('showwarning', title, text, parent)


def showerror(title, text, parent=None):
    return _tell('showerror', title, text, parent)


def askyesno(title, text, parent=None, yes='확인', no='취소', danger=False):
    """True only for the button that does it."""
    over = _over(parent)
    if over is None:
        return native.askyesno(title, f'{text}\n\n예: {yes}\n아니요: {no}', parent=parent)
    return _show(title, text, over, [(no, False, 'plain'), (yes, True, 'danger' if danger else 'primary')], False)


def askyesnocancel(title, text, parent=None, yes='예', no='아니요'):
    """True, False, or None when nothing is to happen."""
    over = _over(parent)
    if over is None:
        return native.askyesnocancel(title, f'{text}\n\n예: {yes}\n아니요: {no}', parent=parent)
    return _show(title, text, over, [('취소', None, 'plain'), (no, False, 'plain'), (yes, True, 'primary')], None)
