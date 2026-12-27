"""Editing one image combination condition in the window (screen 03).

A condition that is already a step is changed at once, through App.edit, as
long as it is valid; a draft that cannot run yet stays here with the reason.
A new condition becomes a step with 조건 추가."""
import copy
import tkinter as tk

import combo
import core
import editor_model as em
import fit_row
import message_box as messagebox
import search_scope
import tiles
import ui_theme as t
import window_scope
from words import after

STATES = (('on', '있음'), ('off', '없음'), ('any', '무시'))
MATCHES = (('all', '모두 만족하면'), ('any', '하나라도 만족하면'), ('count', 'N개 이상 만족하면'))
TIMINGS = (('now', '지금 화면에서'), ('hold', '일정 시간 유지되면'), ('sequence', '차례로 나타나면'))
SEEN = {'visible': ('있음', 'GREEN'), 'absent': ('없음', 'MUTED'), 'hold': ('확인 못함', 'AMBER'), 'wait': ('확인 중', 'ACCENT')}
FIELDS = ('conditions', 'match', 'min_count', 'timing', 'hold_seconds', 'within')
SCOPE = ('roi', 'roi_rel', 'monitor', 'scope_auto', 'window_scope', 'scope_explicit', 'window')
VERDICTS = {'true': ('맞음', 'GREEN', '지금 화면은 조건에 맞아요. 입력은 보내지 않았어요.'),
            'false': ('안 맞음', 'MUTED', '지금 화면은 조건에 맞지 않아요.'),
            'hold': ('확인 못함', 'AMBER', '지금 화면에서는 맞는지 확실하지 않아요.'),
            'narrow': ('확인 못함', 'AMBER', '화면이 복잡해 이미지가 없는지 끝까지 확인하지 못했어요. 찾을 범위를 이미지가 나오는 곳으로 좁혀 주세요.'),
            'wait': ('확인 중', 'ACCENT', '')}


def words(draft):
    """'1, 3, 5가 보이고 2, 4가 없을 때' by row number, or '' when the
    condition needs its full sentence."""
    rows = draft['conditions']
    if draft.get('timing', 'now') == 'sequence' or any(combo.is_group(c) for c in rows):
        return ''
    on = [str(n) for n, c in enumerate(rows, 1) if c['state'] == 'on']
    off = [str(n) for n, c in enumerate(rows, 1) if c['state'] == 'off']
    if not on and not off:
        return ''
    match = draft.get('match', 'all')
    a = f'{", ".join(on)}{after(on[-1], "이", "가")} ' if on else ''
    b = f'{", ".join(off)}{after(off[-1], "이", "가")} ' if off else ''
    if match == 'all':
        text = f'{a}보이고 {b}없을 때' if on and off else f'{a}보일 때' if on else f'{b}없을 때'
    else:
        text = (' 또는 ' if match == 'any' else ' · ').join(x for x in (a and a + '있음', b and b + '없음') if x)
        text += ' 중 하나라도' if match == 'any' else f' 중 {draft.get("min_count", 1)}개 이상'
    if draft.get('timing') == 'hold':
        text += f' · {draft.get("hold_seconds", 1.):g}초 동안'
    return text


def captured_in(taken):
    """The window a capture lies wholly in, or None."""
    window, around, rect = ((taken or {}).get(k) for k in ('window', 'window_rect', 'rect'))
    if not (window and around and rect):
        return None
    (x, y, w, h), (a, b, c, d) = rect, around
    return copy.deepcopy(window) if a <= x and b <= y and x + w <= a + c and y + h <= b + d else None


def same_window(window, taken):
    """Is the window kept so far, beyond doubt, the one this was captured in?"""
    found = window_scope.sure(window)
    return bool(found and found[0] == taken.get('handle'))


