"""'따라 하기' (12-27): one bubble at a time on the real window, beside what to press next. It is pressed for real; the
bubble goes on by itself when that is done, whatever way it was done: what comes next is read from the window as it
is (advice), never from a list of steps that could get out of step with it. Nothing is locked meanwhile."""
import ctypes
import tkinter as tk

import ui_theme as t
from help_overlay import around, bubble_place

ONCE_RUN = 'next', 'mouse', 'try', 'run'         # what need not be told any more after a run
EVERY = 200                 # ms between two looks at the window


def adders(app, *keys):
    """The buttons that add a step, where they are now (the left side, or its narrow form)."""
    where = app.sidebar if app.side_shown else app.rail
    out = [where.adders[k] for k in keys if k in where.adders]
    if 'record' in keys and hasattr(where, 'record'):
        out.append(where.record)
    if 'capture' in keys and hasattr(where, 'add_image'):
        out.append(where.add_image)
    return out


def next_place(app):
    """'다음 할 일' of the chosen node, else the last one that can be seen."""
    v = app.flow_view
    boxes = [(uid in app.selected, v.on_screen(box)) for (uid, port), box in getattr(v, 'port_boxes', {}).items() if port in ('next', 'yes')]
    boxes = [(chosen, box) for chosen, box in boxes if box]
    return max(reversed(boxes), key=lambda b: b[0])[1] if boxes else None


def first_place(app):
    v = app.flow_view
    a = v.canvas.bbox('first')
    return v.on_screen(tuple(q / v.z for q in a)) if a else None


def need_place(app):
    """The node whose window is still to be chosen."""
    for n in app.flow_view.nodes.values():
        if n.kind == 'lane' and n.data.get('need'):
            a, b = n.data['need']
            return app.flow_view.on_screen((a, n.y + 10, b, n.y + 38))
    return None


def advice(app, done):
    """(its name, what to point at, words, can it be passed over) for the window as it is now, or None."""
    if app.start_box.winfo_manager():
        return 'start', lambda: around(app.start_cards[:3]), '만들고 싶은 것을 하나 눌러 보세요', False
    page = app.page_name() if app.page is not None else ''
    if page == 'capture':
        return 'capture', app.page.ok, '찾을 이미지가 맞으면 ‘적용’을 누르세요. 이름은 바꾸지 않아도 돼요', False
    if page == 'preview':
        done.add('try')
        return 'try end', app.page.close, '클릭하지 않고 순서만 보여 줘요. 다 봤으면 여기로 돌아가세요', False
    if page:
        return None
    if app.recorder:
        return 'record', app.record_button, f'평소처럼 해 보세요. 끝나면 {app.hotkey_name("record_end")} 키를 누르세요', False
    if app.runner:
        done.update(ONCE_RUN)
        return 'stop', app.stop_button, f'지금 실행하고 있어요. 멈추려면 여기나 {app.hotkey_name("stop")} 키를 누르세요', False
    if app.making is not None and app.tab_steps:
        return 'back', app.make_bar.back, '다 넣었으면 여기를 눌러 노드로 돌아가세요', False
    if app.mode == 'flow':
        if not app.tab_steps:
            return 'first', lambda: first_place(app), '여기를 눌러 첫 노드를 만드세요. 이미지로 시작할지 키보드로 시작할지 고르면 돼요', False
        if need_place(app):
            return 'window', lambda: need_place(app), '어느 창에 키를 보낼지 골라 주세요', False
        bare = [s['id'] for s in app.tab_steps if s['kind'] == 'image' and not s['children']]
        if bare and 'next' not in done:          # found and nothing done about it: most want it clicked
            return 'act', lambda: next_place(app), '찾은 다음 할 일을 여기서 고르세요. 그 자리를 누르려면 ‘찾은 위치 클릭’이에요', True
        rest = (('next', lambda: next_place(app), '이어서 할 일이 있으면 여기를 누르세요. 없으면 ‘다음’'),
                *((('mouse', app.flow_view.mouse_row, '노드가 여러 개일 때 누구 마우스로 클릭할지 골라요. ‘노드마다 따로’면 동시에 클릭해요'),)
                  if len(app.tab_steps) > 1 else ()))
    else:
        keys = app.work_kind(app.active_tab) == 'keys'
        what = (lambda: around(adders(app, 'key', 'text', 'record') if app.side_shown else list(app.rail.adders.values()))) if keys else (lambda: around(adders(app, 'capture')))
        if not app.tab_steps:
            return 'add', what, '누를 키나 글자를 넣어 보세요. ‘녹화’를 누르면 실제로 한 그대로 기록해요' if keys else '화면에서 눌러야 할 버튼을 캡처하세요', False
        rest = ('next', what, '더 할 일이 있으면 이어서 넣으세요. 없으면 ‘다음’'),
    rest += (('try', app.preview_button, '클릭하지 않고 먼저 시험해 볼 수 있어요'),
             ('run', app.run_button, f'이제 실행해 보세요. 멈출 때는 {app.hotkey_name("stop")} 키를 누르세요'),
             ('save', app.file_button, '마음에 들면 여기서 저장하세요. 그 뒤로는 고칠 때마다 저절로 저장돼요'))
    return next(((name, what, words, True) for name, what, words in rest if name not in done), None)


