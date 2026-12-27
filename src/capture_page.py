"""Editing a captured picture in the window (screen 09): its name and what of
it is looked for (as captured, or without its background). The picture's own
pixels never change. Nothing is written before 적용, and 취소 of
a new capture leaves nothing behind. Sizes, brushes and colors are decided
here, and whatever takes time is done behind with a moving bar (12-24)."""
import copy
import threading
import tkinter as tk

import numpy as np
from PIL import Image, ImageTk

import capture_mode
import core
import editor_model as em
import masks
import message_box as messagebox
import picture_first
import search_scope
import small_nets
import ui_theme as t
from at_once import held
from list_head import REDO_TIP, UNDO_TIP
import word_reader
from tiles import Tile
from words import after

# (choice, name, what it does in a line, picture, more words below)
CHOICES = (('whole', '그대로', '캡처 그대로 찾아요', 'whole', '대부분 이것으로 충분해요. 크기가 조금 달라져도 찾아요.'),
           ('cut', '배경 지우기', '그림과 글자만 남겨요', 'cut', '버튼 뒤 배경이 바뀌는 곳에서 쓰세요. 오른쪽 그림에 남은 부분만 비교해요.'))
OLD_TEXT = '예전 ‘글자만’'     # taken away 12-25; a picture saved that way keeps its check until a way is chosen
NOT_FOUND, NOT_INSIDE = '이 화면에서는 찾지 못했어요', '찾을 범위 안에서는 찾지 못했어요'
WIDER = '‘찾을 범위’에 이 이미지가 들어가는지 확인하세요.'
DELAY = 400                 # ms without an edit before the picture is searched again
SCOPE = ('roi', 'roi_rel', 'monitor', 'scope_auto', 'window_scope', 'scope_explicit', 'window')


def click_of(step):
    """The step that clicks where this image step found its picture."""
    return next((s for s in core.walk(step['children']) if s['kind'] == 'click' and s.get('source') == step['id']), None)


def found_text(result, same):
    """(color, words) for a comparison of the original and the cut-out."""
    cut = result['cutout']
    used = cut if cut is not None else result['original']
    many = f'{used["count"]}곳{"" if used["complete"] else " 이상"}'
    if used['count'] > 1 and not used['found']:
        return t.AMBER, f'비슷한 곳이 {many} 있어 고르지 못했어요'
    if used['held']:
        return t.AMBER, '확실하지 않아 판단을 미뤘어요'
    if used['found']:
        return t.GREEN, '같은 위치에서 찾았어요' if same else '지금 화면에서 찾았어요'
    if cut is not None and result['original']['found']:
        return t.AMBER, '배경을 지우면 찾지 못해요. ‘그대로’를 고르면 찾아요.'
    return t.AMBER, NOT_FOUND


class Choices(tk.Frame):
    """The ways to look for the picture, side by side, one chosen."""

    def __init__(self, parent, value, command, low=False):
        super().__init__(parent, bg=parent.cget('bg'))
        self.value, self.call, self.buttons = value, command, {}
        for n, (key, name, words, picture, _) in enumerate(CHOICES):
            b = Tile(self, name, '' if low else words, picture, lambda k=key: self.pick(k), 'tile_main' if key == value else 'tile',
                     width=200, height=42 if low else 62)
            b.grid(row=0, column=n, padx=(0 if not n else t.px(8), 0))
            for event, d in (('<Left>', -1), ('<Right>', 1)):
                b.bind(event, lambda _, k=key, d=d: self.step(k, d))
            self.buttons[key] = b
        self.bind('<Configure>', self.fit)

    def fit(self, e):
        wide = int((e.width / t.SCALE[0] - 8 * (len(CHOICES) - 1)) / len(CHOICES))
        for b in self.buttons.values():
            if wide > 80 and b.look['width'] != wide:
                b.set(width=wide)

    def step(self, key, d):
        keys = list(self.buttons)
        self.buttons[keys[(keys.index(key) + d) % len(keys)]].focus_set()
        return 'break'

    def pick(self, key):
        if key != self.value:
            self.show(key)
            self.call(key)

    def show(self, key):
        self.value = key
        for k, b in self.buttons.items():
            b.set(kind='tile_main' if k == key else 'tile')