class ConditionPage(tk.Frame):
    name = 'condition'

    def __init__(self, parent, app, at=None, replace=None, preset=None, end_of=None):
        super().__init__(parent, bg=t.WHITE)
        self.app = app
        self.uid = replace['id'] if replace else None
        # P0-02: the same page edits a repeat's end condition (loop['end_group']).
        self.end_of = end_of
        self.where = app.address(at[0]) if at else None
        self.pos = at[1] if at else 0
        self.seen, self.verdict, self.row, self.reason = {}, None, None, ''
        self.last_check = self.short = None         # short: drawn for little room
        self.range_chosen = False       # 찾을 범위 was chosen here: a picture does not change it
        self.before, self.later, self.shown = [], [], None      # what is not in the work yet has its own 실행 취소
        self.draft = self.read(replace or self.end_step() or core.step('combo'))
        if not replace and not end_of:
            self.draft['conditions'] = copy.deepcopy(preset or [])
            app.default_scope(self.draft)
        self.shown = copy.deepcopy(self.draft)
        p = t.px
        head = tk.Frame(self, bg=t.WHITE)
        head.pack(fill='x', padx=p(22), pady=(p(16), p(8)))
        tk.Label(head, text='반복을 끝낼 조건' if end_of else '이미지 조건', bg=t.WHITE, fg=t.INK, font=t.font(19, True)).pack(side='left')
        self.match = t.Btn(head, '', None, kind='select', width=178, height=36, size=14, anchor='w')
        self.match.configure(command=lambda: app.popup_menu(self.match, [
            (text, lambda k=key: self.set_match(k), self.draft['timing'] != 'sequence' or key == 'all', self.draft['match'] == key)
            for key, text in MATCHES]))
        self.match.pack(side='left', padx=(p(16), 0))
        self.head, self.least = head, tk.Frame(self, bg=t.WHITE)      # beside the choice, or below it where there is no room
        self.fewer = t.Btn(self.least, '줄이기', lambda: self.set_least(-1), 'ghost', height=34, size=14, pad=8)
        self.fewer.pack(side='left')
        self.count_note = tk.Label(self.least, bg=t.WHITE, fg=t.INK, font=t.font(14))
        self.count_note.pack(side='left')
        self.greater = t.Btn(self.least, '늘리기', lambda: self.set_least(1), 'ghost', height=34, size=14, pad=8)
        self.greater.pack(side='left')
        self.close = t.Btn(head, '닫기', self.done, 'plain', height=36, size=14)
        self.close.pack(side='right')
        self.foot = tk.Frame(self, bg=t.WHITE)
        self.foot.pack(side='bottom', fill='x', padx=p(22), pady=(p(6), p(16)))
        self.list = t.Scroll(self)
        self.list.pack(fill='both', expand=True, padx=(p(22), p(12)))
        self.list.canvas.bind('<Configure>', lambda _: self.refit(), add='+')

    @staticmethod
    def read(step):
        out = {k: copy.deepcopy(step.get(k)) for k in SCOPE}
        out.update(id=step['id'], kind='combo', image='', conditions=copy.deepcopy(step.get('conditions') or []),
                   match=step.get('match', 'all'), min_count=step.get('min_count', 1), timing=step.get('timing', 'now'),
                   hold_seconds=step.get('hold_seconds', 1.), within=step.get('within', 10.))
        return out

    # -- the draft ------------------------------------------------------------------------------
    def fields(self):
        """What the step stores: of the newer settings only those in use."""
        d = self.draft
        out = {k: copy.deepcopy(d[k]) for k in SCOPE}
        out['conditions'] = copy.deepcopy(d['conditions'])
        for key, used in (('match', d['match'] != 'all'), ('min_count', d['match'] == 'count'), ('timing', d['timing'] != 'now'),
                          ('hold_seconds', d['timing'] == 'hold'), ('within', d['timing'] == 'sequence')):
            if used:
                out[key] = d[key]
        return out

    def wrong(self):
        try:
            combo.validate_step(self.draft, self.app.project['images'])
        except ValueError as error:
            return str(error)
        return ''

    def put(self, step, fields):
        for key in FIELDS[1:]:
            step.pop(key, None)
        step.update(copy.deepcopy(fields))
        step['name'] = ('조건 · ' + ', '.join(self.app.image_name(c['image'])[:8] + (' 있음' if c['state'] == 'on' else ' 없음')
                                            for c in combo.leaves(fields['conditions']) if c['state'] != 'any'))[:60]

    def changed(self):
        """After any change of the draft: into the step when it is valid."""
        self.verdict, self.seen = None, {}
        if not self.uid and not self.end_of and self.draft != self.shown:
            self.before.append(self.shown)
            self.later.clear()
            self.shown = copy.deepcopy(self.draft)
        n = len(combo.effective(self.draft['conditions']))
        if self.draft['match'] == 'count':
            self.draft['min_count'] = max(1, min(max(1, n), self.draft['min_count']))
        self.reason = self.wrong() if self.draft['conditions'] or self.uid or self.end_of else ''
        if self.end_of and not self.reason:
            fields = self.fields()
            loop = self.app.step_of(self.end_of)
            if loop and loop[1].get('end_group') != fields and self.app.edit(lambda: self.app.step_of(self.end_of)[1].update(end_group=fields)):
                return
        if self.uid and not self.reason:
            step = self.app.step_of(self.uid)[1]
            if self.read(step) != self.draft:
                fields = self.fields()
                if self.app.edit(lambda: self.put(self.app.step_of(self.uid)[1], fields)):
                    return                     # drawn by render() -> refresh()
                self.draft = self.read(self.app.step_of(self.uid)[1])
        self.draw()
        self.app.inspector.refresh()

    def undo(self):
        self.back(self.before, self.later, self.app.undo)

    def redo(self):
        self.back(self.later, self.before, self.app.redo)

    def back(self, source, other, in_work):
        """Ctrl+Z and Ctrl+Y did nothing here (12-27)."""
        if self.uid or self.end_of:
            if self.reason:                    # never went into the work: that is what goes first
                self.throw()
            else:
                in_work()
        elif source:
            other.append(self.shown)
            self.shown = source.pop()
            self.draft = copy.deepcopy(self.shown)
            self.verdict, self.seen = None, {}
            self.reason = self.wrong() if self.draft['conditions'] else ''
            self.draw()
            self.app.inspector.refresh()

    def set(self, **values):
        self.draft.update(values)
        self.changed()

    def set_match(self, key):
        n = len(combo.effective(self.draft['conditions']))
        self.set(match=key, min_count=self.draft['min_count'] if self.draft['match'] == 'count' else max(1, (n + 1) // 2))

    def set_least(self, d):
        self.set(min_count=max(1, self.draft['min_count'] + d))

    def set_timing(self, key):
        if key == 'sequence':
            if any(combo.is_group(c) for c in self.draft['conditions']):
                self.app.refuse('차례 조건에는 조건 그룹을 넣을 수 없어요. 그룹을 먼저 푸세요.')
                return
            self.draft['match'] = 'all'
        self.set(timing=key)

    def range_for(self, taken):
        """12-27: a condition looks in the window all its pictures were captured
        in (about four times as fast for '없음'), and everywhere as soon as
        one is from elsewhere. taken: the capture (app.last_selection), None for
        a file or the library. True: the range became the whole screen again."""
        d, chosen = self.draft, self.app.tab_options.get('search_scope')
        kind, empty = search_scope.mode(d), not any(True for _ in combo.leaves(d['conditions']))
        if kind not in ('all', 'window') or kind == 'all' and (
                not empty or self.range_chosen or isinstance(chosen, dict) and chosen.get('kind') != 'window'):
            return False
        window = captured_in(taken)
        if empty:
            d['window'] = window
        elif window is None or not same_window(d['window'], taken):
            d['window'] = None
        search_scope.apply(d, 'window' if d['window'] else 'all')
        return kind == 'window' and not d['window'] and not empty

    def add_image(self, uid, into=None, taken=None):
        rows = self.draft['conditions'] if into is None else into['conditions']
        if uid in {c.get('image') for c in rows}:
            self.app.refuse('이미 이 조건에 있는 이미지예요.')
        elif len(rows) >= combo.MAX_CONDITIONS:
            self.app.refuse(f'한 조건에는 {combo.MAX_CONDITIONS}개까지 넣을 수 있어요.')
        else:
            wider = self.range_for(taken)
            rows.append(dict(image=uid, state='on'))
            self.row = uid
            self.changed()
            if wider:
                self.app.say('다른 곳의 이미지가 들어와서 찾을 범위를 전체 화면으로 바꿨어요.')

    def pick(self, anchor, into=None):
        app = self.app
        rows = [('이미지 캡처', '화면에서 볼 부분을 둘러싸요', 'capture', lambda: self.capture(into)),
                ('이미지 파일 열기', '저장해 둔 그림을 불러와요', 'file', lambda: self.files(into))]
        if app.has_pictures():
            rows.insert(0, ('저장된 이미지', '작업이나 라이브러리에서 골라요', 'library',
                            lambda: app.library_pick('조건에 넣을 이미지', lambda u: self.add_image(u, into))))
        tiles.open_tiles(app, [('조건에서 볼 이미지', rows)], anchor=anchor)

    def capture(self, into):
        from screen_ui import select_screen

        def picked(image, roi):
            made, taken = [], getattr(self.app, 'last_selection', None)
            name = self.app.name_of(image, f'이미지 {len(em.library(self.app.project)) + 1}')
            if self.app.edit(lambda: made.append(self.app.asset(image, name, roi))):
                self.add_image(made[0], into, taken)
        select_screen(self.app, 'image', picked)

    def files(self, into):
        old = set(self.app.project['images'])
        self.app.register_images_only()
        for uid in [u for u in self.app.project['images'] if u not in old]:
            self.add_image(uid, into)

    def add_group(self):
        if self.draft['timing'] == 'sequence':
            self.app.refuse('차례 조건에는 조건 그룹을 넣을 수 없어요.')
            return
        self.draft['conditions'].append(dict(group=True, match='any', conditions=[]))
        self.changed()

    def row_menu(self, anchor, rows, c):
        n = next(i for i, q in enumerate(rows) if q is c)
        top = self.draft['conditions']

        def move(d):
            rows[n], rows[n + d] = rows[n + d], rows[n]
            self.changed()

        def take(to):
            del rows[n]
            to.append(c)
            self.changed()

        def open_up():
            rows[n:n + 1] = c['conditions']
            self.changed()

        def drop():
            del rows[n]
            self.changed()
        entries = [('위로', lambda: move(-1), n > 0, False), ('아래로', lambda: move(1), n < len(rows) - 1, False)]
        if combo.is_group(c):
            entries.append(('그룹 풀기', open_up, True, False))
        else:
            for i, g in enumerate(top, 1):
                if combo.is_group(g) and g['conditions'] is not rows:
                    entries.append((f'{i}번 그룹으로 옮기기', lambda g=g: take(g['conditions']), True, False))
            if rows is not top:
                entries.append(('그룹에서 빼기', lambda: take(top), True, False))
        self.app.popup_menu(anchor, entries + [('빼기', drop, True, False)])

    # -- drawing --------------------------------------------------------------------------------------
    def draw(self):
        app, p, d = self.app, t.px, self.draft
        state = 'normal' if app.editable() else 'disabled'
        self.short = self.room_short()
        self.match.set(text='차례로 모두' if d['timing'] == 'sequence' else dict(MATCHES)[d['match']], state=state)
        if d['match'] == 'count':
            self.count_note.configure(text=f'{d["min_count"]}개 이상')
            self.fewer.set(state='normal' if d['min_count'] > 1 else 'disabled')        # pale at its end (12-27: pressed, nothing happened)
            self.greater.set(state='normal' if d['min_count'] < len(combo.effective(d['conditions'])) else 'disabled')
            self.least.pack(**(dict(after=self.head, side='top', anchor='w', padx=p(22), pady=(0, p(6))) if self.short else
                               dict(in_=self.head, side='left', padx=p(8), pady=0)))
            self.least.lift()
        else:
            self.least.pack_forget()
        body = self.list.body
        where = self.list.canvas.yview()[0]
        for w in body.winfo_children():
            w.destroy()
        for n, c in enumerate(d['conditions'], 1):
            if combo.is_group(c):
                self.draw_group(body, n, c, state)
            else:
                self.draw_row(body, f'{n:02}', d['conditions'], c, state)
        line = tk.Frame(body, bg=t.WHITE)
        line.pack(fill='x', pady=p(10))
        self.add_button = tiles.Tile(line, '이미지 추가', '있는지 없는지 볼 이미지를 넣어요', 'capture', lambda: self.pick(self.add_button),
                                     'tile' if d['conditions'] else 'tile_main', width=258, height=56, state=state)
        self.add_button.pack(anchor='w', side='top' if self.short else 'left')
        if d['conditions']:             # a group makes sense beside something else
            tiles.Tile(line, '조건 그룹 추가', '몇 개를 묶어 따로 판단해요', 'nodes', self.add_group, width=258 if self.short else 236, height=56,
                       state=state).pack(**(dict(anchor='w', pady=(p(8), 0)) if self.short else dict(side='left', padx=p(8))))
        self.draw_foot(state)
        self.list.update_idletasks()
        self.list.canvas.yview_moveto(where)

    def room_short(self):
        """The list is too narrow for a picture, its name and the choices in one line."""
        w = self.list.canvas.winfo_width()
        return self.app.width_class != 'wide' if w < 50 else w < t.px(560)

    def refit(self):
        if self.short is not None and self.room_short() != self.short:
            self.app.after_idle(lambda: self.winfo_exists() and self.draw())

    def draw_row(self, parent, label, rows, c, state, inner=False):
        """In one line: picture, name, verdict, 있음/없음/무시. With little room the name has
        a line of its own: beside the choices nothing of it was left (12-26)."""
        app, p, short = self.app, t.px, self.short
        back = t.TINT if self.row == c['image'] else t.WHITE
        row = tk.Frame(parent, bg=back)
        row.pack(fill='x', padx=(p(30) if inner else 0, 0))
        line = below = tk.Frame(row, bg=back)
        line.pack(fill='x')
        if short:
            below = tk.Frame(row, bg=back)
            below.pack(fill='x', pady=(0, p(8)))
        num = tk.Label(line, text=label, bg=back, fg=t.MUTED, font=t.font(15), width=3)
        num.pack(side='left', padx=(p(8), p(4)), pady=p(2 if short else 8))
        # A condition is about what can be seen, so its pictures always show.
        tile = tk.Canvas(below, width=p(78), height=p(46), bg=back, highlightthickness=0)
        tile.create_image(0, 0, image=t.round_rect(p(78), p(46), 5, t.WHITE, t.EDGE, back=back), anchor='nw')
        photo = app.thumb(c['image'], (68, 38))
        if photo:
            tile.create_image(p(39), p(23), image=photo)
        tile.pack(side='left', padx=(p(12), 0) if short else 0)
        more = t.Btn(line, '더 보기', None, 'ghost', height=32, size=14, pad=8, state=state)
        more.configure(command=lambda: self.row_menu(more, rows, c))
        more.pack(side='right', padx=(p(2), p(6)))
        seg = t.Segment(below, STATES, c['state'], lambda v: self.set_state(c, v), width=60 if inner or short else 76, height=40, kind='choice', size=15)
        seg.pack(side='right', padx=(p(8), p(6) if short else 0))
        for b in seg.buttons.values():
            b.set(state=state)
        seen = self.seen.get(c['image']) if c['state'] != 'any' else None
        if seen:
            text, color = SEEN[seen][0], t.color(SEEN[seen][1])
            tk.Label(line, text=text, bg=back, fg=color, font=t.font(13, True)).pack(side='right', padx=p(4))
        name = fit_row.Words(line, app.image_name(c['image']), bg=back, fg=t.INK, font=t.font(16, True))
        name.pack(side='left', fill='x', expand=True, padx=p(4 if short else 14))
        for w in (row, line, below, num, tile, name):
            w.bind('<Button-1>', lambda _: self.choose(c['image']))
        tk.Frame(parent, bg=t.LINE, height=1).pack(fill='x', padx=(p(30) if inner else 0, 0))

    def draw_group(self, parent, n, c, state):
        app, p = self.app, t.px
        head = tk.Frame(parent, bg=t.SOFT)
        head.pack(fill='x', pady=(p(6), 0))
        tk.Label(head, text=f'{n:02}', bg=t.SOFT, fg=t.MUTED, font=t.font(15), width=3).pack(side='left', padx=(p(8), p(4)), pady=p(8))
        tk.Label(head, text='그룹' if self.short else '조건 그룹', bg=t.SOFT, fg=t.INK, font=t.font(15, True)).pack(side='left')
        match = t.Btn(head, dict(MATCHES)[c.get('match', 'all')], None, kind='select', width=168, height=34, size=14, anchor='w', state=state)

        def choose(key):
            c['match'] = key
            c.pop('min_count', None)
            if key == 'count':
                c['min_count'] = 1
            self.changed()

        def least(d):
            c['min_count'] = max(1, min(max(1, len(combo.effective(c['conditions']))), c['min_count'] + d))
            self.changed()
        match.configure(command=lambda: app.popup_menu(match, [
            (text, lambda k=key: choose(k), True, c.get('match', 'all') == key) for key, text in MATCHES]))
        more = t.Btn(head, '더 보기', None, 'ghost', height=32, size=14, pad=8, state=state)
        more.configure(command=lambda: self.row_menu(more, self.draft['conditions'], c))
        more.pack(side='right', padx=(p(2), p(6)))
        match.pack(side='left', padx=p(6 if self.short else 12))
        if c.get('match') == 'count':
            if self.short:
                head = tk.Frame(parent, bg=t.SOFT, padx=p(30))
                head.pack(fill='x')
            most = len(combo.effective(c['conditions']))
            t.Btn(head, '줄이기', lambda: least(-1), 'ghost', height=32, size=14, pad=8, state=state if c['min_count'] > 1 else 'disabled').pack(side='left')
            tk.Label(head, text=f'{c["min_count"]}개', bg=t.SOFT, fg=t.INK, font=t.font(14)).pack(side='left')
            t.Btn(head, '늘리기', lambda: least(1), 'ghost', height=32, size=14, pad=8, state=state if c['min_count'] < most else 'disabled').pack(side='left')
        for k, q in enumerate(c['conditions'], 1):
            self.draw_row(parent, f'{n}-{k}', c['conditions'], q, state, inner=True)
        add = t.Btn(parent, '그룹에 이미지 추가', None, 'link', height=32, size=13, pad=8, state=state)
        add.configure(command=lambda: self.pick(add, c))
        add.pack(anchor='w', padx=p(30), pady=(p(2), p(6)))

    def draw_foot(self, state):
        app, p, foot = self.app, t.px, self.foot
        for w in foot.winfo_children():
            w.destroy()
        edge = tk.Frame(foot, bg=t.EDGE, padx=1, pady=1)
        edge.pack(fill='x')
        box = tk.Frame(edge, bg=t.WHITE)
        box.pack(fill='x')
        ready = bool(self.draft['conditions']) and not self.wrong()
        self.check = t.Btn(box, '지금 화면에서 확인', self.look, kind='plain', height=40, size=15, state=state if ready else 'disabled')
        self.check.pack(side='right', padx=p(14), pady=p(14))
        found = app.step_of(self.uid) if self.uid else None
        if found:
            self.draw_actions(box, found[1])
        if not self.draft['conditions']:
            text, color = '화면에서 볼 이미지를 추가하세요. 이미지마다 있음, 없음을 골라요.', t.MUTED
        elif not ready:
            text, color = self.wrong(), t.RED
        else:
            text, color = words(self.draft) or combo.sentence(self.draft, app.image_name), t.INK
        said = tk.Label(box, text=text, bg=t.WHITE, fg=color, font=t.font(15), anchor='w', justify='left', width=1)
        said.pack(side='left', fill='x', expand=True, padx=p(16), pady=p(14))
        said.bind('<Configure>', lambda e: said.configure(wraplength=max(80, e.width - 6)))
        if self.verdict:
            word, color, text = VERDICTS.get(self.verdict, ('오류', 'RED', self.verdict))
            color = t.color(color)
            line = tk.Frame(foot, bg=t.WHITE)
            line.pack(fill='x', pady=(p(10), 0))
            tk.Label(line, text=word, bg=t.WHITE, fg=color, font=t.font(15, True)).pack(side='left')
            self.told = tk.Label(line, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14), wraplength=p(560), justify='left')
            self.told.pack(side='left', padx=p(8))
        line = tk.Frame(foot, bg=t.WHITE)
        if self.end_of:
            line.pack(fill='x', pady=(p(12), 0))
            if self.reason:
                tk.Label(line, text='아직 적용하지 않은 변경이에요.', bg=t.WHITE, fg=t.AMBER, font=t.font(14)).pack(side='left')
            t.Btn(line, '완료', self.done, kind='primary', height=42, size=15, width=110).pack(side='right')
        elif self.uid is None:
            line.pack(fill='x', pady=(p(12), 0))
            self.add = t.Btn(line, '조건 추가', self.make, kind='primary', height=42, size=15, width=130, state=state if ready else 'disabled')
            self.add.pack(side='right')
            t.Btn(line, '취소', self.cancel, height=42, size=15, width=90).pack(side='right', padx=p(8))
        elif self.reason:
            line.pack(fill='x', pady=(p(12), 0))
            tk.Label(line, text='아직 적용하지 않은 변경이에요.', bg=t.WHITE, fg=t.AMBER, font=t.font(14)).pack(side='left')
            t.Btn(line, '변경 버리기', self.throw, height=38, size=14).pack(side='right')

    def draw_actions(self, box, s):
        """What runs when the condition holds, in a few words."""
        p = t.px
        acts = em.summary(s)
        room = tk.Frame(box, bg=t.WHITE)
        room.pack(side='right', padx=p(8))
        if not acts:
            tk.Label(room, text='행동 없음', bg=t.WHITE, fg=t.MUTED, font=t.font(14)).pack(side='left')
        shown = acts[:3 if self.app.width_class == 'wide' else 1]
        text = ', '.join(shown) + (f' 외 {len(acts) - len(shown)}개' if len(acts) > len(shown) else '')
        if acts:
            tk.Label(room, text=text, bg=t.WHITE, fg=t.INK, font=t.font(15)).pack(side='left')
        tk.Frame(box, bg=t.LINE, width=1).pack(side='right', fill='y', pady=p(14), padx=p(8))

    def set_state(self, c, value):
        c['state'] = value
        self.row = c['image']
        self.after_idle(self.changed)

    def choose(self, uid):
        self.row = None if self.row == uid else uid
        self.draw()
        self.app.inspector.refresh()

    # -- 지금 확인 ----------------------------------------------------------------------------------------
    def look(self):
        """One read of the screen, judged like a run does; nothing is sent."""
        import combo_check
        if not self.app.inspector.commit() or self.wrong():
            return
        d, project = copy.deepcopy(self.draft), copy.deepcopy(self.app.project)

        def work():
            return combo_check.test_combo_now(project, d['conditions'], area=d, match=d['match'], min_count=d['min_count'])

        def finished(ev, error):
            if not self.winfo_exists():
                return
            self.last_check = ev
            if error is not None:
                self.seen, self.verdict = {}, '화면을 읽지 못했어요. 다시 확인하세요.'
            else:
                self.seen = dict(ev['observed'])
                self.verdict = 'narrow' if ev['verdict'] == 'hold' and combo_check.limited_hold(ev) else ev['verdict']
            self.draw()
        if self.app.off_screen(work, finished):
            self.seen = {c['image']: 'wait' for c in combo.leaves(d['conditions']) if c['state'] != 'any'}
            self.verdict = 'wait'
            self.draw()

    # -- right side -------------------------------------------------------------------------------------------
    def side(self, panel):
        app, d = self.app, self.draft
        panel.title.configure(text='조건 설정')
        if self.row in app.project['images']:
            panel.picture(self.row)
            uses = em.usage(app.project, self.row)
            panel.label(app.image_name(self.row) + (f' · {len(uses)}곳에서 사용' if len(uses) > 1 else ''), 13, fg=t.MUTED, pady=(0, 4))
            panel.rule()
        panel.menu('맞다고 볼 때', dict(TIMINGS)[d['timing']], lambda: [
            (text, lambda k=key: self.set_timing(k), True, d['timing'] == key) for key, text in TIMINGS])
        if d['timing'] == 'hold':
            panel.number('유지 시간', float(d['hold_seconds']), *combo.HOLD_RANGE, lambda n: self.set(hold_seconds=n), '초')
        elif d['timing'] == 'sequence':
            panel.number('제한 시간', float(d['within']), *combo.WITHIN_RANGE, lambda n: self.set(within=n), '초')
            panel.label('위에서부터 차례로, 제한 시간 안에 나타나야 해요.', 12, fg=t.MUTED)
        panel.menu('찾을 범위', search_scope.label(d), lambda: app.scope_choices([d], lambda _, v: self.set_scope(**v)))
        panel.label('‘없음’은 이 범위를 끝까지 찾아도 없을 때만 인정해요.'
                    + (' 그 창이 닫혀 있거나 어느 창인지 확실하지 않으면 전체 화면에서 찾아요.' if search_scope.mode(d) == 'window' else ''), 12, fg=t.MUTED)
        found = app.step_of(self.uid) if self.uid else None
        if not found:
            return
        s = found[1]
        panel.rule()
        panel.combo_waits(s)
        b = panel.button('맞을 때 행동 추가', None)
        b.configure(command=lambda: app.add_menu(b, at=(s['children'], len(s['children'])), owner=s))

    def set_scope(self, kind, monitor=None, roi=None):
        self.range_chosen = True
        self.app.apply_scope([self.draft], kind, monitor, roi)
        self.changed()

    # -- page ----------------------------------------------------------------------------------------------------
    def end_step(self):
        if not self.end_of:
            return None
        found = self.app.step_of(self.end_of)
        group = (found[1].get('end_group') or {}) if found else {}
        return dict(core.step('combo'), **copy.deepcopy(group), id=self.end_of + ':end')

    def refresh(self):
        """The project was changed here or elsewhere (undo, the panel)."""
        if self.end_of:
            if self.app.step_of(self.end_of) is None:
                self.app.after_idle(self.app.close_page)
                return
            if not self.reason:
                now = self.read(self.end_step())
                if now != self.draft:
                    self.draft, self.verdict, self.seen = now, None, {}
            self.draw()
            return
        if self.uid:
            found = self.app.step_of(self.uid)
            if found is None:
                self.app.after_idle(self.app.close_page)
                return
            if not self.reason:
                now = self.read(found[1])
                if now != self.draft:
                    self.draft, self.verdict, self.seen = now, None, {}
        self.draw()

    def done(self):
        """A number typed at the right and not left yet counts too (T133)."""
        if self.app.inspector.commit():
            self.app.leave_page()

    def make(self):
        if not self.app.inspector.commit() or self.wrong():
            return
        s = core.step('combo')
        self.put(s, self.fields())
        try:
            items = self.app.at_address(self.where) if self.where else None
        except (KeyError, IndexError):
            items = None
        if self.app.insert(s, None if items is None else (items, min(self.pos, len(items)))):
            self.uid = self.draft['id'] = s['id']
            self.app.render()
            if self.app.tab_options.get('board') and self.app.leave_page():      # what it does is put in beside it, as after a capture (12-27)
                self.app.reveal(s['id'])
                self.app.say('조건으로 시작하는 노드를 만들었어요. ‘+ 다음 할 일’을 눌러 할 일을 넣으세요.' if any(q is s for q in self.app.tab_steps)
                             else '조건을 추가했어요. ‘+ 다음 할 일’을 눌러 할 일을 넣으세요.')
                return
            self.app.say('조건을 추가했어요. ‘맞을 때 행동’을 이어서 정하세요.')

    def throw(self):
        self.draft = self.read(self.end_step() if self.end_of else self.app.step_of(self.uid)[1])
        self.reason = ''
        self.draw()
        self.app.inspector.refresh()

    def cancel(self):
        self.draft['conditions'] = []
        self.app.leave_page()

    def leave(self, away=False):
        if not self.draft['conditions'] and not self.uid or not self.reason and (self.uid or self.end_of):
            return True                        # nothing made, or kept already
        if self.reason:                        # cannot be kept as it is
            return messagebox.askyesno('조건이 아직 맞지 않아요', f'{self.reason}\n지금 바꾼 것을 버리고 나갈까요?', parent=self.app,
                                       yes='버리고 나가기', no='계속 고치기', danger=True)
        said = messagebox.askyesnocancel('조건을 아직 추가하지 않았어요', '만든 조건을 추가할까요?', parent=self.app, yes='추가', no='버리기')
        if said:
            self.make()                        # may close the page itself
            return self.uid is not None
        return said is False
