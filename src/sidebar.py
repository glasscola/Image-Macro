"""The left side of the editor: the works, and under them what this kind of work
is made of: keys and mouse for a keyboard macro, pictures for an image macro.
Folded it is a narrow bar with the names of what can be added."""
import tkinter as tk

import core
import editor_model as em
import tiles
import ui_theme as t
from at_once import held
from editor_menu import open_menu_at
from list_view import Measure
from macro_tabs import MAX_TABS, tab_count
from words import after

STATES = {'감시 중': 'ACCENT', '동작 중': 'ACCENT', '오류': 'RED', '완료': 'GREEN'}

KEYS_ONLY = 'key', 'text', 'delay'          # what a node that begins by keyboard takes (key_node.INSIDE), besides a recording


class Sidebar(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=t.SOFT)
        self.app = app
        p = t.px
        foot = tk.Frame(self, bg=t.SOFT)
        foot.pack(side='bottom', fill='x', padx=p(10), pady=p(10))
        t.Btn(foot, '접기', lambda: app.fold_side(False), 'ghost', height=34, size=14, pad=6, tip='왼쪽 목록 접기').pack(side='right')
        self.gear = t.Btn(foot, '프로그램 설정', app.settings_dialog, 'ghost', height=34, size=14, pad=6, tip='프로그램 전체 설정')
        self.gear.pack(side='left')
        self.works = tk.Frame(self, bg=t.SOFT)
        self.works.pack(fill='x')
        head = tk.Frame(self.works, bg=t.SOFT)
        head.pack(fill='x', padx=(p(18), p(10)), pady=(p(20), p(8)))
        tk.Label(head, text='작업', bg=t.SOFT, fg=t.INK, font=t.font(17, True)).pack(side='left')
        self.add_tab = t.Btn(head, '추가', self.new_work, 'ghost', height=32, size=14, pad=8, tip='같은 종류의 작업을 하나 더')
        self.add_tab.pack(side='right')
        self.tab_more = t.Btn(head, '메뉴', self.now_menu, 'ghost', height=32, size=14, pad=8, tip='지금 작업의 이름을 바꾸거나 삭제해요')
        self.tab_more.pack(side='right')
        self.tabs = tk.Frame(self.works, bg=t.SOFT)
        self.tabs.pack(fill='x', padx=p(10))
        self.tab_buttons, self.tabs_shown = [], None
        tk.Frame(self.works, bg=t.LINE, height=1).pack(fill='x', padx=p(10), pady=p(12))
        self.shown, self.only = None, False
        self.build_keys()
        self.build_images()

    def build_keys(self):
        """A keyboard macro: record, or put keys and mouse one by one."""
        p, app = t.px, self.app
        self.keys_box = box = tk.Frame(self, bg=t.SOFT)
        name, words, picture, fn = tiles.record_tile(app)
        self.record = tiles.Tile(box, name, words, picture, fn, 'record', width=250, height=66, size=17)
        self.record.pack(padx=p(11), pady=(0, p(12)))
        tk.Label(box, text='하나씩 넣기', bg=t.SOFT, fg=t.MUTED, font=t.font(14)).pack(anchor='w', padx=p(18), pady=(0, p(4)))
        scroll = t.Scroll(box, t.SOFT)
        scroll.pack(fill='both', expand=True, padx=(p(11), 0))
        self.adders = {}
        for name, words, picture, fn in tiles.input_tiles(app) + tiles.flow_tiles(app):
            b = self.adders[picture] = tiles.Tile(scroll.body, name, words, picture, fn, width=248, height=54)
            b.pack(anchor='w', pady=(0, p(6)))

    def build_images(self):
        """An image macro: capture first, then the pictures already there."""
        p, app = t.px, self.app
        self.image_box = box = tk.Frame(self, bg=t.SOFT)
        self.add_image = tiles.Tile(box, '이미지 캡처', '화면에서 찾을 버튼을 둘러싸요', 'capture', lambda: app.capture_target(), 'tile_main',
                                    width=250, height=66, size=17)
        self.add_image.pack(padx=p(11), pady=(0, p(8)))
        self.add_file = tiles.Tile(box, '이미지 파일 열기', 'png, jpg, webp, gif 등', 'file', lambda: app.import_images(), width=250, height=54)
        self.add_file.pack(padx=p(11), pady=(0, p(8)))
        self.library = tiles.Tile(box, '이미지 라이브러리', '모아 둔 이미지를 꺼내 써요', 'library', lambda: app.open_library(), width=250, height=54)
        self.library.pack(padx=p(11))
        head = tk.Frame(box, bg=t.SOFT)
        head.pack(fill='x', padx=(p(18), p(10)), pady=(p(16), 0))
        tk.Label(head, text='등록한 이미지', bg=t.SOFT, fg=t.INK, font=t.font(15, True)).pack(side='left')
        self.count = tk.Label(head, bg=t.SOFT, fg=t.MUTED, font=t.font(14))
        self.count.pack(side='left', padx=p(6))
        self.field = t.Field(box, width=10, hint='이름으로 검색', on_key=lambda _: self.fill(), size=14)
        self.field.pack(fill='x', padx=p(14), pady=p(8))
        self.grid_view = Library(box, app, lambda uid: self.choose(uid), menus=True)
        self.grid_view.pack(fill='both', expand=True, padx=(p(12), p(4)))

    def new_work(self):
        """One more of the kind that is shown; the kinds are in the line above."""
        self.app.add_tab(self.app.work_kind())

    def choose(self, uid):
        """A picture: the next step that uses it (a condition takes it)."""
        app = self.app
        if hasattr(app.page, 'add_image'):
            app.page.add_image(uid)
            return
        uses = []
        for tab, s, _ in em.usage(app.project, uid):
            if (tab, s['id']) not in uses:
                uses.append((tab, s['id']))
        if not uses:
            name = app.image_name(uid)
            app.say(f'‘{name}’{after(name, "을", "를")} 쓰는 단계가 없어요. 이미지에 있는 ‘메뉴’에서 단계로 넣을 수 있어요.')
            return
        now = (app.active_tab, app.main_selected())
        app.go_to(*uses[(uses.index(now) + 1) % len(uses) if now in uses else 0])

    def refresh(self):
        app = self.app
        n = tab_count(app.project)
        while len(self.tab_buttons) < n:
            i = len(self.tab_buttons)
            b = t.Btn(self.tabs, '', lambda i=i: app.select_tab(i), 'row', width=250, height=40, anchor='w', size=15, pad=16)
            b.bind('<Button-3>', lambda e, i=i: self.tab_menu(i, e.x_root, e.y_root))
            b.bind('<Double-1>', lambda _, i=i, b=b: app.name_here(b) if app.active_tab == i else 'break')
            self.tab_buttons.append(b)
        while len(self.tab_buttons) > n:
            self.tab_buttons.pop().destroy()
        kind = app.work_kind()
        shown = [self.tab_buttons[i] for i in range(n) if app.work_kind(i) == kind]
        if shown != self.tabs_shown:           # only the works of this kind
            self.tabs_shown = shown
            for b in self.tab_buttons:
                b.pack_forget()
            for b in shown:
                b.pack(fill='x', pady=p1())
        for i in range(n):
            self.paint_tab(i)
        self.add_tab.set(state='normal' if app.editable() and n < MAX_TABS else 'disabled')
        can = 'normal' if app.editable() else 'disabled'
        self.tab_more.set(state=can)
        for b in (self.add_image, self.add_file, self.library, self.record, *self.adders.values()):
            b.set(state=can)
        # A page (a condition …) takes pictures from here, whatever the work is.
        only = app.making is not None and app.making.keys_only      # a node of keys: only what fits in it is offered
        if only != self.only:
            self.only = only
            self.record.said = (tiles.record_words(app), 'record')
            self.record.paint()
            for b in self.adders.values():
                b.pack_forget()
            for key, b in self.adders.items():
                if not only or key in KEYS_ONLY:
                    b.pack(anchor='w', pady=(0, t.px(6)))
        want = self.keys_box if app.work_kind() == 'keys' and app.page is None else self.image_box
        if want is not self.shown:
            for box in (self.keys_box, self.image_box):
                box.pack_forget()
            want.pack(fill='both', expand=True, pady=(0 if app.making is None else t.px(16), 0))
            self.shown = want
        if (app.making is None) != bool(self.works.winfo_manager()):       # made for a node: no other work now
            if app.making is None:
                self.works.pack(fill='x', before=want)
            else:
                self.works.pack_forget()
            want.pack_configure(pady=(0 if app.making is None else t.px(16), 0))
        self.gear.set(state='normal' if app.editable() else 'disabled')
        self.fill()

    def paint_tab(self, i):
        app = self.app
        if i >= len(self.tab_buttons):
            return
        state = app.tab_status.get(i, '')
        on = i == app.active_tab
        self.tab_buttons[i].set(text=app.tab_title(i), kind='row_on' if on else 'row', bold=on, badge=state, badge_color=t.color(STATES.get(state, 'MUTED')))

    def now_menu(self):
        b = self.tab_more
        self.tab_menu(self.app.active_tab, b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + t.px(2))

    def tab_menu(self, i, x, y):
        app = self.app
        if not app.editable():
            return
        if not app.select_tab(i):
            return                  # something unfinished keeps the other work: the menu is not for that one (T133)
        open_menu_at(app, x, y, [
            ('이름 바꾸기…', app.rename_tab, True, False),
            ('이 작업 삭제', app.remove_tab, tab_count(app.project) > 1, False)])

    def fill(self):
        self.grid_view.filter = self.field.var.get().strip().lower()
        n = self.grid_view.refresh()
        self.count.configure(text=str(n) if n else '')