class CapturePage(tk.Frame):
    name = 'capture'

    def __init__(self, parent, app, image, *, step=None, at=None, roi=None, selection=None, asset=None):
        """step: the image step it belongs to (None: a new one at `at`);
        asset: the registered picture being edited (None: a new capture)."""
        super().__init__(parent, bg=t.WHITE)
        self.app, self.image, self.roi, self.selection = app, image.convert('RGB'), roi, selection
        self.uid = step['id'] if step else None
        self.where = app.address(at[0]) if at else None
        self.pos = at[1] if at else 0
        self.node = getattr(at, 'node', '')     # a node of keys that is to begin with this picture
        self.new = asset is None
        asset = asset or {}
        window = selection['window'] if selection else None
        self.mask = core.decode_mask(asset.get('mask') or asset.get('alpha'))
        self.whole = (self.image, self.roi, self.selection)     # as it was captured
        self.cut = self.mask and (*self.whole, self.mask)       # and without its background: smaller, when the box was too wide
        self.look = dict(id='new', kind='image', image='', **{k: copy.deepcopy((step or core.step('image')).get(k)) for k in SCOPE})
        if self.new and window:
            self.look['window'] = window
        if self.uid is None:
            app.default_scope(self.look)
        self.has_click = bool(step and click_of(step))
        self.draft = dict(mode=asset.get('mode', 'auto'), phrase=asset.get('expected_text', ''), strict=bool(asset.get('strict')),
                          name=asset.get('name') or f'이미지 {len(em.library(app.project)) + 1}', click=False, anchor=False)
        self.alike = False                      # another place looks like it: a landmark can be chosen
        self.choice = 'text' if self.draft['mode'] == 'text' else 'whole' if self.mask is None else 'cut'
        self.first = self.state()
        self.undone, self.redone = [], []
        self.tool, self.size = 'erase', max(3, min(24, max(image.size) // 12))
        self.edits, self.worker, self.checked, self.told = 0, None, None, None
        self.note, self.dropped, self.job = '', False, None
        self.painted = False                    # rubbed out or brought back by hand
        self.doing, self.cutting = {}, 0        # what is being worked on: {what: words}
        self.workers, self.stroke, self.looks = {}, False, 0
        self.screen = (selection['frame'], selection['origin']) if selection else None
        self.same = bool(selection)
        self.build()
        self.show_choice()
        self.bind('<Destroy>', lambda e: small_nets.forget() if e.widget is self else None)
        self.after(60, self.begin)

    def state(self):
        return (self.mask and self.mask.tobytes(), copy.deepcopy(self.draft), {k: copy.deepcopy(self.look.get(k)) for k in SCOPE})

    # -- building --------------------------------------------------------------------------------
    def build(self):
        p = t.px
        self.laid = self.short, low = self.room()
        foot = tk.Frame(self, bg=t.WHITE)
        foot.pack(side='bottom', fill='x')
        tk.Frame(foot, bg=t.LINE, height=1).pack(fill='x')
        self.ok = t.Btn(foot, '적용', self.apply, kind='primary', width=116, height=40, size=15)
        self.ok.pack(side='right', padx=(p(8), p(18)), pady=p(10))
        t.Btn(foot, '취소', self.cancel, width=116, height=40, size=15).pack(side='right', pady=p(10))
        if not self.short:
            tk.Label(self, text='이미지 설정', bg=t.WHITE, fg=t.INK, font=t.font(20, True)).pack(anchor='w', padx=p(24), pady=(p(14), p(6)))
        row = tk.Frame(self, bg=t.WHITE)
        row.pack(fill='x', padx=p(24), pady=(p(8) if self.short else p(2), p(6 if low else 10)))
        tk.Label(row, text='이미지 이름', bg=t.WHITE, fg=t.INK, font=t.font(15, True)).pack(side='left', padx=(0, p(12)))
        self.name_field = t.Field(row, self.draft['name'], 30, on_key=lambda text: self.draft.update(name=text), size=15)
        self.name_button = t.Btn(row, '글자 읽기', lambda: self.propose_name(True), 'plain', height=36, size=14,
                                 tip='그림에 보이는 글자를 이름으로 넣기')
        self.name_button.pack(side='right', padx=(p(8), 0))
        self.name_field.pack(side='left', fill='x', expand=True)
        self.name_field.entry.bind('<Return>', lambda _: self.apply())
        self.name_field.entry.bind('<Escape>', lambda _: (self.app.escape(), 'break')[1])
        self.modes = Choices(self, self.choice, self.choose, low)
        self.modes.pack(fill='x', padx=p(24))
        self.hint = tk.Label(self, bg=t.WHITE, fg=t.MUTED, font=t.font(14), anchor='w', justify='left')
        if not low:
            self.hint.pack(fill='x', padx=p(26), pady=(p(8), 0))
        self.hint.bind('<Configure>', lambda e: self.hint.configure(wraplength=max(50, e.width - p(4))))
        self.status = tk.Frame(foot if self.short else self, bg=t.WHITE)
        if self.short:
            self.status.pack(side='left', padx=p(14))
        else:
            self.status.pack(side='bottom', fill='x', pady=(p(6), p(12)))
        line = tk.Frame(self.status, bg=t.WHITE)
        line.pack(anchor='w' if self.short else 'center')
        self.said = tk.Label(line, bg=t.WHITE, fg=t.INK, font=t.font(13 if self.short else 15, True), justify='left')
        self.moving = t.Moving(line, 110)
        self.again = t.Btn(line, '지금 화면에서 찾아보기', self.look_again, 'plain', height=30 if self.short else 40, size=13 if self.short else 14)
        self.lay_status()
        self.bind('<Configure>', self.placed)
        self.advice = tk.Label(self.status, bg=t.WHITE, fg=t.MUTED, font=t.font(13), justify='center', wraplength=p(620))
        if not self.short:
            self.advice.pack(pady=(p(4), 0))
        self.build_tools()
        panes = tk.Frame(self, bg=t.WHITE)
        panes.pack(fill='both', expand=True, padx=p(24), pady=p(6 if low else 10))
        panes.grid_rowconfigure(0, weight=1)
        self.panes = []
        self.pane_box, self.edges = panes, []
        for n, text in enumerate(('캡처한 그림', '남은 부분')):
            edge = tk.Frame(panes, bg=t.EDGE, padx=1, pady=1)
            edge.grid(row=0, column=n, sticky='nsew', padx=(0 if not n else p(8), p(8) if not n else 0))
            self.edges.append(edge)
            box = tk.Frame(edge, bg=t.WHITE)
            box.pack(fill='both', expand=True)
            tk.Label(box, text=text, bg=t.WHITE, fg=t.INK, font=t.font(13 if low else 15, True)).pack(anchor='w', padx=p(12), pady=p(3 if low else 7))
            c = tk.Canvas(box, bg=t.PICTURE_BG, highlightthickness=0, width=10, height=10, cursor='crosshair' if n else '')
            c.pack(fill='both', expand=True, padx=p(6), pady=(0, p(6)))
            self.panes.append(c)
        for c in self.panes:
            c.bind('<Configure>', lambda _: self.draw())
        self.panes[1].bind('<Button-1>', self.press)
        self.panes[1].bind('<B1-Motion>', self.paint)
        self.panes[1].bind('<ButtonRelease-1>', self.release)

    def room(self):
        """(a low window: the pictures keep the room, a very low one: no words beside what can be pressed)"""
        p = t.px
        high = self.master.master.winfo_height()
        if high <= 50:                         # the first page of a new work: nothing laid out yet
            high = self.winfo_toplevel().winfo_height() - p(106)
        return 50 < high < p(600), 50 < high < p(460)

    def placed(self, _=None):
        self.lay_status()
        if self.room() != self.laid:
            self.after_idle(self.lay_again)

    def lay_again(self):
        """The window became low, or high again, with this page open: the pictures were gone (12-27)."""
        if not self.winfo_exists() or self.room() == self.laid:
            return
        typing = self.focus_get() is self.name_field.entry
        said = [(w.cget('text'), w.cget('fg')) for w in (self.said, self.advice)]
        with held(self):
            for w in self.winfo_children():
                w.destroy()
            self.build()
            self.show_choice()
            self.tell(said[0][1], said[0][0], said[1][0])
            if self.doing:
                self.moving.start()
            self.refresh()
        if typing:
            self.name_field.entry.focus_set()

    def build_tools(self):
        p = t.px
        row = self.tool_row = tk.Frame(self, bg=t.WHITE)
        edge = tk.Frame(row, bg=t.EDGE, padx=1, pady=1)
        edge.pack()
        box = self.tool_box = tk.Frame(edge, bg=t.WHITE, padx=p(8), pady=p(5))
        box.pack()

        def gap():
            tk.Frame(box, bg=t.LINE, width=1).pack(side='left', fill='y', padx=p(8), pady=p(4))

        def word(text, fn, tip=None, icon=None):
            b = t.Btn(box, text, fn, 'ghost', height=36, size=14, pad=9, tip=tip, icon=icon)
            b.pack(side='left', padx=p(1))
            return b
        self.tools = {}
        for key, text in (('erase', '지우기'), ('restore', '복원')):
            self.tools[key] = t.Btn(box, text, lambda k=key: self.use(k), 'on' if key == self.tool else 'ghost', height=36, size=14, pad=10)
            self.tools[key].pack(side='left', padx=p(1))
        gap()
        self.auto_button = word('다시 자동으로', self.automatic, '배경을 처음부터 자동으로 지우기')
        gap()
        self.undo_button = word('실행 취소', self.undo, UNDO_TIP, 'undo')
        self.redo_button = word('다시 실행', self.redo, REDO_TIP, 'redo')

    def begin(self):
        """Where the picture is, and whether another place is like it."""
        if not self.winfo_exists():
            return
        if self.new:
            self.name_field.entry.focus_set()
            self.name_field.entry.selection_range(0, 'end')
            self.propose_name()
        if self.screen:
            self.check_soon(60)
            self.look_around()
        elif not self.look_again():
            self.tell(t.MUTED, '아직 화면에서 찾아보지 않았어요')

    # -- work behind the window ------------------------------------------------------------------------
    def behind(self, what, words, work, done):
        """work() on a thread, then done(result or None) here; the words (when
        there are any) and a moving bar show meanwhile."""
        out = {}

        def run():
            try:
                out['r'] = work()
            except Exception:
                out['r'] = None
        worker = threading.Thread(target=run, daemon=True, name=f'Image Macro capture {what}')
        if words:
            self.busy(what, words)
        self.workers[what] = worker
        worker.start()

        def wait():
            if not self.winfo_exists():
                return
            if worker.is_alive():
                self.after(50, wait)
                return
            if not words:
                done(out.get('r'))
                return
            with held(self):    # the moving bar goes and the answer comes: half a line of it was seen (12-26)
                if self.workers.get(what) is worker:    # not one started before it, while a newer one still works (12-27)
                    self.free(what)
                done(out.get('r'))
        self.after(30, wait)
        return worker

    def lay_status(self, _=None):
        """The answer and 'look again' beside each other; below each other where they do not fit (12-26: in a low, narrow
        window the button was cut off by 취소). Below, the moving bar takes the button's place while something is worked on."""
        p, wide, working = t.px, self.winfo_width(), bool(self.doing)
        below = self.short or wide < p(620)
        self.said.configure(wraplength=max(p(120), wide - p(290 if self.short else 48)) if below else 0)
        self.said.grid(row=0, column=1, padx=0 if below else (0, p(20)), sticky='w' if self.short else '')
        for w, shown, column in ((self.moving, working, 0), (self.again, not (below and working), 2)):
            if shown:
                w.grid(row=int(below), column=1 if below else column, padx=0 if below or column else (0, p(16)), sticky='w' if self.short else '')
            else:
                w.grid_remove()

    def busy(self, what, words):
        self.doing[what] = words
        with held(self):
            self.tell(t.ACCENT, words)
            self.lay_status()
        self.moving.start()

    def free(self, what):
        words = self.doing.pop(what, '')
        if not self.doing:
            self.moving.stop()
            self.lay_status()
        if self.said.cget('text') == words:     # an answer that stands there stays
            left = list(self.doing.values())
            self.tell(t.ACCENT if left else t.INK, left[-1] if left else '')

    # -- its name ----------------------------------------------------------------------------------------
    def propose_name(self, asked=False):
        """The words in the picture as its name. What the person typed
        meanwhile stays, unless they asked with the button."""
        before, image = self.draft['name'], self.image
        control = self.selection.get('control') if self.selection else None
        self.name_button.set(text='읽는 중…', state='disabled')

        def done(name):
            self.name_button.set(text='글자 읽기', state='normal')
            name = word_reader.not_taken(name or '', self.other_names())
            if name and (asked or self.draft['name'] == before):
                if not asked:                   # nothing of the person's own is lost by leaving
                    self.first[1]['name'] = name
                self.name_field.var.set(name)
                if self.name_field.entry.focus_get() is self.name_field.entry:
                    self.name_field.entry.selection_range(0, 'end')
            elif asked:
                self.tell(t.AMBER, '그림에서 글자를 찾지 못했어요', '이름을 직접 적어 주세요.')
        self.behind('name', '', lambda: word_reader.name(np.asarray(image), control), done)

    def other_names(self):
        project = self.app.project
        mine = self.uid and self.app.step_of(self.uid)
        return {a.get('name') for uid, a in project['images'].items() if not mine or uid != mine[1].get('image')}

    # -- what is looked for ----------------------------------------------------------------------------
    def choose(self, key):
        """그대로 or 배경 지우기. A picture saved as 글자만 before stops being
        checked by its words here."""
        self.keep()
        mode = 'auto' if self.draft['mode'] == 'text' else self.draft['mode']
        self.leave_name()
        self.take((key, mode, *(self.cut if key == 'cut' and self.cut else (*self.whole, None))))
        if key == 'cut' and self.mask is None:
            self.automatic(False)

    def leave_name(self):
        """Something else was pressed: Ctrl+Z means that now, not the name (12-27)."""
        if self.focus_get() is self.name_field.entry:
            self.focus_set()

    def now(self):
        """All that 실행 취소 brings back: which way, and the picture it has then."""
        return self.choice, self.draft['mode'], self.image, self.roi, self.selection, self.mask

    def take(self, was):
        """What is shown is what will be saved: the way and its picture always change together (12-27)."""
        self.cutting += 1                          # an answer still on its way no longer counts
        self.workers.pop('cut', None)
        other = was[2] is not self.image
        self.choice, self.draft['mode'], self.image, self.roi, self.selection, self.mask = was
        if self.choice == 'cut':
            self.cut = self.mask and was[2:]
        with held(self):        # gray and blue boxes stood there for .1 s (12-26)
            if 'cut' in self.doing:
                self.free('cut')
            self.show_choice()
            if other and self.selection:
                self.look_around()
            self.edited()

    def go_to(self, was):
        """실행 취소 and 다시 실행. Taken back while the background was still going: it goes again (12-27: nothing was cut)."""
        self.take(was)
        if self.choice == 'cut' and self.mask is None:
            self.automatic(False)

    def show_choice(self):
        key = self.choice
        self.modes.show(key)
        self.hint.configure(text=next((more for k, *_, more in CHOICES if k == key),
                                      f'{OLD_TEXT}으로 저장한 이미지예요. ‘{self.draft["phrase"]}’ 글자도 확인해요. 위에서 고르면 바뀌어요.'))
        cut = key == 'cut'
        self.pane_box.grid_columnconfigure(0, weight=1, uniform='pane' if cut else '')
        self.pane_box.grid_columnconfigure(1, weight=1 if cut else 0, uniform='pane' if cut else '')
        if cut:
            self.edges[1].grid()
            self.tool_row.pack(side='bottom', before=self.pane_box)
        else:
            self.edges[1].grid_remove()
            self.tool_row.pack_forget()

    # -- background ------------------------------------------------------------------------------------------
    def use(self, key):
        self.tool = key
        for k, b in self.tools.items():
            b.set(kind='on' if k == key else 'ghost')

    def keep(self):
        self.undone.append(self.now())
        del self.undone[:-30]
        self.redone.clear()

    def edited(self):
        self.draw()
        self.check_soon()
        self.app.inspector.refresh()

    def around(self):
        """(the screen around the picture, where the picture is in it)."""
        if not self.selection:
            return None
        x, y, w, h = self.selection['rect']
        frame = self.selection['frame']
        x, y = x - self.selection['origin'][0], y - self.selection['origin'][1]
        m = max(12, min(w, h) // 3)
        a, b = max(0, x - m), max(0, y - m)
        return frame.crop((a, b, min(frame.width, x + w + m), min(frame.height, y + h + m))), (x - a, y - b)

    def automatic(self, remember=True):
        """The background goes, worked out behind the window. remember: a step of its own for 실행 취소."""
        self.cutting += 1
        token, image, around = self.cutting, self.image, self.around()

        def done(mask):
            if token != self.cutting or self.choice != 'cut':
                return
            if mask is None:
                self.edits += 1                 # the answer stays: nothing changed to look for
                if self.job:
                    self.after_cancel(self.job)
                    self.job = None
                self.tell(t.AMBER, '지울 배경이 보이지 않아요', '그림이 대상에 딱 맞으면 ‘그대로’로 충분해요. 배경이 남아 있으면 ‘지우기’로 문질러 주세요.')
                self.app.inspector.refresh()
                return
            if remember:
                self.keep()
            self.mask = self.trim(mask) if self.new else masks.closer(mask, crop=False)[1]
            self.cut = (self.image, self.roi, self.selection, self.mask)
            self.edited()
        self.behind('cut', '배경을 지우는 중', lambda: masks.cut(image, around), done)

    def trim(self, mask):
        """A box dragged far too wide around a small thing comes closer to it:
        what is left would be too little of the picture to look for."""
        (a, b, c, d), mask = masks.closer(mask)
        if (a, b, c, d) == (0, 0, *self.image.size):
            return mask
        closer = lambda box: (box[0] + a, box[1] + b, c - a, d - b)
        self.image = self.image.crop((a, b, c, d))
        self.roi = self.roi and closer(self.roi)
        if self.selection:
            self.selection = {k: v for k, v in self.selection.items() if k != 'context'} | dict(rect=closer(self.selection['rect']))
            self.look_around()
        return mask

    def undo(self):
        if self.undone:
            self.redone.append(self.now())
            self.go_to(self.undone.pop())

    def redo(self):
        if self.redone:
            self.undone.append(self.now())
            self.go_to(self.redone.pop())

    def press(self, e):
        self.leave_name()
        self.stroke = 'cut' not in self.doing      # the background is just going: what is rubbed out now would come back with it
        if self.stroke:
            self.painted = True
            self.keep()
            self.paint(e)

    def paint(self, e):
        if not self.stroke:
            return
        k, x0, y0 = self.frame_at(self.panes[1])
        mask = self.mask if self.mask is not None else masks.full(self.image.size)
        self.mask = masks.brush(mask, e.x / k + x0, e.y / k + y0, self.size / 2, self.tool == 'restore')
        self.draw(False)

    def release(self, _):
        if not self.stroke:
            return
        self.stroke = False
        if self.mask is not None and masks.stored(self.mask) is None:
            self.mask = None
        self.cut = self.mask and (self.image, self.roi, self.selection, self.mask)
        self.edited()

    # -- the two pictures ------------------------------------------------------------------------------------------
    def frame_at(self, c):
        """(scale, left, top): which part of the picture a canvas shows."""
        w, h = max(10, c.winfo_width()), max(10, c.winfo_height())
        iw, ih = self.image.size
        k = max(.05, min(.72 * w / iw, .72 * h / ih, 8 * t.SCALE[0]))
        return k, iw / 2 - w / 2 / k, ih / 2 - h / 2 / k

    def draw(self, both=True):
        self.photos = getattr(self, 'photos', {})
        for n, c in enumerate(self.panes):
            if not n and not both or n and self.choice != 'cut':
                continue
            w, h = c.winfo_width(), c.winfo_height()
            if w < 20 or h < 20:
                continue
            k, x0, y0 = self.frame_at(c)
            photo = ImageTk.PhotoImage(self.view(n, w, h, k, x0, y0), master=self)
            self.photos[n] = photo
            c.delete('all')
            c.create_image(0, 0, image=photo, anchor='nw')
            iw, ih = self.image.size
            if not n:
                c.create_rectangle(-x0 * k, -y0 * k, (iw - x0) * k, (ih - y0) * k, outline=t.ACCENT, width=t.px(2))
        self.undo_button.set(state='normal' if self.undone else 'disabled')
        self.redo_button.set(state='normal' if self.redone else 'disabled')
        problem = masks.problem(self.mask) if self.mask is not None else None
        self.ok.set(state='disabled' if problem or not self.app.editable() else 'normal')
        self.note = problem or ''

    def view(self, cut, w, h, k, x0, y0):
        """One canvas: only the visible part is scaled."""
        if cut:
            out = t.draw_checker(w, h, t.px(9))
            source, left, top = self.image, 0, 0
        else:
            out = Image.new('RGB', (w, h), t.PICTURE_BG)
            source, left, top = self.image, 0, 0
            if self.selection:              # with what was around it on the screen
                sx, sy = self.selection['rect'][0] - self.selection['origin'][0], self.selection['rect'][1] - self.selection['origin'][1]
                source, left, top = self.selection['frame'], -sx, -sy
        a, b = max(left, int(x0)), max(top, int(y0))
        c, d = min(left + source.width, int(x0 + w / k) + 1), min(top + source.height, int(y0 + h / k) + 1)
        if c <= a or d <= b:
            return out
        size = max(1, round((c - a) * k)), max(1, round((d - b) * k))
        how = Image.Resampling.NEAREST if k >= 3 else Image.Resampling.BILINEAR
        part = source.crop((a - left, b - top, c - left, d - top)).resize(size, how)
        at = round((a - x0) * k), round((b - y0) * k)
        if cut and self.mask is not None:
            out.paste(part, at, self.mask.crop((a, b, c, d)).resize(size, Image.Resampling.NEAREST))
        else:
            out.paste(part, at)
        return out

    # -- is it found? --------------------------------------------------------------------------------------------------
    def tell(self, color, text, more=''):
        self.said.configure(text=text, fg=color)
        self.advice.configure(text=more)

    def check_soon(self, delay=DELAY):
        self.edits += 1
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(delay, self.check)

    def check(self):
        """Search the kept screen again. Only the answer to the last edit shows."""
        self.job = None
        if not self.screen or not self.winfo_exists():
            return
        if self.worker and self.worker.is_alive():
            self.job = self.after(120, self.check)
            return
        edit = self.edits
        if 'cut' in self.doing:      # what to look for is not known yet
            self.job = self.after(120, self.check)
            return
        if self.mask is not None and masks.problem(self.mask):
            self.tell(t.RED, masks.problem(self.mask))
            return
        mask = self.mask and self.mask.copy()
        d, screen, image = copy.deepcopy(self.draft), self.within(), self.image
        whole = search_scope.mode(self.look) == 'all'
        if screen is None or not whole and (screen.width < image.width or screen.height < image.height):
            self.checked = None
            self.tell(t.AMBER, '찾을 범위가 지금 화면에 없어요' if screen is None else NOT_INSIDE, WIDER)
            return

        def done(r):
            if edit != self.edits:
                return
            self.checked = r
            if r is None:
                self.tell(t.AMBER, '찾아보지 못했어요. 다시 눌러 주세요.')
                return
            color, text = found_text(r, self.same)
            many = (r['cutout'] or r['original'])['count'] > 1
            if not whole and text == NOT_FOUND:
                self.tell(color, NOT_INSIDE, WIDER)
                return
            self.tell(color, text, self.told or (
                '' if not many else '모양이 비슷한 곳이 더 있지만 이 이미지만 골랐어요. ‘찾을 범위’를 좁히면 더 확실해요.' if color == t.GREEN
                else '실행할 때는 주변 글자와 버튼 이름도 보고 골라요. ‘찾을 범위’를 좁히면 더 확실해요.' if self.more_known()
                else '오른쪽 ‘찾을 범위’를 좁히면 다른 곳을 누르지 않아요.'))
        self.worker = self.behind('check', '화면에서 찾아보는 중',
                                  lambda: capture_mode.compare(screen, image, mask, mode=d['mode'], phrase=d['phrase']), done)

    def more_known(self):
        """A run has more than the picture to choose by."""
        found = self.app.step_of(self.uid) if self.uid and not self.new else None
        return bool(found and any(found[1].get(k) for k in ('context', 'anchor', 'uia')))

    def within(self):
        """The part of the kept screen that is searched when it runs, None where there is no such part now.
        (The whole screen was searched: 'found' stood there for a picture outside of it, 12-27.)"""
        frame, (ox, oy) = self.screen
        if search_scope.mode(self.look) == 'all':
            return frame
        try:
            x, y, w, h = self.app.scope_rect(self.look)
        except Exception:
            return None
        box = max(0, x - ox), max(0, y - oy), min(frame.width, x - ox + w), min(frame.height, y - oy + h)
        return frame.crop(box) if box[0] < box[2] and box[1] < box[3] else None

    def look_again(self):
        """Read the screen as it is now, without this window, and search it."""
        def done(result, error):
            if not self.winfo_exists():
                return
            self.free('screen')
            if error is not None:
                self.tell(t.AMBER, '화면을 읽지 못했어요')
                return
            self.screen, self.same, self.told = result, False, ''
            self.check_soon(1)
        if self.app.off_screen(self.app.read_screen, done):
            self.busy('screen', '화면을 읽는 중')
            return True
        return False

    def look_around(self):
        """Once for a new capture: is there another place like it, here or in
        other windows? (capture_check, as before this screen existed)"""
        import desktop
        from capture_check import advice, check_capture
        from window_scope import find_window, label
        selection, image, window = self.selection, self.image, self.look.get('window')
        out = {}
        self.looks += 1
        mine, self.told, self.alike = self.looks, None, False

        def work():
            try:
                rect = find_window(window, desktop.bounds()) if window else None
                regions = [dict(rect=tuple(m['rect']), dpi=m['dpi'], device=m['device']) for m in selection['displays']]
                out['r'] = check_capture(selection['frame'], selection['origin'], regions, selection['rect'], image, window_rect=rect)
                if out['r'] and out['r']['elsewhere']:
                    from anchor_setup import auto_landmark
                    dpi = next((m['dpi'] for m in selection['displays'] if search_scope.contains(m['rect'], selection['rect'])), 96)
                    selection['context'] = auto_landmark(selection, image, dpi, core.step('image'))
            except Exception:
                out['r'] = None
        worker = threading.Thread(target=work, daemon=True, name='Image Macro capture around')
        worker.start()

        def wait():
            if not self.winfo_exists():
                return
            if worker.is_alive():
                self.after(80, wait)
                return
            r = out['r']
            if mine != self.looks or not r or not r['elsewhere'] and not r['plain']:
                return
            if r['elsewhere'] and r['in_window'] is False and search_scope.mode(self.look) in ('all', 'monitor'):
                # Told, not changed: a new picture is looked for on the whole screen (12-24).
                self.told = f'다른 창에 비슷한 곳이 있어요. ‘찾을 범위’에서 ‘{label(window)}’ 창 안으로 좁히면 그곳은 찾지 않아요.'
            elif r['elsewhere']:
                self.alike = True
                self.told = '비슷한 곳이 더 있어요. 오른쪽 ‘적용 뒤 기준점 고르기’를 켜면 바로 옆 글자나 아이콘으로 구분해요.'
            else:
                self.told = advice(r)
            self.advice.configure(text=self.told)
            self.app.inspector.refresh()
        self.after(80, wait)

    # -- right side --------------------------------------------------------------------------------------------------------
    def side(self, panel):
        app, d = self.app, self.draft
        panel.title.configure(text='찾기 설정')
        panel.menu('찾을 범위', search_scope.label(self.look), lambda: app.scope_choices([self.look], lambda _, v: self.set_scope(**v)))
        panel.label('범위를 좁히면 더 빠르고, 비슷한 다른 곳을 누르지 않아요.', 13, fg=t.MUTED, pady=(4, 0))
        if self.uid is None:
            panel.rule()
            panel.toggle('찾으면 클릭', d['click'], lambda on: self.put(click=on))
            if self.node:
                panel.label(picture_first.WHERE, 13, fg=t.MUTED, pady=(4, 0))
            if d['click']:
                panel.label('이미지 가운데를 눌러요. 다른 곳을 누르려면 적용한 뒤 ‘클릭 위치 바꾸기’에서 고르세요.', 13, fg=t.MUTED, pady=(4, 0))
        if self.alike:
            panel.rule()
            panel.toggle('적용 뒤 기준점 고르기', d['anchor'], lambda on: self.put(anchor=on))

    def put(self, **values):
        self.draft.update(values)
        self.app.inspector.refresh()

    def set_scope(self, kind, monitor=None, roi=None):
        self.app.apply_scope([self.look], kind, monitor, roi)
        self.check_soon(60)
        self.app.inspector.refresh()

    # -- page ----------------------------------------------------------------------------------------------------------------
    def asset_fields(self, entry):
        """Write what was chosen into a picture's entry."""
        d = self.draft
        before = self.first[0]
        now = self.mask and self.mask.tobytes()
        if now != before:
            for k in ('mask', 'mask_source', 'alpha'):
                entry.pop(k, None)
            kept = masks.stored(self.mask) if self.mask is not None else None
            if kept is not None:
                entry.update(mask=core.encode_mask(kept), mask_source='manual')
        for key, value in (('mode', d['mode'] if d['mode'] != 'auto' else None), ('expected_text', d['phrase'].strip() if d['mode'] == 'text' else None),
                           ('strict', True if d['strict'] else None)):
            entry.pop(key, None)
            if value:
                entry[key] = value
        entry['name'] = d['name']
        core.describe_asset(entry)

    def apply(self):
        app, d = self.app, self.draft
        if not app.inspector.commit():
            return
        if 'cut' in self.doing:
            app.refuse(self.doing['cut'] + '이에요. 끝나면 다시 눌러 주세요.')
            return
        d['name'] = d['name'].strip()[:60]
        if not d['name']:
            app.refuse('이미지 이름을 적어 주세요.')
            self.name_field.entry.focus_set()
            return
        if self.mask is not None and masks.problem(self.mask):
            app.refuse(masks.problem(self.mask))
            return
        place = {k: copy.deepcopy(self.look.get(k)) for k in SCOPE}
        made, told = [], []

        def on_step(step):
            step.update(copy.deepcopy(place))

        def new():
            uid = app.asset(self.image, d['name'], self.roi)
            entry = app.project['images'][uid]
            self.asset_fields(entry)
            if self.selection and self.selection.get('window_rect'):
                entry['capture_window'] = list(self.selection['window_rect'])
            control = self.selection.get('control') if self.selection else None
            extra = dict(image=uid, uia=control if place['window'] else None, context=None)
            if self.uid:
                step = app.step_of(self.uid)[1]
                step.update(extra)
                step['anchor'] = None
            else:
                step = core.step('image')
                step.update(extra, image_action='actions', wait_forever=True)
                if d['click']:
                    step['children'] = [dict(core.step('click'), source=step['id'], configured_target=True)]
                items, pos = self.spot()
                items.insert(pos, step)
                app.join_group(step)
                if self.node:
                    told.append(picture_first.join(app, self.node, step))
                em.settle(app.project, app.active_tab)
            on_step(step)
            app.attach_context(step, self.selection)
            made.append(step['id'])
        self.dropped = True                    # close_page() inside must not ask
        if self.new:
            done = app.edit(new, lambda _: made)
        else:
            s = app.step_of(self.uid)
            changed = self.state()
            if changed == self.first:
                app.leave_page()
                return
            entry = changed[0] != self.first[0] or any(changed[1][k] != self.first[1][k] for k in ('mode', 'strict', 'name'))
            if entry:
                done = s and app.share_image(s[1], self.asset_fields, on_step)
            else:
                done = s and app.edit(lambda: on_step(app.step_of(self.uid)[1]))
        if not done:
            self.dropped = False
            return
        app.leave_page()
        uid = made[0] if made else self.uid
        app.reveal(uid)
        app.say(f'‘{d["name"]}’{after(d["name"], "을", "를")} {"추가했어요" if self.new and not self.uid else "적용했어요"}.' + (' ' + told[-1] if told else ''))
        if self.new:
            app.warn_alike(app.step_of(uid)[1]['image'])
        if d['anchor']:
            app.after(150, lambda: app.step_of(uid) and app.set_anchor(app.step_of(uid)[1]))

    def spot(self):
        try:
            if self.where:
                items = self.app.at_address(self.where)
                return items, min(self.pos, len(items))
        except (KeyError, IndexError):
            pass
        return self.app.insertion()

    def refresh(self):
        self.draw()
        self.again.set(state='normal' if self.app.editable() else 'disabled')

    def cancel(self):
        self.dropped = True
        self.app.leave_page()

    def leave(self, away=False):
        """away: the whole work goes (the window closes). A new capture that is just as
        it was taken goes with it without a question (12-27: X seemed to be blocked). Otherwise
        a capture is never thrown away without a word (12-27: 다시 캡처, then 실행)."""
        if self.dropped or not self.new and self.state() == self.first:
            return True
        if away and self.new and not self.uid and not self.painted and not self.undone and self.state() == self.first:
            return True
        said = messagebox.askyesnocancel(*(
            ('캡처한 이미지를 아직 적용하지 않았어요', '캡처한 이미지를 적용할까요?') if self.new else
            ('이미지 설정을 아직 적용하지 않았어요', '고친 이미지 설정을 적용할까요?')), parent=self.app, yes='적용', no='버리기')
        if said:
            self.apply()                       # closes the page, or says what is missing
            return self.app.page is not self
        return said is False
