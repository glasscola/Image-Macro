"""How often a work runs, chosen right under its button (12-24): a number with
- and +, and a switch for '계속 반복'. No window of its own and nothing to
confirm: what is seen when it closes is kept as one change (one undo), Esc
leaves everything as it was."""
import tkinter as tk

import editor_model as em
import ui_theme as t
from editor_menu import Popup

MOST = 100000
FOREVER, AGAIN = '계속 반복', '다시 보일 때마다'


def words(n, again=False):
    return f'{n:,}회' if n else AGAIN if again else FOREVER


def read(text):
    """The number typed, or None."""
    text = text.strip().replace(',', '')
    if not (text.isascii() and text.isdigit() and len(text) <= len(str(MOST))):
        return None
    return int(text) if 1 <= int(text) <= MOST else None


class RepeatPanel(Popup):
    def __init__(self, app, anchor):
        super().__init__(app, anchor)
        n = app.tab_options.get('workflow_repeats', 1)
        again = bool(not n and app.tab_options.get('repeat_on_reappear'))
        self.first, self.n = (n, again), n or 1
        self.mode = 'count' if n else 'again' if again else 'forever'
        p = t.px
        box = tk.Frame(self.panel, bg=t.WHITE)
        box.pack(fill='both', expand=True, padx=p(10), pady=p(8))
        tk.Label(box, text='반복 횟수', bg=t.WHITE, fg=t.INK, font=t.font(14, True)).pack(anchor='w')
        row = tk.Frame(box, bg=t.WHITE)
        row.pack(fill='x', pady=(p(6), p(10)))
        self.less = t.Btn(row, '−', lambda: self.step(-1), 'plain', width=40, height=38, size=18, pad=4)
        self.less.pack(side='left')
        self.more = t.Btn(row, '+', lambda: self.step(1), 'plain', width=40, height=38, size=18, pad=4)
        self.more.pack(side='right')
        self.field = t.Field(row, str(self.n), 8, on_key=self.typed, justify='center', size=16)
        self.field.pack(side='left', fill='x', expand=True, padx=p(6))
        entry = self.field.entry
        for key, d in (('Up', 1), ('Down', -1)):
            entry.bind(f'<{key}>', lambda _, d=d: (self.step(d), 'break')[1])
        for key in ('Return', 'KP_Enter'):
            entry.bind(f'<{key}>', lambda _: (self.dismiss(), 'break')[1])
        self.window.bind('<Escape>', lambda _: self.cancel())
        tk.Frame(box, bg=t.LINE, height=1).pack(fill='x', pady=(0, p(6)))
        self.switches = {}
        self.switch(box, 'forever', FOREVER)
        if again or em.begins_with_image(app.tab_steps):      # each time that image comes back
            self.switch(box, 'again', AGAIN)
        self.paint()

    def switch(self, box, mode, text):
        line = tk.Frame(box, bg=t.WHITE)
        line.pack(fill='x', pady=t.px(3))
        tk.Label(line, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14)).pack(side='left', padx=(0, t.px(24)))
        self.switches[mode] = t.Toggle(line, self.mode == mode, lambda on: self.turn(mode, on), text=text, width=92, height=32)
        self.switches[mode].pack(side='right')

    def value(self):
        """(how many times, 0 without an end; each time the image comes back)"""
        return (self.n if self.mode == 'count' else 0), self.mode == 'again'

    def paint(self):
        count = self.mode == 'count'
        self.field.entry.configure(state='normal' if count else 'disabled')
        self.less.set(state='normal' if count and self.n > 1 else 'disabled')
        self.more.set(state='normal' if count and self.n < MOST else 'disabled')
        for mode, w in self.switches.items():
            w.value = self.mode == mode
            w.paint()
        self.anchor.set(text=words(*self.value()))

    def step(self, d):
        if self.mode == 'count':
            self.n = max(1, min(MOST, self.n + d))
            self.field.var.set(str(self.n))         # typed() paints
            self.field.entry.icursor('end')

    def typed(self, text):
        """A number that cannot be is marked; the last good one stays."""
        n = read(text)
        self.field.mark(t.RED if n is None else t.ACCENT if self.field.focus_get() is self.field.entry else t.EDGE)
        if n is not None:
            self.n = n
            self.paint()

    def turn(self, mode, on):
        self.mode = mode if on else 'count'
        if self.mode == 'count':
            self.field.var.set(str(self.n))
        self.paint()
        if self.mode == 'count':
            self.type_here()

    def type_here(self):
        self.field.entry.focus_set()
        self.field.entry.select_range(0, 'end')

    def cancel(self):
        n, again = self.first
        self.field.var.set(str(n or 1))         # (what was typed is given up: nothing to say about it)
        self.n, self.mode = n or 1, 'count' if n else 'again' if again else 'forever'
        self.dismiss()

    def dismiss(self, back=True):
        if not self.window.winfo_exists():
            return
        super().dismiss(back)
        app, now = self.app, self.value()
        wrong = self.mode == 'count' and read(self.field.var.get()) is None
        if getattr(app, 'destroying', False):
            return
        if now != self.first and app.editable():
            app.save_cycles(*now)
        else:
            app.update_header()             # the button says again what is kept
        if wrong:                           # (it went back to the old number without a word, 12-27)
            app.say(f'1~{MOST:,} 사이 정수만 쓸 수 있어요. {self.n:,}회로 두었어요.', 'warn')


def open_repeat(app):
    """Under the button above the list. Returns the panel."""
    app.repeat_panel = panel = RepeatPanel(app, app.cycle_button)
    panel.show()
    if panel.mode == 'count':
        panel.type_here()
    return panel
