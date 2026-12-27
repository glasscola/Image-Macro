"""Help on the window itself: what can be explained has a thin line around it, and where the mouse goes there is
one bubble that says what it does (12-27, the user: five explanations at once on a dark window read like a manual).
Nothing below can be clicked meanwhile; Esc or F1 ends it. '따라 하기' begins the other help (coach)."""
import ctypes
import tkinter as tk
from ctypes import wintypes

from PIL import Image, ImageTk

import help_words
import ui_theme as t
from tiles import record_words

DIM = .12                   # how much of the window's light is taken while the help is on
WIDE = 340                  # a bubble's words go on in a second line after this


def window_picture(widget):
    """The window's own content (never what lies over it)."""
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    user.GetDC.restype = gdi.CreateCompatibleDC.restype = gdi.CreateCompatibleBitmap.restype = gdi.SelectObject.restype = ctypes.c_void_p
    hwnd = wintypes.HWND(widget.winfo_id())
    w, h = widget.winfo_width(), widget.winfo_height()
    screen = ctypes.c_void_p(user.GetDC(hwnd))
    memory = ctypes.c_void_p(gdi.CreateCompatibleDC(screen))
    bitmap = ctypes.c_void_p(gdi.CreateCompatibleBitmap(screen, w, h))
    old = ctypes.c_void_p(gdi.SelectObject(memory, bitmap))
    try:
        user.PrintWindow(hwnd, memory, 3)          # client area, as it is composed

        class Header(ctypes.Structure):
            _fields_ = [('size', wintypes.DWORD), ('w', wintypes.LONG), ('h', wintypes.LONG), ('planes', wintypes.WORD), ('bits', wintypes.WORD),
                        ('compression', wintypes.DWORD), ('image', wintypes.DWORD), ('x', wintypes.LONG), ('y', wintypes.LONG),
                        ('used', wintypes.DWORD), ('important', wintypes.DWORD)]
        header = Header(ctypes.sizeof(Header), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        data = ctypes.create_string_buffer(w * h * 4)
        gdi.GetDIBits(memory, bitmap, 0, h, data, ctypes.byref(header), 0)
        return Image.frombuffer('RGB', (w, h), data, 'raw', 'BGRX', 0, 1)
    finally:
        gdi.SelectObject(memory, old)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(hwnd, screen)


# What each thing that can be added is for: tiles on the left, words on the folded side.
ADDS = {'key': '누를 키를 정해요. 여러 키를 함께 눌러도 돼요', 'text': '적어 둔 글을 그대로 입력해요', 'click': '화면에서 누를 곳을 찍어요',
        'drag': '왼쪽 버튼을 누른 채 끌고 갈 길을 그려요', 'move': '왼쪽 버튼을 누른 채 마우스가 지나갈 길을 그려요. 클릭하면 그곳으로 바로 가요', 'wheel': '화면을 위아래로 굴려요',
        'more_click': '오른쪽 클릭, 더블 클릭, 좌표로 누르기예요', 'delay': '정한 시간만큼 멈춰요', 'loop': '안에 넣은 단계를 되풀이해요',
        'capture': '화면에서 찾을 이미지를 캡처해요', 'image': '작업이나 라이브러리에 저장된 이미지를 써요',
        'mouse': '클릭, 드래그, 이동, 휠을 넣어요', 'combo': '여러 이미지를 함께 보고 정해요'}


def everything(w):
    yield w
    for child in w.winfo_children():
        if not isinstance(child, tk.Toplevel):
            yield from everything(child)


def topics(app, part=''):
    """Every control that can be seen, with its words: those with a place in the order first, then the rest."""
    if part == 'panel':
        return panel_topics(app.inspector)
    out = named_topics(app)
    foot = foot_topics(app)
    known = {w for w, _ in out + foot if isinstance(w, tk.Misc)} | {app.help_button, *(b for b, *_ in app.work_tabs.values())}
    for w in everything(app):
        if isinstance(w, tk.Button) and w not in known and w.winfo_ismapped() and not str(w).startswith(str(app.inspector) + '.'):
            words = help_words.MORE.get(w.cget('text')) or getattr(w, 'tip', '')
            if words:
                out.append((w, words))
    return out + foot


def panel_topics(side):
    """The settings of the chosen step, from the top down."""
    out = [(w, help_words.panel(name)) for name, w in side.named.items()]
    known = {w for w, _ in out}
    out += [(w, help_words.panel(w.cget('text')) or getattr(w, 'tip', '')) for w in everything(side)
            if isinstance(w, tk.Button) and w is not side.help and w not in known]
    return sorted(((w, words) for w, words in out if words and w.winfo_exists() and w.winfo_ismapped()), key=lambda q: (q[0].winfo_rooty(), q[0].winfo_rootx()))


def named_topics(app):
    """[(what to point at, words)]: a widget, or a function giving a box
    (x0, y0, x1, y1) on the screen, or None when it is not there. Every
    control of the window that can be seen has its words here."""
    page = app.page_name()
    if app.start_box.winfo_manager():
        return [(c, words) for c, words in zip(app.start_cards, (
            '키와 마우스를 녹화하거나 하나씩 넣어요', '화면의 버튼을 캡처하면 찾아서 눌러요', '창마다 노드를 하나씩 두고 한꺼번에 돌려요',
            '저장한 작업 파일을 열어요'))]
    if page == 'condition':
        q = app.page
        return [(q.match, '몇 개가 맞아야 하는지 정해요'), (q.add_button, '조건에서 볼 이미지를 넣어요'),
                (q.check, '클릭하지 않고 지금 화면만 확인해요'), (q.close, '작업 순서로 돌아가요')]
    if page == 'capture':
        q = app.page
        out = [(q.name_field, '알아보기 쉬운 이름을 적어요'), (q.modes, '이미지에서 무엇을 찾을지 골라요')]
        if q.choice == 'text':
            out.append((q.phrase, '화면에 보이는 글자와 똑같이 적어요'))
        if q.choice == 'cut':
            out += [(q.tools['erase'], '남은 배경을 문질러 지워요'), (q.tools['restore'], '잘못 지운 곳을 되살려요'),
                    (q.auto_button, '배경을 처음부터 다시 지워요')]
        return out + [(q.again, '지금 화면에서 찾아지는지 봐요'), (q.ok, '적용해야 저장돼요')]
    if page == 'preview':
        q = app.page
        return [(q.one, '고른 단계만 시험해요'), (q.part_button, '고른 단계의 앞이나 뒤만 시험해요'), (q.again, '처음부터 다시 봐요'),
                (q.close, '작업 순서로 돌아가요')]
    if page == 'library':
        q = app.page
        return [(q.field, '이름으로 이미지를 찾아요'), (q.add, '그림 파일을 여기에 모아요'),
                *([(q.new, '폴더를 만들고 이미지를 끌어다 넣어요')] if q.new.winfo_manager() else []),
                (q.shelf, '두 번 누르면 작업에 넣고, 이름을 다시 누르면 바꿔요')]
    if app.recorder:
        return [(app.record_button, f'녹화를 끝내요 ({app.hotkey_name("record_end")})')]
    out = []
    if app.runner:
        out += [(app.pause_button, '잠시 멈췄다가 이어서 해요'), (app.stop_button, f'바로 멈춰요 ({app.hotkey_name("stop")})')]
    else:
        out += [(app.run_button, f'실제로 실행해요 ({app.hotkey_name("run")})'), (app.preview_button, '클릭 없이 시험해요'),
                (app.run_all, '같은 종류의 작업을 모두 동시에 실행해요')]
    out += [(lambda: around([b[0] for b in app.work_tabs.values()]), '여기서 매크로 종류를 오가요. 만든 작업은 그대로 있어요'),
            (app.file_button, '새로 만들기, 열기, 저장, 예약 실행이 들어 있어요')]
    if app.saved_mark.cget('text'):
        out.append((app.saved_mark, app.save_tip()))
    if app.mode == 'list':
        side = app.sidebar
        if app.side_shown:
            out += [(side.record, record_words(app)), (side.add_image, ADDS['capture']), (side.add_file, '저장해 둔 그림을 불러와요'),
                    (side.library, '지금까지 캡처한 이미지를 모아 둔 곳이에요'),
                    (side.add_tab, '작업을 하나 더 만들어요'), (side.tab_more, '지금 작업의 이름을 바꾸거나 삭제해요'), *((b, ADDS[key]) for key, b in side.adders.items() if key in ADDS),
                    (side.gear, '단축키와 알림을 정해요')]
        else:
            out += [*((b, record_words(app) if key == 'record' else ADDS[key]) for key, b in app.rail.adders.items() if key in ADDS or key == 'record'), (app.rail.open, '작업과 이미지 목록을 펼쳐요')]
        out += [(app.head_title if app.side_shown else app.head_tab, '두 번 누르면 이름을 바꿔요' if app.side_shown else '다른 작업으로 바꿔요'),
                (app.cycle_button, '몇 번 반복할지 골라요'), (app.speed_button, '기다리는 시간을 빠르거나 느리게 해요'),
                (app.make_bar.back, '고친 내용을 노드에 넣고 돌아가요'),
                (app.add_step_button, '여기에 다음 단계를 넣어요'),
                (app.undo_button, '방금 한 편집을 되돌려요'), (app.redo_button, '되돌린 편집을 다시 해요'),
                *[(w, words) for w, words in ((app.fold_button, '묶음과 반복을 모두 접거나 펼쳐요'),
                                              (app.search_button, '단계를 이름으로 찾아요')) if w.winfo_manager()],
                *app.list_view.help_spots()]
    else:
        out += list(app.flow_view.help_spots())
    if app.panel_shown:
        out.append((app.inspector.help, '고른 단계의 설정은 여기를 누르면 하나씩 알려 줘요'))
    return out


def foot_topics(app):
    """The line at the bottom, the same on every screen."""
    out = []
    if app.scope_button.winfo_manager():
        out.append((app.scope_button, '이 작업은 정한 곳 안에서만 찾고 눌러요. 벗어나면 멈춰요'))
    if app.mouse_button.winfo_manager():
        out.append((app.mouse_button, '내 마우스로 클릭할지, 내 마우스와 따로 클릭할지 골라요'))
    out += [(app.window_button, '실행할 때 이 창을 내릴지, 그대로 둘지, 숨길지 골라요'), (app.look_mode, '밝은 화면과 어두운 화면을 바꿔요')]
    if app.schedule_button.winfo_manager():
        out.append((app.schedule_button, '다음에 저절로 실행할 때예요'))
    return out


def around(widgets):
    """One box around widgets that are explained together, or None."""
    seen = [w for w in widgets if w.winfo_ismapped() and w.winfo_width() > 7]
    return seen and (min(w.winfo_rootx() for w in seen), min(w.winfo_rooty() for w in seen),
                     max(w.winfo_rootx() + w.winfo_width() for w in seen), max(w.winfo_rooty() + w.winfo_height() for w in seen)) or None


class HelpLayer:
    def __init__(self, app, part=''):
        self.app, self.part = app, part
        self.focus = app.focus_get()
        self.spots, self.now, self.job, self.size = [], None, None, None
        self.canvas = c = tk.Canvas(app, highlightthickness=0, bg=t.NOTE_BG, takefocus=1, cursor='question_arrow')
        for key in ('<Escape>', '<F1>'):
            c.bind(key, lambda _: (app.close_help(), 'break')[1])
        for keys, d in ((('<Right>', '<Down>', '<space>', '<Return>', '<Next>', '<Tab>'), 1), (('<Left>', '<Up>', '<Prior>', '<Shift-Tab>'), -1)):
            for key in keys:
                c.bind(key, lambda _, d=d: (self.turn(d), 'break')[1])
        c.bind('<Motion>', lambda e: (self.point(e.x, e.y), 'break')[1])
        c.bind('<Button-1>', lambda e: (app.close_help() if self.on_button(e) else self.point(e.x, e.y), 'break')[1])
        for event in ('<Button-3>', '<Double-1>', '<ButtonRelease-1>'):
            c.bind(event, lambda _: 'break')
        c.wheel = self.wheel
        self.watch = app.bind('<Configure>', self.moved, add='+')
        self.open()

    def on_button(self, e):
        """도움말 again: it goes, as every button that is pressed twice (12-27)."""
        a, b, c, d = around([self.app.help_button]) or (0, 0, 0, 0)
        return a <= e.x_root < c and b <= e.y_root < d

    def open(self):
        app = self.app
        self.canvas.place_forget()
        app.update_idletasks()
        app.update()                               # the buttons as they are now
        if self.app.help_layer not in (None, self):
            return
        self.photo = window_picture(app)
        self.size = app.winfo_width(), app.winfo_height()
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(self.canvas)
        self.canvas.focus_set()
        self.draw()

    def moved(self, e):
        if e.widget is self.app and self.size and (e.width, e.height) != self.size:
            self.size = (e.width, e.height)
            self.soon(160)

    def soon(self, ms):
        if self.job:
            self.app.after_cancel(self.job)
        self.job = self.app.after(ms, self.again)

    def again(self):
        self.job = None
        if self.canvas.winfo_exists():
            self.open()

    def wheel(self, event):
        """The settings go on below what is seen: they are turned to while the help is on."""
        if self.part == 'panel':
            self.app.inspector.scroll.canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
            self.soon(120)

    def turn(self, d):
        """The next explanation with a key."""
        if self.spots:
            self.show(self.spots[(self.spots.index(self.now) + d) % len(self.spots) if self.now in self.spots else 0])

    def point(self, x, y):
        inside = [s for s in self.spots if s[0][0] <= x <= s[0][2] and s[0][1] <= y <= s[0][3]]
        spot = min(inside, key=lambda s: (s[0][2] - s[0][0]) * (s[0][3] - s[0][1]), default=None)
        if spot is not None and spot != self.now:        # beside them all the last one stays: it can be read on
            self.show(spot)

    def seen(self, what):
        """Is this control there, and not scrolled out of sight?"""
        if not what.winfo_exists() or not what.winfo_ismapped() or what.winfo_width() < 8:
            return False
        b, d = what.winfo_rooty(), what.winfo_rooty() + what.winfo_height()
        clip = what.master
        while clip is not None and clip is not self.app:
            if isinstance(clip, tk.Canvas) and not (clip.winfo_rooty() <= b and d <= clip.winfo_rooty() + clip.winfo_height()):
                return False
            clip = clip.master
        return clip is self.app

    def visible(self):
        """[(box in the window, words)] of what can really be seen."""
        app = self.app
        x0, y0 = app.winfo_rootx(), app.winfo_rooty()
        w, h = self.size
        out = []
        for what, words in topics(app, self.part):
            if callable(what) and not isinstance(what, tk.Misc):
                box = what()
                if not box:
                    continue
                a, b, c, d = box
            else:
                if not self.seen(what):
                    continue
                a, b = what.winfo_rootx(), what.winfo_rooty()
                c, d = a + what.winfo_width(), b + what.winfo_height()
            box = tuple(round(v) for v in (a - x0, b - y0, c - x0, d - y0))
            if box[0] >= 0 and box[1] >= 0 and box[2] <= w and box[3] <= h:
                out.append((box, words))
        return out

    def draw(self):
        c, p = self.canvas, t.px
        c.delete('all')
        self.spots = self.visible()
        w, h = self.size
        self.dim = Image.blend(self.photo, Image.new('RGB', self.photo.size, '#0D1018'), DIM)
        self.shown = ImageTk.PhotoImage(self.dim, master=c)
        c.create_image(0, 0, image=self.shown, anchor='nw')
        for a, b, x, y in (box for box, _ in self.spots):
            c.create_image(a - 1, b - 1, image=t.round_rect(x - a + 2, y - b + 2, 7, None, t.ACCENT), anchor='nw')
        row = tk.Frame(c, bg=t.NOTE_BG, padx=p(14), pady=p(8), highlightthickness=1, highlightbackground=t.ACCENT)
        tk.Label(row, text='궁금한 곳에 마우스를 올려 보세요', bg=t.NOTE_BG, fg=t.ON_DARK, font=t.font(15, True)).pack(side='left', padx=(0, p(14)))
        if self.part != 'panel':
            t.Btn(row, '따라 하기', self.follow, kind='primary', height=38, size=15, width=110).pack(side='left', padx=(0, p(8)))
        t.Btn(row, '닫기   Esc', self.app.close_help, height=38, size=15, width=110).pack(side='left')
        self.bar = c.create_window(w / 2, h - p(62), window=row)
        self.now = None
        x, y = c.winfo_pointerx() - c.winfo_rootx(), c.winfo_pointery() - c.winfo_rooty()
        self.point(x, y)
        if self.now is None and self.spots:         # never a window without a word
            self.show(self.spots[0])

    def follow(self):
        self.app.close_help()
        self.app.start_coach()

    def show(self, spot):
        """The one bubble, beside what it is about."""
        self.now, c, p = spot, self.canvas, t.px
        (a, b, x, y), words = spot
        c.delete('now')
        self.lit = ImageTk.PhotoImage(self.photo.crop((a, b, x, y)), master=c)
        c.create_image(a, b, image=self.lit, anchor='nw', tags='now')
        m = p(3)
        c.create_image(a - m, b - m, image=t.round_rect(x - a + 2 * m, y - b + 2 * m, 9, None, t.ACCENT, p(3)), anchor='nw', tags='now')
        self.told = bubble(c, (a, b, x, y), words, self.size, 'now')          # where the words are
        c.tag_raise(self.bar)

    def close(self):
        app = self.app
        if self.job:
            app.after_cancel(self.job)
        try:
            app.unbind('<Configure>', self.watch)
        except tk.TclError:
            pass
        self.canvas.destroy()
        try:
            (self.focus if self.focus is not None and self.focus.winfo_exists() else app.view.canvas).focus_set()
        except (tk.TclError, AttributeError, KeyError):
            pass


def bubble_place(box, size, window, p, floor=96):
    """(x, y, side) of a bubble of this size beside a box: below, above, right or left of it, wholly in the window."""
    (a, b, c, d), (w, h), (wide, high) = box, size, window
    off, low = p(16), high - p(floor)
    x = max(p(8), min(wide - w - p(8), (a + c) / 2 - w / 2))
    y = max(p(8), min(low - h, (b + d) / 2 - h / 2))
    for side, left, top in (('below', x, d + off), ('above', x, b - off - h), ('right', c + off, y), ('left', a - off - w, y)):
        if left >= p(6) and top >= p(6) and left + w <= wide - p(6) and top + h <= low:
            return round(left), round(top), side
    return round(x), round(max(p(8), min(low - h, d - h - off))), ''        # as large as the window: inside it


def bubble(c, box, words, window, tags, floor=96):
    """Words in the accent colour with a small point towards what they are about."""
    p = t.px
    item = c.create_text(0, 0, text=words, font=t.font(16, True), fill=t.WHITE, width=p(WIDE), anchor='nw', tags=tags)
    x0, y0, x1, y1 = c.bbox(item)
    w, h = x1 - x0 + p(28), y1 - y0 + p(20)
    x, y, side = bubble_place(box, (w, h), window, p, floor)
    mx, my, r = max(x + p(16), min(x + w - p(16), (box[0] + box[2]) / 2)), max(y + p(14), min(y + h - p(14), (box[1] + box[3]) / 2)), p(9)
    tip = {'below': (mx - r, y + 1, mx + r, y + 1, mx, y - r), 'above': (mx - r, y + h - 1, mx + r, y + h - 1, mx, y + h + r),
           'right': (x + 1, my - r, x + 1, my + r, x - r, my), 'left': (x + w - 1, my - r, x + w - 1, my + r, x + w + r, my)}.get(side)
    if tip:
        c.create_polygon(tip, fill=t.ACCENT, outline='', tags=tags)
    c.create_image(x, y, image=t.round_rect(w, h, 10, t.ACCENT), anchor='nw', tags=tags)
    c.coords(item, x + p(14), y + p(10))
    c.tag_raise(item)
    return x, y, x + w, y + h
