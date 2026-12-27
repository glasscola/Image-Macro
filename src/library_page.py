"""The picture library on the screen (12-24): pictures stand like files in a
Windows folder, the picture above and its name below. LibraryPage is where they
are looked after; choose_picture() is the small window that asks for one."""
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import filedialog

from PIL import Image, ImageDraw

import dialogs
import editor_model as em
import fit_row
import message_box as messagebox
import ui_theme as t
from editor_menu import open_editor_menu, open_menu_at
from error_report import report
from words import after

CELL_W, CELL_H, ART = 132, 156, 96          # one picture with its name, and the picture in it
TICK = 20                                   # its tick box, where several can be chosen


def folder_picture(size):
    """A folder, drawn here in the colours of the present look."""
    k = 4
    im = Image.new('RGBA', (size * k, size * k), t.WHITE + '00')
    d, u = ImageDraw.Draw(im), size * k / 96
    box = lambda a, b, x, y, r, fill: d.rounded_rectangle((a * u, b * u, x * u, y * u), r * u, fill=fill)
    box(8, 18, 46, 46, 6, t.FLOW_LINE)
    box(8, 26, 88, 80, 6, t.FLOW_LINE)
    box(8, 36, 88, 80, 6, t.GROUP_EDGE)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def two_lines(name, room, size):
    """A name in at most two lines, as under a file."""
    lines = []
    for n in range(2):
        cut = len(name)
        while cut > 1 and t.text_width(name[:cut], size) > room:
            cut -= 1
        if cut < len(name) and n == 0 and ' ' in name[1:cut + 1]:
            cut = name.rindex(' ', 1, cut + 1) + 1
        lines.append(name[:cut].strip())
        name = name[cut:].strip()
        if not name:
            break
    if name:
        last = lines[-1]
        while last and t.text_width(last + '…', size) > room:
            last = last[:-1]
        lines[-1] = last + '…'
    return lines


