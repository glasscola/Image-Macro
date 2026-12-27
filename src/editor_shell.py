"""The editor window: top bar, left side, the two views, settings panel, status
line and run record (mixed into App).

What is only shown (which view, open groups, scroll place, zoom, places of
boxes) is kept in self.views per tab, never among the steps; it is written
next to them when the project is saved (editor_view)."""
import gc
import time
import tkinter as tk
import uuid
from contextlib import nullcontext

from PIL import Image
from tkinterdnd2 import DND_FILES

import boxes
import core
import editor_model as em
import fit_row
import mouse_overlay
import node_make
import path_group
import settings_window
import ui_theme as t
from at_once import held
from editor_edit import EditorEdit
from editor_menu import open_editor_menu
from list_head import ListHead
from macro_tabs import MAX_TABS, tab_count, tab_name, tab_steps
from run_summary import INPUT_KINDS

TOP_H, SIDE_W, RAIL_W, PANEL_W, FOLD_W = 64, 272, 88, 340, 62
NARROW, TIGHT = 1120, 800          # window widths below which the left side, then the panel, fold
# A state in words and the name of its colour (preview_page.py).
RECORD_WORDS = dict(done=('완료', 'GREEN'), wait=('확인 중', 'ACCENT'), hold=('멈춤', 'AMBER'), error=('오류', 'RED'), stopped=('정지', 'MUTED'))
LEVELS = ('compact', 'open', 'detail')
LIT_TIME = 1.2              # s at most a step stays lit after its picture was found or its key was sent
LIT_INPUTS = tuple(k for k in INPUT_KINDS if k != 'image')
WORK_WORDS = {'keys': '키보드 매크로', 'image': '이미지 매크로', 'nodes': '노드 매크로'}
WORK_SHORT = {'keys': '키보드', 'image': '이미지', 'nodes': '노드'}      # in a narrow window
LOOK_WORDS = {'basic': '기본 모드', 'dark': '다크 모드'}


def fresh_view():
    # T30 'stack': the flow view's layout of flow.png (one middle line; a loop's
    # steps in one frame below it). A view kept before it, with places set by
    # hand, keeps the layout it was arranged in (read_view).
    return dict(open={}, closed=set(), scroll=0, zoom=1., pan=None, pos={}, level='compact', lines=None, stack=True)


def read_view(data):
    """A tab's kept view; anything odd in the file is left out."""
    out = fresh_view()
    if not isinstance(data, dict):
        return out
    number = lambda v: type(v) in (int, float) and abs(v) < 1e6
    if isinstance(data.get('open'), dict):
        out['open'] = {k: bool(v) for k, v in data['open'].items()}
    if isinstance(data.get('closed'), list):
        out['closed'] = {g for g in data['closed'] if isinstance(g, str)}
    if number(data.get('scroll')):
        out['scroll'] = max(0, data['scroll'])
    if number(data.get('zoom')):
        out['zoom'] = min(2., max(.25, data['zoom']))
    pair = lambda v: isinstance(v, (list, tuple)) and len(v) == 2 and all(map(number, v))
    if pair(data.get('pan')):
        out['pan'] = tuple(data['pan'])
        out['fitted'] = data.get('fitted') is True      # opened again as it was left; one never seen is shown whole
    if isinstance(data.get('pos'), dict):
        out['pos'] = {k: tuple(v) for k, v in data['pos'].items() if pair(v)}
    if data.get('level') in LEVELS:
        out['level'] = data['level']
    if type(data.get('lines')) is bool:
        out['lines'] = data['lines']
    if data.get('make') in ('keys', 'image'):      # which left side the work has
        out['make'] = data['make']
    out['stack'] = data['stack'] if type(data.get('stack')) is bool else not out['pos']
    return out


