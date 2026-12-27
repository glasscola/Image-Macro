"""What the small windows of the editor share: margins, lines of entries, the
buttons at the foot (취소, then the one that does it) and one question."""
import tkinter as tk

import ui_theme as t


def form(app, title):
    """(window, body, foot)"""
    win = app.dialog(title)
    foot = tk.Frame(win, bg=t.WHITE)
    foot.pack(side='bottom', fill='x', padx=t.px(20), pady=(t.px(6), t.px(16)))
    body = tk.Frame(win, bg=t.WHITE)
    body.pack(fill='both', expand=True, padx=t.px(20), pady=(t.px(16), t.px(8)))
    win.bind('<Escape>', lambda _: win.destroy())
    return win, body, foot


def buttons(win, foot, text, done, close='취소', wide=True):
    """The last button does what the window is for; returns it."""
    ok = t.Btn(foot, text, done, kind='primary', height=38, size=14, width=96 if wide else None)
    ok.pack(side='right')
    if close:
        t.Btn(foot, close, win.destroy, height=38, size=14, width=88).pack(side='right', padx=t.px(8))
    return ok


def words(parent, text, size=14, bold=False, fg=None, wrap=0, **pack):
    w = tk.Label(parent, text=text, bg=t.WHITE, fg=fg or t.INK, font=t.font(size, bold), justify='left', anchor='w', wraplength=t.px(wrap))
    w.pack(**dict(dict(fill='x'), **pack))
    return w


def line(grid, row, text, value, width=9, unit=''):
    """A named entry in a grid; returns the t.Field and everything in the line."""
    name = tk.Label(grid, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14), anchor='w')
    name.grid(row=row, column=0, sticky='w', pady=t.px(4), padx=(0, t.px(24)))
    field = t.Field(grid, value, width, justify='right')
    field.grid(row=row, column=1, sticky='w', pady=t.px(4))
    after = tk.Label(grid, text=unit, bg=t.WHITE, fg=t.MUTED, font=t.font(13))
    after.grid(row=row, column=2, sticky='w', padx=t.px(8))
    return field, (name, field, after)


def ask(app, title, text, value='', low=None, high=None, whole=False):
    """One text, or one number from low to high. None: cancelled."""
    win, body, foot = form(app, title)
    words(body, text, pady=(0, t.px(8)))
    field = t.Field(body, value if low is None else f'{value:g}', 34 if low is None else 12)
    field.pack(fill='x' if low is None else None, anchor='w')
    note = words(body, '', 13, fg=t.RED, pady=(t.px(4), 0))
    out = []

    def done(_=None):
        said = field.var.get()
        if low is not None:
            try:
                said = int(said) if whole else float(said)
                if not low <= said <= high:
                    raise ValueError
            except ValueError:
                field.bad()
                note.configure(text=f'{low:g}부터 {high:g}까지의 {"정수" if whole else "숫자"}를 적어 주세요.')
                return
        out.append(said)
        win.destroy()
    buttons(win, foot, '확인', done)
    field.entry.bind('<Return>', done)
    field.entry.select_range(0, 'end')
    field.entry.focus_set()
    win.wait_window()
    return out[0] if out else None


def confirm(app, title, text, yes='확인'):
    """A question before something goes; True when the user says so."""
    win, body, foot = form(app, title)
    words(body, text, wrap=360, pady=(t.px(4), t.px(8)))
    out = []
    ok = t.Btn(foot, yes, lambda: (out.append(True), win.destroy()), kind='danger', height=38, size=14, width=96)
    ok.pack(side='right')
    t.Btn(foot, '취소', win.destroy, height=38, size=14, width=88).pack(side='right', padx=t.px(8))
    ok.focus_set()
    win.wait_window()
    return bool(out)