class Shelf(tk.Frame):
    """Folders and pictures as files. use(id): a double click or Enter on a
    picture; changed(): another choice; tidy: names, folders and pictures can
    be changed here (not where one is only picked)."""

    def __init__(self, parent, app, use, changed=lambda: None, tidy=True):
        super().__init__(parent, bg=t.WHITE)
        self.app, self.store, self.use, self.changed, self.tidy = app, app.pictures, use, changed, tidy
        self.folder, self.wanted, self.rows, self.chosen, self.at = '', '', [], set(), 0
        self.press = self.drag = self.over = self.job = self.entry = None
        self.wide = CELL_W + (16 if tidy else 0)       # room for the tick box beside the picture
        self.canvas = c = tk.Canvas(self, bg=t.WHITE, highlightthickness=0, width=10, height=10, yscrollincrement=1, takefocus=1)
        self.bar = t.Bar(self, c.yview, t.WHITE)
        self.bar.pack(side='right', fill='y')
        c.pack(side='left', fill='both', expand=True)
        c.configure(yscrollcommand=lambda a, b: (self.bar.set(a, b), self.draw_rows()))
        for event, fn in (('<Configure>', lambda _: self.draw()), ('<ButtonPress-1>', self.pressed), ('<B1-Motion>', self.moved),
                          ('<ButtonRelease-1>', self.released), ('<Double-Button-1>', self.doubled), ('<ButtonPress-3>', self.menu),
                          ('<FocusIn>', lambda _: self.draw_rows()), ('<FocusOut>', lambda _: self.draw_rows()),
                          ('<Return>', lambda _: self.open()), ('<BackSpace>', lambda _: self.go(''))):
            c.bind(event, fn)
        for key, d in (('Left', lambda: -1), ('Right', lambda: 1), ('Up', lambda: -self.columns()), ('Down', self.columns)):
            c.bind(f'<{key}>', lambda _, d=d: self.step(d()))
        c.bind('<Control-a>', lambda _: self.choose(self.shown()))
        if tidy:
            c.bind('<F2>', lambda _: self.rename())
            c.bind('<Delete>', lambda _: self.remove())

    # -- what is shown ----------------------------------------------------------------
    def refresh(self):
        """rows: ('folder', name) then ('picture', id)."""
        self.close_entry(True)          # a name typed is kept, whatever is pressed next (12-27)
        if self.folder not in ('', *self.store.folders):
            self.folder = ''
        self.items = {q['id']: q for q in self.store.listed(self.folder, self.wanted)}
        folders = sorted(self.store.folders) if not self.folder and not self.wanted else []
        self.rows = [('folder', name) for name in folders] + [('picture', uid) for uid in self.items]
        self.chosen &= {key for _, key in self.rows}
        self.at = max(0, min(self.at, len(self.rows) - 1))
        self.draw()
        self.changed()

    def go(self, folder):
        self.folder, self.at, self.chosen = folder, 0, set()
        self.refresh()
        self.canvas.yview_moveto(0)
        return 'break'

    def find(self, text):
        if text != self.wanted:
            self.wanted, self.chosen, self.at = text, set(), 0
            self.refresh()

    def pictures(self):
        """The chosen pictures, in the order they stand."""
        return [key for kind, key in self.rows if kind == 'picture' and key in self.chosen]

    def shown(self):
        """Every picture that stands here now (in this folder, of what was
        searched for): what '전체 선택' takes. Never a folder."""
        return [key for kind, key in self.rows if kind == 'picture']

    def folders(self):
        return [key for kind, key in self.rows if kind == 'folder' and key in self.chosen]

    def columns(self):
        return max(1, self.canvas.winfo_width() // t.px(self.wide))

    def place(self, i):
        n = self.columns()
        return i % n * t.px(self.wide), i // n * t.px(CELL_H)

    def draw(self):
        lines = -(-len(self.rows) // self.columns())
        self.canvas.configure(scrollregion=(0, 0, 10, max(lines * t.px(CELL_H) + t.px(8), self.canvas.winfo_height())))
        self.draw_rows()

    def draw_rows(self):
        c, p = self.canvas, t.px
        c.delete('cell')
        if not self.rows:
            words = ('찾는 이미지가 없어요.' if self.wanted else '이 폴더는 비어 있어요.' if self.folder else
                     '아직 이미지가 없어요.\n이미지를 캡처하거나 파일을 열면 여기에도 저장돼요.')
            c.create_text(c.winfo_width() / 2, p(90), text=words, font=t.font(15), fill=t.MUTED, justify='center', tags='cell')
            return
        n, top = self.columns(), c.canvasy(0)
        first = int(top // p(CELL_H)) * n
        for i in range(first, min(len(self.rows), first + (c.winfo_height() // p(CELL_H) + 2) * n)):
            self.draw_cell(i)

    def draw_cell(self, i):
        c, p = self.canvas, t.px
        kind, key = self.rows[i]
        x, y = self.place(i)
        w, h = p(self.wide), p(CELL_H)
        on, here = key in self.chosen, self.focus_get() is c and i == self.at
        if on or here or i == self.over:
            c.create_image(x + p(3), y + p(3), anchor='nw', tags='cell', image=t.round_rect(
                w - p(6), h - p(6), 6, t.TINT2 if on or i == self.over else t.WHITE, t.ACCENT if here or i == self.over else None))
        photo = t.PICTURES.get(('folder', p(ART)), lambda: folder_picture(p(ART))) if kind == 'folder' else self.photo(key)
        if photo:
            c.create_image(x + w / 2, y + p(10) + p(ART) / 2, image=photo, tags='cell')
        else:
            c.create_text(x + w / 2, y + p(10) + p(ART) / 2, text='열 수 없음', font=t.font(13), fill=t.RED, tags='cell')
        if self.tidy and kind == 'picture':
            back = t.TINT2 if on or i == self.over else t.WHITE
            c.create_image(x + p(8), y + p(9), anchor='nw', image=t.check_picture(on, back, TICK), tags='cell')
        name = key if kind == 'folder' else self.items[key]['name']
        for n, line in enumerate(two_lines(name, w - p(16), p(13))):
            c.create_text(x + w / 2, y + p(ART + 23) + n * p(18), text=line, font=t.font(13), fill=t.INK, tags='cell')

    def photo(self, uid):
        """The picture as large as its place allows; a small one is not blown up."""
        room = t.px(ART)

        def make():
            im = self.store.small(uid)
            if im is None:
                return Image.new('RGBA', (1, 1))
            size = self.items[uid]['size']
            k = min(room / im.width, room / im.height, max(1, size[0] / im.width) * t.SCALE[0])
            return im.resize((max(2, round(im.width * k)), max(2, round(im.height * k))), Image.Resampling.LANCZOS)
        photo = t.PICTURES.get(('library', uid, room), make)
        return photo if photo.width() > 1 else None

    # -- choosing ------------------------------------------------------------------------
    def hit(self, e):
        """(row or None, whether on its name)"""
        x, y = self.canvas.canvasx(e.x), self.canvas.canvasy(e.y)
        n, col = self.columns(), int(x // t.px(self.wide))
        i = int(y // t.px(CELL_H)) * n + col
        if x < 0 or y < 0 or col >= n or i >= len(self.rows):
            return None, False
        return i, y % t.px(CELL_H) > t.px(ART + 12)

    def on_tick(self, e, i):
        """The tick box of row i is under the pointer (a little more than what is drawn)."""
        if not self.tidy or self.rows[i][0] != 'picture':
            return False
        x, y = self.place(i)
        return self.canvas.canvasx(e.x) - x < t.px(TICK + 12) and self.canvas.canvasy(e.y) - y < t.px(TICK + 13)

    def choose(self, keys):
        self.close_entry(True)
        self.chosen = set(keys)
        self.draw_rows()
        self.changed()
        return 'break'

    def pressed(self, e):
        self.close_entry(True)
        self.cancel_rename()
        self.canvas.focus_set()
        i, name = self.hit(e)
        self.press = self.drag = None
        if i is None:
            self.choose(())
            return
        key, ctrl, shift = self.rows[i][1], e.state & 4, e.state & 1
        if self.on_tick(e, i):             # only this one more, or one less
            self.at = i
            self.choose(self.chosen ^ {key})
            return
        again = self.chosen == {key} and name and not ctrl and not shift
        self.press = dict(i=i, x=e.x, y=e.y, again=again, single=not ctrl and not shift and key in self.chosen)
        if shift:
            a, b = sorted((self.at, i))
            self.choose({k for _, k in self.rows[a:b + 1]})
            return
        self.at = i
        if ctrl:
            self.choose(self.chosen ^ {key})
        elif key not in self.chosen:
            self.choose({key})
        else:
            self.draw_rows()

    def moved(self, e):
        if not self.press or not self.tidy or not self.pictures():
            return
        if self.drag is None and abs(e.x - self.press['x']) + abs(e.y - self.press['y']) < t.px(8):
            return
        self.drag = True
        i, _ = self.hit(e)
        over = i if i is not None and self.rows[i][0] == 'folder' and self.rows[i][1] not in self.chosen else None
        if over != self.over:
            self.over = over
            self.draw_rows()
        c = self.canvas
        c.delete('ghost')
        text = f'{len(self.pictures())}개 옮기기'
        w = t.text_width(text, t.px(13)) + t.px(20)
        x, y = c.canvasx(e.x) + t.px(12), c.canvasy(e.y) + t.px(8)
        c.create_image(x, y, image=t.round_rect(w, t.px(28), 6, t.NOTE_BG), anchor='nw', tags='ghost')
        c.create_text(x + w / 2, y + t.px(14), text=text, font=t.font(13), fill=t.ON_DARK, tags='ghost')

    def released(self, _):
        press, dragged, over = self.press, self.drag, self.over
        self.press = self.drag = self.over = None
        self.canvas.delete('ghost')
        if dragged:
            if over is not None:
                self.app.on_disk(lambda: self.store.move(self.pictures(), self.rows[over][1]))
                self.refresh()
            else:
                self.draw_rows()
        elif press and press['i'] < len(self.rows):
            if press['single'] and len(self.chosen) > 1:
                self.choose({self.rows[press['i']][1]})
            elif press['again'] and self.tidy:         # the name of a chosen one, clicked once more
                self.job = self.after(450, self.rename)

    def cancel_rename(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None

    def doubled(self, e):
        i = self.hit(e)[0]
        if i is not None and self.on_tick(e, i):
            self.pressed(e)                # two quick clicks on a tick box: on and off
            return 'break'
        self.cancel_rename()
        self.press = None
        if i is not None:
            self.open()
        return 'break'

    def open(self):
        if 0 <= self.at < len(self.rows):
            kind, key = self.rows[self.at]
            self.go(key) if kind == 'folder' else self.use(key)
        return 'break'

    def step(self, d):
        if self.rows:
            self.at = max(0, min(len(self.rows) - 1, self.at + d))
            self.choose({self.rows[self.at][1]})
            c, y = self.canvas, self.place(self.at)[1]
            if not c.canvasy(0) <= y <= c.canvasy(0) + c.winfo_height() - t.px(CELL_H):
                c.yview_moveto(y / max(1, float(c.cget('scrollregion').split()[3])))
        return 'break'

    def wheel(self, e):
        if float(self.canvas.cget('scrollregion').split()[3]) > self.canvas.winfo_height():
            self.canvas.yview_scroll(-int(e.delta / 120 * t.px(72)), 'units')

    # -- changing ------------------------------------------------------------------------
    def rename(self):
        """Its name becomes a field at the same place."""
        self.job = None
        key = next(iter(self.chosen), None)
        i = next((n for n, row in enumerate(self.rows) if row[1] == key), None)
        if len(self.chosen) != 1 or i is None:
            return 'break'
        kind = self.rows[i][0]
        name = key if kind == 'folder' else self.items[key]['name']
        x, y = self.place(i)
        self.entry = e = tk.Entry(self.canvas, font=t.font(13), justify='center', bg=t.WHITE, fg=t.INK, insertbackground=t.INK, bd=0,
                                  highlightthickness=max(1, t.px(1)), highlightcolor=t.ACCENT, highlightbackground=t.EDGE)
        e.renames = kind, key
        e.insert(0, name)
        e.select_range(0, 'end')
        self.canvas.create_window(x + t.px(6), y + t.px(ART + 13), window=e, anchor='nw', width=t.px(self.wide - 12), height=t.px(26), tags='entry')
        e.bind('<Return>', lambda _: (self.close_entry(True), 'break')[1])
        e.bind('<Escape>', lambda _: (self.close_entry(), 'break')[1])
        e.bind('<FocusOut>', lambda _: self.close_entry(True, False))
        e.focus_set()
        return 'break'

    def close_entry(self, keep=False, here=True):
        """here: the keys belong to the pictures again; not when another field was pressed (12-27: it got none)."""
        e, self.entry = self.entry, None
        if e is None:
            return
        (kind, key), name = e.renames, e.get().strip()
        self.canvas.delete('entry')
        e.destroy()
        if here:
            self.canvas.focus_set()
        if not keep or not name:
            return
        if kind == 'picture':
            self.app.on_disk(lambda: self.store.rename(key, name))
        elif self.app.on_disk(lambda: self.store.rename_folder(key, name)) is False:
            self.app.refuse('같은 이름의 폴더가 있어요.')
        else:
            self.chosen = {name}
        self.refresh()

    def remove(self):
        if self.chosen and self.tidy:
            self.app.page.remove()
        return 'break'

    def menu(self, e):
        i, _ = self.hit(e)
        if i is None or not self.tidy:
            return
        self.close_entry(True)
        kind, key = self.rows[i]
        self.at = i
        if key not in self.chosen:
            self.choose({key})
        page = self.app.page
        if kind == 'folder' and not self.pictures():
            rows = [('열기', lambda: self.go(key), True, False), ('이름 바꾸기', self.rename, len(self.chosen) == 1, False),
                    None, ('폴더 없애기', page.remove, True, False)]
        else:
            rows = [('이 작업에 넣기', page.put, True, False), ('이름 바꾸기', self.rename, len(self.chosen) == 1, False),
                    ('폴더로 옮기기…', lambda: open_menu_at(self.app, e.x_root, e.y_root, page.folder_rows()), True, False),
                    ('파일로 내보내기…', page.export, True, False), None, ('삭제', page.remove, True, False)]
        open_menu_at(self.app, e.x_root, e.y_root, rows)


class LibraryPage(tk.Frame):
    """Where the kept pictures are looked after."""
    name = 'library'

    def __init__(self, parent, app):
        super().__init__(parent, bg=t.WHITE)
        self.app, self.store = app, app.pictures
        p = t.px
        head = tk.Frame(self, bg=t.WHITE)
        head.pack(fill='x', padx=p(22), pady=(p(16), p(8)))
        self.up = t.Btn(head, '전체로 돌아가기', lambda: self.shelf.go(''), 'link', height=34, size=14, pad=8)
        t.Btn(head, '닫기', app.leave_page, 'plain', height=36, size=14).pack(side='right')
        self.add = t.Btn(head, '파일 가져오기', self.bring, 'plain', height=36, size=14)
        self.add.pack(side='right', padx=p(6))
        self.title = fit_row.Words(head, '이미지 라이브러리', bg=t.WHITE, fg=t.INK, font=t.font(19, True))
        self.title.pack(side='left', fill='x', expand=True)
        line = tk.Frame(self, bg=t.WHITE)
        line.pack(fill='x', padx=p(22), pady=(0, p(8)))
        self.new = t.Btn(line, '새 폴더', self.new_folder, 'ghost', height=36, size=14, pad=10)
        self.new.pack(side='right')
        self.field = t.Field(line, width=14, hint='이름으로 검색', on_key=lambda text: self.shelf.find(text.strip()), size=14)
        self.field.pack(side='left')
        self.all = t.Check(line, '전체 선택', command=lambda on: self.shelf.choose(self.shelf.shown() if on else ()))
        self.foot = tk.Frame(self, bg=t.WHITE)
        self.foot.pack(side='bottom', fill='x', padx=p(22), pady=(p(8), p(16)))
        self.told = tk.Label(self.foot, bg=t.WHITE, fg=t.MUTED, font=t.font(14))
        self.told.pack(side='left')
        self.undo_button = t.Btn(self.foot, '되돌리기', self.undo, 'link', height=38, size=14, pad=8, bold=True)
        look = dict(height=38, size=14, pad=12)
        self.put_button = t.Btn(self.foot, '이 작업에 넣기', self.put, 'primary', **look)
        self.acts = [t.Btn(self.foot, '삭제', self.remove, 'danger', **look), t.Btn(self.foot, '내보내기', self.export, 'plain', **look)]
        self.move_button = t.Btn(self.foot, '폴더로 옮기기', lambda: open_editor_menu(app, self.move_button, self.folder_rows()), 'plain', **look)
        self.acts.append(self.move_button)
        self.more_button = t.Btn(self.foot, '더 보기', None, 'plain', **look)
        self.row = None
        self.foot.bind('<Configure>', lambda e: self.row and self.row.fit(e.width))
        self.note = ''
        self.shelf = Shelf(self, app, lambda uid: self.put([uid]), self.chosen)
        self.shelf.pack(fill='both', expand=True, padx=(p(18), p(8)))
        self.serial = self.job = None
        self.watch()

    def watch(self):
        """A capture kept on another thread appears by itself."""
        if self.serial != self.store.serial and self.shelf.entry is None and not self.shelf.press:
            self.serial = self.store.serial
            self.shelf.refresh()
        self.job = self.after(300, self.watch)

    def destroy(self):
        self.after_cancel(self.job)
        super().destroy()

    def chosen(self):
        """The words and buttons that fit what is chosen."""
        p, shelf = t.px, getattr(self, 'shelf', None)
        if shelf is None:
            return
        self.title.configure(text=shelf.folder or '이미지 라이브러리')
        self.up.pack(side='left', padx=(0, p(8)), before=self.title) if shelf.folder else self.up.pack_forget()
        self.new.pack_forget() if shelf.folder else self.new.pack(side='right', before=self.field)
        n, folders, shown = len(shelf.pictures()), len(shelf.folders()), len(shelf.shown())
        self.all.show(0 < n == shown, 0 < n < shown)
        self.all.pack(side='left', padx=p(16)) if shown else self.all.pack_forget()
        self.told.configure(text=f'{n + folders}개 고름' if n + folders else self.note or f'이미지 {len(self.store.read())}개')
        self.undo_button.pack(side='left', padx=p(6)) if (self.store.gone or self.store.dropped) and not n + folders else self.undo_button.pack_forget()
        buttons = (self.put_button, *self.acts, self.more_button)
        for b in buttons:
            b.pack_forget()
        self.row = None
        if n:
            for b in buttons:
                b.pack(side='right', padx=(p(8), 0))
            self.row = fit_row.GiveWay(self.app, self.foot, (self.acts[1], self.move_button, self.acts[0]), self.more_button)
            if self.foot.winfo_width() > p(100):
                self.row.fit(self.foot.winfo_width())
        elif folders:
            self.acts[0].pack(side='right')
        self.app.inspector.refresh()

    def side(self, panel):
        """What is chosen, large (the settings panel)."""
        found = self.shelf.pictures()
        if len(found) != 1:
            panel.title.configure(text='이미지 라이브러리')
            panel.label('여기 있는 이미지는 어느 작업에서나 쓸 수 있어요. 지우거나 이름을 바꿔도 이미 만든 작업은 그대로예요.', 14, fg=t.MUTED)
            return
        item = self.shelf.items[found[0]]
        panel.title.configure(text='이미지')
        w, h = t.px(296), t.px(190)

        def make():
            im = t.draw_checker(w, h, t.px(8)).convert('RGBA')
            picture = self.store.small(found[0])
            if picture is not None:
                k = min((w - t.px(24)) / picture.width, (h - t.px(24)) / picture.height, 2.)
                picture = picture.resize((max(2, round(picture.width * k)), max(2, round(picture.height * k))), Image.Resampling.LANCZOS)
                im.alpha_composite(picture, ((w - picture.width) // 2, (h - picture.height) // 2))
            return im.convert('RGB')
        tk.Label(panel.box, image=t.PICTURES.get(('library large', found[0], w, h), make), bg=t.WHITE, bd=0).pack(anchor='w', pady=(0, t.px(10)))
        panel.label(item['name'], 16, True)
        panel.label('{}×{}  '.format(*item['size']) + time.strftime('%Y년 %m월 %d일', time.localtime(item['added'])), 13, fg=t.MUTED, pady=(2, 8))
        panel.button('이름 바꾸기', self.shelf.rename, height=38, size=14)

    # -- what can be done ---------------------------------------------------------------
    def put(self, ids=None):
        self.app.use_pictures(ids or self.shelf.pictures())

    def bring(self):
        from image_files import IMAGE_TYPES
        paths = filedialog.askopenfilenames(parent=self.app, filetypes=[
            ('이미지', ' '.join('*.' + x for x in IMAGE_TYPES)), ('모든 파일', '*.*')])
        self.note = ''
        wrong, new, there = [], 0, []
        for path in paths or ():
            try:
                before = len(self.store.read())
                uid = self.store.add(self.app.file_asset(path), folder=self.shelf.folder)
                if len(self.store.read()) > before:
                    new += 1
                else:
                    there.append(self.store.read()[uid])
            except Exception as error:
                wrong.append(f'‘{Path(path).name}’\n{report("이미지 가져오기", error)}')
        if there:                               # nothing came in and nothing was said (12-27)
            q = there[0]
            self.note = (f'{new}개를 가져왔어요. ' if new else '') + (
                f'{len(there)}개는 이미 있어요.' if len(there) > 1 else f'‘{q["name"]}’{after(q["name"], "으로", "로")} 이미 있어요{" · 폴더 " + q["folder"] if q["folder"] else ""}.')
            self.chosen()
        if wrong:
            messagebox.showerror('이미지 가져오기', '\n\n'.join(wrong[:5]) + (
                f'\n\n그 밖에 {len(wrong) - 5}개도 가져오지 못했어요.' if len(wrong) > 5 else ''), parent=self.app)

    def new_folder(self):
        self.field.var.set('')                  # what is searched for shows no folders (12-27: an error, and nothing to be seen)
        made = self.app.on_disk(self.store.new_folder)
        if made:
            self.shelf.refresh()
            self.shelf.choose({made})
            self.shelf.rename()

    def folder_rows(self):
        ids, here = self.shelf.pictures(), self.shelf.folder

        def go(name):
            self.app.on_disk(lambda: self.store.move(ids, name))
            self.shelf.refresh()

        def fresh():
            name = dialogs.ask(self.app, '새 폴더', '폴더 이름을 적으세요.')
            if name and name.strip():
                made = self.app.on_disk(lambda: self.store.new_folder(name))
                if made:
                    go(made)
        rows = [(name, lambda n=name: go(n), name != here, name == here) for name in sorted(self.store.folders)]
        return ([('폴더에서 꺼내기', lambda: go(''), True, False)] if here else []) + rows + ([None] if rows else []) + [
            ('새 폴더…', fresh, True, False)]

    def remove(self):
        shelf = self.shelf
        ids, folders = shelf.pictures(), shelf.folders()
        if ids:
            also = f' 지우고, 폴더 {len(folders)}개를 없앨까요?\n폴더 안의 다른 이미지는 전체에 남아요. ' if folders else ' 지울까요?\n'
            if not dialogs.confirm(self.app, '이미지 삭제', f'고른 이미지 {len(ids)}개를 라이브러리에서{also}이미 만든 작업은 그대로예요.', '삭제'):
                return
        elif not folders or not dialogs.confirm(self.app, '폴더 없애기', '폴더만 없애요. 안에 있던 이미지는 전체에 남아요.', '없애기'):
            return
        n = self.app.on_disk(lambda: self.store.remove(ids, folders))
        self.note = '' if n is None else ', '.join(
            q for q in (n and f'이미지 {n}개를 지웠어요', folders and f'폴더 {len(folders)}개를 없앴어요') if q) + '.'
        shelf.choose(())
        shelf.refresh()

    def undo(self):
        if not self.store.gone and not self.store.dropped:
            return
        n = self.app.on_disk(self.store.bring_back)
        self.note = f'{n}개를 되돌렸어요.' if n else '되돌렸어요.' if n is not None else ''
        self.shelf.refresh()

    def export(self):
        ids = self.shelf.pictures()
        folder = ids and filedialog.askdirectory(parent=self.app, title='이미지를 저장할 폴더')
        if folder:
            done = 0
            for uid in ids:
                try:
                    self.store.export(uid, folder)
                    done += 1
                except (OSError, ValueError) as error:
                    messagebox.showerror('이미지 내보내기', report('이미지 내보내기', error), parent=self.app)
                    break
            if done:
                self.app.say(f'이미지 {done}개를 내보냈어요.')

    def refresh(self):
        self.put_button.set(state='normal' if self.app.editable() else 'disabled')

    def leave(self, away=False):
        self.shelf.close_entry(True)
        self.app.on_disk(self.store.empty_trash)
        return True


class PictureLibrary:
    """What the rest of the program asks of the library (mixed into App)."""
    _pictures = None

    @property
    def pictures(self):
        if self._pictures is None:
            from image_library import Store
            self._pictures = Store()
        return self._pictures

    def on_disk(self, fn):
        """fn(), or None and a word in the status line when the disk refuses."""
        try:
            return fn()
        except OSError as error:
            self.refuse(report('이미지 라이브러리', error))
            return None

    def keep_picture(self, uid):
        """A picture just captured or opened goes into the library too, off the
        window's thread. A disk that refuses never stops the capture."""
        asset = self.project['images'].get(uid)
        if asset is None:                  # the step was not made after all
            return
        asset, store = dict(asset), self.pictures

        def work():
            try:
                store.add(asset)
            except Exception as error:
                self.queue.put(('log', '이미지 라이브러리에 저장하지 못함 · ' + report('이미지 라이브러리', error)))
        threading.Thread(target=work, name='Image Macro library').start()

    def open_library(self):
        if self.page_name() == 'library' or not self.editable():
            return
        if hasattr(self.page, 'add_image'):        # the condition page takes a picture where it is
            self.library_pick('조건에 넣을 이미지', self.page.add_image, True)
        elif self.inspector.commit() and self.leave_page():
            self.open_page(LibraryPage(self.page_box, self))

    def take_picture(self, uid):
        """A copy of a kept picture in this work (inside an edit); its id there."""
        asset = self.pictures.get(uid)
        if asset is None:
            raise ValueError('이 이미지는 파일이 손상되어 쓸 수 없어요.')
        return self.own_picture(asset)

    def own_picture(self, asset):
        same = lambda q: all((q.get(k) or '') == (asset.get(k) or '') for k in ('data', 'mask', 'alpha'))
        found = next((k for k in em.library(self.project) if same(self.project['images'][k])), None)
        if found is None:
            found = uuid.uuid4().hex
            self.project['images'][found] = asset
        return found

    def use_pictures(self, ids):
        """Kept pictures as steps of this work, as if their files were opened."""
        rows = [dict(asset=asset, name=asset['name']) for asset in map(self.pictures.get, ids) if asset]
        if len(rows) < len(ids):
            self.refuse('손상되어 쓸 수 없는 이미지가 있어요.')
        if rows and self.leave_page() and self.add_images(rows):
            self.say(f'이미지 {len(rows)}개를 이 작업에 넣었어요.')

    def has_pictures(self):
        return bool(em.library(self.project) or self.pictures.read())

    def library_pick(self, title, fn, kept=None):
        """One picture of this work or of the library: fn(its id in this work).
        kept: begin with the library."""
        from sidebar import Library
        win = self.dialog(title)
        win.geometry(f'{t.px(600)}x{t.px(520)}')
        mine = bool(em.library(self.project))
        kept = not mine if kept is None else kept or not mine
        foot = tk.Frame(win, bg=t.WHITE)
        foot.pack(side='bottom', fill='x', padx=t.px(14), pady=t.px(12))

        def pick(uid):
            win.destroy()
            fn(uid)

        def take(uid):
            made = []
            win.destroy()
            if self.edit(lambda: made.append(self.take_picture(uid))):
                before = self.undo_items[-1]
                fn(made[0])
                if len(self.undo_items) > 1 and self.undo_items[-2] is before:
                    del self.undo_items[-1]        # bringing it in and using it are undone together
        here = Library(win, self, pick, t.WHITE, columns=4)
        shelf = Shelf(win, self, take, lambda: ok.set(state='normal' if shown() is shelf and shelf.pictures() else 'disabled'), tidy=False)
        ok = t.Btn(foot, '고르기', lambda: take(shelf.pictures()[0]), 'primary', height=38, width=96, state='disabled')
        ok.pack(side='right')
        t.Btn(foot, '취소', win.destroy, height=38, width=88).pack(side='right', padx=t.px(8))
        seg = t.Segment(win, ((False, '이 작업의 이미지'), (True, '이미지 라이브러리')), kept, lambda on: win.after_idle(show, on), width=170)
        shown = lambda: shelf if seg.value else here
        if mine:
            seg.pack(anchor='w', padx=t.px(14), pady=(t.px(12), 0))
        field = t.Field(win, width=10, hint='이름으로 검색', size=14)
        field.pack(fill='x', padx=t.px(14), pady=t.px(12))

        def find(*_):
            text = field.var.get().strip()
            here.filter = text.lower()
            here.refresh()
            shelf.find(text)

        def show(on):
            for box in (here, shelf):
                box.pack_forget()
            (shelf if on else here).pack(fill='both', expand=True, padx=t.px(10))
            shelf.refresh() if on else here.refresh()
        field.var.trace_add('write', find)
        win.bind('<Escape>', lambda _: win.destroy())
        win.after(40, show, kept)
        field.entry.focus_set()
        return win
