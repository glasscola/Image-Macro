"""The first screen: three ways to begin, side by side, and the projects used last."""
import time
import tkinter as tk
from pathlib import Path

import settings as stored
import ui_theme as t

# Three ways to begin, always side by side (12-24: never one below the other),
# each with a line that says what it is for. (kind, name, words, picture)
WORKS = (('keys', '키보드 매크로', '키와 마우스를 순서대로 눌러요', 'key'),
         ('image', '이미지 매크로', '화면에서 이미지를 찾아 눌러요', 'capture'),
         ('nodes', '노드 매크로', '여러 창을 한꺼번에 따로 해요', 'nodes'))


def ago(then, now=None):
    """'3분 전' for a file time."""
    s = max(0, (now or time.time()) - then)
    for limit, size, unit in ((60, 1, ''), (3600, 60, '분'), (86400, 3600, '시간'), (30 * 86400, 86400, '일')):
        if s < limit:
            return f'{int(s // size)}{unit} 전' if unit else '방금 전'
    return time.strftime('%Y-%m-%d', time.localtime(then))


class Card(tk.Canvas):
    """A large button: a picture of what it makes, its name and what it is for."""

    def __init__(self, parent, title, words, art, command, w, h, look='CARD_IMAGE'):
        super().__init__(parent, width=w, height=h, bg=t.WHITE, highlightthickness=0, takefocus=1, cursor='hand2')
        self.text, self.command, self.hover = (title, words), command, False
        self.art, self.look = art, look
        # When it is let go, as every button: a page that changes under a pressed mouse may miss that it was let go,
        # and Tk then takes no notice of the next press (the first node's menu stayed away, 12-27).
        self.bind('<Button-1>', lambda _: self.focus_set())
        self.bind('<ButtonRelease-1>', lambda e: 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height() and command())
        for key in ('<Return>', '<space>'):
            self.bind(key, lambda _: command())
        self.bind('<Enter>', lambda _: self.paint(True))
        self.bind('<Leave>', lambda _: self.paint(False))
        self.bind('<FocusIn>', lambda _: self.paint())
        self.bind('<FocusOut>', lambda _: self.paint())
        self.paint()

    def paint(self, hover=None):
        self.hover = self.hover if hover is None else hover
        self.delete('all')
        w, h, p = int(self.cget('width')), int(self.cget('height')), t.px
        title, words = self.text
        ring = self.focus_get() is self
        edge = t.ACCENT if ring else t.color(self.look + '_EDGE')
        ground = t.color(self.look + '_OVER' if self.hover else self.look)
        self.create_image(0, 0, anchor='nw', image=t.round_rect(w, h, 14, ground, edge, p(2) if ring else 1, back=t.WHITE))
        getattr(self, 'art_' + self.art)(w / 2, h * .33, min(w / p(330), h / p(300)) * t.SCALE[0])
        big = h > p(200) and w > p(230)
        self.create_text(w / 2, h * .70, text=title, font=t.font(24 if big else 18, True), fill=t.INK, anchor='center')
        self.create_text(w / 2, h * .70 + p(21 if big else 17), text=words, font=t.font(14 if big else 13), fill=t.CARD_SUB, anchor='n',
                         width=w - p(16), justify='center')

    # -- the pictures (drawn, nothing from elsewhere) -------------------------------------------
    def box(self, x0, y0, x1, y1, fill, edge, r=6, line=1):
        w, h = max(2, round(x1 - x0)), max(2, round(y1 - y0))
        self.create_image(x0, y0, anchor='nw', image=t.round_rect(w, h, r, fill, edge, max(1, round(line)), back=None))

    def art_key(self, cx, cy, k):
        size = 84 * k
        cap = t.keycap('Q', size, scaled=False)
        gap = 40 * k
        self.create_image(cx - gap, cy, image=cap, anchor='e')
        self.create_text(cx, cy, text='+', font=t.font(26 * k / t.SCALE[0], True), fill=t.CARD_SUB)
        self.create_image(cx + gap, cy, image=t.keycap('E', size, scaled=False), anchor='w')

    def art_capture(self, cx, cy, k):
        w, h = 190 * k, 100 * k
        self.box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, t.WHITE, t.EDGE, 6 * k)
        self.create_rectangle(cx - w / 2 + 2, cy - h / 2 + 2, cx + w / 2 - 2, cy - h / 2 + 16 * k, fill=t.LINE, outline='')
        self.box(cx - 66 * k, cy - 14 * k, cx + 66 * k, cy + 30 * k, t.ACCENT, t.ACCENT, 7 * k)
        self.create_text(cx, cy + 8 * k, text='저장', font=t.font(19 * k / t.SCALE[0], True), fill=t.WHITE)
        a, b, L = w / 2 + 14 * k, h / 2 + 14 * k, 18 * k
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            x, y = cx + sx * a, cy + sy * b
            self.create_line(x, y - sy * L, x, y, x - sx * L, y, fill=t.ACCENT, width=max(2, round(4 * k)))

    def art_nodes(self, cx, cy, k):
        w, h, gap = 74 * k, 58 * k, 22 * k
        xs = [cx - w * 1.5 - gap, cx - w / 2, cx + w / 2 + gap]
        for i, x in enumerate(xs):
            self.box(x, cy - h / 2, x + w, cy + h / 2, t.WHITE, t.EDGE, 5 * k)
            if i == 0:
                for r in range(2):
                    for c in range(3):
                        fx, fy = x + 10 * k + c * 20 * k, cy - 12 * k + r * 16 * k
                        self.create_rectangle(fx, fy, fx + 14 * k, fy + 10 * k, fill=t.THUMB, outline='')
            elif i == 1:
                for r in range(4):
                    self.create_line(x + 4 * k, cy - 18 * k + r * 12 * k, x + w - 4 * k, cy - 18 * k + r * 12 * k, fill=t.EDGE)
                self.create_line(x + w / 2, cy - 22 * k, x + w / 2, cy + 22 * k, fill=t.EDGE)
                self.create_rectangle(x + w / 2, cy - 6 * k, x + w - 6 * k, cy + 6 * k, outline=t.ACCENT, width=max(1, round(2 * k)))
            else:
                self.box(x + 10 * k, cy - 10 * k, x + w - 10 * k, cy + 12 * k, t.ACCENT, t.ACCENT, 4 * k)
                self.create_text(x + w / 2, cy + 1 * k, text='저장', font=t.font(10 * k / t.SCALE[0], True), fill=t.WHITE)
            if i < 2:
                self.create_line(x + w + 3 * k, cy, x + w + gap - 3 * k, cy, fill=t.CARD_SUB, width=max(2, round(3 * k)),
                                 arrow='last', arrowshape=(8 * k, 9 * k, 4 * k))

    def cget(self, key):
        return self.text[0] if key == 'text' else super().cget(key)


