"""The list view: the steps of a tab from top to bottom.

One canvas; only the rows on screen are drawn (50 images and more scroll
without building widgets). A row is its number, its name and what it does, in
words, with a tick box before it (choosing several needs no key held) and its
picture. It reads the project through the app and changes
it only through App.edit, as the flow view does."""
import bisect
import tkinter as tk
from collections import namedtuple
from tkinter import font as tkfont

import boxes
import core
import editor_model as em
import help_words
import node_make
import path_group
import ui_theme as t

Row = namedtuple('Row', 'kind y h depth step data')
STEP_H, CHILD_H, GROUP_H, ADD_H, GAP, CAPTION_H, SEAM_H = 62, 52, 50, 40, 10, 38, 42
DEPTH = 40                  # P1-04: how far a nested row moves right (its line at the left)
TAG_W, TAG_FROM = 66, 520   # the 구분 column; shown when the list is at least this wide
STATE_LOOK = {'running': ('BLUE_BG', 'ACCENT'), 'lit': ('LIT', 'LIT_INK'), 'paused': ('AMBER_BG', 'AMBER'), 'done': (None, 'GREEN'),
              'error': ('RED_BG', 'RED'), 'stopped': (None, 'MUTED')}
LIVE = ('running', 'lit', 'paused', 'error')      # states a closed step or group shows of what is in it
TAG_LOOKS = {'plain': ('TAG_BG', 'TAG_INK'), 'ok': ('OK_BG', 'OK_INK'), 'off': ('OFF_BG', 'OFF_TAG_INK')}


def state_look(state):
    """(ground or None, words) in the present colours; None: nothing special."""
    look = STATE_LOOK.get(state)
    return look and (look[0] and t.color(look[0]), t.color(look[1]))



def step_tag(s):
    """(word, look) of a step's 구분: the same words in the list and the
    flow. A step that is off says so in words (꺼짐), never only by colour."""
    if not s['enabled']:
        return '꺼짐', 'off'
    kind = s['kind']
    if kind in em.RECOGNISE:
        return '이미지', 'plain'
    if kind == 'loop':
        return '반복', 'ok'
    if kind in ('area', 'combo', 'value_if'):
        return '조건', 'ok'
    if kind == 'snap':
        return '저장', 'plain'
    if em.keys_of(s) or kind in ('key', 'hold', 'text'):
        return '키보드', 'plain'
    if kind in ('point', 'drag', 'scroll', 'click') or path_group.is_path(s):
        return '마우스', 'plain'
    if kind == 'record':
        return '녹화', 'plain'
    if kind == 'delay':
        return '기다리기', 'plain'
    if kind == 'value_set':
        return '횟수', 'plain'
    return '흐름', 'plain'


class Measure:
    """Pixel widths of canvas texts, remembered."""

    def __init__(self):
        self.fonts, self.widths = {}, {}

    def __call__(self, text, f):
        key = (text, f)
        if key not in self.widths:
            if f not in self.fonts:
                self.fonts[f] = tkfont.Font(font=f)
            if len(self.widths) > 4000:
                self.widths.clear()
            self.widths[key] = self.fonts[f].measure(text)
        return self.widths[key]

    def fit(self, text, f, room):
        if self(text, f) <= room:
            return text
        while text and self(text + '…', f) > room:
            text = text[:-1]
        return text + '…' if text else ''