class Coach:
    def __init__(self, app):
        self.app, self.done, self.shown, self.place, self.job = app, set(), None, None, None
        p = t.px
        self.ring = [tk.Frame(app, bg=t.ACCENT) for _ in range(4)]
        self.box = box = tk.Frame(app, bg=t.ACCENT, padx=p(14), pady=p(10))
        self.words = tk.Label(box, bg=t.ACCENT, fg=t.WHITE, font=t.font(16, True), wraplength=p(330), justify='left')
        self.words.pack(anchor='w')
        row = tk.Frame(box, bg=t.ACCENT)
        row.pack(anchor='e', pady=(p(8), 0))
        self.next = t.Btn(row, '다음', self.go_on, 'plain', height=32, size=14, pad=14)
        t.Btn(row, '그만하기', self.end, 'plain', height=32, size=14, pad=10).pack(side='right')
        self.tick()

    def go_on(self):
        self.done.add('next' if self.shown == 'act' else self.shown)
        self.look()

    def tick(self):
        if not self.app.winfo_exists():
            return
        self.look()
        if self.job is not False:
            self.job = self.app.after(EVERY, self.tick)

    def busy(self):
        """A dialog, the help or the drawing on the screen has the word now."""
        return self.app.help_layer is not None or self.app.state() != 'normal' and self.app.state() != 'zoomed' or bool(self.app.grab_current())

    def look(self):
        app = self.app
        if app.runner:
            self.done.update(ONCE_RUN)      # also when the window went down for the run
        now = None if self.busy() else advice(app, self.done)
        if now is None:
            self.hide()
            if not self.busy() and app.page is None and 'save' in self.done:
                self.end(told=True)
            return
        name, what, words, passes = now
        box = around([what]) if isinstance(what, tk.Misc) else what()
        if not box:
            if passes and isinstance(what, tk.Misc) or name in ('next', 'act'):
                self.done.add('next' if name == 'act' else name)         # not to be seen here: the next one
            self.hide()
            return
        if (name, words) != (self.shown, self.words.cget('text')):
            self.shown = name
            self.words.configure(text=words)
            if passes != bool(self.next.winfo_manager()):
                self.next.pack(side='right', padx=(0, t.px(8))) if passes else self.next.pack_forget()
            self.next.set(text='끝내기' if name == 'save' else '다음')
            self.place = None
        x0, y0 = app.winfo_rootx(), app.winfo_rooty()
        box = tuple(round(v) for v in (box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0))
        window = app.winfo_width(), app.winfo_height()
        if (box, window) != self.place:
            self.put(box, window)

    def put(self, box, window):
        self.place = box, window
        (a, b, c, d), m, n = box, t.px(3), t.px(3)
        for f, (x, y, w, h) in zip(self.ring, ((a - m, b - m, c - a + 2 * m, n), (a - m, d + m - n, c - a + 2 * m, n),
                                               (a - m, b - m, n, d - b + 2 * m), (c + m - n, b - m, n, d - b + 2 * m))):
            f.place(x=x, y=y, width=max(1, w), height=max(1, h))
            f.lift()
        self.box.update_idletasks()
        x, y, _ = bubble_place(box, (self.box.winfo_reqwidth(), self.box.winfo_reqheight()), window, t.px, 8)
        self.box.place(x=x, y=y)
        w, h, r = self.box.winfo_reqwidth(), self.box.winfo_reqheight(), t.px(18)
        region = ctypes.WinDLL('gdi32').CreateRoundRectRgn(0, 0, w + 1, h + 1, r, r)       # round, like the help's
        ctypes.WinDLL('user32').SetWindowRgn(self.box.winfo_id(), region, True)
        self.box.lift()

    def hide(self):
        if self.place is not None or self.shown is not None:
            self.place = self.shown = None
            for w in (*self.ring, self.box):
                w.place_forget()

    def end(self, told=False):
        if self.job:
            self.app.after_cancel(self.job)
        self.job = False
        for w in (*self.ring, self.box):
            w.destroy()
        self.app.coach = None
        self.app.say('따라 하기를 마쳤어요. 궁금한 버튼은 ‘도움말’에서 볼 수 있어요.' if told else '따라 하기를 껐어요. ‘도움말’에서 다시 켤 수 있어요.')
