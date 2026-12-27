"""The small window while recording: a map of the screens with the way the
pointer goes, drawn as it happens, and what was recorded last. It only reads
the pointer's place; nothing is laid over the screen and no input is taken."""
import tkinter as tk

import desktop
import ui_theme as t
import window_scope
from at_once import drawn_first
from screen_ui import screen_point

MAP_W, MAP_H = 300, 128
EVERY = 40                  # ms between two looks at the pointer
TRAIL = 220                 # points kept: about the last nine seconds


def corner(size, screen, avoid):
    """The corner of the screen where a window of this size covers least of the one that is used."""
    (w, h), (x, y, sw, sh), gap = size, screen, t.px(18)
    low = y + sh - h - t.px(64)                     # above the taskbar
    spots = [(x + gap, y + gap), (x + sw - w - gap, y + gap), (x + sw - w - gap, low), (x + gap, low)]
    if avoid is None:
        return spots[0]
    ax, ay, aw, ah = avoid
    return min(spots, key=lambda q: max(0, min(q[0] + w, ax + aw) - max(q[0], ax)) * max(0, min(q[1] + h, ay + ah) - max(q[1], ay)))


class RecordView(tk.Toplevel):
    def __init__(self, app, place, stop, key, only_keys=False, near=None):
        """only_keys: what is recorded goes into a node of keys; near: where the window for it is."""
        super().__init__(app)
        self.app, self.only_keys = app, only_keys
        p = t.px
        drawn_first(self)
        self.title('Image Macro 녹화 중')
        self.attributes('-topmost', True)
        self.resizable(False, False)
        self.configure(bg=t.WHITE, padx=p(14), pady=p(12))
        self.protocol('WM_DELETE_WINDOW', stop)
        self.count, self.trail, self.job = 0, [], None
        head = tk.Frame(self, bg=t.WHITE)
        head.pack(fill='x')
        dot = tk.Canvas(head, width=p(14), height=p(14), bg=t.WHITE, highlightthickness=0)
        dot.create_oval(p(2), p(2), p(12), p(12), fill=t.RED, outline='')
        dot.pack(side='left', padx=(0, p(6)))
        tk.Label(head, text='녹화 중', bg=t.WHITE, fg=t.RED, font=t.font(16, True)).pack(side='left')
        self.steps = tk.Label(head, text='0단계', bg=t.WHITE, fg=t.INK, font=t.font(15, True))
        self.steps.pack(side='right')
        self.place = tk.Label(self, text=f'{place}에 키만 기록해요.\n키를 받을 창을 누르고 치세요.' if only_keys else f'{place}에 기록해요. 하려는 작업을 평소처럼 하세요.', bg=t.WHITE, fg=t.MUTED, font=t.font(13),
                              anchor='w', justify='left', wraplength=p(MAP_W))
        self.place.pack(fill='x', pady=(p(4), p(8)))
        if not only_keys:
            self.build_map()
        self.last = tk.Label(self, text='아직 기록한 입력이 없어요', bg=t.WHITE, fg=t.INK, font=t.font(14), anchor='w', width=10)
        self.last.pack(fill='x', pady=(p(8), p(8)))
        self.end = t.Btn(self, f'녹화 끝내기  {key}', stop, 'record', width=MAP_W, height=42, size=15)
        self.end.pack()
        self.withdraw()                         # shown at its own place at once: one that is moved while it opens is put elsewhere by Windows
        self.update_idletasks()
        first = next((m['rect'] for m in desktop.monitors() if m['rect'][:2] == (0, 0)), None) or desktop.bounds()
        at = corner((self.winfo_reqwidth(), self.winfo_reqheight() + p(34)), first, near or window_scope.front_rect())
        self.geometry(f'+{int(at[0])}+{int(at[1])}')
        self.deiconify()
        self.bind('<Destroy>', lambda e: e.widget is self and self.quiet())
        if not only_keys:
            self.follow()

    def build_map(self):
        """The monitors in their places, as small as the window."""
        p = t.px
        self.left, self.top, w, h = desktop.bounds()
        self.k = min((p(MAP_W) - 4) / max(1, w), (p(MAP_H) - 4) / max(1, h))
        self.dx, self.dy = (p(MAP_W) - w * self.k) / 2, (p(MAP_H) - h * self.k) / 2
        self.map = c = tk.Canvas(self, width=p(MAP_W), height=p(MAP_H), bg=t.SOFT, highlightthickness=0)
        c.pack()
        for m in desktop.monitors():
            x, y, mw, mh = m['rect']
            c.create_rectangle(*self.at(x, y), *self.at(x + mw, y + mh), fill=t.WHITE, outline=t.LINE)

    def at(self, x, y):
        return self.dx + (x - self.left) * self.k, self.dy + (y - self.top) * self.k

    def follow(self):
        """The line behind the pointer, a little longer every time."""
        here = self.at(*screen_point(0, 0))
        if not self.trail or here != self.trail[-1]:
            self.trail.append(here)
            del self.trail[:-TRAIL]
            c, r = self.map, t.px(4)
            c.delete('way')
            if len(self.trail) > 1:
                c.create_line(*[v for q in self.trail for v in q], fill=t.ACCENT, width=t.px(2), joinstyle='round', tags='way')
            c.create_oval(here[0] - r, here[1] - r, here[0] + r, here[1] + r, fill=t.ACCENT, outline=t.WHITE, tags='way')
        if not self.count and self.moving():       # a path is one step, made when it ends: say so before
            self.last.configure(text='마우스가 움직인 길을 기록하고 있어요')
        self.job = self.after(EVERY, self.follow)

    def moving(self):
        return bool(getattr(self.app.recorder, 'path', None))

    def added(self, label, events, count):
        """One more step was recorded."""
        self.count = count
        self.steps.configure(text=f'{count}단계')
        self.last.configure(text=f'방금: {label}')
        place = next((e for e in reversed(events) if e['type'] in ('mouse', 'scroll')), None)
        if place is not None and not self.only_keys:                 # where a button or the wheel was used stays marked
            (x, y), r = self.at(place['x'], place['y']), t.px(3)
            self.map.create_oval(x - r, y - r, x + r, y + r, fill=t.RED, outline='', tags='mark')

    def quiet(self):
        job, self.job = self.job, None
        if job is not None:
            self.after_cancel(job)