def draw_start(box, app):
    """Fill box with the first screen (drawn again when the window changes).
    Everything fits the window: the cards take their share of its height and
    only as many recent works are listed as there is room for."""
    for w in box.winfo_children():
        w.destroy()
    p = t.px
    app.start_width, app.start_height = app.winfo_width(), app.winfo_height()
    width = max(p(420), min(p(1010), int(app.width_now() * t.SCALE[0]) - p(80)))
    room = int(app.height_now() * t.SCALE[0]) - p(64 + 41 + 53)      # without the lines above and below
    foot = tk.Frame(box, bg=t.WHITE)
    foot.pack(side='bottom', fill='x')
    tk.Frame(foot, bg=t.LINE, height=1).pack(fill='x')
    t.Btn(foot, '프로그램 설정', app.settings_dialog, 'ghost', size=15, pad=10, tip='프로그램 전체 설정').pack(side='left', padx=p(10), pady=p(8))
    page = t.Scroll(box)
    page.pack(fill='both', expand=True)
    inner = tk.Frame(page.body, bg=t.WHITE, width=width)
    top_gap = p(36 if room > p(620) else 16)
    inner.pack(pady=(top_gap, p(12)))
    top = tk.Frame(inner, bg=t.WHITE)
    top.pack(fill='x', pady=(0, p(14)))
    tk.Label(top, text='무엇을 만들까요?', bg=t.WHITE, fg=t.INK, font=t.font(28, True)).pack(side='left')
    t.Btn(top, '처음이면 따라 하기', app.start_coach, 'link', height=38, size=16, pad=10, bold=True,
          tip='무엇을 누르면 되는지 하나씩 알려 줘요').pack(side='right')
    row = tk.Frame(inner, bg=t.WHITE)
    row.pack(anchor='w')
    gap = p(16)
    w = (width - 2 * gap) // 3
    h = min(p(300), round(w * .92), max(p(150), round(room * .44)))
    app.start_cards = []
    for n, (kind, title, words, art) in enumerate(WORKS):
        card = Card(row, title, words, art, lambda k=kind: app.editable() and app.start_empty(k), w, h, 'CARD_' + kind.upper())
        card.grid(row=0, column=n, padx=(0 if not n else gap, 0))
        app.start_cards.append(card)
    saved = draw_recovery(inner, app, width, room - top_gap - p(12) - p(58) - h)
    draw_recent(inner, app, width, room - top_gap - p(12) - p(58) - h - saved)