class ListView(tk.Frame):
    name = 'list'

    def __init__(self, parent, app):
        super().__init__(parent, bg=t.WHITE)
        self.app = app
        self.canvas = tk.Canvas(self, bg=t.WHITE, highlightthickness=0, takefocus=1, yscrollincrement=1)
        self.bar = t.Bar(self, self.yview)
        self.bar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.canvas.configure(yscrollcommand=self.scrolled)
        self.rows, self.tops, self.at, self.drawn, self.zones = [], [], {}, set(), {}
        self.measure = Measure()
        self.filter = ''
        self.press = self.drag = self.over = None
        self.total, self.pictured = 0, False
        c = self.canvas
        c.bind('<Configure>', self.resized)
        c.bind('<Button-1>', self.down)
        c.bind('<B1-Motion>', self.motion)
        c.bind('<ButtonRelease-1>', self.up)
        c.bind('<Double-1>', self.double)
        c.bind('<Button-3>', self.menu)
        c.bind('<Motion>', self.pointer)
        c.bind('<Leave>', lambda _: self.mark(None))
        c.bind('<Up>', lambda e: self.key_move(-1, e))
        c.bind('<Down>', lambda e: self.key_move(1, e))
        c.bind('<Alt-Up>', lambda _: self.key_shift(-1))
        c.bind('<Alt-Down>', lambda _: self.key_shift(1))
        c.bind('<Right>', lambda _: self.key_fold(True))
        c.bind('<Left>', lambda _: self.key_fold(False))
        c.bind('<space>', lambda _: self.key_fold(None))
        c.bind('<Return>', lambda _: (app.focus_inspector(), 'break')[1])
        c.bind('<Escape>', self.cancel_drag)
        c.bind('<Shift-F10>', self.key_menu)

    # -- what is shown --------------------------------------------------------------
    def opened(self, s):
        """Containers with two branches, loops and 'look again' start open;
        a plain image with a few actions shows them in its own row."""
        kept = self.app.tab_view()['open'].get(s['id'])
        if kept is not None:
            return kept
        if s['kind'] in ('loop', 'combo', 'value_if', 'area'):     # T30: a new condition shows its steps (repeat.png 3.1)
            return True
        return bool(s['otherwise'] or s.get('retry_count') or len(s['children']) > 3
                    or any(c['children'] or c['otherwise'] for c in s['children']))

    def matches(self, s):
        if not self.filter:
            return True
        title, desc = self.app.caption(s)
        return self.filter in (title + ' ' + desc).lower() or any(self.matches(c) for c in s['children'] + s['otherwise'])

    def build(self):
        rows, y = [], t.px(4)

        def add(kind, h, depth=0, step=None, **data):
            nonlocal y
            rows.append(Row(kind, y, t.px(h), depth, step, data))
            y += t.px(h)

        def branch(owner, name, depth, trail, base):
            items = owner[name]
            # A branch of a condition says which one it is; a loop's steps need no word.
            label = em.branch_names(owner['kind'])[name == 'otherwise'] if owner['kind'] in em.YES_NO else ''
            if name == 'children' and owner['kind'] in em.YES_NO and (owner['otherwise'] or owner.get('retry_count')):
                trail += (depth,)      # the line goes on to the other branch
            first = True
            start = len(owner['children']) + 1 if name == 'otherwise' else 1
            for i, s in enumerate(items, start):
                step_rows(s, depth, dict(pill=label if first else '', owner=owner, branch=name, trail=trail), f'{base}.{i}')
                first = False
            if name == 'otherwise' and owner.get('retry_count'):
                add('again', CHILD_H, depth, None, owner=owner, branch=name, pill=label if first else '', trail=trail)
                first = False
            if self.app.editable():
                add('add', ADD_H, depth, None, owner=owner, branch=name, pill=label if first else '', trail=trail,
                    other=name == 'children' and owner['kind'] in em.YES_NO and not owner['otherwise']
                    and not owner.get('retry_count') and not self.app.no_other(owner))

        def step_rows(s, depth, data, no=None):
            # P1-04: 01, 02 at the top; 2.1, 2.2 (and 2.1.1) inside.
            if no is None:
                numbers = getattr(self.app, 'top_numbers', None) or {}
                no = '%02d' % (numbers.get(s['id'], 0) + 1)
            data = dict(data, open=s['kind'] in em.CONTAINERS and self.opened(s), no=no)
            add('step', CHILD_H if depth else STEP_H, depth, s, **data)
            if data['open']:
                trail = data.get('trail', ())
                base = no if depth else no.lstrip('0') or '0'
                branch(s, 'children', depth + 1, trail, base)
                if s['kind'] in em.YES_NO and (s['otherwise'] or s.get('retry_count')):
                    branch(s, 'otherwise', depth + 1, trail, base)

        closed = self.app.tab_view()['closed']
        inside, last = self.inside_box(), None
        if self.app.tab_steps:
            add('caption', CAPTION_H)       # 순서 / 단계 / 동작 / 구분
            y += t.px(2)
        for group, steps in em.blocks(self.app.project, self.app.active_tab):
            shown = [s for s in steps if self.matches(s)]
            if not shown:
                continue
            if group is None:
                s = shown[0]
                if inside and last is not None and boxes.fits(s) and boxes.fits(last) and boxes.number(s) not in (None, boxes.number(last)):
                    add('seam', SEAM_H, uid=s['id'])
                step_rows(s, 0, dict(group=None))
                if inside and self.app.selected == {s['id']} and self.app.editable():
                    add('between', SEAM_H, s=s, more=s is not self.app.tab_steps[-1])
                last = s
                continue
            folded = group['id'] in closed and not self.filter
            y += t.px(GAP) if rows else 0
            add('group', GROUP_H, 0, None, group=group, steps=steps, open=not folded)
            if not folded:
                for s in shown:
                    step_rows(s, 0, dict(group=group))
            y += t.px(GAP)
        self.rows, self.total = rows, y + t.px(64)       # room below for a drop after the last one
        self.pictured = any(self.has_picture(r.step) for r in rows if r.step is not None)
        self.tops = [r.y for r in rows]
        self.at = {}
        for n, r in enumerate(rows):
            if r.step is not None:
                self.at[r.step['id']] = n

    def inside_box(self):
        """A box of the node view is open: its lines can be divided, and a picture put between them."""
        return self.app.making is not None and self.app.making.opened and not self.filter

    def refresh(self):
        keep, self.over = self.canvas.canvasy(0), None
        self.build()
        c = self.canvas
        c.delete('all')
        self.drawn.clear()
        self.zones.clear()
        c.configure(scrollregion=(0, 0, 10, max(self.total, c.winfo_height())))
        c.yview_moveto(max(0, min(keep, self.total - c.winfo_height())) / max(1, self.total, c.winfo_height()))
        self.draw_visible()

    def resized(self, _=None):
        self.canvas.configure(scrollregion=(0, 0, 10, max(self.total, self.canvas.winfo_height())))
        self.canvas.delete('all')
        self.drawn.clear()
        self.draw_visible()

    def yview(self, *args):
        self.canvas.yview(*args)

    def scrolled(self, a, b):
        self.bar.set(a, b)
        self.app.tab_view()['scroll'] = self.canvas.canvasy(0) / t.SCALE[0]
        self.draw_visible()

    def restore_scroll(self):
        y = t.px(self.app.tab_view().get('scroll', 0))
        self.canvas.yview_moveto(y / max(1, self.total, self.canvas.winfo_height()))

    def wheel(self, event):
        if self.total > self.canvas.winfo_height():
            self.canvas.yview_scroll(-int(event.delta / 120 * t.px(72)), 'units')

    def visible(self, margin=60):
        top = self.canvas.canvasy(0) - margin
        bottom = top + self.canvas.winfo_height() + 2 * margin
        first = max(0, bisect.bisect_right(self.tops, top) - 1)
        last = bisect.bisect_right(self.tops, bottom)
        return range(first, last)

    def draw_visible(self):
        want = set(self.visible())
        for n in self.drawn - want:
            self.canvas.delete(f'r{n}')
            self.zones.pop(n, None)
        for n in sorted(want - self.drawn):
            self.draw(n)
        self.drawn = want
        self.draw_empty()

    def draw_empty(self):
        """12-27: someone new saw a white page and no word on it: what to press first, in the middle."""
        c, app = self.canvas, self.app
        c.delete('empty')
        if self.rows or not app.editable():
            return
        side = '‘녹화’는 하는 대로 기록하고, 나머지는 하나씩 넣어요'
        big, small = (('왼쪽에서 하나를 고르세요', '하나를 만들면 바로 노드로 돌아가요') if app.making is not None and not app.making.opened else
                      ('왼쪽의 ‘캡처’를 누르세요' if not app.side_shown else '왼쪽의 ‘이미지 캡처’를 누르세요', '화면에서 누를 버튼을 둘러싸면 찾아서 눌러요') if app.work_kind() == 'image' else ('왼쪽에서 할 일을 고르세요', side))
        for y, text, size, bold, fill in ((-16, big, 20, True, t.INK), (18, small, 15, False, t.MUTED)):
            c.create_text(c.winfo_width() / 2, c.winfo_height() * .4 + t.px(y), text=text, font=t.font(size, bold), fill=fill, tags='empty')

    def paint(self, uid):
        """One step changed its look (selection, run state)."""
        n = self.at.get(uid)
        if n is None:
            n = next((i for i, r in enumerate(self.rows) if r.kind == 'group' and any(
                s['id'] == uid for s in r.data['steps'])), None)
        if n is not None and n in self.drawn:
            self.canvas.delete(f'r{n}')
            self.draw(n)

    def repaint(self):
        if self.inside_box():           # what can be done under the chosen line goes along with it
            self.refresh()
            return
        for n in self.drawn:
            self.canvas.delete(f'r{n}')
        for n in sorted(self.drawn):
            self.draw(n)

    def reveal(self, uid, center=False):
        """Scroll to a step, opening only what hides it."""
        entries = em.index(self.app.tab_steps)
        if uid not in entries:
            return
        if uid not in self.at:
            view = self.app.tab_view()
            for a, _ in em.ancestors(entries, uid):
                if not self.opened(entries[a].step):
                    view['open'][a] = True
            view['closed'].discard(entries[em.top_of(entries, uid)].step.get('group'))
            self.refresh()
        n = self.at.get(uid)
        if n is None:
            return
        r, top, h = self.rows[n], self.canvas.canvasy(0), self.canvas.winfo_height()
        if center or r.y < top or r.y + r.h > top + h:
            goal = r.y - (h - r.h) / 2
            self.canvas.yview_moveto(max(0, min(goal, self.total - h)) / max(1, self.total, h))

    # -- drawing -----------------------------------------------------------------------
    def left(self, r):
        """Where a row's own content starts."""
        return t.px(10 + r.depth * DEPTH)

    def columns(self, width):
        """(x of 구분 or None in a narrow list, where the words of a chosen
        row (접기, 메뉴) begin, x of 동작)."""
        p = t.px
        tag = width - p(16) - p(TAG_W) if width >= p(TAG_FROM) else None
        end = tag if tag is not None else width - p(10)
        return tag, end - p(108), round(width * .56)

    def side(self, width):
        """Where the words of a chosen row (접기, 메뉴) begin."""
        return self.columns(width)[1]

    def words_end(self, width):
        """The right end of the words of a chosen row."""
        tag = self.columns(width)[0]
        return (tag if tag is not None else width - t.px(10)) - t.px(12)

    def draw_tag(self, x, mid, word, look, tags):
        """A small tag (이미지, 반복, 꺼짐 …); returns its width."""
        f = t.font(13)
        w = self.measure(word, f) + t.px(16)
        back, ink = map(t.color, TAG_LOOKS[look])
        self.canvas.create_image(x, mid, image=t.round_rect(w, t.px(24), 5, back), anchor='w', tags=tags)
        self.canvas.create_text(x + w / 2, mid, text=word, font=f, fill=ink, tags=tags)
        return w

    def draw_caption(self, n, r, tags, width):
        """The head of the columns: 순서 / 단계 / 동작 / 구분."""
        c, p = self.canvas, t.px
        tag, side, action = self.columns(width)
        mid, f = r.y + r.h / 2, t.font(14)
        c.create_image(p(8), r.y + p(2), image=t.round_rect(width - p(16), r.h - p(4), 6, t.SOFT), anchor='nw', tags=tags)
        x = self.left(r) + p(14)
        # All of them, or none; half ticked while only some are chosen.
        every = {s['id'] for s in self.app.tab_steps}
        chosen = every & self.app.selected
        c.create_image(x + p(8), mid, image=t.check_picture(chosen == every, t.SOFT, half=bool(self.app.selected) and chosen != every), tags=tags)
        self.zone(n, x - p(8), x + p(24), lambda: self.app.select([]) if chosen == every else self.app.select_all())
        x += p(28)
        c.create_text(x + p(4), mid, text='순서', font=f, fill=t.MUTED, anchor='w', tags=tags)
        c.create_text(x + p(46), mid, text='단계', font=f, fill=t.MUTED, anchor='w', tags=tags)
        if action <= side - p(80) and action > x + p(46) + p(60):
            c.create_text(action, mid, text='동작', font=f, fill=t.MUTED, anchor='w', tags=tags)
        if tag is not None:
            c.create_text(tag, mid, text='구분', font=f, fill=t.MUTED, anchor='w', tags=tags)

    def draw(self, n):
        r = self.rows[n]
        self.zones[n] = []
        getattr(self, 'draw_' + r.kind)(n, r, (f'r{n}',), self.canvas.winfo_width())

    def zone(self, n, x0, x1, action):
        self.zones[n].append((x0, x1, action))

    def help_spots(self):
        """[(box on the screen, words)]: one of each word and small button that is drawn in the rows."""
        out, c = {}, self.canvas
        for n in sorted(self.drawn):
            for item in c.find_withtag(f'r{n}'):
                word = c.itemcget(item, 'text') if c.type(item) == 'text' else ''
                if word in help_words.LIST and word not in out:
                    a, b, x, y = c.bbox(item)
                    dx, dy = c.winfo_rootx() - c.canvasx(0), c.winfo_rooty() - c.canvasy(0)
                    out[word] = tuple(round(v) for v in (a + dx - 6, b + dy - 4, x + dx + 6, y + dy + 4))
        return [(lambda box=box: box, help_words.LIST[word]) for word, box in out.items()]

    def gutter(self, r, tags):
        """P1-04: the steps inside another one stand right of a thin line, one
        line for every level (the branch's name is a tag in the row)."""
        if 'owner' not in r.data or not r.depth:
            return
        c, wide = self.canvas, max(1, t.px(1))
        for depth in range(1, r.depth + 1):
            x = t.px(28 + (depth - 1) * DEPTH)
            c.create_line(x, r.y, x, r.y + r.h, fill=t.LINE, width=wide, tags=tags)

    def branch_tag(self, r, x, mid, tags):
        """'있을 때' / '아닐 때' before the first row of a condition's branch."""
        if not r.data.get('pill'):
            return x
        return x + self.draw_tag(x, mid, r.data['pill'], 'ok', tags) + t.px(10)

    def state_of(self, s):
        """Own state, or that of a hidden child that runs or failed."""
        states = self.app.states
        state = states.get(s['id'], ('', ''))
        for child in core.walk(s['children'] + s['otherwise']):
            if child['id'] not in self.at and states.get(child['id'], ('',))[0] in LIVE:
                return states[child['id']]
        return state

    def word(self, n, x, mid, text, action, tags, fill=None, size=14, bold=False, anchor='e'):
        """A word that is a button; returns its far end."""
        f = t.font(size, bold)
        w = self.measure(text, f)
        self.canvas.create_text(x, mid, text=text, font=f, fill=fill or t.NAVY, anchor=anchor, tags=tags)
        x0 = x - w if anchor == 'e' else x
        self.zone(n, x0 - t.px(8), x0 + w + t.px(8), action)
        return x0 if anchor == 'e' else x0 + w

    def draw_step(self, n, r, tags, width):
        c, s, app = self.canvas, r.step, self.app
        p = t.px
        uid = s['id']
        mid = r.y + r.h // 2
        x = self.left(r)
        state, note = self.state_of(s)
        look, chosen = state_look(state), uid in app.selected
        fill = t.TINT2 if chosen else look and look[0] or (t.HOVER if n == self.over else None)
        tag_x, side, action = self.columns(width)
        self.gutter(r, tags)
        c.create_line(x, r.y + r.h - 1, width - p(8), r.y + r.h - 1, fill=t.LINE, tags=tags)
        if fill:
            c.create_image(x - p(2), r.y, image=t.round_rect(width - x - p(6), r.h - p(1), 8, fill,
                           t.ACCENT if state == 'running' and uid == app.current else None), anchor='nw', tags=tags)
        if chosen:      # P1-04: the chosen row has a bar of the accent at its left
            c.create_rectangle(x - p(2), r.y + p(1), x - p(2) + max(2, p(3)), r.y + r.h - p(2), fill=t.ACCENT, outline='', tags=tags)
        dim = not s['enabled']
        ink = t.OFF_INK if dim else t.CHOSEN_INK if chosen else t.INK
        x += p(14)
        c.create_image(x + p(8), mid, image=t.check_picture(chosen, fill or t.WHITE), tags=tags)
        self.zone(n, x - p(8), x + p(22), lambda: app.toggle_select(uid))
        x += p(28)
        no = r.data.get('no') or f'{app.top_numbers.get(uid, 0) + 1:02}'
        f_no = t.font(14 if not r.depth else 13)
        c.create_text(x + p(4), mid, text=no, font=f_no, anchor='w', tags=tags,
                      fill=look[1] if look else t.CHOSEN_INK if chosen else t.MUTED)
        x += max(p(46), self.measure(no, f_no) + p(18))
        x = self.branch_tag(r, x, mid, tags)
        # At the right of the chosen row: its menu and, when it holds steps, opening and closing.
        right = self.words_end(width)
        alone = chosen and len(app.selected) == 1
        limit = right              # the name may go on to the words that are really there
        if alone and app.editable():
            limit = self.word(n, right, mid, '메뉴', lambda: app.step_menu(uid, *self.root_at(right - p(30), mid + p(10))), tags) - p(12)
        if s['kind'] in em.CONTAINERS and (alone or r.data['open']):
            limit = self.word(n, right - p(46), mid, '접기' if r.data['open'] else '펼치기', lambda: self.fold(uid), tags, t.NAVY if alone else t.MUTED) - p(12)
        x = self.draw_picture(s, x, mid, tags, limit)
        title, desc = app.caption(s)
        keys = em.keys_of(s)
        f, small = t.font(16, True), t.font(14)
        column = max(x + p(90), action)
        wide = column <= side - p(80)          # room for the column of actions
        if keys:                               # the key itself has to be there, or it is told by its name (12-27, a small window)
            note_wide = self.measure(em.key_note(s), t.font(14)) + p(12) if em.key_note(s) else 0
            ends = min(limit, max(side - p(8), column + p(90)))
            wide = column + t.keycap(em.key_text(keys[0][0]), 27).width() + note_wide + (p(36) if len(keys[0]) > 1 else 0) <= ends
            title = '키 입력' if wide else em.key_words(s)
        sub = self.notes(s, note if state else '', desc, tag_x is None)
        if not wide:
            pass
        elif (s['kind'] in em.RECOGNISE or s['kind'] in em.YES_NO) and not r.data['open']:
            limit = self.draw_summary(s, column, side - p(10), mid, tags, x + min(p(130), self.measure(title, f)) + p(14), ink) - p(12)
        elif s['kind'] == 'loop':
            c.create_text(column, mid, text=self.measure.fit('안의 단계 반복', t.font(15), side - p(10) - column), font=t.font(15),
                          fill=ink, anchor='w', tags=tags)
            limit = column - p(12)
        elif keys:
            self.draw_keys(s, column, mid, tags, ends)
            limit = column - p(12)
        elif path_group.is_path(s):
            text = f'{path_group.duration(s["events"]) / path_group.speed_of(s):.1f}초'
            c.create_text(column, mid, text=text, font=t.font(15), fill=ink, anchor='w', tags=tags)
            limit = column - p(12)
        room = max(p(30), limit - x)
        if keys and not wide and em.key_note(s) and self.measure(title, f) > room:      # the key first, how long and how often under it
            title, sub = title[:-len(em.key_note(s))].rstrip(), ' · '.join(q for q in (em.key_note(s), sub) if q)
        if sub:
            c.create_text(x, mid - p(10), text=self.measure.fit(title, f, room), font=f, fill=ink, anchor='w', tags=tags)
            c.create_text(x, mid + p(12), text=self.measure.fit(sub, small, room), font=small, anchor='w', tags=tags,
                          fill=look[1] if look else t.OFF_INK if dim else t.MUTED)
        else:
            c.create_text(x, mid, text=self.measure.fit(title, f, room), font=f, fill=ink, anchor='w', tags=tags)
        if tag_x is not None:
            word, kind = step_tag(s)
            self.draw_tag(tag_x, mid, word, kind, tags)

    def notes(self, s, state, desc, off_word=False):
        """The small second line: the run state, or what differs from usual.
        off_word: the list is too narrow for the 구분 column, so 꺼짐 is said here."""
        if state:
            return state
        out = ['꺼짐'] if off_word and not s['enabled'] else []
        if s['kind'] in em.RECOGNISE:
            import search_scope
            if s.get('repeat_while_visible'):
                out.append('보이는 동안 반복')
            if s.get('alternates'):
                out.append(f'다른 모양 {len(s["alternates"])}개')
            if search_scope.mode(s) != 'all' and not s.get('scope_auto'):
                out.append(search_scope.label(s))
            if not s.get('wait_forever') and s['kind'] == 'image':
                out.append('한 번 확인' if s['image_mode'] == 'once' else f'최대 {s["timeout"]:g}초')
            if self.app.tab_options.get('board') and s.get('priority', 5) != 5:
                out.append(f'우선순위 {s["priority"]}')
        elif desc and not em.keys_of(s) and not path_group.is_path(s):
            out.append(desc)
        if s.get('before') and not any('시작 전' in q for q in out):       # (its own line says it already)
            out.append(f'{round(s["before"], 2):g}초 뒤')
        if s.get('then') in self.app.top_numbers:      # v68: a line to another row
            out.append(f'다음: {self.app.top_numbers[s["then"]] + 1:02}줄')
        return ' · '.join(out)

    @staticmethod
    def has_picture(s):
        return s['kind'] in em.RECOGNISE or path_group.is_path(s) or bool(s.get('preview'))

    def draw_picture(self, s, x, mid, tags, limit):
        """The registered picture of an image step, or the drawn path of a
        mouse step, before the name. A list without any keeps no room for it,
        nor does a step without one whose name would not fit (12-26: '1.1
        있을 때' stood there without its name in a list 400 px wide)."""
        c, p, app = self.canvas, t.px, self.app
        if not self.pictured:
            return x
        drawn = s['kind'] == 'record' and sum(e.get('type') == 'move' for e in s['events'][:4]) > 1
        w, h = p(64), p(36)
        photo = None
        if s['kind'] in em.RECOGNISE:
            photo = app.thumb(s['image'], (54, 28)) if s['image'] in app.project['images'] else None
        elif drawn or path_group.is_path(s):
            photo = app.path_thumb(s, (64, 36))
        elif s.get('preview'):
            photo = app.thumbnail(s['preview'], s['id'], (p(54), p(28)))
        if photo:
            c.create_image(x, mid, image=t.round_rect(w, h, 5, t.PICTURE_BG, t.EDGE), anchor='w', tags=tags)
            c.create_image(x + w / 2, mid, image=photo, tags=tags)
        elif limit - (x + w + p(14)) < p(130):
            return x
        return x + w + p(14)

    def draw_keys(self, s, x, mid, tags, limit):
        """The keys of a step as keys, then how long or how often."""
        (names, mode), note = em.keys_of(s), em.key_note(s)
        f = t.font(14)
        end = limit - (self.measure(note, f) + t.px(12) if note else 0)
        for n, k in enumerate(names):
            cap = t.keycap(em.key_text(k), 27)
            if x + (t.px(18) if n else 0) + cap.width() > end:
                self.canvas.create_text(x + t.px(4), mid, text='…', font=f, fill=t.MUTED, anchor='w', tags=tags)
                x += t.px(18)
                break
            if n:
                self.canvas.create_text(x + t.px(9), mid, text='+' if mode == 'chord' else '→', font=f, fill=t.MUTED, tags=tags)
                x += t.px(18)
            self.canvas.create_image(x, mid, image=cap, anchor='w', tags=tags)
            x += cap.width()
        if note:
            self.canvas.create_text(x + t.px(10), mid, text=note, font=f, fill=t.INK, anchor='w', tags=tags)

    def draw_summary(self, s, column, right, mid, tags, least, ink):
        """What the step does, in the column of actions. Returns where it
        starts (always the column; 'least' is no longer used)."""
        c, p, f = self.canvas, t.px, t.font(15)
        parts = em.summary(s)
        if not parts:
            c.create_text(column, mid, text='찾으면 다음 단계로' if s['kind'] == 'image' else '', font=f, fill=t.FAINT, anchor='w', tags=tags)
            return column
        # T30: the actions stay in their column (2.3 확인: '왼쪽 클릭 · 0.5초
        # 대기 · Enter 입력' no longer spreads left over the names); what does
        # not fit is counted ('외 2개'), the whole is in the settings panel.
        room, shown = right - column, len(parts)
        while True:
            text = ' · '.join(parts[:shown])
            more = f' 외 {len(parts) - shown}개' if shown < len(parts) else ''
            if shown == 1 or self.measure(text + more, f) <= room:
                break
            shown -= 1
        text = self.measure.fit(text, f, max(p(20), room - (self.measure(more, f) if more else 0)))
        # One text item: a second one placed by measured width touched the
        # first at 200 % (editor check L 'no drawn text over another').
        c.create_text(column, mid, text=text + more, font=f, fill=ink, anchor='w', tags=tags)
        return column

    def draw_again(self, n, r, tags, width):
        c, p, s = self.canvas, t.px, r.data['owner']
        mid, x = r.y + r.h // 2, self.left(r)
        self.gutter(r, tags)
        c.create_line(x, r.y + r.h - 1, width - p(8), r.y + r.h - 1, fill=t.LINE, tags=tags)
        x = self.branch_tag(r, x + p(42), mid, tags)
        for text in (f'{s.get("retry_wait", 1.):g}초 기다리기', f'다시 찾기 {s["retry_count"]}회까지'):
            c.create_text(x, mid, text=text, font=t.font(15), fill=t.INK, anchor='w', tags=tags)
            x += p(26) + self.measure(text, t.font(15))
        self.zone(n, self.left(r), width, lambda: self.app.select([s['id']]))

    def draw_add(self, n, r, tags, width):
        p = t.px
        mid, x = r.y + r.h // 2, self.left(r) + p(42)        # under the names, not under the tick boxes
        self.gutter(r, tags)
        x = self.branch_tag(r, x, mid, tags)
        owner, branch = r.data['owner'], r.data['branch']
        links = [(f'{"반복할 단계" if owner["kind"] == "loop" else "행동"} 추가', owner[branch], owner)]
        if r.data['other']:
            links.append((em.branch_names(owner['kind'])[1] + ' 추가', owner['otherwise'], owner))
        for text, items, host in links:
            x = self.word(n, x, mid, text, lambda i=items, h=host, a=x: self.app.add_menu(
                at=(i, len(i)), owner=h, x=self.root_at(a, 0)[0], y=self.root_at(0, r.y + r.h)[1]), tags, t.ACCENT, anchor='w') + p(26)

    def draw_seam(self, n, r, tags, width):
        """Where one box ends and the next begins."""
        c, p, mid, f = self.canvas, t.px, r.y + r.h // 2, t.font(13)
        text, x = '여기부터 다른 상자', p(24)
        c.create_line(p(10), mid, width - p(10), mid, fill=t.ACCENT, dash=(6, 4), width=max(1, p(1)), tags=tags)
        w = self.measure(text, f) + p(20)
        c.create_image(x, mid, image=t.round_rect(w, p(24), 5, t.WHITE), anchor='w', tags=tags)
        c.create_text(x + p(10), mid, text=text, font=f, fill=t.MUTED, anchor='w', tags=tags)
        self.pill(n, x + w + p(8), mid, '앞 상자와 합치기', lambda: node_make.join_before(self.app, r.data['uid']), tags)

    def draw_between(self, n, r, tags, width):
        """Under the chosen line of an open box: what can be done right there."""
        p, app, uid, mid = t.px, self.app, r.data['s']['id'], r.y + r.h // 2
        x = p(52)
        at = lambda: self.root_at(p(52), r.y + r.h)
        below = lambda: (app.tab_steps, em.place_of(app.tab_steps, r.data['s']) + 1)
        for text, fn, on in (('여기서 나누기', lambda: node_make.cut_after(app, uid), r.data['more']),
                             ('이미지 넣기', lambda: node_make.picture_after(app, uid, *at()), not app.making.of_keys),
                             ('단계 넣기', lambda: app.add_menu(at=below(), x=at()[0], y=at()[1]), True)):
            if on:
                x = self.pill(n, x, mid, text, fn, tags) + p(8)

    def pill(self, n, x, mid, text, action, tags):
        """A small button drawn in the list; returns its right end."""
        f = t.font(13, True)
        w = self.measure(text, f) + t.px(22)
        self.canvas.create_image(x, mid, image=t.round_rect(w, t.px(28), 6, t.WHITE, t.ACCENT), anchor='w', tags=tags)
        self.canvas.create_text(x + w / 2, mid, text=text, font=f, fill=t.ACCENT, tags=tags)
        self.zone(n, x, x + w, action)
        return x + w

    def draw_group(self, n, r, tags, width):
        c, p, app = self.canvas, t.px, self.app
        g, steps, open_ = r.data['group'], r.data['steps'], r.data['open']
        gid, mid = g['id'], r.y + r.h // 2
        chosen = sum(s['id'] in app.selected for s in steps)
        c.create_image(p(8), r.y, image=t.round_rect(width - p(16), r.h, 6, t.HEAD if n != self.over else t.PRESSED), anchor='nw', tags=tags)
        x = p(26)
        c.create_image(x + p(8), mid, image=t.check_picture(chosen == len(steps), t.HEAD, half=0 < chosen < len(steps)), tags=tags)
        self.zone(n, x - p(8), x + p(24), lambda: app.select_group(gid, chosen < len(steps)))
        x += p(32)
        f = t.font(16, True)
        on = 'off' not in g
        name = self.measure.fit(g['name'], f, max(p(60), (width - x) * .34))
        c.create_text(x, mid, text=name, font=f, fill=t.INK if on else t.FAINT, anchor='w', tags=tags)
        x += self.measure(name, f) + p(16)
        count = f'{len(steps)}개' + ('' if on else '  꺼짐')
        c.create_text(x, mid, text=count, font=t.font(15), fill=t.MUTED, anchor='w', tags=tags)
        x += self.measure(count, t.font(15)) + p(24)
        right = self.word(n, width - p(24), mid, '접기' if open_ else '펼치기', lambda: self.fold_group(gid), tags, size=15) - p(20)
        if app.editable() and (app.group_shown == gid or n == self.over):
            self.word(n, width - p(84), mid, '메뉴', lambda: app.group_menu(gid, *self.root_at(width - p(120), mid + p(10))), tags, size=15)
        right = min(right, width - p(128))
        if open_:
            return
        # What the closed group holds: the step that runs or failed, or the names.
        states = [app.states.get(s['id'], ('', ''))[0] for s in steps]
        live = next((s for s, q in zip(steps, states) if q in LIVE), None)
        small = t.font(14)
        if live is not None:
            q, note = app.states[live['id']]
            text, color = f'{app.caption(live)[0]} · {note}', state_look(q)[1]
        elif any(s['image'] in app.project['images'] for s in steps):
            for s in steps[:max(0, min(int((right - x) // p(68)), 5))]:
                photo = app.thumb(s['image'], (50, 26)) if s['image'] in app.project['images'] else None
                if photo:
                    c.create_image(x, mid, image=t.round_rect(p(60), p(34), 5, t.WHITE, t.EDGE), anchor='w', tags=tags)
                    c.create_image(x + p(30), mid, image=photo, tags=tags)
                    x += p(68)
            return
        else:
            text, color = ', '.join(app.caption(s)[0] for s in steps[:12]), t.MUTED
        c.create_text(x, mid, text=self.measure.fit(text, small, max(0, right - x)), font=small, fill=color, anchor='w', tags=tags)

    # -- pointer and keys ----------------------------------------------------------------
    def root_at(self, x, y):
        c = self.canvas
        return c.winfo_rootx() + int(x), c.winfo_rooty() + int(y - c.canvasy(0))

    def row_at(self, y):
        n = bisect.bisect_right(self.tops, y) - 1
        return n if n >= 0 and y < self.rows[n].y + self.rows[n].h else None

    def hit(self, e):
        n = self.row_at(self.canvas.canvasy(e.y))
        action = None
        if n is not None:
            action = next((a for x0, x1, a in self.zones.get(n, ()) if x0 <= e.x < x1), None)
        return n, action

    def pointer(self, e):
        n, action = self.hit(e)
        row = n is not None and self.rows[n].kind in ('step', 'group')
        self.canvas.configure(cursor='hand2' if action or row else '')
        self.mark(n if row else None)

    def mark(self, n):
        """The row under the pointer."""
        old, self.over = self.over, n
        for k in {old, n} - {None} if old != n else ():
            if k in self.drawn:
                self.canvas.delete(f'r{k}')
                self.draw(k)

    def down(self, e):
        self.canvas.focus_set()
        n, action = self.hit(e)
        self.press = None
        if action:
            action()
            return 'break'
        if n is None:
            self.app.select([])
            return
        r = self.rows[n]
        if r.kind == 'group':
            self.press = (e.x, e.y, ('group', r.data['group']['id']), None)
        elif r.kind == 'step':
            uid = r.step['id']
            later = None
            if e.state & 1:
                self.app.select_to(uid, [q.step['id'] for q in self.rows if q.kind == 'step' and q.depth == r.depth
                                         and (not q.depth or q.data['owner'] is r.data.get('owner'))])
            elif e.state & 4:
                self.app.toggle_select(uid)
            elif uid in self.app.selected and len(self.app.selected) > 1:
                later = uid            # a drag moves them all; a plain click chooses this one
            else:
                self.app.select([uid])
            self.press = (e.x, e.y, ('steps', uid), later)

    def motion(self, e):
        if self.press is None or not self.app.editable():
            return
        x, y, what, _ = self.press
        if self.drag is None:
            if abs(e.x - x) + abs(e.y - y) < t.px(6):
                return
            self.drag = what
            self.canvas.configure(cursor='fleur')
        edge = t.px(36)
        if e.y < edge or e.y > self.canvas.winfo_height() - edge:
            self.canvas.yview_scroll(t.px(-14 if e.y < edge else 14), 'units')
        self.show_drop(self.drop_target(e.x, self.canvas.canvasy(e.y), group=what[0] == 'group'))
        self.ghost(e)

    def ghost(self, e):
        c = self.canvas
        c.delete('ghost')
        kind, uid = self.drag
        if kind == 'group':
            text = em.group_of(self.app.project, self.app.active_tab, uid)['name']
        else:
            count = len(self.app.selected) if uid in self.app.selected else 1
            text = f'{count}개 단계' if count > 1 else self.app.caption(em.index(self.app.tab_steps)[uid].step)[0]
        x, y = c.canvasx(e.x) + t.px(14), c.canvasy(e.y) + t.px(6)
        w = self.measure(text, t.font(13)) + t.px(20)
        c.create_image(x, y, image=t.round_rect(w, t.px(28), 6, t.INK), anchor='nw', tags='ghost')
        c.create_text(x + w / 2, y + t.px(14), text=text, font=t.font(13), fill=t.WHITE, tags='ghost')

    def drop_target(self, x, y, group=False):
        """dict(items, pos, gid, line (x, y) or box row) at a place of the
        list, or None. gid: the display group the steps then belong to."""
        steps = self.app.tab_steps
        n = self.row_at(y)
        if n is None:
            return dict(items=steps, pos=len(steps), gid=None, line=(t.px(10), self.rows[-1].y + self.rows[-1].h if self.rows else t.px(4)))
        r = self.rows[n]
        part = (y - r.y) / r.h
        if r.kind == 'caption':         # the head of the columns: before the first step
            return dict(items=steps, pos=0, gid=None, line=(t.px(10), r.y + r.h))
        if group:
            block = r.data.get('steps') or next(
                (b for g, b in em.blocks(self.app.project, self.app.active_tab)
                 if any(s['id'] == em.top_of(em.index(steps), (r.step or r.data['owner'])['id']) for s in b)), steps[-1:])
            after = part > .5
            return dict(items=steps, pos=em.place_of(steps, block[-1] if after else block[0]) + after, gid=None,
                        line=(t.px(10), r.y + (r.h if after else 0)))
        if r.kind == 'group':
            if part < .3:
                return dict(items=steps, pos=em.place_of(steps, r.data['steps'][0]), gid=None, line=(t.px(10), r.y))
            first = r.data['open']
            member = r.data['steps'][0 if first else -1]
            return dict(items=steps, pos=em.place_of(steps, member) + (not first), gid=r.data['group']['id'], box=n)
        if r.kind in ('seam', 'between'):
            k = em.place_of(steps, r.data['s']) + 1 if r.kind == 'between' else next(i for i, s in enumerate(steps) if s['id'] == r.data['uid'])
            return dict(items=steps, pos=k, gid=None, line=(t.px(10), r.y))
        if r.kind in ('add', 'again'):
            items = r.data['owner'][r.data['branch']]
            return dict(items=items, pos=len(items), gid=None, line=(self.left(r), r.y))
        s, g = r.step, (r.data.get('group') or {}).get('id')
        items = r.data['owner'][r.data['branch']] if r.depth else steps
        if s['kind'] in em.CONTAINERS and .3 < part < .7:
            return dict(items=s['children'], pos=len(s['children']), gid=None, box=n)
        if part >= .5 and r.data['open']:
            return dict(items=s['children'], pos=0, gid=None, line=(self.left(r) + t.px(DEPTH), r.y + r.h))
        after = part >= .5
        first = not r.depth and g and s is em.members(self.app.project, self.app.active_tab, g)[0]
        return dict(items=items, pos=em.place_of(items, s) + after, gid=None if first and not after else g,
                    line=(self.left(r), r.y + (r.h if after else 0)))

    def show_drop(self, where):
        c = self.canvas
        c.delete('drop')
        self.where = where
        if where is None:
            return
        if 'box' in where:
            r = self.rows[where['box']]
            x = self.left(r) - t.px(4)
            c.create_rectangle(x, r.y + 1, c.winfo_width() - t.px(6), r.y + r.h - 1, outline=t.ACCENT, width=t.px(2), tags='drop')
        else:
            x, y = where['line']
            c.create_line(x, y, c.winfo_width() - t.px(10), y, fill=t.ACCENT, width=t.px(3), tags='drop')

    def up(self, e):
        press, drag, self.press, self.drag = self.press, self.drag, None, None
        self.canvas.delete('ghost', 'drop')
        self.canvas.configure(cursor='')
        if drag is None:
            if press and press[3]:
                self.app.select([press[3]])
            elif press and press[2][0] == 'group':
                self.app.select_group_settings(press[2][1])
            return
        inside = 0 <= e.x < self.canvas.winfo_width() and 0 <= e.y < self.canvas.winfo_height()
        if inside and getattr(self, 'where', None):
            if drag[0] == 'group':
                self.app.move_group_to(drag[1], self.where['pos'])
            else:
                ids = self.app.selected if drag[1] in self.app.selected else {drag[1]}
                self.app.move_steps(ids, self.where)

    def cancel_drag(self, _=None):
        if self.drag is None:
            return None
        self.press = self.drag = self.where = None
        self.canvas.delete('ghost', 'drop')
        return 'break'

    def file_target(self, x_root, y_root):
        """(items, pos) for a file or picture dropped on the list."""
        c = self.canvas
        where = self.drop_target(x_root - c.winfo_rootx(), c.canvasy(y_root - c.winfo_rooty()))
        return where and (where['items'], where['pos'])

    def double(self, e):
        n, action = self.hit(e)
        if action is None and n is not None:
            r = self.rows[n]
            if r.kind == 'group':
                self.fold_group(r.data['group']['id'])
            elif r.kind == 'step':
                self.app.open_step(r.step['id'])
        return 'break'

    def menu(self, e):
        n, _ = self.hit(e)
        if n is None or not self.app.editable():
            return
        r = self.rows[n]
        if r.kind == 'group':
            self.app.group_menu(r.data['group']['id'], e.x_root, e.y_root)
        elif r.kind == 'step':
            if r.step['id'] not in self.app.selected:
                self.app.select([r.step['id']])
            self.app.step_menu(r.step['id'], e.x_root, e.y_root)

    def key_menu(self, _):
        uid = self.app.main_selected()
        n = self.at.get(uid)
        if n is not None:
            self.app.step_menu(uid, *self.root_at(self.left(self.rows[n]), self.rows[n].y + self.rows[n].h))
        return 'break'

    def key_move(self, d, e):
        ids = [r.step['id'] for r in self.rows if r.kind == 'step']
        if not ids:
            return 'break'
        now = self.app.main_selected()
        at = ids.index(now) + d if now in ids else (0 if d > 0 else len(ids) - 1)
        uid = ids[max(0, min(len(ids) - 1, at))]
        if e.state & 1:
            self.app.select_to(uid, ids)
        else:
            self.app.select([uid])
        self.reveal(uid)
        return 'break'

    def key_shift(self, d):
        self.app.nudge(d)
        return 'break'

    def key_fold(self, open_):
        uid = self.app.main_selected()
        n = self.at.get(uid)
        if n is not None and self.rows[n].step['kind'] in em.CONTAINERS and (open_ is None or open_ != self.rows[n].data['open']):
            self.fold(uid)
        return 'break'

    def fold(self, uid):
        s = em.index(self.app.tab_steps)[uid].step
        self.app.tab_view()['open'][uid] = not self.opened(s)
        self.refresh()

    def fold_group(self, gid):
        self.app.tab_view()['closed'].symmetric_difference_update({gid})
        self.refresh()
