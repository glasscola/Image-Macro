"""Colours, sizes and small controls of the editor window.

Functions are named in words; nothing is told by an icon. What is drawn is
data (pictures, keys, lines) or a plain control: the tick of a check box and
the arrow of a drop-down list.

Sizes are written in logical pixels (as at 100 %) and scaled by px().
Rounded shapes are drawn once with Pillow at four times the size, so they
are smooth at every scale, and kept in a cache."""
import ctypes
import math
import os
import time
import tkinter as tk
import weakref
from collections import OrderedDict
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, ImageTk

# 12-24: every colour of the program in two looks, measured on the pictures the
# user gave: 'basic' (white and a clear blue, the first one) and 'dark' (dark
# grey and white). A name keeps its meaning in both, so nothing else asks which
# look is on. What is fixed when a module loads (a constant, a default value)
# must not hold a colour: it would keep the look of the start (test_theme).
LOOKS = {                       # name: (basic, dark)
    'WHITE': ('#FFFFFF', '#1E1F22'),            # the ground, and words on the accent
    'SOFT': ('#F4F8FF', '#1E1F22'),             # left side, status line
    'CAPTION': ('#F3F4F6', '#17181A'),          # the title bar of the window
    'INK': ('#101828', '#F2F2F2'), 'MUTED': ('#4C5B73', '#B2B5BA'),
    'FAINT': ('#5F6E86', '#9A9EA5'),            # a hint in a field
    'OFF_INK': ('#66748A', '#8F939A'),          # a step that is off: grey, never erased
    'LINE': ('#DCE5F3', '#34363A'), 'EDGE': ('#C3D0E4', '#54575D'),
    'ACCENT': ('#0F5CE8', '#F2F2F2'), 'ACCENT_DARK': ('#0B49BD', '#D3D5D9'),
    'TINT': ('#E6F0FF', '#2A2C30'), 'TINT2': ('#DCE9FF', '#36383D'),
    'HEAD': ('#EAF1FC', '#2A2C30'),             # the head line of a group
    'HOVER': ('#EEF4FF', '#292B2F'), 'PRESSED': ('#E3EDFD', '#34363A'),      # under the pointer
    'GRID': ('#F7FAFF', '#1A1B1E'), 'DOTS': ('#D3DEF0', '#33353A'),
    'SUMMARY_BG': ('#E6F0FF', '#2A2C30'), 'SUMMARY_EDGE': ('#E6F0FF', '#2A2C30'),
    'TAG_BG': ('#EAF1FC', '#34363A'), 'TAG_INK': ('#4C5B73', '#C3C6CB'),     # plain tag (이미지, 저장)
    'OK_BG': ('#DCE9FF', '#3E4147'), 'OK_INK': ('#0B49BD', '#F2F2F2'),       # marked tag (반복, 조건)
    'OFF_BG': ('#FFF0D4', '#3B3121'), 'OFF_TAG_INK': ('#845513', '#E9C07C'),  # 꺼짐
    'NODE_EDGE': ('#C3D0E4', '#54575D'), 'FLOW_LINE': ('#7F93B5', '#80848C'),
    'GROUP_EDGE': ('#BBD2FB', '#54575D'), 'GROUP_BG': ('#FAFCFF', '#212327'), 'HALO': ('#CFE0FF', '#44474E'),
    'CHOSEN_INK': ('#0B49BD', '#FFFFFF'),
    # The three ways to begin (start_page): ground, edge, ground under the pointer.
    'CARD_KEYS': ('#FFEDB8', '#3A3222'), 'CARD_KEYS_EDGE': ('#D9C79A', '#6A5B36'), 'CARD_KEYS_OVER': ('#FFE59C', '#463C28'),
    'CARD_IMAGE': ('#DCEAFF', '#222E42'), 'CARD_IMAGE_EDGE': ('#B4C6E4', '#43597D'), 'CARD_IMAGE_OVER': ('#CADFFF', '#2A3850'),
    'CARD_NODES': ('#FFDFD6', '#3E2A27'), 'CARD_NODES_EDGE': ('#DFBDB3', '#6E4B44'), 'CARD_NODES_OVER': ('#FFD0C3', '#4A322E'),
    'CARD_SUB': ('#4A4F5C', '#C9CCD2'),         # the words and arrows on them
    'GREEN': ('#1E7F45', '#63CB8C'), 'GREEN_BG': ('#E9F8EE', '#1F3528'),
    'RED': ('#C92A3B', '#FF808A'), 'RED_BG': ('#FDECEE', '#40252A'), 'RED_EDGE': ('#E3B9BE', '#7A444B'),
    'RECORD': ('#D92B3A', '#D63B48'), 'RECORD_DARK': ('#B01F2D', '#B82F3B'), 'RECORD_OFF': ('#F0BEC3', '#4C2C31'),
    'AMBER': ('#946010', '#E9B95C'), 'AMBER_BG': ('#FFF8E1', '#3A311D'), 'AMBER_EDGE': ('#F0DFA8', '#66552D'),
    'BLUE_BG': ('#E6F0FF', '#2A2C30'),
    'LIT': ('#FFE27A', '#6B5518'), 'LIT_EDGE': ('#F2A900', '#FFC940'), 'LIT_GLOW': ('#FFF3C4', '#463A1C'),    # a step that has just
    'LIT_INK': ('#7A5200', '#FFDF8A'),          # found its picture or sent its key: a lamp that is on
    'NO_BG': ('#DDE3EC', '#33353A'), 'NO_INK': ('#7B8798', '#84888F'),       # what cannot be pressed now
    'THUMB': ('#BFCBE0', '#54575D'),            # the scroll bar, the edge of an empty tick box
    'NOTE_BG': ('#20242F', '#45484F'),          # a tip: always dark, with ON_DARK words
    'PICTURE_BG': ('#EDF2FA', '#26282C'),       # behind a captured picture
    'KEY_FACE': ('#FBFCFE', '#3A3D43'), 'KEY_EDGE': ('#BCC9DD', '#6A6E76')}