def draw_recent(inner, app, width, room):
    """The works used last, as many as fit into room; the rest after '모두 보기'."""
    p = t.px
    head = tk.Frame(inner, bg=t.WHITE)
    head.pack(anchor='w', fill='x', pady=(p(24), p(6)))
    tk.Label(head, text='최근 작업', bg=t.WHITE, fg=t.INK, font=t.font(20, True)).pack(side='left')
    open_file = t.Btn(head, '파일 열기', lambda: app.editable() and app.open(), 'link', height=38, size=16, pad=6, bold=True)
    open_file.pack(side='right')
    open_file.command = lambda: app.editable() and app.open()
    app.start_cards.append(open_file)          # an existing file
    wanted = getattr(app, 'start_search', '')
    paths = listed(app.settings, wanted)
    if len(paths) > 5 or wanted:
        # P0-05: search by name or tag (shown only when the list is long).
        box = t.Field(head, wanted, 18)
        box.pack(side='right')
        tk.Label(head, text='찾기', bg=t.WHITE, fg=t.MUTED, font=t.font(14)).pack(side='right', padx=p(8))

        def typed(*_):
            app.start_search = box.var.get().strip()
            app.after_idle(app.render)
        box.entry.bind('<Return>', typed)
        wait = [None]

        def soon(e):
            """While typing, without a press of Enter (12-27: nothing said that it needed one)."""
            if e.keysym in ('Return', 'Escape') or box.var.get().strip() == getattr(app, 'start_search', ''):
                return
            if wait[0]:
                box.after_cancel(wait[0])
            wait[0] = box.after(350, lambda: (typed(), app.after_idle(find_field, app)))
        box.entry.bind('<KeyRelease>', soon)
        app.start_find = box.entry
        box.entry.bind('<Escape>', lambda _: (box.var.set(''), typed(), 'break')[2])
    fits = max(1, int((room - p(70)) // p(55)))
    if len(paths) > fits and not getattr(app, 'start_all', False):
        def everything():
            app.start_all = True
            app.after_idle(app.render)
        t.Btn(head, f'모두 보기 {len(paths)}개', everything, 'ghost', height=34, size=14, pad=8).pack(side='left', padx=p(10))
        paths = paths[:fits]
    if not paths:
        tk.Label(inner, text='찾는 작업이 없어요.' if wanted else '아직 저장한 작업이 없어요.',
                 bg=t.WHITE, fg=t.MUTED, font=t.font(14)).pack(anchor='w')
    else:
        table = tk.Frame(inner, bg=t.WHITE, width=width)
        table.pack(anchor='w', fill='x')
        for n, path in enumerate(paths):
            line = tk.Frame(table, bg=t.WHITE)
            line.pack(fill='x', padx=p(2), pady=p(6))
            tk.Frame(table, bg=t.LINE, height=1).pack(fill='x')
            # The folder is not shown: it may say more than the user wants on screen.
            fav = favorite(app.settings, path)
            tags = app.settings['tags'].get(str(path), [])
            label = path.name.removesuffix('.imacro.json') + (' · ' + ' '.join('#' + w for w in tags) if tags else '')
            room = width - p(300) - (p(84) if fav else 0)
            # T30: as wide as the name (at most the room), so 즐겨찾기 stands right beside it.
            room = min(room, t.text_width(label, p(15)) + p(14) * 2 + p(2))
            t.Btn(line, label, lambda q=path: app.open_recent(q), 'row', anchor='w',
                  width=room / t.SCALE[0], height=42, size=15, bold=False).pack(side='left')
            if fav:     # a word, not a star (P1-04)
                tk.Label(line, text='즐겨찾기', bg=t.OK_BG, fg=t.OK_INK, font=t.font(13), padx=p(8), pady=p(2)).pack(side='left', padx=p(8))
            more = t.Btn(line, '메뉴', None, 'ghost', height=34, size=14, pad=10)
            more.configure(command=lambda q=path, b=more: app.popup_menu(b, [
                ('열기', lambda: app.open_recent(q), True, False),
                ('즐겨찾기 해제' if favorite(app.settings, q) else '즐겨찾기', lambda: toggle_favorite(app, q), True, False),
                ('태그 붙이기', lambda: edit_tags(app, q), True, False),
                ('복제', lambda: duplicate(app, q), True, False),
                ('목록에서 빼기', lambda: forget(app, q), True, False)]))
            more.pack(side='right', padx=p(4))
            t.Btn(line, '열기', lambda q=path: app.open_recent(q), 'plain', height=36, size=14, pad=12, bold=True).pack(side='right', padx=p(4))
            tk.Label(line, text=ago(path.stat().st_mtime), bg=t.WHITE, fg=t.MUTED, font=t.font(14)).pack(side='right', padx=p(10))


def find_field(app):
    """The list was drawn anew: go on typing where one was."""
    field = getattr(app, 'start_find', None)
    if field is not None and field.winfo_exists():
        field.focus_set()
        field.icursor('end')


def forget(app, path):
    for name in ('recent', 'favorites'):        # (a favourite stayed in the list, T133)
        app.settings[name] = [q for q in app.settings[name] if Path(q) != Path(path)]
    stored.save(app.settings)
    app.render()


# -- P0-05: favourites, tags, search, duplicate, recovery ---------------------------
def favorite(values, path):
    return any(Path(q) == Path(path) for q in values['favorites'])


def listed(values, wanted=''):
    """Favourites first, then the recent ones; only files that exist.
    wanted: part of the name or a tag (case ignored)."""
    seen, out = set(), []
    for q in list(values['favorites']) + list(values['recent']):
        key = str(Path(q)).lower()
        if key in seen or not Path(q).is_file():
            continue
        seen.add(key)
        out.append(Path(q))
    if wanted:
        w = wanted.lower().lstrip('#')
        out = [q for q in out if w in q.name.lower() or any(w in tag.lower() for tag in values['tags'].get(str(q), []))]
    return out


def toggle_favorite(app, path):
    text = str(path)
    if favorite(app.settings, path):
        app.settings['favorites'] = [q for q in app.settings['favorites'] if Path(q) != Path(path)]
    else:
        app.settings['favorites'] = [text] + app.settings['favorites'][:stored.FAVORITES - 1]
    stored.save(app.settings)
    app.render()


def edit_tags(app, path):
    import dialogs
    now = ' '.join(app.settings['tags'].get(str(path), []))
    said = dialogs.ask(app, '태그', '띄어쓰기로 나눠 적어요 (최대 8개, 각 20자).', now)
    if said is None:
        return
    words = [w.lstrip('#') for w in said.split() if w.lstrip('#')][:8]
    words = [w[:20] for w in words]
    if words:
        app.settings['tags'][str(path)] = words
    else:
        app.settings['tags'].pop(str(path), None)
    stored.save(app.settings)
    app.render()


def copy_name(path):
    """'작업 (사본).imacro.json', then '(사본 2)' …: never an existing file."""
    stem = path.name.removesuffix('.imacro.json')
    for n in range(1, 1000):
        name = f'{stem} (사본{"" if n == 1 else " " + str(n)}).imacro.json'
        if not (path.parent / name).exists():
            return path.parent / name
    raise OSError('복제할 이름을 정하지 못했어요.')


def duplicate(app, path):
    import shutil
    import message_box as messagebox
    from error_report import log_error
    try:
        target = copy_name(path)
        temp = target.with_name(target.name + '.tmp')
        shutil.copyfile(path, temp)
        temp.replace(target)
    except OSError as error:
        log_error('작업 복제', error)
        messagebox.showerror('복제', '작업 파일을 복제하지 못했어요. 저장한 폴더에 쓸 수 있는지, 남은 공간이 있는지 확인해 주세요.', parent=app)
        return
    stored.remember(app.settings, target)
    stored.save(app.settings)
    app.render()


def draw_recovery(inner, app, width, room=1e9):
    """After a crash: the works earlier sessions left, one line each, with a
    choice. Returns the height taken."""
    try:
        works = app.recovery.pending_works()
    except Exception:
        works = []
    if not works:
        return 0
    p = t.px
    items = works[:max(1, min(3, int((room - p(66)) // p(88))))]       # with their buttons in sight

    def throw(gone):
        left = sum(not app.recovery.discard_work(i['path']) for i in gone)
        app.render()
        if left:
            app.refuse('지우지 못한 작업이 있어요. 잠시 뒤 다시 눌러 주세요.')
        else:
            app.say('저장하지 않은 작업을 버렸어요.')

    def throw_all():
        import message_box as messagebox
        if messagebox.askyesno('모두 버리기', f'저장하지 않은 작업 {len(works)}개를 모두 버릴까요?\n버린 작업은 다시 열 수 없어요.',
                               parent=app, yes='모두 버리기', danger=True):
            throw(works)

    def throw_one(item):
        import message_box as messagebox
        if messagebox.askyesno('저장하지 않은 작업 버리기', '이 작업을 버릴까요?\n버린 작업은 다시 열 수 없어요.', parent=app, yes='버리기', danger=True):
            throw([item])
    # P1-04 (home.png): each copy in a tinted box, 버리기 and 복구해서 열기 on its right.
    top = tk.Frame(inner, bg=t.WHITE)
    top.pack(fill='x', pady=(p(32), p(10)))
    tk.Label(top, text='저장하지 않은 작업' + (f' {len(works)}개' if len(works) > 1 else ''), bg=t.WHITE, fg=t.INK,
             font=t.font(17, True)).pack(side='left')
    if len(works) > 1:
        t.Btn(top, '모두 버리기', throw_all, 'ghost', height=32, size=14, pad=10).pack(side='right')
    for item in items:
        box = t.Box(inner, 1, t.SUMMARY_BG, t.SUMMARY_EDGE, 9)
        box.pack(anchor='w', fill='x', pady=(0, p(8)))
        line = tk.Frame(box.inner, bg=t.SUMMARY_BG)
        line.pack(fill='x', padx=p(18), pady=p(12))
        t.Btn(line, '복구해서 열기', lambda i=item: app.open_recovery(i), 'primary',
              height=38, size=14, pad=14).pack(side='right', padx=(p(8), 0))
        t.Btn(line, '버리기', lambda i=item: throw_one(i), 'ghost',
              height=38, size=14, pad=10).pack(side='right')
        words = tk.Frame(line, bg=t.SUMMARY_BG)
        words.pack(side='left', fill='x', expand=True)
        name = Path(item['original']).name.removesuffix('.imacro.json') if item['original'] else '이름 없는 작업'
        head = tk.Frame(words, bg=t.SUMMARY_BG)
        head.pack(fill='x')
        tk.Label(head, text=name, bg=t.SUMMARY_BG, fg=t.INK, font=t.font(15, True)).pack(side='left')
        tk.Label(head, text=f"{item['steps_recovery']}단계 · {ago(item['saved'])}", bg=t.SUMMARY_BG, fg=t.MUTED,
                 font=t.font(14)).pack(side='left', padx=p(12))
        note = (f"원본 {item['steps_original']}단계는 그대로 남아 있어요." if item['steps_original'] is not None
                else '원래 파일은 바뀌지 않았어요.')
        tk.Label(words, text=note, bg=t.SUMMARY_BG, fg=t.MUTED, font=t.font(14), anchor='w').pack(fill='x', pady=(p(4), 0))
    return p(66) + len(items) * p(88)