class EditorShell(ListHead, EditorEdit):
    mode = 'list'
    page = None               # what stands in the middle instead of a view
    at_start = True
    group_shown = group_hint = anchor = clip = None
    busy = ''                 # a test that uses the screen right now
    making = None             # node_make.Making: a macro is made for a node now
    node_panel = False        # the node view shows the settings of a node at the right
    look_waits = False        # the other look was asked for while something ran

    # -- building ----------------------------------------------------------------------
    def build(self):
        t.set_look(self.settings['look'])
        t.set_scale(t.window_scale(self))
        t.pick_font(self)
        self.option_add('*Font', (t.FONT, 10))     # dialogs and menus in the same face as the editor
        for part, name in (('background', 'WHITE'), ('foreground', 'INK'), ('Entry.background', 'WHITE'), ('Entry.insertBackground', 'INK')):
            self.option_add('*Toplevel*' + part, t.color(name), 'startupFile')      # plain parts of the dialogs
        self.bind_class('Toplevel', '<Map>', lambda e: t.dress(e.widget))
        self.after_idle(t.dress, self)
        self.configure(bg=t.WHITE)
        self.views = getattr(self, 'views', {})
        self.run_log = getattr(self, 'run_log', [])
        self.to_paint = set()
        self.lit = {}                          # step: until when its light stays on
        self.record_dirty = False
        self.start_width, self.start_height, self.start_job = 0, 0, None
        self.sides = {}                        # folded or not, chosen since the window got narrow
        self.width_class = None
        self.mode = self.settings['view']            # render() puts it right for the work shown
        self.root_frame = tk.Frame(self, bg=t.WHITE)
        self.root_frame.pack(fill='both', expand=True)
        self.build_top()
        self.build_bottom()
        self.middle = tk.Frame(self.root_frame, bg=t.WHITE)
        self.middle.pack(fill='both', expand=True)
        self.start_box = tk.Frame(self.middle, bg=t.WHITE)
        self.body = tk.Frame(self.middle, bg=t.LINE)
        self.side_box = tk.Frame(self.body, bg=t.SOFT)
        self.panel_box = tk.Frame(self.body, bg=t.WHITE)
        self.center = tk.Frame(self.body, bg=t.WHITE)
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(1, weight=1)
        self.side_box.grid(row=0, column=0, sticky='nsew', padx=(0, 1))
        self.center.grid(row=0, column=1, sticky='nsew')
        self.panel_box.grid(row=0, column=2, sticky='nsew', padx=(1, 0))
        for box in (self.side_box, self.panel_box):
            box.pack_propagate(False)
        from sidebar import Rail, Sidebar
        from inspector import Inspector
        self.sidebar = Sidebar(self.side_box, self)
        self.rail = Rail(self.side_box, self)
        self.inspector = Inspector(self.panel_box, self)
        self.panel_open = t.Btn(self.panel_box, '설정\n펼치기', lambda: self.fold_panel(True), 'ghost', height=52, size=14, pad=6)
        self.build_center()
        self.canvas = self.list_view.canvas
        self.drop_target_register(DND_FILES)
        self.dnd_bind('<<Drop>>', self.drop)
        self.bind_all('<MouseWheel>', self.wheel)
        self.bind('<Configure>', self.resized, add='+')
        self.status_kind = 'ready'
        self.cycle_caption = ''
        self.tab_status, self.tab_current, self.tab_cycles = {}, {}, {}
        self.layout(force=True)

    def build_top(self):
        p = t.px
        bar = self.toolbar = tk.Frame(self.root_frame, bg=t.WHITE, height=p(TOP_H))
        bar.pack(fill='x')
        bar.pack_propagate(False)
        tk.Frame(self.root_frame, bg=t.LINE, height=1).pack(fill='x')
        left = tk.Frame(bar, bg=t.WHITE)
        left.pack(side='left', padx=(p(22), 0))
        # P1-04: 'Image Macro' with 'Macro' in the accent, a thin line, the work's name.
        self.app_name = tk.Frame(left, bg=t.WHITE)
        self.app_name.pack(side='left')
        tk.Label(self.app_name, text='Image', bg=t.WHITE, fg=t.INK, font=t.font(19, True), bd=0, padx=0).pack(side='left')
        tk.Label(self.app_name, text='Macro', bg=t.WHITE, fg=t.ACCENT, font=t.font(19, True), bd=0, padx=0).pack(side='left', padx=(p(5), 0))
        self.slash = tk.Frame(left, bg=t.LINE, width=max(1, p(1)), height=p(20))
        self.slash.pack(side='left', padx=(p(14), p(6)))
        self.file_button = t.Btn(left, '파일', self.file_menu, kind='row', size=15, bold=True, height=36, pad=10, tip='작업을 새로 만들거나 열고 저장해요', more=True)
        self.file_button.pack(side='left', padx=(p(2), 0))
        self.build_works(bar)
        self.saved_mark = tk.Label(bar, bg=t.WHITE, fg=t.MUTED, font=t.font(13))
        self.saved_mark.pack(side='left', padx=(p(8), 0))
        t.Tip(self.saved_mark, lambda: self.save_tip() if self.saved_mark.cget('text') else '')
        right = self.toolbar_controls = tk.Frame(bar, bg=t.WHITE)
        right.pack(side='right', padx=(0, p(18)))
        self.help_button = t.Btn(right, '도움말', self.toggle_help, 'row', height=38, size=15, pad=10)
        self.help_button.pack(side='right', padx=(p(8), 0))
        self.run_all = t.Btn(right, '모두 실행', lambda: self.pressed_once(self.run_alike), 'plain', height=38, size=15, pad=14,
                             tip=lambda: f'‘{WORK_WORDS[self.work_kind()]}’ 작업 {len(self.alike_tabs())}개를 동시에 실행해요')
        self.run_button = t.Btn(right, '실행', lambda: self.pressed_once(self.run_shown), 'primary', height=38, size=15, pad=24)
        self.stop_button = t.Btn(right, '정지', lambda: self.pressed_once(self.stop), 'danger', height=38, size=15, pad=22)
        self.pause_button = t.Btn(right, '일시정지', self.pause, 'primary', height=38, size=15, pad=18)
        self.preview_button = t.Btn(right, '미리보기', self.toggle_preview, 'plain', height=38, size=15, pad=14, tip='입력 없이 시험')
        self.fitted, self.all_fits = None, True         # what fit_top went by last; is there room for 모두 실행
        self.place_run_buttons()

    def build_works(self, bar):
        """12-24: the three kinds of work right beside the work's name, always at
        the same place; one click goes to the work of that kind."""
        p = t.px
        self.works_bar = tk.Frame(bar, bg=t.WHITE)
        self.works_bar.pack(side='left', fill='y', padx=(p(8), 0))
        self.work_tabs = {}
        for kind, word in WORK_WORDS.items():
            box = tk.Frame(self.works_bar, bg=t.WHITE)
            box.pack(side='left', fill='y')
            line = tk.Frame(box, bg=t.WHITE, height=max(2, p(3)))
            line.pack(side='bottom', fill='x', padx=p(6))
            b = t.Btn(box, word, lambda k=kind: self.open_work(k), 'ghost', height=40, size=15, pad=11)
            b.pack(expand=True)
            self.work_tabs[kind] = b, line
        self.last_work, self.shown_work = {}, (None, None)

    def show_works(self, start):
        """Which kind is shown (render)."""
        if start or self.making is not None:
            self.works_bar.pack_forget()
            self.shown_work = (None, None)
            return
        if not self.works_bar.winfo_manager():
            self.works_bar.pack(side='left', fill='y', padx=(t.px(8), 0), before=self.saved_mark)
            self.fitted = None
        kind, key = self.work_kind(), self.tab_key()
        if kind != 'nodes' and self.tab_steps and not self.tab_view().get('make'):
            self.make_kind(key, kind)          # emptied later it stays where it is
        self.last_work[kind] = key
        for k, (b, line) in self.work_tabs.items():
            b.set(kind='link' if k == kind else 'ghost', bold=k == kind)
            line.configure(bg=t.ACCENT if k == kind else t.WHITE)
        if self.shown_work == (key, 'keys') and kind == 'image' and self.tab_steps:       # (not an empty one that was turned)
            self.after_idle(lambda: self.say('이미지를 넣어서 이 작업을 ‘이미지 매크로’로 옮겼어요.'))
        self.shown_work = key, kind
        self.fit_top()

    def open_work(self, kind):
        """A click on a kind: its work seen last, or a new empty one. No step is
        changed or turned into another kind."""
        if self.start_box.winfo_manager():
            return
        if self.making is not None and kind == 'nodes':
            node_make.back(self)               # opened from a node: this is the way back to the nodes
            return
        if kind == self.work_kind():
            self.leave_page()                  # the library, a picture, a preview: back to its list (12-27)
            return
        mine = [i for i in range(tab_count(self.project)) if self.work_kind(i) == kind]
        if mine:
            self.select_tab(next((i for i in mine if self.tab_key(i) == self.last_work.get(kind)), mine[0]))
        elif not self.editable():
            self.refuse(f'아직 만든 ‘{WORK_WORDS[kind]}’가 없어요. 끝난 뒤에 만들 수 있어요.')
        elif not self.tab_steps:               # nothing in it yet: it becomes the other kind
            if self.leave_page():
                self.start_empty(kind)
        elif tab_count(self.project) >= MAX_TABS:
            self.refuse(f'작업은 {MAX_TABS}개까지 만들 수 있어요.')
        else:
            self.add_tab(kind)

    def pressed_once(self, fn):
        """정지 comes where 실행 was: the second press of a double click stopped what the first had begun, or began it
        again (12-27). The stop key and the corner of the screen go another way."""
        now, last = time.monotonic(), getattr(self, 'run_pressed', None)
        if last is None or last[0] == fn or now - last[1] > .5:
            self.run_pressed = fn, now
            fn()

    def place_run_buttons(self):
        """Pause and stop while running; run and preview before. 모두 실행 only
        when more than one work of the kind that is shown has something to run. A button that stays is not
        touched: taken away and put back it was seen to jump (12-26)."""
        want = [self.stop_button, self.pause_button] if self.runner else [self.run_button]
        if not self.runner and self.all_fits and len(self.alike_tabs()) > 1:
            want.append(self.run_all)
        want.append(self.preview_button)
        gone = [b for b in (self.run_all, self.run_button, self.stop_button, self.pause_button) if b not in want and b.winfo_manager()]
        if not gone and all(b.winfo_manager() for b in want):
            return
        with held(self):
            for b in gone:
                b.pack_forget()
            for n, b in enumerate(want):
                if not b.winfo_manager():
                    after = next((q for q in want[n + 1:] if q.winfo_manager()), None)
                    b.pack(side='right', padx=(t.px(8), 0), **(dict(before=after) if after else {}))

    def build_center(self):
        from list_view import ListView
        p = t.px
        self.build_head()
        self.make_bar = node_make.MakeBar(self.center, self)
        bar = self.choose_bar = tk.Frame(self.center, bg=t.TINT)
        self.chosen_label = tk.Label(bar, bg=t.TINT, fg=t.INK, font=t.font(14, True))
        self.chosen_label.pack(side='left', padx=(p(14), p(6)), pady=p(5))
        self.chosen_buttons = []
        for text, fn in (('그룹', lambda: open_editor_menu(self, self.chosen_buttons[0], self.group_entries())),
                         ('복사', self.copy_steps), ('복제', self.duplicate_steps), ('켜기·끄기', self.toggle_steps),
                         ('삭제', self.delete), ('선택 해제', lambda: self.select([]))):
            b = t.Btn(bar, text, fn, 'ghost', height=32, size=14, pad=10)
            b.pack(side='left', padx=p(1))
            self.chosen_buttons.append(b)
        self.apart_button = t.Btn(bar, '따로 떼기', lambda: node_make.take_apart(self), 'ghost', height=32, size=14, pad=10,
                                  tip='고른 줄을 노드에서 따로 보이는 상자로 만들어요')
        self.view_box = tk.Frame(self.center, bg=t.WHITE)
        self.page_box = tk.Frame(self.center, bg=t.WHITE)
        self.list_view = ListView(self.view_box, self)
        self.flow_view = None
        self.view = self.list_view
        if self.mode == 'flow':
            self.use_view('flow')
        else:
            self.list_view.pack(fill='both', expand=True)

    def build_bottom(self):
        p = t.px
        # P1-04: the run state on the left; whose mouse, the part of the screen a
        # run may use, the run and stop keys and the look of the program on the right.
        foot = self.status_bar = tk.Frame(self.root_frame, bg=t.SOFT, height=p(40))
        foot.pack(fill='x', side='bottom')
        foot.pack_propagate(False)
        tk.Frame(self.root_frame, bg=t.LINE, height=1).pack(fill='x', side='bottom')
        self.look_mode = t.Btn(foot, LOOK_WORDS[t.LOOK[0]], self.flip_look, 'row', height=30, size=14, pad=10,
                               tip='누르면 ' + LOOK_WORDS['basic' if t.LOOK[0] == 'dark' else 'dark'] + '로 바꿔요')
        self.look_mode.pack(side='right', padx=(p(4), p(14)))
        self.hotkey_label = tk.Label(foot, bg=t.SOFT, fg=t.MUTED, font=t.font(14))
        self.hotkey_label.pack(side='right', padx=p(10))
        self.scope_button = t.Btn(foot, '', lambda: self.popup_menu(self.scope_button, self.run_scope_entries()), 'ghost',
                                  height=30, size=14, pad=10, more=True, tip='여기서만 찾고 눌러요. 벗어나면 멈춰요')
        # Only for a work that was limited before (12-27, the user: where to look is chosen for each picture): shown by
        # update_header, so that such a limit is seen and can be taken off.
        self.mouse_button = t.Btn(foot, mouse_overlay.label(self), lambda: mouse_overlay.menu(self), 'ghost',
                                  height=30, size=14, pad=10, more=True)
        self.mouse_button.pack(side='right')
        self.window_button = t.Btn(foot, settings_window.window_label(self),
                                   lambda: self.popup_menu(self.window_button, settings_window.window_entries(self)), 'ghost',
                                   height=30, size=14, pad=10, more=True, tip='실행할 때 이 창을 내릴지, 그대로 둘지, 숨길지 골라요')
        self.window_button.pack(side='right')
        foot.bind('<Configure>', self.fit_foot)
        self.schedule_button = t.Btn(foot, '', self.schedule_dialog, 'ghost', height=30, size=14, pad=10, tip='예약 실행 바꾸기')
        self.diagnostics = t.Btn(foot, '읽은 화면', self.show_frame, 'ghost', height=30, size=14, pad=10)
        self.moving = t.Moving(foot)            # while the screen is read or searched
        self.status = fit_row.Words(foot, '준비', bg=t.SOFT, fg=t.INK, font=t.font(14))
        self.status.pack(side='left', fill='x', expand=True, padx=(p(22), p(8)))
        self.result_bar = tk.Frame(self.root_frame, bg=t.GREEN_BG)

    def fit_foot(self, event):
        """In a narrow window the keys give way to what the run is doing (they are in 프로그램 설정 too)."""
        if event.width < t.px(1080):
            self.hotkey_label.pack_forget()
        elif not self.hotkey_label.winfo_manager():
            self.hotkey_label.pack(side='right', padx=t.px(10), after=self.look_mode)

    def show_result(self, told):
        """How the run just ended, until it is closed or the next run: which step
        failed and a button to it. Nothing of it is written to a file."""
        p, bar = t.px, self.result_bar
        for w in bar.winfo_children():
            w.destroy()
        uid = self.failed_at if self.failed_at and self.step_of(self.failed_at) else None
        wrong = self.run_status == '오류' or uid is not None
        bg, ink = (t.RED_BG, t.RED) if wrong else (t.GREEN_BG, t.GREEN)
        bar.configure(bg=bg)
        look = dict(height=32, size=14, pad=12)
        t.Btn(bar, '닫기', self.hide_result, 'ghost', **look).pack(side='right', padx=(p(4), p(14)), pady=p(6))
        if wrong and self.seen_frame()[1] is not None:
            t.Btn(bar, '그때 화면 보기', self.show_frame, 'ghost', **look).pack(side='right', padx=(p(4), 0))
        if uid:
            t.Btn(bar, '그 단계 열기', lambda: self.show_recorded(uid), 'plain', **look).pack(side='right', padx=(p(8), 0))
        tk.Label(bar, text=self.run_status, bg=bg, fg=ink, font=t.font(15, True)).pack(side='left', padx=(p(22), p(12)))
        text = self.last_error if wrong and self.last_error else told.removeprefix(self.run_status + ' · ')
        fit_row.Words(bar, text, bg=bg, fg=t.INK, font=t.font(14)).pack(side='left', fill='x', expand=True)
        if not bar.winfo_manager():
            bar.pack(fill='x', side='bottom', before=self.middle)

    def hide_result(self):
        self.result_bar.pack_forget()

    def show_begin(self):
        with held(self):
            self.hide_result()
            self.render()

    # -- sizes ----------------------------------------------------------------------------
    last_size = None                    # of the window, when its parts were fitted last

    def resized(self, event):
        if event.widget is not self:
            return
        scale = t.window_scale(self)
        if abs(scale - t.SCALE[0]) > .01 and not self.runner and self.page is None:
            self.after_idle(self.rebuild)
            return
        size = self.winfo_width(), self.winfo_height()
        if size == self.last_size:
            return                      # only moved: this runs for every pixel of it
        self.last_size = size
        self.layout()
        self.fit_top()
        self.fit_head()
        if self.start_box.winfo_manager() and (
                abs(self.winfo_width() - self.start_width) > t.px(8) or abs(self.winfo_height() - self.start_height) > t.px(8)):
            if self.start_job is not None:      # while an edge is dragged: once, when it rests
                self.after_cancel(self.start_job)
            self.start_job = self.after(80, self.start_again)

    def start_again(self):
        self.start_job = None
        if self.start_box.winfo_manager():
            from start_page import draw_start
            draw_start(self.start_box, self)

    def flip_look(self):
        """기본 모드 <-> 다크 모드. While something runs it waits for the end
        (update_header); what is being edited stays as it is."""
        if not self.editable():
            self.look_waits = not self.look_waits
            other = LOOK_WORDS['basic' if t.LOOK[0] == 'dark' else 'dark']
            self.say(f'끝나면 {other}로 바꿀게요.' if self.look_waits else '모드를 바꾸지 않을게요.')
            return
        if self.inspector.commit() and self.leave_page():
            self.look_waits = False
            self.settings['look'] = 'basic' if t.LOOK[0] == 'dark' else 'dark'
            self.save_settings()
            self.rebuild(look=True)

    def rebuild(self, look=False):
        """Another scale (moved to another screen) or the other look: everything
        is drawn anew. What is only shown (folded sides) stays."""
        if self.page is not None or not look and abs(t.window_scale(self) - t.SCALE[0]) <= .01:
            return
        self.inspector.commit()     # what was typed and not left yet (moved to another screen, T133)
        sides = dict(self.sides)
        self.close_help()
        self.unbind('<Configure>')
        kept = self.status.cget('text')
        self.root_frame.destroy()
        self.last_size = None
        t.PICTURES.clear()
        self.preview_cache.clear()
        self.build()
        self.sides.update(sides)
        self.layout(force=True)
        self.status.configure(text=kept)
        self.render()
        if self.coach is not None:          # its words lay under the new window (12-27)
            self.coach.place = None

    def width_now(self):
        w = self.winfo_width()
        return (w if w > 10 else int(self.settings['geometry'].split('x')[0])) / t.SCALE[0]

    def height_now(self):
        h = self.winfo_height()
        return (h if h > 10 else int(self.settings['geometry'].split('+')[0].split('x')[1])) / t.SCALE[0]

    def layout(self, force=False):
        """Which of the side parts are open. The left one folds first."""
        w = self.width_now()
        kind = 'tight' if w < TIGHT else 'narrow' if w < NARROW else 'wide'
        if kind == self.width_class and not force:
            return
        with held(self):
            self.place_sides(kind)

    def place_sides(self, kind):
        if kind != self.width_class:
            self.sides.clear()
        self.width_class = kind
        p = t.px
        side = self.sides.get('side', self.settings[f'side_{self.mode}'] and kind == 'wide')
        node = self.mode == 'flow'
        self.page_side = self.on_page()
        # v68 (02-nodes.png): the node view uses the whole width; its settings
        # come on the right only when a node is opened (수정, double click).
        (self.side_box.grid_remove if node else self.side_box.grid)()
        self.side_box.configure(width=p(SIDE_W if side else RAIL_W), bg=t.SOFT if side else t.RAIL)
        self.rail.pack_forget()
        self.sidebar.pack_forget()
        (self.sidebar if side else self.rail).pack(fill='both', expand=True)
        if side:
            self.sidebar.refresh()
        # 12-24: only for something that is chosen (or a run, a page); else the list has the room.
        wanted = self.panel_seen = self.panel_needed()
        panel = wanted and self.sides.get('panel', self.settings['inspector'] and kind != 'tight')
        # A page has its own settings there, in the node view as well (12-26: 찾을 범위 and
        # 찾으면 클릭 of a picture just captured were not to be seen).
        node = node and not self.page_side
        if node:
            panel = wanted and bool(getattr(self, 'node_panel', False))
        (self.panel_box.grid if panel or wanted and not node else self.panel_box.grid_remove)()
        self.inspector.fold_button.set(text='닫기' if node else '접기')
        self.panel_box.configure(width=p(PANEL_W if panel else FOLD_W))
        self.inspector.pack_forget()
        self.panel_open.pack_forget()
        if panel:
            self.inspector.pack(fill='both', expand=True)
            self.inspector.refresh()        # nothing is drawn in it while it is closed
        else:
            self.panel_open.pack(pady=p(12))
        self.side_shown, self.panel_shown = side, panel
        self.fit_top()
        self.fit_head()

    def on_page(self):
        """A page is open that has settings of its own for the right side."""
        return hasattr(self.page, 'side')

    def panel_needed(self):
        """Is there anything the right side could show?"""
        if self.runner and self.page_name() != 'preview' or self.on_page():
            return True
        return bool(self.selected or self.group_shown)

    def fit_panel(self):
        """After choosing something, or nothing any more."""
        wanted = self.panel_needed()
        if not wanted or self.chosen_box():
            self.node_panel = False         # the node view opens it for a node, not for the next click
        if wanted != self.panel_seen or self.mode == 'flow' and (self.on_page() != self.page_side or self.panel_shown and not (
                self.node_panel or self.on_page())):
            self.layout(force=True)

    def side_width(self):
        return 0 if self.mode == 'flow' else SIDE_W if self.side_shown else RAIL_W

    def panel_width(self):
        return PANEL_W if self.panel_shown else FOLD_W if self.panel_seen and (self.mode != 'flow' or self.page_side) else 0

    def show_name(self, on=True):
        """The program's name and the thin line after it; on the first screen the name alone."""
        start = bool(self.start_box.winfo_manager())
        for w, show, pad in ((self.slash, on and not start, (t.px(12), t.px(2))), (self.app_name, on or start, 0)):
            if not show:
                w.pack_forget()
            elif not w.winfo_manager():
                first = next((s for s in self.app_name.master.pack_slaves() if s is not self.app_name), None)
                w.pack(side='left', padx=pad, **(dict(before=first) if first else {}))

    def fit_top(self):
        """The top line in the room there is. The three kinds of work and 실행 always
        stay; what gives way, in this order: a long file name, the program's name, the
        save mark, the long names of the kinds, 도움말 (F1 opens it too), 모두 실행.
        There is room for the buttons of a run and of no run alike, so nothing on the
        left moves when one begins or ends; and the sizes are worked out first, so a
        part is put away or shown once, not tried on the screen (12-26)."""
        p = t.px
        if self.start_box.winfo_manager():
            self.fitted = None
            self.show_name()
            if not self.help_button.winfo_manager():     # a narrow work took it away
                self.help_button.pack(side='right', padx=(p(8), 0))
            return
        whole = self.width_now() * t.SCALE[0]
        title = self.path.name.removesuffix('.imacro.json') if self.path else '새 작업'
        several = len(self.alike_tabs()) > 1
        # On the way from the first screen the run buttons are not there yet: update_header
        # places them and comes back here (12-24, opening a file with several works).
        placed = bool(self.preview_button.winfo_manager())
        key = whole, title, self.save_word(), several, placed, tuple(b.look['bold'] for b, _ in self.work_tabs.values())
        if key == self.fitted:
            return
        self.fitted = key
        wide = lambda *buttons: sum(b.winfo_reqwidth() + p(8) for b in buttons)
        # On the first screen the name stands without the thin line after it.
        name_parts = (self.app_name, fit_row.needs(self.app_name)), (self.slash, self.slash.winfo_reqwidth() + p(14))
        shown = sum(n for w, n in name_parts if w.winfo_manager())
        held = [b for b in (self.run_button, self.run_all, self.stop_button, self.pause_button, self.help_button) if b.winfo_manager()]
        #         letters, program's name, save mark, long names, help, 모두 실행
        for letters, name, mark, long, helps, both in (
                (18, 1, 1, 1, 1, 1), (10, 1, 1, 1, 1, 1), (18, 0, 1, 1, 1, 1), (10, 0, 1, 1, 1, 1), (10, 0, 0, 1, 1, 1),
                (10, 0, 1, 0, 1, 1), (10, 0, 0, 0, 1, 1), (6, 0, 0, 0, 1, 1), (6, 0, 0, 0, 0, 1), (3, 0, 0, 0, 0, 1), (3, 0, 0, 0, 0, 0)):
            self.saved_mark.configure(text=self.save_word() if mark else '')
            self.file_button.set(text=title if len(title) <= letters else title[:letters - 1] + '…')
            for kind, (b, _) in self.work_tabs.items():
                b.set(text=(WORK_WORDS if long else WORK_SHORT)[kind])
            fixed = fit_row.needs(self.toolbar) - wide(*held) - shown
            runs = max(wide(self.stop_button, self.pause_button), wide(self.run_button, *([self.run_all] if several and both else [])))
            if fixed + runs + (sum(n for _, n in name_parts) if name else 0) + (wide(self.help_button) if helps else 0) + p(12) <= whole:
                break
        self.show_name(bool(name))
        self.all_fits = bool(both)
        if placed:
            self.place_run_buttons()
        if helps and not self.help_button.winfo_manager():
            first = self.toolbar_controls.pack_slaves()
            self.help_button.pack(side='right', padx=(p(8), 0), **(dict(before=first[0]) if first else {}))
        elif not helps:
            self.help_button.pack_forget()

    def fold_side(self, on):
        self.sides['side'] = on
        if self.width_class == 'wide':
            self.settings[f'side_{self.mode}'] = on
        self.layout(force=True)

    def fold_panel(self, on):
        if self.mode == 'flow' and not self.on_page():
            # v68: the node panel; closing gives the canvas its width back,
            # its zoom and place stay (the view keeps them).
            self.node_panel = on
            self.layout(force=True)
            if self.flow_view is not None:
                self.after_idle(self.flow_view.redraw)
            return
        self.sides['panel'] = on
        if self.width_class != 'tight':
            self.settings['inspector'] = on
        self.layout(force=True)

    def focus_inspector(self):
        if not self.panel_needed():
            return
        if not self.panel_shown:
            self.fold_panel(True)
        self.inspector.refresh(now=True)
        self.inspector.focus_first()

    # -- what is shown of each tab ----------------------------------------------------------
    def tab_key(self, index=None):
        index = self.active_tab if index is None else index
        return self.project.get('first_tab_id', '') if index == 0 else self.project['tabs'][index - 1].get('id', '')

    def name_tabs(self):
        """Every tab gets an id of its own when a project is opened."""
        self.project.setdefault('first_tab_id', uuid.uuid4().hex)
        for tab in self.project.get('tabs', []):
            tab.setdefault('id', uuid.uuid4().hex)

    def tab_view(self):
        return self.views.setdefault(self.tab_key(), fresh_view())

    def kept_view(self):
        """What is written into the file next to the steps."""
        out = {}
        for i in range(tab_count(self.project)):
            v = self.views.get(self.tab_key(i))
            if v is None:
                continue
            ids = {s['id'] for s in core.walk(tab_steps(self.project, i))}
            groups = set(em.groups_of(self.project, i))
            known = lambda k: k in ids or k[2:] in ids | groups
            out[self.tab_key(i)] = dict(
                open={k: o for k, o in v['open'].items() if k in ids}, closed=sorted(v['closed'] & groups), scroll=round(v['scroll']),
                zoom=v['zoom'], pan=v['pan'] and [round(n) for n in v['pan']], pos={k: list(q) for k, q in v['pos'].items() if known(k)},
                level=v['level'], lines=v['lines'], stack=v.get('stack', True), **({'make': v['make']} if v.get('make') else {}),
                **({'fitted': True} if v.get('fitted') and v['pan'] else {}), **({'shown': True} if i == self.active_tab else {}))
        return out

    def take_view(self):
        """Read the view kept in a project that was just opened."""
        kept = self.project.pop('editor_view', None)
        self.views = {k: read_view(v) for k, v in kept.items()} if isinstance(kept, dict) else {}
        self.name_tabs()
        shown = {k for k, v in kept.items() if isinstance(v, dict) and v.get('shown') is True} if isinstance(kept, dict) else ()
        self.active_tab = next((i for i in range(tab_count(self.project)) if self.tab_key(i) in shown), 0)     # opened where it was left

    # -- drawing --------------------------------------------------------------------------------
    def render(self):
        """Show the project as it is now, all of it at once. Cheap: only what is on screen."""
        with held(self):
            self.render_parts()

    def render_parts(self):
        entries = em.index(self.tab_steps)
        self.selected &= set(entries)
        if self.selected and self.in_nodes():
            self.selected = boxes.whole(self.tab_steps, self.selected)
        self.top_numbers = {s['id']: i for i, s in enumerate(self.tab_steps)}
        self.stage_numbers = {}
        for i, s in enumerate(self.tab_steps, 1):
            for q in core.walk([s]):
                self.stage_numbers[q['id']] = i
        if self.group_shown not in em.groups_of(self.project, self.active_tab):
            self.group_shown = None
        self.note_group()
        empty = not self.project['images'] and not any(tab_steps(self.project, i) for i in range(tab_count(self.project)))
        if not empty:
            self.at_start = False
        start = self.at_start and self.page is None and not self.runner
        if not start and self.page is None:
            self.fit_view()
        if start != bool(self.start_box.winfo_manager()) or not (start or self.body.winfo_manager()):
            (self.body if start else self.start_box).pack_forget()
            (self.start_box if start else self.body).pack(fill='both', expand=True)
        if start:
            from start_page import draw_start
            draw_start(self.start_box, self)
        else:
            for w in self.start_box.winfo_children():
                w.destroy()
            self.fit_panel()
            self.place_center()
            if self.page is None:
                self.view.refresh()
            else:
                self.page.refresh()
            (self.sidebar if self.side_shown else self.rail).refresh()
            self.inspector.refresh()
            self.paint_bar()
        self.show_works(start)
        self.to_paint.clear()
        self.update_header()
        if self.making is not None:
            self.after_idle(node_make.arrived, self, self.making)

    def place_center(self):
        p = t.px
        for w in (self.make_bar, self.list_head, self.kept_box, self.choose_bar, self.view_box, self.page_box):
            w.pack_forget()
        if self.page is not None:
            self.page_box.pack(fill='both', expand=True)
            return
        if self.making is not None:
            self.make_bar.pack(fill='x')
        if self.mode != 'flow':      # v68: the node view has its own line of tools
            self.list_head.pack(fill='x', padx=(p(24), p(18)), pady=(p(16), p(10)))
        self.view_box.pack(fill='both', expand=True, padx=p(12) if self.mode == 'list' else 0)
        self.place_kept()
        self.bar_shown = False
        self.paint_bar()

    def paint_bar(self):
        """The bar of several chosen steps."""
        n = len(self.selected)
        show = n > 1 and self.page is None and self.editable() and not self.chosen_box()
        if show:
            self.fit_chosen()
            self.chosen_label.configure(text=f'{n}개 선택')
        if show != getattr(self, 'bar_shown', False):
            self.bar_shown = show
            if show:
                self.choose_bar.pack(fill='x', padx=t.px(18) if self.mode == 'list' else 0, pady=(0, t.px(6)) if self.mode == 'list' else 0,
                                     before=self.view_box)
            else:
                self.choose_bar.pack_forget()

    def fit_chosen(self):
        """Inside an open box the chosen lines can be taken apart; groups are not known there."""
        inside = self.making is not None and self.making.opened
        group, first = self.chosen_buttons[0], self.chosen_buttons[1]
        for b, on in ((group, self.making is None), (self.apart_button, inside)):
            if on != bool(b.winfo_manager()):
                b.pack(side='left', padx=t.px(1), before=first) if on else b.pack_forget()

    def update_header(self):
        start = bool(self.start_box.winfo_manager())
        if start:
            self.file_button.pack_forget()
            self.saved_mark.configure(text='')
        else:
            self.file_button.pack(side='left', padx=(t.px(2), 0))
        if start:
            self.show_name()
        can = self.editable()
        for b in (self.run_button, self.preview_button, self.run_all):
            if start:
                b.pack_forget()
        on = 'normal' if can and any(s['enabled'] for s in self.tab_steps) else 'disabled'
        turns = not start and bool(self.runner) != bool(self.stop_button.winfo_manager())        # a run begins or ends
        with held(self) if turns else nullcontext():
            if not start:
                self.place_run_buttons()
            self.run_button.set(state=on)
            self.run_all.set(state='normal' if can else 'disabled')
            self.preview_button.set(state=on if self.page is None else 'normal', kind='on' if self.page_name() == 'preview' else 'plain')
            self.head_tab.set(text=self.tab_title(self.active_tab))
            self.update_head(can)
            self.fit_top()
        import run_scope
        self.make_bar.update_words(can)
        limit = self.project.get('run_scope') if self.making is None else None      # changed there it would be lost
        self.scope_button.set(text='움직일 곳: ' + run_scope.label(limit), state='normal' if can else 'disabled')
        if limit is None:
            self.scope_button.pack_forget()
        elif not self.scope_button.winfo_manager():
            self.scope_button.pack(side='right', before=self.mouse_button if self.mouse_button.winfo_manager() else self.window_button)
        self.window_button.set(text=settings_window.window_label(self), state='normal' if can else 'disabled')
        self.show_hotkeys()
        self.paint_dot()
        if self.look_waits and can:         # asked for while it ran
            self.look_waits = False
            self.after_idle(self.flip_look)

    def show_hotkeys(self):
        """Which keys run and stop, or that they do not work now."""
        on = self.hotkeys is not None
        self.hotkey_label.configure(text=f'{self.hotkey_name("run")} 실행    {self.hotkey_name("stop")} 정지' if on else '단축키 꺼짐',
                                    fg=t.MUTED if on else t.AMBER)

    def say(self, text, kind=''):
        """One line at the bottom. kind 'warn': something was refused."""
        self.status.configure(text=text)
        self.paint_dot(kind)

    def paint_dot(self, kind=''):
        color = (t.AMBER if kind == 'warn' or self.run_status == '일시정지' and self.runner else
                 t.RED if self.recorder or self.run_status == '오류' and not self.runner else t.ACCENT if self.runner or self.busy else t.INK)
        self.status.configure(fg=color)

    # -- the view of a work: 노드 매크로 across, every other work as a list -----------------------------
    def work_kind(self, index=None):
        """'keys', 'image' or 'nodes': what a work (the one shown) is made of."""
        index = self.active_tab if index is None else index
        options = self.project if index == 0 else self.project['tabs'][index - 1]
        if options.get('board'):
            return 'nodes'
        if self.making is not None:             # what was opened from a node stays what it is
            return self.making.kind
        made = (self.views.get(self.tab_key(index)) or {}).get('make')
        steps = list(core.walk(tab_steps(self.project, index)))
        seen = made != 'image' and any(s['kind'] in em.RECOGNISE or s['kind'] in ('combo', 'area', 'snap') for s in steps)
        if made == 'image' or seen:          # a keyboard macro that got a picture shows the pictures too
            return 'image'
        return 'keys' if steps or made == 'keys' else 'image'

    def make_kind(self, key, kind):
        """Remember what a work (its id) was begun as."""
        self.views.setdefault(key, fresh_view())['make'] = kind if kind in ('keys', 'image') else None

    def use_view(self, mode):
        if mode == 'flow' and self.flow_view is None:
            from row_view import RowView        # v68: the node view across
            self.flow_view = RowView(self.view_box, self)
        self.view.pack_forget()
        self.view = self.flow_view if mode == 'flow' else self.list_view
        if mode == 'flow':                  # above the nodes it is chosen where it can be seen (RowView.mouse_row)
            self.mouse_button.pack_forget()
        elif not self.mouse_button.winfo_manager():
            self.mouse_button.pack(side='right', before=self.window_button)
        self.view.pack(fill='both', expand=True)

    def fit_view(self):
        """Asked at every drawing: nobody chooses a view (12-24), the work does."""
        want = 'flow' if self.tab_options.get('board') else 'list'
        if want != self.mode:
            self.change_view(want)

    def change_view(self, mode):
        self.mode = self.settings['view'] = mode
        self.sides.pop('side', None)
        self.node_panel = False
        self.use_view(mode)
        self.close_help()
        self.layout(force=True)
        self.place_center()
        self.after_idle(self.show_place)

    def show_place(self):
        """After a change of view: the step that runs or is chosen, or the place seen last."""
        if self.page is not None or self.start_box.winfo_manager():
            return
        follow = self.runner and self.current and not self.tab_options.get('board')
        uid = self.current if follow else self.main_selected()
        if uid:
            self.view.reveal(uid, True)
        else:
            self.view.restore_scroll()

    # -- pages (condition, preview, capture) -------------------------------------------------------------
    def open_page(self, page):
        self.close_help()
        self.page = page
        self.at_start = False
        with held(self):
            page.pack(fill='both', expand=True)
            self.render()

    def page_name(self):
        return getattr(self.page, 'name', '')

    def leave_page(self, away=False):
        """False when the user stays with what is unfinished there.
        away: the work itself goes out of sight (closing, another work)."""
        if self.page is None:
            return True
        if not self.page.leave(away):
            return False
        self.close_page()
        return True

    def close_page(self):
        page, self.page = self.page, None
        if page is not None:
            with held(self):
                page.destroy()
                self.render()
            page = None
            self.after(400, gc.collect)     # its pictures of the screen go now, not some time later

    # -- tabs ------------------------------------------------------------------------------------------------
    def tab_title(self, index):
        return tab_name(self.project, index)

    def tab_switcher(self, anchor):
        kind = self.work_kind()
        rows = [(self.tab_title(i), lambda i=i: self.select_tab(i), True, i == self.active_tab)
                for i in range(tab_count(self.project)) if self.work_kind(i) == kind]
        rows += [None, ('새 작업 추가', lambda: self.add_tab(kind), self.editable() and tab_count(self.project) < MAX_TABS, False),
                 ('이름 바꾸기…', self.rename_tab, self.editable(), False),
                 ('이 작업 삭제', self.remove_tab, self.editable() and tab_count(self.project) > 1, False)]
        open_editor_menu(self, anchor, rows)

    # -- pictures ------------------------------------------------------------------------------------------------
    def small(self, uid):
        """A registered picture, small, without its removed background."""
        asset = self.project['images'].get(uid)
        if not asset:
            return None
        key = ('small', hash(asset['data']), hash(asset.get('mask')), hash(asset.get('alpha')))
        if key not in self.preview_cache:
            if len(self.preview_cache) > 400:
                self.preview_cache.clear()
            try:
                im = core.decode_image(asset['data']).convert('RGBA')
                cut = asset.get('mask') or asset.get('alpha')
                if cut:
                    im.putalpha(core.decode_mask(cut).convert('L').resize(im.size))
                if max(im.size) > 480:
                    im.thumbnail((480, 480), Image.Resampling.LANCZOS)
                self.preview_cache[key] = im
            except Exception:
                self.preview_cache[key] = None
        return self.preview_cache[key] and (key, self.preview_cache[key])

    def thumb(self, uid, size, grow=1.):
        """PhotoImage of a registered picture in a box of logical size."""
        found = self.small(uid)
        if found is None:
            return None
        key, im = found
        w, h = max(2, t.px(size[0])), max(2, t.px(size[1]))

        def make():
            k = min(w / im.width, h / im.height, grow * t.SCALE[0])
            n = max(1, round(im.width * k)), max(1, round(im.height * k))
            return im.resize(n, Image.Resampling.LANCZOS if k < 1 else Image.Resampling.BICUBIC)
        return t.PICTURES.get((key, w, h, grow), make)

    def path_thumb(self, s, size):
        events = s['events']
        last = events[-1] if events else {}
        w, h = max(8, t.px(size[0])), max(8, t.px(size[1]))
        key = ('path', s['id'], len(events), last.get('x'), last.get('y'), w, h)
        return t.PICTURES.get(key, lambda: path_group.preview(s, (w, h)) or Image.new('RGB', (w, h), t.PICTURE_BG))

    def thumbnail(self, data, key, size=(58, 42)):
        """PhotoImage of any stored picture in a box of real pixels."""
        def make():
            im = core.decode_image(data)
            im.thumbnail(size)
            return im
        try:
            return t.PICTURES.get(('stored', hash(data), size), make)
        except Exception:
            return None

    # -- run state on screen ------------------------------------------------------------------------------------------
    def set_state(self, uid, state, label):
        before = self.states.get(uid)
        self.states[uid] = (state, label)
        if before != (state, label):
            self.to_paint.add(uid)

    def light_up(self, uid, word):
        """Its picture was found, or its key was sent: the step lights up for a
        moment (12-25). A step takes a few ms; without this nobody sees which."""
        self.lit[uid] = time.monotonic() + LIT_TIME
        self.set_state(uid, 'lit', word)

    def found_step(self, uid):
        """A picture was found: what was lit before it in its work (its node, where
        nodes run side by side) is over, so the light shows where the work is."""
        home = self.home_of(uid)
        for other in [u for u in self.lit if u != uid and self.home_of(u) == home]:
            self.lit[other] = 0.
        self.lights_out()
        self.light_up(uid, '찾음')
        self.follow(uid)

    def follow(self, uid):
        """The view goes along with the run: the list step by step, the node view page by page. Watched cards of a list do not move it."""
        if self.state() != 'normal' or self.page is not None:
            return
        if self.mode == 'flow':
            self.view.follow(uid)
        elif not self.tab_options.get('board') and self.current == uid and getattr(self.runner, 'tab_index', None) == self.active_tab:
            self.view.reveal(uid)

    def home_of(self, uid):
        """(work, its node or None) a step belongs to."""
        for n in range(tab_count(self.project)):
            for top in tab_steps(self.project, n):
                if any(s['id'] == uid for s in core.walk([top])):
                    options = self.project if n == 0 else self.project['tabs'][n - 1]
                    return n, top['id'] if options.get('board') else None
        return None

    def step_over(self, uid):
        """The step is done: at once, or when its light goes out."""
        if self.states.get(uid, ('',))[0] == 'lit':
            return
        found = self.step_of(uid)
        if found and found[1]['kind'] in LIT_INPUTS:
            self.light_up(uid, '입력함')
        else:
            self.set_state(uid, 'done', '완료')

    def nothing_runs(self, broken_off):
        """The run is over: no step may still say that it runs. The nodes of a
        watched board run without being the current step (12-25)."""
        for uid in [u for u, state in self.states.items() if state[0] in ('running', 'paused')]:
            if broken_off:
                self.set_state(uid, 'stopped', '정지됨')
            else:
                del self.states[uid]
                self.to_paint.add(uid)

    def lights_out(self):
        now = time.monotonic()
        for uid in [u for u, until in self.lit.items() if until <= now]:
            del self.lit[uid]
            if self.states.get(uid, ('',))[0] == 'lit':
                self.set_state(uid, 'done', '완료')

    def flush_paint(self):
        """Once per timer tick, only when the window can be seen."""
        if self.lit:
            self.lights_out()
        if self.state() == 'withdrawn' or not (self.to_paint or self.record_dirty):
            return
        if self.state() == 'iconic':
            return
        if self.page is None and not self.start_box.winfo_manager():
            for uid in self.to_paint:
                self.view.paint(uid)
        if self.to_paint or self.record_dirty:
            self.inspector.run_changed()
        self.to_paint.clear()
        self.record_dirty = False

    def keep_record(self, kind, uid, text=''):
        """A line of what the run did: 'done', 'wait', 'hold', 'error', 'stopped'."""
        found = self.step_of(uid) if uid else None
        name = self.caption(found[1])[0] if found else ''
        line = (kind, time.strftime('%H:%M:%S'), uid, name + (' · ' + text if text and name else text))
        if self.run_log and self.run_log[-1][0] == line[0] and self.run_log[-1][2:] == line[2:]:
            self.run_log[-1] = line
        else:
            self.run_log.append(line)
            del self.run_log[:-200]
        self.record_dirty = True

    def show_recorded(self, uid):
        found = self.step_of(uid)
        if found and self.page is None:
            self.go_to(found[0], uid)

    # -- pointer and keys ------------------------------------------------------------------------------------------------
    def wheel(self, event):
        """The part under the pointer scrolls."""
        w = self.winfo_containing(event.x_root, event.y_root)
        while w is not None:
            if callable(getattr(w, 'wheel', None)) and w is not self:
                w.wheel(event)
                return 'break'
            w = getattr(w, 'master', None)
        return None

    def bind_keys(self):
        """Shortcuts of the window. A text field keeps its own keys; under
        the help nothing is done; a page has no steps to copy or delete."""
        def bind(key, fn, typing=False):
            def call(event):
                if not typing and isinstance(event.widget, (tk.Entry, tk.Text)):
                    return None
                if self.help_layer is not None and key not in ('F1', 'Escape'):
                    return 'break'
                if self.page is not None and not typing and key != 'Escape':
                    own = getattr(self.page, {'Control-z': 'undo', 'Control-y': 'redo'}.get(key, ''), None)
                    if own:
                        own()
                    return 'break'
                fn()
                return 'break'
            self.bind(f'<{key}>', call)
        bind('Control-s', self.save, True)
        bind('Control-Shift-S', lambda: self.save(True), True)   # P0-05: save under another name
        bind('Control-o', self.open, True)
        bind('Control-f', self.find_step, True)
        bind('F1', self.toggle_help, True)
        for key, fn in (('Control-z', self.undo), ('Control-y', self.redo), ('Control-v', self.paste), ('Control-c', self.copy_steps),
                        ('Control-x', lambda: self.copy_steps(True)), ('Control-d', self.duplicate_steps),
                        ('Control-a', self.select_all), ('Control-g', self.group_selected), ('Delete', self.delete),
                        ('Escape', self.escape)):
            bind(key, fn)

    def escape(self):
        if self.help_layer is not None:
            self.close_help()
        elif self.page is not None:
            self.leave_page()
        elif len(self.selected) > 1 and not self.chosen_box():
            self.select([])
        elif self.making is not None:
            node_make.back(self)

    # -- help --------------------------------------------------------------------------------------------------------------
    help_layer = None
    coach = None                        # '따라 하기' while it is on

    def start_coach(self):
        from coach import Coach
        if self.coach is None:
            self.coach = Coach(self)

    def toggle_help(self, part=''):
        """part 'panel': only the settings of the chosen step (its own 도움말)."""
        if self.help_layer is not None:
            self.close_help()
            return
        from help_overlay import HelpLayer
        self.help_layer = HelpLayer(self, part)

    def close_help(self):
        layer, self.help_layer = self.help_layer, None
        if layer is not None:
            layer.close()
