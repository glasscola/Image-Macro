"""The line above the step list (mixed into App): the work's name, how often and
how fast it runs, undo and redo, and '단계 추가'. One line; what has no room goes
to a second one, never out of the window.

Under it stands a line with the settings of a work that are not usual any more
and have no place of their own (the whole work's search range, its place among
works that act at once, kept presets): shown only for a work that has them, so
that nothing hidden has an effect."""
import tkinter as tk

import core
import editor_model as em
import repeat_panel
import search_scope
import ui_theme as t
from macro_tabs import tab_name

MANY = 20                   # more steps than this: finding and folding are offered
NAME = 32                   # letters in a work's name (macro_tabs.validate_tabs)
SPEED_TIP = '정해 둔 기다리는 시간만 바뀌어요. 이미지 찾기와 누르고 있기는 그대로예요'

UNDO_TIP, REDO_TIP = '방금 한 편집 되돌리기 (Ctrl+Z)', '되돌린 편집 다시 하기 (Ctrl+Y)'


def speed_words(v):
    return f'{v:g}배속'


class ListHead:
    # -- building ----------------------------------------------------------------------
    def build_head(self):
        head = self.list_head = tk.Frame(self.center, bg=t.WHITE)
        self.head_top, self.head_sub = tk.Frame(head, bg=t.WHITE), tk.Frame(head, bg=t.WHITE)
        self.head_top.pack(fill='x')
        self.head_tab = t.Btn(head, '', lambda: self.tab_switcher(self.head_tab), kind='select', height=36, size=14, tip='작업 바꾸기')
        self.head_title = tk.Label(head, bg=t.WHITE, fg=t.INK, font=t.font(20, True), cursor='xterm')
        self.head_title.bind('<Double-1>', lambda _: self.name_here(self.head_title))
        t.Tip(self.head_title, '두 번 누르면 이름을 바꿔요')
        self.cycle_button = t.Btn(head, '', lambda: repeat_panel.open_repeat(self), 'select',
                                  height=34, size=14, pad=10, tip='이 작업을 몇 번 반복할지')
        self.speed_button = t.Btn(head, '', lambda: self.popup_menu(self.speed_button, self.speed_entries()), 'select',
                                  height=34, size=14, pad=10, tip=SPEED_TIP)
        look = dict(kind='row', height=34, size=14, pad=8)
        self.search_field = t.Field(head, width=14, hint='단계 찾기', on_key=self.search, size=14)
        self.search_field.entry.bind('<Escape>', lambda _: (self.toggle_search(False), 'break')[1])
        self.search_button = t.Btn(head, '찾기', self.toggle_search, tip='단계 찾기 (Ctrl+F)', **look)
        self.fold_button = t.Btn(head, '모두 접기', self.fold_all, **look)
        self.undo_button = t.Btn(head, '실행 취소', self.undo, icon='undo', tip=UNDO_TIP, **look)
        self.redo_button = t.Btn(head, '다시 실행', self.redo, icon='redo', tip=REDO_TIP, **look)
        self.record_button = t.Btn(head, '녹화 끝내기', self.end_record, 'danger', height=38, size=15)
        self.add_step_button = t.Btn(head, '단계 추가', lambda: self.add_menu(button=self.add_step_button), 'plain', height=38, size=15, pad=13)
        self.head_places, self.searching = None, False
        self.kept_box, self.kept_shown = tk.Frame(self.center, bg=t.WHITE), None

    # -- what is shown -------------------------------------------------------------------
    def foldable(self):
        """What can be closed: groups, and steps with steps in them."""
        return (list(em.groups_of(self.project, self.active_tab)),
                [s for s in core.walk(self.tab_steps) if s['kind'] in em.CONTAINERS and (s['children'] or s['otherwise'])])

    def anything_open(self):
        groups, holders = self.foldable()
        closed = self.tab_view()['closed']
        return any(g not in closed for g in groups) or any(self.list_view.opened(s) for s in holders)

    def fold_all(self):
        """Everything closed, or everything open when it already is."""
        if not self.inspector.commit():
            return
        fold, view = self.anything_open(), self.tab_view()
        groups, holders = self.foldable()
        view['closed'] = set(groups) if fold else set()
        view['open'] = dict(view['open'], **{s['id']: not fold for s in holders})
        self.render()

    def head_parts(self):
        """{place in the line: its buttons}, from what the work is now."""
        many = sum(1 for _ in core.walk(self.tab_steps)) > MANY
        find = [self.search_field] if self.searching else []
        find += [self.search_button] if many or self.searching else []
        find += [self.fold_button] if many and any(self.foldable()) else []
        # A macro made for a node runs as often and as fast as the node does.
        return dict(run=[] if self.making else [self.cycle_button, self.speed_button], find=find, undo=[self.undo_button, self.redo_button])

    def fit_head(self):
        """In the room there is: the name gets shorter first, then the run
        buttons go to the second line, then finding, then undo and redo."""
        if not self.list_head.winfo_manager():
            return
        p = t.px
        whole = self.width_now() * t.SCALE[0] - p(self.side_width()) - p(self.panel_width()) - p(60)
        tab = not self.side_shown and self.making is None           # the name is a menu of the works while the left side is folded
        name, title = self.head_tab if tab else self.head_title, self.tab_title(self.active_tab)
        parts = self.head_parts()
        wide = {key: sum(w.winfo_reqwidth() + p(6) for w in row) for key, row in parts.items()}
        fixed = [self.add_step_button] + ([self.record_button] if self.recorder else [])
        always = sum(w.winfo_reqwidth() + p(6) for w in fixed) + p(16)
        for letters, low in ((18, ()), (9, ()), (18, ('run',)), (9, ('run',)), (9, ('run', 'find')), (9, ('run', 'find', 'undo')),
                             (5, ('run', 'find', 'undo'))):
            short = title if len(title) <= letters else title[:letters - 1] + '…'
            (name.set if tab else name.configure)(text=short)
            if name.winfo_reqwidth() + always + sum(w for key, w in wide.items() if key not in low) <= whole:
                break
        places = tab, low, tuple(map(str, (*parts['run'], *parts['find'], *parts['undo'], *fixed)))
        if places == self.head_places:
            return
        self.head_places = places
        for w in self.list_head.winfo_children():
            if w not in (self.head_top, self.head_sub):
                w.pack_forget()
        name.pack(in_=self.head_top, side='left', padx=(0, p(14)))
        for w in fixed:
            w.pack(in_=self.head_top, side='right', padx=(p(6), 0))
        for key in ('undo', 'find'):
            for w in reversed(parts[key]):
                w.pack(in_=self.head_sub if key in low else self.head_top, side='right', padx=(p(6), 0))
        for w in parts['run']:
            w.pack(in_=self.head_sub if 'run' in low else self.head_top, side='left', padx=(0, p(6)))
        self.head_sub.pack(fill='x', pady=(p(6), 0)) if low else self.head_sub.pack_forget()

    def update_head(self, can):
        """Words and states of the line (update_header)."""
        self.cycle_button.set(text=self.repeat_words(), state='normal' if can else 'disabled')
        live = can or self.runner is not None        # F11: the speed also while it runs
        self.speed_button.set(text=speed_words(self.project.get('run_speed', 1.)), state='normal' if live else 'disabled')
        self.undo_button.set(state='normal' if can and self.undo_items else 'disabled')
        self.redo_button.set(state='normal' if can and self.redo_items else 'disabled')
        self.add_step_button.set(state='normal' if can and self.page is None else 'disabled')
        self.search_button.set(kind='on' if self.searching else 'row')
        self.fold_button.set(text='모두 접기' if self.anything_open() else '모두 펼치기')
        if self.recorder:
            self.record_button.set(text=f'녹화 끝내기 {self.hotkey_name("record_end")}')
        if self.mode == 'flow' and self.flow_view is not None:
            self.flow_view.paint_speed()             # its own line has the speed too
        self.show_kept(can)
        self.fit_head()

    # -- how often, how fast -----------------------------------------------------------------
    def repeat_words(self):
        return repeat_panel.words(self.tab_options.get('workflow_repeats', 1), self.tab_options.get('repeat_on_reappear'))

    def speed_entries(self):
        now = self.project.get('run_speed', 1.)
        return [(speed_words(v) + (' (기본)' if v == 1 else ''), lambda v=v: self.set_speed(v), True, v == now) for v in core.SPEEDS]

    def set_speed(self, v):
        if self.runner is None:
            if v != self.project.get('run_speed', 1.):      # (1배속 again was a change: it was not written down before)
                self.edit(lambda: self.project.__setitem__('run_speed', v))
            return
        # F11: while it runs, the engine's own set_speed: the next wait uses it,
        # a wait already begun and holds, limits stay as they are.
        self.runner.set_speed(v)
        self.project['run_speed'] = v
        self.dirty = True           # shown as the work's own speed: kept as such too (T133)
        self.autosave_wait.touch()
        self.say(f'{speed_words(v)} · 다음 기다림부터')
        self.update_header()

    # -- the name, changed where it stands ---------------------------------------------------
    def name_here(self, over):
        """A field over the shown work's name (the heading, or its line at the
        left). Return or leaving it keeps the name, Esc does not."""
        if not self.editable() or self.making is not None:
            return 'break'
        old = tab_name(self.project, self.active_tab)
        field = t.Field(over.master, old, 10, size=15)
        field.place(in_=over, x=0, rely=.5, anchor='w', width=max(over.winfo_width(), t.px(230)), height=t.px(38))
        field.lift()
        done = []

        def end(keep):
            if done:
                return 'break'
            done.append(True)
            name = field.var.get().strip()[:NAME]
            field.destroy()
            if keep and name and name != old and self.editable():
                self.edit(lambda: self.tab_options.update({'name' if self.active_tab else 'first_tab_name': name}))
            return 'break'
        field.entry.bind('<Return>', lambda _: end(True))
        field.entry.bind('<Escape>', lambda _: end(False))
        field.entry.bind('<FocusOut>', lambda _: end(True), add='+')
        field.entry.select_range(0, 'end')
        field.entry.focus_set()
        return 'break'

    # -- finding steps -------------------------------------------------------------------------
    def toggle_search(self, on=None):
        self.searching = not self.searching if on is None else on
        self.search_button.set(kind='on' if self.searching else 'row')
        self.fit_head()
        if self.searching:
            self.search_field.entry.focus_set()
        else:
            self.search_field.var.set('')
            self.list_view.canvas.focus_set()

    def find_step(self):
        """Ctrl+F."""
        if self.page is None and not self.start_box.winfo_manager():
            self.flow_view.toggle_find(True) if self.mode == 'flow' else self.toggle_search(True)

    def search(self, text):
        self.list_view.filter = text.strip().lower()
        self.list_view.refresh()

    # -- settings of this work that are not usual ------------------------------------------------
    def kept_settings(self):
        """[(words, menu lines)] of what has no button of its own any more."""
        out, options = [], self.tab_options
        scope = options.get('search_scope') or {}
        if scope.get('kind') in ('monitor', 'window', 'rect'):
            name = {'monitor': lambda: search_scope.monitor_name(scope.get('monitor')), 'window': lambda: '창 안',
                    'rect': lambda: '그린 곳'}[scope['kind']]()
            out.append((f'이미지를 찾을 곳: {name}', lambda: self.scope_entries([], tab=True)))
        first = options.get('input_priority', 5)
        if first != 5:
            names = {1: '1 (가장 먼저)', 5: '5 (기본)', 9: '9 (나중)'}
            out.append((f'입력 순서: {names.get(first, first)}', lambda: [
                (names.get(v, str(v)), lambda v=v: self.save_priority(v), True, v == first) for v in range(1, 10)]))
        presets = self.project.get('presets') or []
        if presets:
            out.append((f'저장해 둔 설정 {len(presets)}개', self.preset_entries))
        return out

    def show_kept(self, can):
        rows = self.kept_settings() if self.page is None else []
        now = tuple(words for words, _ in rows), can
        if now == self.kept_shown:
            return
        self.kept_shown = now
        for w in self.kept_box.winfo_children():
            w.destroy()
        if not rows:
            self.kept_box.pack_forget()
            return
        p = t.px
        for words, entries in rows:
            b = t.Btn(self.kept_box, words, None, 'select', height=32, size=13, pad=10, state='normal' if can else 'disabled',
                      tip='이 작업에 정해 둔 값이에요. 눌러서 바꾸거나 없애요')
            b.configure(command=lambda b=b, entries=entries: self.popup_menu(b, entries()))
            b.pack(side='left', padx=(0, p(6)))
        self.place_kept()

    def place_kept(self):
        """Above the view, in a list and in a work of nodes alike (place_center)."""
        if self.kept_box.winfo_children() and self.page is None and self.view_box.winfo_manager():
            self.kept_box.pack(fill='x', padx=(t.px(24), t.px(18)), pady=t.px(6), before=self.view_box)
