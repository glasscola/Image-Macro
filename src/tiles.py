"""Tiles: a drawn picture, a name and one line that says what it does.

What can be added to a work is offered as tiles everywhere: on the left side
of a keyboard macro, and in the window of '단계 추가'. The words are kept here
once, so that the help and both places say the same."""
import tkinter as tk
from functools import lru_cache

from PIL import Image, ImageDraw

import core
import ui_theme as t
from editor_menu import Popup, screen_at

TILE_W, TILE_H = 244, 58


# -- the pictures (drawn here, nothing from elsewhere) ------------------------------------
def _arrow(d, u, w, color, x, y, dx, dy):
    """The two short lines of an arrow head at (x, y), pointing along (dx, dy)."""
    for sx, sy in ((-dx - dy, -dy + dx), (-dx + dy, -dy - dx)):
        d.line((x * u, y * u, (x + sx * 3) * u, (y + sy * 3) * u), fill=color, width=w)


def _pointer(d, u, color, x=7, y=4):
    d.polygon([((x + a) * u, (y + b) * u) for a, b in ((0, 0), (0, 14), (3.6, 10.6), (6, 16), (8.6, 14.9), (6.2, 9.7), (11, 9.7))], fill=color)


def _draw(kind, d, u, w, c):
    line = lambda *p: d.line([v * u for v in p], fill=c, width=w, joint='curve')
    box = lambda a, b, x, y, r=2., fill=None: d.rounded_rectangle((a * u, b * u, x * u, y * u), r * u, outline=c, width=w, fill=fill)
    arc = lambda a, b, x, y, s, e: d.arc((a * u, b * u, x * u, y * u), s, e, fill=c, width=w)
    dot = lambda x, y, r: d.ellipse(((x - r) * u, (y - r) * u, (x + r) * u, (y + r) * u), fill=c)
    if kind == 'capture':
        for x, sx in ((3, 1), (21, -1)):
            for y, sy in ((4, 1), (20, -1)):
                line(x, y + 5 * sy, x, y, x + 5 * sx, y)
        box(8, 9, 16, 15, 1.5, c)
    elif kind == 'file':
        line(3, 19, 3, 5, 9, 5, 11, 8, 21, 8, 21, 19, 3, 19)
    elif kind == 'whole':       # the picture as it was captured
        box(3, 4, 21, 20)
        box(8, 9, 16, 15, 1.5, c)
    elif kind == 'cut':         # what is left when the background is gone
        for a in range(4, 21, 5):
            line(a, 4, min(21, a + 2), 4)
            line(a, 20, min(21, a + 2), 20)
        for b in (9, 14):
            line(3.5, b, 3.5, b + 2)
            line(20.5, b, 20.5, b + 2)
        box(8, 9, 16, 15, 1.5, c)
    elif kind == 'library':
        box(3, 7, 17, 20)
        line(7, 7, 7, 3.5, 21, 3.5, 21, 16, 17, 16)
    elif kind == 'combo':
        for y in (7, 16):
            line(3, y, 5.5, y + 2.6, 9.5, y - 2.6)
            line(13, y, 21, y)
    elif kind == 'record':
        d.ellipse((3 * u, 3 * u, 21 * u, 21 * u), outline=c, width=w)
        dot(12, 12, 5)
    elif kind == 'key':
        box(3, 5, 21, 19, 3)
        line(8, 15.5, 16, 15.5)
        line(12, 8, 12, 11.5)
    elif kind == 'text':
        line(4, 5, 16, 5)
        line(10, 5, 10, 19)
        line(20, 9, 20, 20)
    elif kind == 'click':
        _pointer(d, u, c)
    elif kind == 'more_click':
        _pointer(d, u, c, 9, 6)
        line(4, 11, 4, 4, 11, 4)
    elif kind == 'drag':
        dot(5, 18, 2.6)
        line(6.5, 16.5, 19, 5)
        _arrow(d, u, w, c, 19, 5, 1, -1)
    elif kind == 'move':
        arc(2, 7, 12, 17, 180, 360)
        arc(12, 7, 22, 17, 0, 180)
        dot(3, 13, 2)
        dot(21, 11, 2)
    elif kind == 'wheel':
        box(6, 2.5, 18, 21.5, 6)
        line(12, 6.5, 12, 11)
    elif kind == 'delay':
        d.ellipse((3 * u, 3 * u, 21 * u, 21 * u), outline=c, width=w)
        line(12, 7, 12, 12, 16, 14)
    elif kind == 'loop':
        arc(4, 4, 20, 20, -40, 230)
        _arrow(d, u, w, c, 6.9, 5.9, .8, -.6)
    elif kind == 'break':
        line(12, 4, 4, 4, 4, 20, 12, 20)
        line(9, 12, 21, 12)
        _arrow(d, u, w, c, 21, 12, 1.3, 0)
    elif kind == 'next':
        for x in (6, 13):
            line(x, 6, x + 6, 12, x, 18)
    elif kind == 'area':
        box(3, 4, 21, 20)
        box(12, 11, 21, 20, 1, c)
    elif kind == 'snap':
        box(3, 7, 21, 20)
        d.ellipse((8.5 * u, 10 * u, 15.5 * u, 17 * u), outline=c, width=w)
        line(8, 7, 9.5, 4, 14.5, 4, 16, 7)
    elif kind == 'count':
        line(3, 12, 11, 12)
        line(7, 8, 7, 16)
        line(15, 8, 18, 6, 18, 18)
    elif kind == 'compare':
        line(5, 9, 19, 9)
        line(5, 15, 19, 15)
    elif kind == 'stop':
        box(5, 5, 19, 19, 2, c)
    elif kind == 'nodes':
        for y in (4, 10, 16):
            box(3, y, 9, y + 4.5, 1)
            line(12, y + 2.2, 21, y + 2.2)
    else:                       # '더 보기'
        for x in (5, 12, 19):
            dot(x, 12, 1.8)