def p1():
    return t.px(1)


class Library(tk.Frame):
    """The registered pictures with their names. Only what is on screen is
    drawn. pick(uid): a click. menus: the picture under the
    pointer has a small '메뉴' (what the right button opens too)."""

    def __init__(self, parent, app, pick, bg=None, columns=None, menus=False):
        bg = bg or t.SOFT
        super().__init__(parent, bg=bg)
        self.app, self.pick, self.columns, self.menus = app, pick, columns, menus
        self.canvas = c = tk.Canvas(self, bg=bg, highlightthickness=0, width=10, height=10, yscrollincrement=1, takefocus=1)
        self.bar = t.Bar(self, c.yview, bg)
        self.bar.pack(side='right', fill='y')
        c.pack(side='left', fill='both', expand=True)
        c.configure(yscrollcommand=self.scrolled)
        self.ids, self.filter, self.focus_at, self.tip = [], '', 0, None
        self.measure = Measure()
        c.bind('<Configure>', lambda _: self.draw())
        c.bind('<Button-1>', self.click)
        c.bind('<Button-3>', self.menu)
        c.bind('<Motion>', self.motion)
        c.bind('<Leave>', lambda _: self.name(None))
        for key, d in (('Left', -1), ('Right', 1)):
            c.bind(f'<{key}>', lambda _, d=d: self.step(d))
        c.bind('<Up>', lambda _: self.step(-self.cells()[0]))
        c.bind('<Down>', lambda _: self.step(self.cells()[0]))
        c.bind('<Return>', lambda _: self.ids and self.pick(self.ids[self.focus_at]))
        c.bind('<FocusIn>', lambda _: self.draw())
        c.bind('<FocusOut>', lambda _: self.draw())

    def refresh(self):
        images = self.app.project['images']
        self.ids = [u for u in em.library(self.app.project) if self.filter in (images[u].get('name') or '').lower()]
        self.focus_at = min(self.focus_at, max(0, len(self.ids) - 1))
        self.draw()
        return len(self.ids)

    def cells(self):
        n = self.columns or 2
        w = (self.canvas.winfo_width() - t.px(6)) / n
        return n, w, t.px(88)

    def scrolled(self, a, b):
        self.bar.set(a, b)
        self.draw_rows()

    def draw(self):
        n, _, h = self.cells()
        total = -(-len(self.ids) // n) * h + t.px(8)
        self.canvas.configure(scrollregion=(0, 0, 10, max(total, self.canvas.winfo_height())))
        self.draw_rows()

    def draw_rows(self):
        c, p = self.canvas, t.px
        c.delete('all')
        n, w, h = self.cells()
        if w < 24:
            return
        if not self.ids:
            c.create_text(c.winfo_width() / 2, p(28), text='찾는 이미지가 없어요.' if self.filter else '등록한 이미지가 없어요.',
                          font=t.font(13), fill=t.MUTED)
            return
        top = c.canvasy(0)
        chosen = set()
        entries = em.index(self.app.tab_steps)
        for uid in self.app.selected:
            if uid in entries:
                chosen.update(core.step_images(entries[uid].step))
        focus = self.focus_get() is c
        first = max(0, int(top // h) * n)
        for i in range(first, min(len(self.ids), first + (int(c.winfo_height() // h) + 2) * n)):
            uid = self.ids[i]
            x, y = (i % n) * w + p(3), (i // n) * h + p(3)
            cw, ch = round(w - p(8)), round(h - p(8))
            on = uid in chosen or focus and i == self.focus_at
            name = self.app.image_name(uid)
            f = t.font(12)
            c.create_image(x, y, image=t.round_rect(cw, ch, 6, t.WHITE, t.ACCENT if on else t.EDGE, p(2) if on else 1), anchor='nw')
            photo = self.app.thumb(uid, (cw / t.SCALE[0] - 12, ch / t.SCALE[0] - 30))
            if photo:
                c.create_image(x + cw / 2, y + (ch - p(20)) / 2, image=photo)
            c.create_text(x + cw / 2, y + ch - p(12), text=self.measure.fit(name, f, cw - p(8)), font=f, fill=t.INK)

    def at(self, e):
        n, w, h = self.cells()
        i = int(self.canvas.canvasy(e.y) // h) * n + min(n - 1, int(e.x // max(1, w)))
        return i if 0 <= i < len(self.ids) else None

    def click(self, e):
        self.canvas.focus_set()
        i = self.at(e)
        if i is not None:
            self.focus_at = i
            if self.on_menu(i, e):
                self.menu(e)
            else:
                self.pick(self.ids[i])

    def menu_box(self, i):
        """(x0, y0, x1, y1) of the small '메뉴' of a picture."""
        n, w, h = self.cells()
        x, y = (i % n + 1) * w - t.px(8), i // n * h + t.px(6)
        return x - t.px(42), y, x, y + t.px(24)

    def on_menu(self, i, e):
        a, b, c, d = self.menu_box(i)
        return self.menus and a <= e.x <= c and b <= self.canvas.canvasy(e.y) <= d

    def step(self, d):
        self.focus_at = max(0, min(len(self.ids) - 1, self.focus_at + d))
        n, _, h = self.cells()
        y, c = self.focus_at // n * h, self.canvas
        if not c.canvasy(0) <= y <= c.canvasy(0) + c.winfo_height() - h:
            c.yview_moveto(y / max(1, float(c.cget('scrollregion').split()[3])))
        self.draw_rows()
        return 'break'

    def menu(self, e):
        i = self.at(e)
        if i is not None:
            self.app.image_menu(self.ids[i], e.x_root, e.y_root)

    def motion(self, e):
        i = self.at(e)
        self.canvas.configure(cursor='hand2' if i is not None else '')
        self.name(i)

    def name(self, i):
        """The picture's name while the pointer is on it."""
        c = self.canvas
        if i == self.tip and c.find_withtag('tip'):
            return
        self.tip = i
        c.delete('tip')
        if i is None:
            return
        n, w, h = self.cells()
        f = t.font(12)
        text = self.measure.fit(self.app.image_name(self.ids[i]), f, c.winfo_width() - t.px(20))
        tw = self.measure(text, f) + t.px(14)
        x = max(tw / 2 + 2, min(c.winfo_width() - tw / 2 - 2, (i % n + .5) * w))
        y = (i // n + 1) * h - t.px(8)
        c.create_image(x, y, image=t.round_rect(tw, t.px(22), 5, t.NOTE_BG), tags='tip')
        c.create_text(x, y, text=text, font=f, fill=t.ON_DARK, tags='tip')
        if self.menus:
            x0, y0, x1, y1 = self.menu_box(i)
            c.create_image(x0, y0, image=t.round_rect(round(x1 - x0), round(y1 - y0), 5, t.TINT, t.ACCENT), anchor='nw', tags='tip')
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text='메뉴', font=f, fill=t.ACCENT, tags='tip')

    def wheel(self, e):
        if float(self.canvas.cget('scrollregion').split()[3]) > self.canvas.winfo_height():
            self.canvas.yview_scroll(-int(e.delta / 120 * t.px(64)), 'units')


class Rail(tk.Frame):
    """The folded left side: the kinds of steps to add."""

    def __init__(self, parent, app):
        super().__init__(parent, bg=t.RAIL)
        self.app = app
        self.adders = {}
        foot = tk.Frame(self, bg=t.RAIL)
        foot.pack(side='bottom', fill='x', pady=(0, t.px(8)))
        self.open = t.Btn(foot, '펼치기', lambda: app.fold_side(True), 'rail', width=80, height=36, size=14, pad=4,
                          tip='작업 목록과 이미지 보관함')
        self.open.pack()
        self.gear = t.Btn(foot, '프로그램\n설정', app.settings_dialog, 'rail', width=80, height=46, size=13, pad=4, tip='프로그램 전체 설정')
        self.gear.pack()
        self.shown, self.look = (), None
        for key, text, fn in (
                ('capture', '캡처', lambda: app.capture_target()),
                ('record', '녹화', lambda: app.toggle_record()),
                ('image', '이미지', lambda: app.pick_library(app.insertion())),
                ('key', '키 입력', lambda: app.new_keys()),
                ('text', '글자 입력', lambda: app.text_dialog()),
                ('mouse', '마우스', self.mouse),
                ('delay', '기다리기', lambda: app.insert(core.step('delay'))),
                ('combo', '조건', lambda: app.combo_dialog()),
                ('loop', '반복', lambda: app.add_loop(app.insertion()))):
            self.adders[key] = t.Btn(self, text, lambda fn=fn: self.app.typed() and fn(), {'record': 'record', 'capture': 'on'}.get(key, 'rail'), width=76, height=44, size=16, pad=4)
        self.bind('<Configure>', self.fit)

    def fit(self, e=None):
        """As much room for each name as the window gives."""
        h = ((e.height if e else self.winfo_height()) / t.SCALE[0] - 110) / max(1, len(self.shown)) - 4
        look = dict(height=round(max(26, min(50, h))), size=16 if h > 30 else 14)
        if look != self.look:
            self.look = look
            with held(self):            # one after another: a name stood there twice for a moment (12-26)
                for b in self.adders.values():
                    b.set(**look)

    def mouse(self):
        app = self.app
        tiles.open_tiles(app, [('마우스', [q for q in tiles.input_tiles(app) if q[2] not in ('key', 'text')])], anchor=self.adders['mouse'])

    def refresh(self):
        can = self.app.editable()
        board = bool(self.app.tab_options.get('board')) and self.app.insertion()[0] is self.app.tab_steps
        keys = self.app.work_kind() == 'keys' and self.app.page is None
        only = self.app.making is not None and self.app.making.keys_only
        want = ('record', *KEYS_ONLY) if only else ('record', 'key', 'text', 'mouse', 'delay', 'loop') if keys else (
            'capture', 'image', 'combo', 'record', 'key', 'text', 'mouse', 'delay', 'loop')
        if want != self.shown:
            self.shown = want
            for b in self.adders.values():
                b.pack_forget()
            for n, key in enumerate(want):
                self.adders[key].pack(pady=(t.px(8) if not n else t.px(4), 0))
            self.fit()
        for key, b in self.adders.items():
            b.set(state='normal' if can and (not board or key in ('capture', 'image', 'combo')) else 'disabled')
        self.gear.set(state='normal' if can else 'disabled')

    def paint_tab(self, i):
        pass