SAME_NAMES = dict(BODY_INK='INK', SUB_INK='MUTED', BRAND='ACCENT', SELECT_BG='TINT', SIDE_BG='SOFT', BORDER='LINE', RAIL='SOFT',
                  NAVY='MUTED', SIDE_ON='TINT2', SIDE_ON_INK='INK', SUMMARY_INK='INK', TILE_BG='TINT', TILE_EDGE='GROUP_EDGE',
                  TILE_INK='OK_INK')
ON_DARK = '#FFFFFF'             # words on red, on a tip, on a mouse mark: white in both looks
LOOK = ['basic']
# set_look gives them their colours:
WHITE = SOFT = CAPTION = INK = MUTED = FAINT = OFF_INK = LINE = EDGE = ACCENT = ACCENT_DARK = TINT = TINT2 = HEAD = \
    HOVER = PRESSED = GRID = DOTS = SUMMARY_BG = SUMMARY_EDGE = TAG_BG = TAG_INK = OK_BG = OK_INK = OFF_BG = OFF_TAG_INK = \
    NODE_EDGE = FLOW_LINE = GROUP_EDGE = GROUP_BG = HALO = CHOSEN_INK = GREEN = GREEN_BG = RED = RED_BG = RED_EDGE = \
    RECORD = RECORD_DARK = RECORD_OFF = AMBER = AMBER_BG = AMBER_EDGE = BLUE_BG = LIT = LIT_EDGE = LIT_GLOW = LIT_INK = NO_BG = NO_INK = THUMB = NOTE_BG = \
    CARD_KEYS = CARD_KEYS_EDGE = CARD_KEYS_OVER = CARD_IMAGE = CARD_IMAGE_EDGE = CARD_IMAGE_OVER = CARD_NODES = CARD_NODES_EDGE = \
    CARD_NODES_OVER = CARD_SUB = \
    PICTURE_BG = KEY_FACE = KEY_EDGE = BODY_INK = SUB_INK = BRAND = SELECT_BG = SIDE_BG = BORDER = RAIL = NAVY = SIDE_ON = \
    SIDE_ON_INK = SUMMARY_INK = TILE_BG = TILE_EDGE = TILE_INK = ''
KINDS = {}


def set_look(name):
    """'basic' or 'dark' from now on; what is drawn already is drawn anew by
    the caller. An unknown name gives the basic one."""
    LOOK[0] = name if name in ('basic', 'dark') else 'basic'
    n = LOOK[0] == 'dark'
    here = globals()
    here.update({key: pair[n] for key, pair in LOOKS.items()})
    here.update({key: here[of] for key, of in SAME_NAMES.items()})
    # kind of button: normal fill, text, outline, fill under the pointer
    KINDS.update(
        plain=(WHITE, INK, EDGE, HOVER), select=(WHITE, INK, EDGE, HOVER),
        primary=(ACCENT, WHITE, None, ACCENT_DARK), danger=(WHITE, RED, RED_EDGE, RED_BG),
        record=(RECORD, ON_DARK, None, RECORD_DARK),       # 녹화: the only filled red button
        tile=(WHITE, INK, EDGE, HOVER), tile_main=(TINT, ACCENT, ACCENT, TINT2),    # tiles.py
        ghost=(None, MUTED, None, PRESSED),                # words alone: a button by place
        link=(None, ACCENT, None, TINT), on=(TINT, ACCENT, None, TINT2), choice=(TINT, ACCENT, None, TINT2),
        rail=(None, INK, None, PRESSED), row=(None, INK, None, PRESSED), row_on=(TINT2, INK, None, TINT2),
        field=(None, INK, None, HOVER),                    # a line of a panel that opens
        quiet=(None, MUTED, None, PRESSED),                # a second line that opens something
        tab=(None, MUTED, None, PRESSED), tab_on=(WHITE, ACCENT, None, WHITE))      # the list / flow switch


def color(name):
    """A colour by its name, for tables that are made when a module loads."""
    return globals()[name]


def dress(window):
    """The title bar Windows draws, in the present look (Windows 11: the very
    colour; Windows 10: dark or light). Nothing on an older one."""
    try:
        user = ctypes.windll.user32
        handle = ctypes.c_void_p(user.GetAncestor(window.winfo_id(), 2) or window.winfo_id())
        put = ctypes.windll.dwmapi.DwmSetWindowAttribute
        bgr = lambda c: int(c[5:7] + c[3:5] + c[1:3], 16)
        for key, value in ((20, LOOK[0] == 'dark'), (35, bgr(CAPTION)), (36, bgr(INK))):
            put(handle, key, ctypes.byref(ctypes.c_int(int(value))), 4)
    except (AttributeError, OSError, tk.TclError):
        pass