@lru_cache(256)
def picture(kind, size, color):
    """One of the small pictures, size real pixels wide and high."""
    k = 4
    im = Image.new('RGBA', (size * k, size * k), color + '00')
    u = size * k / 24
    _draw(kind, ImageDraw.Draw(im), u, max(k, round(1.9 * u)), color)
    return im.resize((size, size), Image.Resampling.LANCZOS)


class Tile(t.Btn):
    """A button with a picture, its name and what it does."""

    def __init__(self, parent, name, words, kind_of_picture, command, kind='tile', width=TILE_W, height=TILE_H, **look):
        self.said = (words, kind_of_picture)
        app = parent.winfo_toplevel()
        typed = getattr(app if hasattr(app, 'typed') else app.master, 'typed', None)
        super().__init__(parent, name, command if typed is None else lambda: typed() and command(), kind, width=width, height=height, size=look.pop('size', 15), radius=8, **look)

    def paint(self):
        text = self.cget('text')
        off = str(self.cget('state')) == 'disabled'
        key = ('tile', text, off, self.hover and not off, self.ring, self.back, t.SCALE[0], *self.look.values(), *self.said)
        self.picture = t.PICTURES.get(key, lambda: self.draw(text, off))
        tk.Button.configure(self, image=self.picture)

    def draw(self, text, off):
        p, s = t.px, self.look
        words, what = self.said
        fill, ink, outline, over = t.KINDS[s['kind']]
        fill = over if self.hover and not off else fill
        soft = t.ON_DARK if s['kind'] == 'record' else t.MUTED
        mark = ink if s['kind'] != 'tile' else t.RED if what == 'record' else t.ACCENT
        if off:
            fill, ink, soft, mark = (t.RECORD_OFF, *[t.ON_DARK if t.LOOK[0] == 'basic' else t.NO_INK] * 3) if s['kind'] == 'record' else (t.SOFT, *[t.NO_INK] * 3)
        w, h = p(s['width']), p(s['height'])
        pic = t.draw_round(w, h, p(8), fill, t.ACCENT if self.ring else outline, p(2) if self.ring else max(1, p(1)), self.back)
        size = p(24 if s['height'] < 64 else 28)
        pic.alpha_composite(picture(what, size, mark), (p(13), (h - size) // 2))
        x = p(13) + size + p(12)

        def fit(line, n, bold):
            f = t.pil_font(p(n), bold)
            if f.getlength(line) > w - x - p(8):
                while line and f.getlength(line + '…') > w - x - p(8):
                    line = line[:-1]
                line += '…'
            return line
        n = s['size']
        t.put_text(pic, (x, h * (.33 if words else .5)), fit(text, n, True), p(n), True, ink)
        if words:
            t.put_text(pic, (x, h * .69), fit(words, 12, False), p(12), False, soft)
        return pic


# -- what can be added: (name, what it does, picture, command) ------------------------------
def record_words(app):
    making = getattr(app, 'making', None)
    return '치는 키만 기록해요' if making is not None and making.keys_only else '키와 마우스를 그대로 기록해요'


def record_tile(app, at=None):
    return '녹화 시작', record_words(app), 'record', lambda: app.toggle_record(at)


def input_tiles(app, at=None):
    return [('키 입력', 'Q, Enter, Ctrl+S 같은 키', 'key', lambda: app.new_keys(at)),
            ('글자 입력', '적어 둔 글을 그대로 써요', 'text', lambda: app.text_dialog(at=at)),
            ('마우스 클릭', '화면에서 누를 곳을 찍어요', 'click', lambda: app.pick_motion('point', at=at)),
            ('드래그', '누른 채 끌어서 옮겨요', 'drag', lambda: app.pick_motion('drag', at=at)),
            ('마우스 이동', '클릭 없이 마우스만 움직여요', 'move', lambda: app.pick_motion('point_move', at=at)),
            ('휠 굴리기', '화면을 위아래로 넘겨요', 'wheel', lambda: app.pick_motion('scroll', at=at)),
            ('다른 클릭', '오른쪽·더블 클릭, 좌표 입력', 'more_click', lambda: app.mouse_dialog(at=at))]


def flow_tiles(app, at=None, inside=False):
    out = [('기다리기', '정한 시간만큼 멈춰요', 'delay', lambda: app.insert(core.step('delay'), at)),
           ('반복', '안에 넣은 단계를 되풀이해요', 'loop', lambda: app.add_loop(at))]
    if inside:
        out += [('반복 끝내기', '반복을 나가 다음 단계로 가요', 'break', lambda: app.insert(core.step('break'), at)),
                ('다음 반복으로', '남은 단계를 건너뛰고 처음부터 다시 해요', 'next', lambda: app.insert(core.step('continue'), at))]
    return out


def image_tiles(app, at=None):
    out = [('이미지 캡처', '화면에서 찾을 버튼을 둘러싸요', 'capture', lambda: app.capture_target(at=at)),
           ('이미지 파일 열기', '저장해 둔 그림을 불러와요', 'file', lambda: app.import_images(at))]
    if app.has_pictures():
        out.append(('저장된 이미지', '작업이나 라이브러리에서 골라요', 'library', lambda: app.pick_library(at)))
    out.append(('이미지 조건', '여러 이미지를 함께 보고 정해요', 'combo', lambda: app.combo_dialog(at=at)))
    return out


def key_tiles(app, at=None):
    """Inside a node that begins by keyboard: nothing that needs a place."""
    return [q for q in input_tiles(app, at) if q[2] in ('key', 'text')] + flow_tiles(app, at)[:1]


def rest_tiles(app, at=None, keys=False):
    """keys: in a keyboard macro, which looks at nothing on the screen."""
    looks = [('화면 변화 조건', '정한 곳이 바뀌면 이어가요', 'area', lambda: app.add_area_step(at)),
             ('화면 저장', '지금 화면을 그림 파일로 남겨요', 'snap', lambda: app.add_snap_step(at))]
    return ([] if keys else looks) + [
            ('횟수 세기', '숫자를 하나씩 더하거나 빼요', 'count', lambda: app.insert(core.step('value_set'), at)),
            ('횟수 조건', '센 숫자가 맞을 때만 실행해요', 'compare', lambda: app.insert(core.step('value_if'), at)),
            ('실행 끝내기', '여기서 매크로를 멈춰요', 'stop', lambda: app.insert(core.step('stop'), at))]


def open_tiles(app, sections, *, more=(), turns=(), columns=3, x=None, y=None, anchor=None, note='', above=False, middle=False):
    """The window of tiles. sections and more: [(heading, tiles)]; more comes
    after '더 보기'; turns: tiles that open another window in the place of this.
    Returns the window."""
    popup = Popup(app, anchor)
    if x is None and anchor is not None:
        at = anchor.winfo_rootx(), anchor.winfo_rooty()
    else:
        x, y = (app.winfo_pointerx() if x is None else x), (app.winfo_pointery() if y is None else y)
        at = int(x), int(y)
    _, _, wide, high = screen_at(*at)
    p = t.px
    most = max(len(tiles) for _, tiles in sections)
    columns = max(1, min(columns, most, int((wide - p(60)) // p(TILE_W + 8))))
    scroll = t.Scroll(popup.panel)
    scroll.pack(fill='both', expand=True)
    body = tk.Frame(scroll.body, bg=t.WHITE)
    body.pack(fill='both', padx=p(11), pady=(p(5), p(9)))
    if note:
        tk.Label(body, text=note, bg=t.WHITE, fg=t.MUTED, font=t.font(13), anchor='w', justify='left',
                 wraplength=columns * p(TILE_W + 8) - p(12)).pack(fill='x', pady=(p(6), 0))
    last = len(sections) - 1
    for n, (heading, tiles) in enumerate(sections):
        tk.Label(body, text=heading, bg=t.WHITE, fg=t.INK, font=t.font(14, True), anchor='w').pack(fill='x', pady=(p(10), p(4)))
        grid = tk.Frame(body, bg=t.WHITE)
        grid.pack(anchor='w')
        rows = [(name, words, what, lambda fn=fn: popup.invoke(fn)) for name, words, what, fn in tiles]
        if n == last:
            rows += [(name, words, what, lambda fn=fn: popup.turn_into(fn)) for name, words, what, fn in turns]
        if more and n == last:
            names = [name for _, extra in more for name, *_ in extra]
            rows.append(('더 보기', ', '.join(names if len(names) < 4 else names[:2]) + (' 등' if len(names) > 3 else ''), 'more', lambda: popup.turn_into(
                lambda: open_tiles(app, [*sections, *more], x=x, y=y, anchor=anchor, note=note, above=above, middle=middle, turns=turns, columns=columns))))
        for i, (name, words, what, fn) in enumerate(rows):
            b = Tile(grid, name, words, what, fn)
            b.grid(row=i // columns, column=i % columns, padx=(0, p(8)), pady=(0, p(8)))
            popup.choices.append(b)
    popup.keys(Left=-1, Right=1, Up=-columns, Down=columns)
    scroll.body.update_idletasks()
    need = body.winfo_reqheight() + p(14)
    scroll.bar.configure(height=1)      # a canvas asks for 7 cm by itself: that was empty room below (12-26)
    scroll.canvas.configure(width=body.winfo_reqwidth() + p(22), height=min(need, int(high * .8)))
    return popup.show(x, y, above, middle)