FONT = '맑은 고딕'
FONT_FILES = {}             # bold -> font file Pillow draws with (the same face as Tk)

SCALE = [1.]


def _font_folders():
    folders = [os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')]
    local = os.environ.get('LOCALAPPDATA')
    if local:
        folders.append(os.path.join(local, 'Microsoft', 'Windows', 'Fonts'))
    return folders


def _noto_files():
    """{False: regular file, True: bold file} of Noto Sans KR, or {} when it
    is not installed as a file Pillow can read. A variable font serves both
    weights (pil_font sets its weight)."""
    found = {}
    for folder in _font_folders():
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            low = name.lower().replace(' ', '').replace('_', '-')
            if not low.startswith('notosanskr') or not low.endswith(('.otf', '.ttf')):
                continue
            path = os.path.join(folder, name)
            if '-vf' in low or 'variable' in low or '[wght]' in low:
                found.setdefault('vf', path)
            elif low.endswith(('-regular.otf', '-regular.ttf')):
                found.setdefault(False, path)
            elif low.endswith(('-bold.otf', '-bold.ttf')):
                found.setdefault(True, path)
    if False in found and True in found:
        return {False: found[False], True: found[True]}
    if 'vf' in found:
        return {False: found['vf'], True: found['vf']}
    return {}


def pick_font(root):
    """P1-04: 'Noto Sans KR' when Tk knows the family and Pillow can read its
    file, so words drawn into pictures and words drawn by Tk have the same
    widths; otherwise 맑은 고딕 for both. Called once a Tk window exists."""
    global FONT
    from tkinter import font as tkfont
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        families = set()
    files = _noto_files() if 'Noto Sans KR' in families else {}
    chosen = 'Noto Sans KR' if files else '맑은 고딕'
    if chosen != FONT or files != FONT_FILES:
        FONT = chosen
        FONT_FILES.clear()
        FONT_FILES.update(files)
        pil_font.cache_clear()
        PICTURES.clear()
    return FONT


def set_scale(value):
    SCALE[0] = max(.75, min(4., value))


def window_scale(widget):
    """The scale of the screen the window is on (1.5 = 150 %)."""
    forced = os.environ.get('IMAGEMACRO_UI_SCALE')
    if forced:
        return float(forced)
    try:
        user = ctypes.windll.user32
        return (user.GetDpiForWindow(user.GetAncestor(widget.winfo_id(), 2)) or 96) / 96
    except (AttributeError, OSError):
        return 1.


def px(n):
    return round(n * SCALE[0])


def font(size=14, bold=False):
    return (FONT, -max(6, px(size)), 'bold') if bold else (FONT, -max(6, px(size)))


@lru_cache(64)
def pil_font(size, bold=False):
    """The face Tk uses (FONT), at a size in pixels like Tk's negative sizes."""
    path = FONT_FILES.get(bool(bold))
    if path:
        try:
            f = ImageFont.truetype(path, max(6, size))
            if path == FONT_FILES.get(not bold):        # one variable file for both weights
                try:
                    f.set_variation_by_axes([700 if bold else 400])
                except (OSError, ValueError, AttributeError):
                    pass
            return f
        except OSError:
            pass
    folder = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
    for name in (('malgunbd.ttf',) if bold else ()) + ('malgun.ttf', 'segoeui.ttf'):
        try:
            return ImageFont.truetype(os.path.join(folder, name), max(6, size))
        except OSError:
            continue
    return ImageFont.load_default()


def put_text(im, at, text, size, bold=False, fill=None, anchor='lm'):
    """Words on a picture, drawn at four times the size: at their own size the
    font's hints take strokes out of some letters ('닫', '받')."""
    k = 4
    f = pil_font(size * k, bold)
    x0, y0, x1, y1 = f.getbbox(text, anchor=anchor)
    x, y = at
    left, top = int(x + x0 / k) - 1, int(y + y0 / k) - 1
    w, h = int((x1 - x0) / k) + 4, int((y1 - y0) / k) + 4
    mask = Image.new('L', (w * k, h * k))
    ImageDraw.Draw(mask).text(((x - left) * k, (y - top) * k), text, font=f, fill=255, anchor=anchor)
    mask = mask.resize((w, h), Image.Resampling.BOX)
    im.paste(fill or INK, (left, top), mask)


class Cache:
    """PhotoImages by key, the least used dropped first."""

    def __init__(self, limit=900):
        self.items, self.limit = OrderedDict(), limit

    def get(self, key, make):
        if key in self.items:
            self.items.move_to_end(key)
            return self.items[key]
        value = self.items[key] = ImageTk.PhotoImage(make())
        if len(self.items) > self.limit:
            self.items.popitem(last=False)
        return value

    def clear(self):
        self.items.clear()


PICTURES = Cache()


# -- shapes -----------------------------------------------------------------------
def turned(kind):
    """The lines of the arrow back ('undo') or forward ('redo'), on a square of 24."""
    bend = [(14.5 + 5 * math.sin(a * math.pi / 12), 14 - 5 * math.cos(a * math.pi / 12)) for a in range(13)]
    lines = [[(9, 4), (4, 9), (9, 14)], [(4, 9), *bend, (9.5, 19)]]
    return lines if kind == 'undo' else [[(24 - x, y) for x, y in line] for line in lines]


def draw_mark(kind, size, color, stroke=1.8):
    """The marks of plain controls: 'tick', 'dash' (some), 'down' (a list opens), 'undo' and 'redo'."""
    k = 4
    u = size * k / 24
    im = Image.new('RGBA', (size * k, size * k), color + '00')
    d = ImageDraw.Draw(im)
    w = max(k, round(stroke * u))
    lines = turned(kind) if kind in ('undo', 'redo') else [{'tick': ((5, 12.5), (10, 17.5), (19.5, 7)), 'dash': ((5, 12), (19, 12)),
                                                            'down': ((6, 9.5), (12, 15.5), (18, 9.5))}[kind]]
    for line in lines:
        pts = [(x * u, y * u) for x, y in line]
        d.line(pts, fill=color, width=w, joint='curve')
        for x, y in pts:
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=color)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def draw_round(w, h, radius, fill=None, outline=None, line=1, back=None):
    """A rounded rectangle; only its corners are drawn large, so wide rows
    cost no more than buttons. fill None: transparent."""
    w, h = max(2, round(w)), max(2, round(h))
    radius = max(1, min(radius, w // 2, h // 2))
    clear = (back or fill or WHITE) + '00'
    im = Image.new('RGBA', (w, h), fill or clear)
    d = ImageDraw.Draw(im)
    if outline:
        for i in range(line):
            d.rectangle((i, i, w - 1 - i, h - 1 - i), outline=outline)
    k, c = 4, radius + line
    big = Image.new('RGBA', (2 * c * k, 2 * c * k), (back + 'FF') if back else (outline or fill or WHITE) + '00')
    bd = ImageDraw.Draw(big)
    bd.rounded_rectangle((0, 0, 2 * c * k - 1, 2 * c * k - 1), radius * k, fill=fill or clear, outline=outline,
                         width=line * k if outline else 0)
    small = big.resize((2 * c, 2 * c), Image.Resampling.LANCZOS)
    if 2 * c <= w and 2 * c <= h:
        for sx, sy, x, y in ((0, 0, 0, 0), (c, 0, w - c, 0), (0, c, 0, h - c), (c, c, w - c, h - c)):
            im.paste(small.crop((sx, sy, sx + c, sy + c)), (x, y))
        return im
    big = Image.new('RGBA', (w * k, h * k), (back + 'FF') if back else (outline or fill or WHITE) + '00')
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius * k, fill=fill or clear, outline=outline,
                                          width=line * k if outline else 0)
    return big.resize((w, h), Image.Resampling.LANCZOS)


def round_rect(w, h, radius=6, fill='', outline=None, line=1, back=None):
    """w, h in real pixels, radius in logical ones. fill '': the ground."""
    fill = WHITE if fill == '' else fill
    w, h, r = round(w), round(h), max(1, px(radius))
    return PICTURES.get(('round', w, h, r, fill, outline, line, back), lambda: draw_round(w, h, r, fill, outline, line, back))


def draw_checker(w, h, cell=8, a='#FFFFFF', b='#ECEEF3'):
    im = Image.new('RGB', (w, h), a)
    d = ImageDraw.Draw(im)
    for y in range(0, h, cell):
        for x in range((y // cell % 2) * cell, w, 2 * cell):
            d.rectangle((x, y, x + cell - 1, y + cell - 1), fill=b)
    return im


def text_width(text, size, bold=False):
    return round(pil_font(round(size), bold).getlength(text))


def draw_keycap(text, h, pressed=False):
    """A key drawn as a key, h pixels high."""
    size = round(h * .46)
    f = pil_font(size, True)
    w = max(h, round(f.getlength(text) + h * .62))
    k = 3
    im = Image.new('RGBA', (w * k, h * k), '#FFFFFF00')
    d = ImageDraw.Draw(im)
    r = round(h * k * .16)
    d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), r, fill=KEY_EDGE)
    edge = max(k, round(h * k * .03))
    d.rounded_rectangle((edge, edge, w * k - 1 - edge, h * k - 1 - round(h * k * .1)), r, fill=KEY_FACE)
    im = im.resize((w, h), Image.Resampling.LANCZOS)
    put_text(im, (w / 2, h * .455), text, size, True, anchor='mm')
    return im


def keycap(text, size=28, scaled=True):
    h = px(size) if scaled else max(8, round(size))
    return PICTURES.get(('cap', text, h), lambda: draw_keycap(text, h))


# -- controls ------------------------------------------------------------------------
def plain_color(w):
    """The background of a widget as '#rrggbb' (Windows names its own colours)."""
    return '#%02x%02x%02x' % tuple(v >> 8 for v in w.winfo_rgb(w.cget('bg')))


DOUBLE_MS = 500
PRESS = {}      # the last press that counted: when, where, on which button, with which words


def watch_press(button):
    """The second press of a double-click is not for a button that has only just come to that place
    (12-27: 삭제 pressed twice took the next step away too)."""
    button.skip = False

    def pressed(e):
        now = e.time or round(time.monotonic() * 1000)
        text, last = str(button.cget('text')), PRESS.get('last')
        if last and 0 <= now - last[0] < DOUBLE_MS and abs(e.x_root - last[1]) <= 6 and abs(e.y_root - last[2]) <= 6:
            same = last[3]() is button
            button.skip = last[4] != text or getattr(button, 'look', {}).get('kind') == 'danger'
            if button.skip or same:
                return
        PRESS['last'] = now, e.x_root, e.y_root, weakref.ref(button), text

    button.bind('<Button-1>', pressed, add='+')
    button.bind('<Leave>', lambda _: setattr(button, 'skip', False), add='+')       # let go elsewhere


def skipped(button):
    skip, button.skip = button.skip, False
    return skip


class Btn(tk.Button):
    """A rounded button drawn as one picture. Its text stays readable through
    cget('text') (tests, screen readers) and it works from the keyboard."""

    def __init__(self, parent, text='', command=None, kind='plain', *, width=None, height=36, size=14,
                 bold=None, anchor='center', tip=None, radius=6, back=None, pad=14, state='normal', badge='',
                 badge_color=None, more=False, icon=None):
        self.look = dict(more=more, icon=icon, kind=kind, width=width, height=height, size=size, bold=bold, anchor=anchor,
                         radius=radius, pad=pad, badge=badge, badge_color=badge_color or MUTED)
        self.back = back or plain_color(parent)
        self.hover = self.ring = False
        self.call, self.off, self.tip = command or (lambda: None), state == 'disabled', tip or ''
        super().__init__(parent, text=text, command=self.run, bd=0, highlightthickness=0, padx=0, pady=0,
                         bg=self.back, activebackground=self.back, relief='flat', overrelief='flat', cursor='hand2',
                         takefocus=0 if self.off else 1)
        self.bind('<Enter>', lambda _: self.mark(hover=True), add='+')
        self.bind('<Leave>', lambda _: self.mark(hover=False), add='+')
        self.bind('<FocusIn>', lambda _: self.mark(ring=self.keyboard_focus()), add='+')
        self.bind('<FocusOut>', lambda _: self.mark(ring=False), add='+')
        self.bind('<Return>', lambda _: (self.invoke(), 'break')[1], add='+')
        watch_press(self)
        if tip:
            Tip(self, tip)
        self.paint()

    # Tk draws a grey pattern over the picture of a disabled button, so the
    # state is kept here; cget('state') and configure(state=...) still tell it.
    def run(self):
        return None if skipped(self) or self.off else self.call()

    def cget(self, key):
        return ('disabled' if self.off else 'normal') if key == 'state' else super().cget(key)
    __getitem__ = cget

    def switch(self, state):
        self.off = str(state) == 'disabled'
        super().configure(cursor='arrow' if self.off else 'hand2', takefocus=0 if self.off else 1)

    def keyboard_focus(self):
        x, y = self.winfo_pointerxy()
        return self.winfo_containing(x, y) is not self

    def mark(self, **flags):
        self.__dict__.update(flags)
        self.paint()

    def set(self, text=None, state=None, **look):
        """Change the text, the state or any part of the look."""
        new = {k: v for k, v in look.items() if self.look.get(k) != v}
        same = (text is None or text == self.cget('text')) and (state is None or state == str(self.cget('state')))
        if same and not new:
            return
        self.look.update(new)
        if text is not None:
            super().configure(text=text)
        if state is not None:
            self.switch(state)
        self.paint()

    def configure(self, cnf=None, **kw):
        state, command = kw.pop('state', None), kw.pop('command', None)
        if state is not None:
            self.switch(state)
        if command is not None and hasattr(self, 'look'):
            self.call = command
        result = super().configure(cnf, **kw) if cnf is not None or kw else super().configure()
        if hasattr(self, 'look') and (state is not None or 'text' in kw):
            self.paint()
        return result
    config = configure

    def paint(self):
        s = self.look
        text = self.cget('text')
        off = str(self.cget('state')) == 'disabled'
        key = ('btn', text, off, self.hover and not off, self.ring, self.back, SCALE[0], *s.values())
        self.picture = PICTURES.get(key, lambda: self.draw(text, off))
        super().configure(image=self.picture)

    def draw(self, text, off):
        s = self.look
        fill, ink, outline, over = KINDS[s['kind']]
        if self.hover and not off:
            fill = over
        if off:
            ink, fill, outline = {'primary': (NO_INK, NO_BG, None), 'record': (ON_DARK if LOOK[0] == 'basic' else NO_INK, RECORD_OFF, None),
                                  'rail': (NO_INK, None, None)}.get(s['kind'], (NO_INK, fill, outline))
        h = px(s['height'])
        if s['icon']:               # a mark instead of the words, which are in its tip
            size = px(20)
            w = px(s['width']) if s['width'] else size + 2 * px(s['pad'])
            pic = draw_round(w, h, px(s['radius']), fill or self.back, ACCENT if self.ring else outline, px(2) if self.ring else max(1, px(1)), self.back)
            pic.alpha_composite(draw_mark(s['icon'], size, ink, 2.), ((w - size) // 2, (h - size) // 2))
            return pic
        bold = s['bold'] if s['bold'] is not None else s['kind'] in ('primary', 'choice', 'on', 'record')
        f = pil_font(px(s['size']), bold)
        lines = text.split('\n')
        wide = max(f.getlength(t) for t in lines)
        pad = px(s['pad'])
        arrow = px(22) if s['kind'] == 'select' or s['more'] else 0
        small = pil_font(px(12))
        note = round(small.getlength(s['badge'])) + px(8) if s['badge'] else 0
        w = px(s['width']) if s['width'] else round(wide + arrow + note + 2 * pad)
        pic = draw_round(w, h, px(s['radius']), fill or self.back, ACCENT if self.ring else outline, px(2) if self.ring else max(1, px(1)),
                         self.back)
        room = w - arrow - note - 2 * pad
        if wide > room + 1 and len(lines) == 1:
            while text and f.getlength(text + '…') > room:
                text = text[:-1]
            text += '…'
            lines, wide = [text], f.getlength(text)
        x = pad if s['anchor'] == 'w' else (w - arrow - note - wide) / 2
        top = h / 2 - (len(lines) - 1) * px(s['size']) * .65
        for n, t in enumerate(lines):
            put_text(pic, (x, top + n * px(s['size']) * 1.3), t, px(s['size']), bold, ink)
        if s['badge']:
            put_text(pic, (w - pad, h / 2), s['badge'], px(12), fill=s['badge_color'], anchor='rm')
        if arrow:
            pic.alpha_composite(draw_mark('down', px(16), NO_INK if off else MUTED), (w - px(min(12, s['pad'])) - px(16), (h - px(16)) // 2))
        return pic


class Tip:
    """More about a button than its short name, shown after a moment."""

    def __init__(self, widget, text):
        self.widget, self.text, self.job, self.window = widget, text, None, None
        widget.bind('<Enter>', self.wait, add='+')
        for event in ('<Leave>', '<ButtonPress>', '<Destroy>'):
            widget.bind(event, self.hide, add='+')

    def wait(self, _=None):
        self.hide()
        self.job = self.widget.after(550, self.show)

    def show(self):
        self.job = None
        text = self.text() if callable(self.text) else self.text
        if not text or not self.widget.winfo_ismapped():
            return
        top = self.widget.winfo_toplevel()
        self.window = tk.Label(top, text=text, bg=NOTE_BG, fg=ON_DARK, font=font(12), padx=px(8), pady=px(4))
        self.window.update_idletasks()
        w, h = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
        x = self.widget.winfo_rootx() - top.winfo_rootx() + (self.widget.winfo_width() - w) // 2
        y = self.widget.winfo_rooty() - top.winfo_rooty() + self.widget.winfo_height() + px(4)
        if y + h > top.winfo_height():
            y = self.widget.winfo_rooty() - top.winfo_rooty() - h - px(4)
        self.window.place(x=max(px(4), min(x, top.winfo_width() - w - px(4))), y=y)

    def hide(self, _=None):
        if self.job:
            try:
                self.widget.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None
        if self.window is not None:
            try:
                self.window.destroy()
            except tk.TclError:
                pass
            self.window = None


class Toggle(tk.Button):
    """끔 and 켬 side by side, the present one marked. command(value) is called after a click."""

    def __init__(self, parent, value=False, command=None, text='', state='normal', back=None, width=178, height=36):
        self.value, self.call, self.size = bool(value), command, (width, height)
        self.back = back or plain_color(parent)
        super().__init__(parent, text=text, bd=0, highlightthickness=0, bg=self.back, activebackground=self.back,
                         relief='flat', cursor='hand2', state=state, command=self.flip)
        self.bind('<FocusIn>', lambda _: self.paint(True), add='+')
        self.bind('<FocusOut>', lambda _: self.paint(), add='+')
        self.side = None        # the half under the mouse: the one that is lit already changes nothing (12-27)
        watch_press(self)
        self.bind('<Button-1>', lambda e: setattr(self, 'side', e.x >= self.winfo_width() / 2), add='+')
        self.bind('<Leave>', lambda _: setattr(self, 'side', None), add='+')
        self.paint()

    def flip(self):
        side, self.side = self.side, None
        if skipped(self) or side is self.value:
            return
        self.value = not self.value
        self.paint()
        if self.call:
            self.call(self.value)

    def paint(self, ring=False):
        off = str(self.cget('state')) == 'disabled'
        self.picture = toggle_picture(self.value, off, ring, self.back, *self.size)
        super().configure(image=self.picture)


def toggle_picture(value, off=False, ring=False, back=None, width=178, height=36):
    back = back or WHITE

    def draw():
        w, h = px(width), px(height)
        im = draw_round(w, h, px(6), WHITE, ACCENT if ring else EDGE, px(2) if ring else max(1, px(1)), back)
        m = px(2) + ring
        half = draw_round(w // 2 - m, h - 2 * m, px(5), NO_BG if off else TINT2, back=WHITE)
        im.alpha_composite(half, (w // 2 if value else m, m))
        for n, text in enumerate(('끔', '켬')):
            on = n == value
            put_text(im, (w * (n * 2 + 1) / 4, h / 2), text, px(14), on, FAINT if off else ACCENT if on else INK, 'mm')
        return im
    return PICTURES.get(('toggle', value, off, ring, back, SCALE[0], width, height), draw)


def check_picture(value, back=None, size=20, half=False):
    """A tick box; half: some but not all."""
    back = back or WHITE
    return PICTURES.get(('check', value, half, back, SCALE[0], size), lambda: check_image(value, back, px(size), half))


def check_image(value, back, n, half=False):
    im = draw_round(n, n, px(4), ACCENT if value or half else WHITE, ACCENT if value or half else THUMB, max(1, px(1.4)), back)
    if value or half:
        im.alpha_composite(draw_mark('tick' if value else 'dash', n, WHITE, 2.4))
    return im


class Check(tk.Button):
    """A tick box with its words; .value, command(value) after a click; show() changes it."""

    def __init__(self, parent, text, value=False, command=None, size=14, state='normal'):
        self.value, self.half, self.call = bool(value), False, command
        back = plain_color(parent)
        super().__init__(parent, text=text, compound='left', font=font(size), fg=INK, bg=back, activebackground=back, activeforeground=INK,
                         bd=0, highlightthickness=1, highlightbackground=back, highlightcolor=back, relief='flat', overrelief='flat',
                         cursor='hand2', anchor='w', justify='left', padx=px(2), pady=px(5), state=state, command=self.flip)
        self.bind('<FocusIn>', lambda _: self.configure(highlightcolor=ACCENT), add='+')
        watch_press(self)
        self.paint()

    def flip(self):
        if skipped(self):
            return
        self.value, self.half = not self.value, False
        self.paint()
        if self.call:
            self.call(self.value)

    def show(self, value, half=False):
        """half: some of them are on, not all."""
        if (value, half) != (self.value, self.half):
            self.value, self.half = value, half
            self.paint()

    def paint(self):
        back = self.cget('bg')

        def draw():         # the box and the room before the words
            n = px(20)
            im = Image.new('RGBA', (n + px(10), n), back)
            im.paste(check_image(self.value, back, n, self.half), (0, 0))
            return im
        self.picture = PICTURES.get(('check box', self.value, self.half, back, SCALE[0]), draw)
        self.configure(image=self.picture)


class Box(tk.Frame):
    """A white frame with round corners and a thin line; put things into .inner."""

    def __init__(self, parent, pad=3, fill=None, line=None, radius=6):
        super().__init__(parent, bg=plain_color(parent))
        fill, line = fill or WHITE, line or EDGE
        self.line, self.size, self.fill, self.radius = line, (0, 0), fill, radius
        self.behind = tk.Label(self, bd=0, bg=self.cget('bg'))
        self.behind.place(x=0, y=0)
        self.inner = tk.Frame(self, bg=fill)
        self.inner.pack(fill='both', expand=True, padx=px(pad), pady=px(pad))
        self.bind('<Configure>', lambda e: self.mark(size=(e.width, e.height)))

    def mark(self, line=None, size=None):
        self.line, self.size = line or self.line, size or self.size
        if min(self.size) > 8:
            self.picture = round_rect(*self.size, self.radius, self.fill, self.line, max(1, px(1)), back=self.cget('bg'))
            self.behind.configure(image=self.picture)


class Segment(tk.Frame):
    """A few choices side by side, one chosen. command(value) on a change."""

    def __init__(self, parent, choices, value, command=lambda _: None, *, width=None, height=36, kind='on', size=14, columns=9):
        super().__init__(parent, bg=parent.cget('bg'))
        self.value, self.call, self.kind = value, command, kind
        self.rest = 'tab' if kind == 'tab_on' else 'ghost'      # tab_on: the grey switch of the design
        self.buttons = {}
        box = Box(self, 4, HEAD, HEAD, 9) if kind == 'tab_on' else Box(self)
        box.pack(fill='x')
        inner = box.inner
        width = width or round(max(text_width(text, px(size), True) for _, text in choices) / SCALE[0]) + 20
        for n, (key, text) in enumerate(choices):
            b = Btn(inner, text, lambda k=key: self.pick(k), kind=kind if key == value else self.rest,
                    width=width, height=height - 4, radius=5, size=size, pad=8, bold=key == value)
            b.grid(row=n // columns, column=n % columns, sticky='ew', padx=(0 if not n % columns else px(2), 0))
            inner.grid_columnconfigure(n % columns, weight=1)
            b.bind('<Left>', lambda _, d=-1: self.step(d))
            b.bind('<Right>', lambda _, d=1: self.step(d))
            self.buttons[key] = b

    def step(self, d):
        keys = list(self.buttons)
        key = keys[(keys.index(self.value) + d) % len(keys)]
        self.buttons[key].focus_set()
        self.pick(key)

    def pick(self, key):
        if key != self.value and self.call(key) is not False:
            self.show(key)

    def show(self, key):
        self.value = key
        for k, b in self.buttons.items():
            if b.winfo_exists():
                b.set(kind=self.kind if k == key else self.rest, bold=k == key)


class Field(Box):
    """A one-line entry with a border that shows the focus."""

    def __init__(self, parent, value='', width=10, *, hint='', on_key=None, justify='left', size=14):
        super().__init__(parent)
        inner = self.inner
        self.var = tk.StringVar(self, value=value)
        self.entry = tk.Entry(inner, textvariable=self.var, bd=0, highlightthickness=0, bg=WHITE, fg=INK, font=font(size),
                              width=width, insertbackground=INK, justify=justify, disabledbackground=SOFT,
                              disabledforeground=FAINT)
        self.entry.pack(side='left', fill='both', expand=True, padx=px(6), pady=px(4))
        self.hint = None
        if hint:
            self.hint = tk.Label(inner, text=hint, bg=WHITE, fg=FAINT, font=font(size), cursor='xterm')
            self.hint.bind('<Button-1>', lambda _: self.entry.focus_set())
            self.var.trace_add('write', lambda *_: self.show_hint())
            self.after_idle(self.show_hint)
        self.entry.bind('<FocusIn>', lambda _: (self.mark(ACCENT), self.show_hint()), add='+')
        self.entry.bind('<FocusOut>', lambda _: (self.mark(EDGE), self.show_hint()), add='+')
        if on_key:
            self.var.trace_add('write', lambda *_: on_key(self.var.get()))

    def show_hint(self):
        if self.hint is None or not self.winfo_exists():
            return
        if self.var.get() or self.focus_get() is self.entry:
            self.hint.place_forget()
        else:
            self.hint.place(in_=self.entry, x=0, rely=.5, anchor='w')

    def bad(self, wrong=True):
        self.mark(RED if wrong else EDGE)


class Scroll(tk.Frame):
    """A frame that scrolls up and down; put things into .body."""

    def __init__(self, parent, bg=None, bar=True):
        bg = bg or WHITE
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, width=10, height=10, yscrollincrement=1)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.bar = Bar(self, self.canvas.yview, bg) if bar else None
        if bar:
            self.canvas.configure(yscrollcommand=self.bar.set)
            self.bar.pack(side='right', fill='y')
        self.body = tk.Frame(self.canvas, bg=bg)
        self.item = self.canvas.create_window(0, 0, window=self.body, anchor='nw')
        self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfigure(self.item, width=e.width))
        self.body.bind('<Configure>', lambda e: self.canvas.configure(scrollregion=(0, 0, e.width, e.height)))

    def wheel(self, event):
        delta = getattr(event, 'delta', event)
        if self.body.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-int(delta / 120 * px(60)), 'units')


class Bar(tk.Canvas):
    """A thin scroll bar that hides when everything fits."""

    def __init__(self, parent, command, bg=None, orient='vertical'):
        bg = bg or WHITE
        self.tall = orient == 'vertical'
        size = dict(width=px(10)) if self.tall else dict(height=px(10))
        super().__init__(parent, bg=bg, highlightthickness=0, **size)
        self.command, self.span, self.grab_at = command, (0., 1.), None
        self.bind('<Configure>', lambda _: self.paint())
        self.bind('<Button-1>', self.press)
        self.bind('<B1-Motion>', self.drag)

    def length(self):
        return max(1, self.winfo_height() if self.tall else self.winfo_width())

    def set(self, a, b):
        self.span = float(a), float(b)
        self.paint()

    def paint(self):
        self.delete('all')
        a, b = self.span
        if b - a >= .999:
            return
        n, w = self.length(), px(10)
        lo, hi = a * n, max(b * n, a * n + px(24))
        m = w / 2
        ends = (m, lo + m, m, hi - m) if self.tall else (lo + m, m, hi - m, m)
        self.create_line(*ends, width=px(5), capstyle='round', fill=THUMB)

    def press(self, e):
        at = (e.y if self.tall else e.x) / self.length()
        a, b = self.span
        if not a <= at <= b:
            self.command('moveto', at - (b - a) / 2)
            a = at - (b - a) / 2
        self.grab_at = at - a

    def drag(self, e):
        if self.grab_at is not None:
            self.command('moveto', (e.y if self.tall else e.x) / self.length() - self.grab_at)


class Moving(tk.Canvas):
    """A small bar that keeps moving while something is worked on, so that
    waiting is never taken for a program that hangs. start() and stop()."""

    def __init__(self, parent, width=132, height=6):
        super().__init__(parent, width=px(width), height=px(height), bg=plain_color(parent), highlightthickness=0)
        self.at, self.job = 0., None
        self.bind('<Destroy>', lambda _: self.stop(), add='+')

    def start(self):
        if self.job is None:
            self.tick()

    def tick(self):
        w, h = int(self.cget('width')), int(self.cget('height'))
        self.at = (self.at + .025) % 1.
        self.delete('all')
        self.create_line(h / 2, h / 2, w - h / 2, h / 2, width=h, capstyle='round', fill=HEAD)
        x = -w * .3 + self.at * w * 1.3
        a, b = max(h / 2, x), min(w - h / 2, x + w * .3)
        if b > a:
            self.create_line(a, h / 2, b, h / 2, width=h, capstyle='round', fill=ACCENT)
        self.job = self.after(40, self.tick)

    def stop(self):
        job, self.job = self.job, None
        if job is not None:
            try:
                self.after_cancel(job)
                self.delete('all')
            except tk.TclError:
                pass            # the window is being closed


set_look('basic')
