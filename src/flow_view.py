"""The flow view: the same steps as boxes and lines.

Nothing here is stored apart from places and zoom (App.tab_view). A line is
the order or the nesting of the steps, so joining a line calls
editor_model.connect, which moves the step in the project; the list shows
the result. Only boxes on screen are drawn. A box holds words: the name, the
actions, a condition's images; pictures only when asked for."""
import tkinter as tk

import core
import editor_model as em
import path_group
import ui_theme as t
from list_view import LIVE, Measure, state_look

NODE_W, CARD_W, GROUP_W, REACH = 224, 252, 330, 124
HEAD, ROW, THUMB = 46, 44, 84
ZOOMS = (.25, .33, .4, .5, .6, .7, .8, .9, 1., 1.1, 1.25, 1.5, 1.75, 2.)
LEVELS = (('compact', '간단히'), ('open', '행동까지'), ('detail', '하나씩'))
ALL_LINES_UP_TO = 14       # more blocks than this: only the chosen step's lines, unless asked
# T30 (flow.png): one middle line the boxes stand on; a loop (or a condition
# with one branch) and its steps in one frame; 전체 맞춤 never smaller than readable.
AXIS, WRAP_PAD, FIT_LEAST = GROUP_W, 18, .7


# How far past the boxes the view can be moved, in views.
PAST = 1.


class Node:
    __slots__ = 'id kind step x y w h data rows'.split()

    def __init__(self, id, kind, step, w, h, data=None, rows=()):
        self.id, self.kind, self.step, self.w, self.h = id, kind, step, w, h
        self.x = self.y = 0
        self.data, self.rows = data or {}, list(rows)

    def box(self):
        return self.x, self.y, self.x + self.w, self.y + self.h


class Edge:
    __slots__ = 'kind points label uids ref dashed'.split()

    def __init__(self, kind, points, uids, ref=None, label='', dashed=False):
        self.kind, self.points, self.uids, self.ref, self.label, self.dashed = kind, points, uids, ref, label, dashed


class FlowView(tk.Frame):
    name = 'flow'
    fit_least = FIT_LEAST
    handle_off = 0          # how far below a level line its button stands

    def __init__(self, parent, app):
        super().__init__(parent, bg=t.GRID)
        self.app = app
        self.foot = tk.Frame(self, bg=t.GRID)
        self.foot.pack(side='bottom', fill='x', padx=t.px(16), pady=(t.px(6), t.px(12)))
        # P1-04: the title, how the work runs, undo and redo are in the window's
        # line above both views (EditorShell.list_head); this line is kept for
        # its parts (tab_button, count, undo_button, redo_button) but not shown.
        self.head = tk.Frame(self, bg=t.GRID)
        tk.Frame(self, bg=t.LINE, height=1).pack(fill='x')
        self.canvas = c = tk.Canvas(self, bg=t.GRID, highlightthickness=0, takefocus=1, xscrollincrement=1, yscrollincrement=1)
        c.pack(fill='both', expand=True)
        self.measure = Measure()
        self.nodes, self.edges, self.spot, self.drawn = {}, [], {}, set()
        self.tool, self.edge, self.hover = 'select', None, None
        self.ports = []
        self.press = self.drag = None
        self.bounds = (0, 0, 100, 100)
        self.grid_image = None
        c.bind('<Configure>', self.resized)
        for event, fn in (('<Button-1>', self.down), ('<B1-Motion>', self.motion), ('<ButtonRelease-1>', self.up),
                          ('<Double-1>', self.double), ('<Button-3>', self.menu), ('<Motion>', self.pointer),
                          ('<Button-2>', self.pan_start), ('<B2-Motion>', self.pan_move), ('<ButtonRelease-2>', self.pan_end),
                          ('<Control-MouseWheel>', self.wheel_zoom)):
            c.bind(event, fn)
        c.bind('<Escape>', self.cancel)
        c.bind('<Return>', lambda _: (app.focus_inspector(), 'break')[1])
        c.bind('<Delete>', self.key_delete)
        for key, d in (('Up', -1), ('Left', -1), ('Down', 1), ('Right', 1)):
            c.bind(f'<{key}>', lambda e, d=d: self.key_move(d))
            c.bind(f'<Alt-{key}>', lambda _, d=d: (app.nudge(d), 'break')[1])
        c.bind('<Shift-F10>', self.key_menu)
        self.tools()

    # -- the lines above and below the canvas -------------------------------------------------------------
    def tools(self):
        self.floats = []
        def panel(gap):
            f = t.Box(self.foot, 4)
            f.pack(side='left', padx=(0, gap))
            self.floats.append(f)
            return f.inner
        p = t.px
        self.tab_button = t.Btn(self.head, '', lambda: self.app.tab_switcher(self.tab_button), kind='select', height=38, size=15, tip='작업 바꾸기')
        self.tab_button.pack(side='left')
        self.count = tk.Label(self.head, bg=t.GRID, fg=t.INK, font=t.font(16, True))
        self.count.pack(side='left', padx=p(16))
        self.back = tk.Frame(self.head, bg=t.GRID)
        self.back.pack(side='right', before=self.tab_button)
        self.undo_button = t.Btn(self.back, '실행 취소', self.app.undo, kind='ghost', height=34, size=14, pad=10)
        self.undo_button.pack(side='left')
        self.redo_button = t.Btn(self.back, '다시 실행', self.app.redo, kind='ghost', height=34, size=14, pad=10)
        self.redo_button.pack(side='left')
        left = panel(p(12))
        look = dict(kind='ghost', height=36, size=14, pad=10)
        t.Btn(left, '축소', lambda: self.step_zoom(-1), **look).pack(side='left')
        self.zoom_label = t.Btn(left, '100%', lambda: self.zoom_menu(self.zoom_label), width=58, tip='크기 고르기', **dict(look, pad=4))
        self.zoom_label.pack(side='left')
        t.Btn(left, '확대', lambda: self.step_zoom(1), **look).pack(side='left')
        self.fit_button = t.Btn(left, '전체 맞춤', self.fit, **look)
        self.fit_button.pack(side='left')
        mid = panel(0)
        self.move_button = t.Btn(mid, '이동', lambda: self.set_tool('select' if self.tool == 'hand' else 'hand'), tip='켜고 끌면 화면이 움직여요', **look)
        self.move_button.pack(side='left')
        self.align_button = t.Btn(mid, '자동 정렬', self.align, **look)
        self.align_button.pack(side='left')
        self.lines_button = t.Btn(mid, '전체 연결선', self.toggle_lines, tip='모든 연결선 보이기', **look)
        self.lines_button.pack(side='left')
        # T30: 단계 추가 is in the line above (editor_shell.add_step_button);
        # here it is kept only in the menu beside (level_menu), not twice on screen.
        self.add_button = t.Btn(mid, '단계 추가', self.add_here, **look)
        self.level_button = t.Btn(mid, '간단히', self.level_menu, kind='select', height=34, size=14, tip='보여 줄 만큼')
        self.level_button.pack(side='left', padx=(p(6), p(2)))

    def set_tool(self, key):
        self.tool = key
        self.move_button.set(kind='on' if key == 'hand' else 'ghost')

    def add_here(self):
        b = self.add_button if self.add_button.winfo_ismapped() else self.level_button
        self.app.add_menu(x=b.winfo_rootx(), y=b.winfo_rooty() - t.px(8), above=True)

    def level_menu(self):
        from editor_menu import open_editor_menu
        now = self.view()['level']
        hand = self.tool == 'hand'          # what a narrow window has no room for
        more = [(b.cget('text'), b.call, b.cget('state') != 'disabled', on)
                for b, on in ((self.lines_button, self.all_lines()), (self.move_button, hand), (self.align_button, False), (self.add_button, False))
                if not b.winfo_manager()]
        open_editor_menu(self.app, self.level_button, [(text, lambda k=key: self.set_level(k), True, key == now)
                                                       for key, text in LEVELS] + more)

    def set_level(self, level):
        self.view()['level'] = level
        self.refresh()
        uid = self.app.main_selected()
        if uid:
            self.reveal(uid)

    def toggle_lines(self):
        self.view()['lines'] = not self.all_lines()
        self.refresh()

    def view(self):
        return self.app.tab_view()

    def all_lines(self):
        asked = self.view().get('lines')
        return asked if asked is not None else len(em.blocks(self.app.project, self.app.active_tab)) <= ALL_LINES_UP_TO

    # -- layout (logical units) ------------------------------------------------------------
    def flat(self, items, depth=0, label=''):
        """Rows of a card: every step inside, indented, with branch names."""
        out = []
        for s in items:
            out.append((ROW, 'step', s, depth, label))
            label = ''
            yes, no = em.branch_names(s['kind'])
            if s['children']:
                out += self.flat(s['children'], depth + 1, yes if s['kind'] in em.YES_NO else '')
            if s['otherwise']:
                out += self.flat(s['otherwise'], depth + 1, no)
            if s.get('retry_count'):
                out.append((ROW, 'again', s, depth + 1, no if not s['otherwise'] else ''))
        return out

    def step_node(self, s):
        """A box and the lines of words in it."""
        app, h = self.app, HEAD
        data = dict(words=[], art='')
        if s['kind'] in em.RECOGNISE:
            data['art'] = 'image'
            h += THUMB + 10
        elif em.keys_of(s):
            data['art'] = 'keys'
            h += 46
        elif path_group.is_path(s) or s.get('preview'):
            data['art'] = 'path'
            h += 72
        elif s['kind'] == 'combo':
            data['words'] = self.combo_words(s)
        elif app.caption(s)[1] and not (s['kind'] in em.RECOGNISE and em.summary(s)):
            data['words'] = [(app.caption(s)[1], t.MUTED)]
        h += 24 * len(data['words']) + (8 if data['words'] else 0)
        data['short'] = s['kind'] in em.RECOGNISE and not self.sides(s) and bool(em.summary(s))
        data['opened'] = not data['short'] and bool(s['children']) and self.folds(s) and bool(self.view()['open'].get(s['id']))
        if data['short'] or data['opened']:
            h += 36
        return Node(s['id'], 'step', s, NODE_W, h, data)

    def combo_words(self, s):
        """'있음: 시작, 준비' and '없음: 경고' for a condition's box."""
        import combo
        out = []
        for state, word in (('on', '있음'), ('off', '없음')):
            names = [self.app.image_name(c['image']) for c in combo.leaves(s['conditions']) if c['state'] == state]
            if names:
                out.append((f'{word}: {", ".join(names)}', t.INK))
        return out

    def sides(self, s):
        """Whether the step's branches are drawn beside it."""
        if s['kind'] not in em.CONTAINERS:
            return False
        if self.folds(s):
            kept = self.view()['open'].get(s['id'])     # opened by hand, also in the list
            if kept is not None and s['children']:
                return kept
            return bool(s['otherwise'] or s.get('retry_count')
                        or any(c['children'] or c['otherwise'] for c in s['children']))
        return True

    def folds(self, s):
        """A short box whose few actions can be opened beside it."""
        return self.view()['level'] == 'compact' and s['kind'] in ('image', 'condition')

    def unfold(self, uid, on):
        self.view()['open'][uid] = on
        self.refresh()

    def card(self, owner, branch, title=''):
        rows = self.flat(owner[branch])
        if branch == 'otherwise' and owner.get('retry_count'):
            rows += [(ROW, 'wait', owner, 0, ''), (ROW, 'again', owner, 0, '')]
        if self.app.editable():
            rows.append((ROW, 'add', owner, 0, ''))
        top = 46 if title else 10
        return Node(('y:' if branch == 'children' else 'n:') + owner['id'], 'card', owner, CARD_W,
                    top + sum(r[0] for r in rows) + 8, dict(branch=branch, title=title, top=top), rows)

    def branches(self, s):
        """[(branch, port)] the step shows beside it."""
        out = [('children', 'yes')]
        if s['kind'] in em.YES_NO and (s['otherwise'] or s.get('retry_count')):
            out.append(('otherwise', 'no'))
        return out

    def step_box(self, s):
        """(nodes with places relative to the box, width, height)."""
        main = self.step_node(s)
        nodes = [main]
        if not self.sides(s):
            return nodes, main.w, main.h
        detail = self.view()['level'] == 'detail'
        parts = []
        for branch, port in self.branches(s):
            if detail and s[branch]:
                parts.append(self.chain(s[branch], s.get('retry_count') if branch == 'otherwise' else 0, s))
            elif branch == 'otherwise' or s[branch] or self.app.editable():
                card = self.card(s, branch)
                parts.append(([card], card.w, card.h))
        if not parts:
            return nodes, main.w, main.h
        if len(parts) == 1 and not detail and self.stacked():
            return self.wrap_box(s, main, parts[0])
        gap = 34
        tall = sum(p[2] for p in parts) + gap * (len(parts) - 1)
        h = max(tall, main.h)
        main.y = (h - main.h) / 2
        y = (h - tall) / 2
        for part, w, ph in parts:
            for n in part:
                n.x += NODE_W + REACH
                n.y += y
            nodes += part
            y += ph + gap
        extra = 34 if s['kind'] == 'loop' or s.get('retry_count') else 0      # room for the line back
        return nodes, NODE_W + REACH + max(p[1] for p in parts), h + extra

    def stacked(self):
        """T30: the layout of flow.png. A view arranged by hand before it keeps its own."""
        return self.view().get('stack', True)

    def wrap_box(self, s, main, part):
        """T30 (flow.png): the step on top and its one branch below it, both in
        one frame, on the same middle line."""
        cards, cw, ch = part
        inner = max(main.w, cw)
        main.x, main.y = WRAP_PAD + (inner - main.w) / 2, WRAP_PAD
        main.data['stack'] = True
        top = WRAP_PAD + main.h + 30
        for n in cards:
            n.x += WRAP_PAD + (inner - cw) / 2
            n.y += top
        wrap = Node('w:' + s['id'], 'wrap', s, inner + 2 * WRAP_PAD, top + ch + WRAP_PAD)
        return [wrap, main] + cards, wrap.w, wrap.h

    def outer(self, n):
        """The frame a step stands in with its branch, or the step's box."""
        return self.nodes.get('w:' + n.step['id'], n) if n.kind == 'step' and n.data.get('stack') else n

    def chain(self, items, retry, owner):
        """Child steps one after the other, each its own box (하나씩)."""
        boxes = [self.step_box(s) for s in items]
        if retry:
            card = Node('n:' + owner['id'], 'card', owner, CARD_W, 10 + 2 * ROW + 8, dict(branch='otherwise', title='', top=10),
                        [(ROW, 'wait', owner, 0, ''), (ROW, 'again', owner, 0, '')])
            boxes.append(([card], card.w, card.h))
        h = max(b[2] for b in boxes)
        out, x = [], 0
        for nodes, w, bh in boxes:
            for n in nodes:
                n.x += x
                n.y += (h - bh) / 2
            out += nodes
            x += w + 64
        return out, x - 64, h

    def group_box(self, group, steps):
        gid, view = group['id'], self.view()
        closed = gid in view['closed']
        if view['level'] == 'detail' and not closed:
            out, y, w = [], 58, 0
            for s in steps:
                nodes, bw, bh = self.step_box(s)
                for n in nodes:
                    n.x += 20
                    n.y += y
                out += nodes
                y += bh + 44
                w = max(w, bw)
            frame = Node('g:' + gid, 'frame', None, w + 40, y - 24, dict(group=group, steps=steps))
            return [frame] + out, frame.w, frame.h
        if closed:
            h = 52 + (50 * ((min(len(steps), 15) + 4) // 5) if self.pictured(steps) else 22 * len(self.name_lines(steps)) + 12)
            return [Node('g:' + gid, 'group', None, GROUP_W, h, dict(group=group, steps=steps, closed=True))], GROUP_W, h
        rows = [(ROW, 'step', s, 0, '') for s in steps]
        node = Node('g:' + gid, 'group', None, GROUP_W, 52 + sum(r[0] for r in rows) + 10, dict(group=group, steps=steps, top=52), rows)
        return [node], GROUP_W, node.h

    def pictured(self, steps):
        """A closed group shows its pictures; one without any, its names."""
        return any(s['image'] in self.app.project['images'] for s in steps)

    def name_lines(self, steps):
        """The names in a closed group, on at most three lines."""
        f, room, lines = t.font(14), t.px(GROUP_W - 44), ['']
        for n, s in enumerate(steps):
            name = self.measure.fit(self.app.caption(s)[0], f, room)
            longer = lines[-1] + (', ' if lines[-1] else '') + name
            if self.measure(longer, f) <= room:
                lines[-1] = longer
            elif len(lines) < 3:
                lines[-1] += ','
                lines.append(name)
            else:
                lines[-1] = self.measure.fit(lines[-1], f, room - t.px(60)) + f' 외 {len(steps) - n}개'
                break
        return lines

    def build(self):
        app, view = self.app, self.view()
        self.nodes, self.edges, self.spot = {}, [], {}
        blocks = em.blocks(app.project, app.active_tab)
        detail = view['level'] == 'detail'
        grouped = any(g for g, _ in blocks)
        # P1-04 (flow.png): boxes stand one below the other by default. Only
        # places nobody chose are laid out here; a place kept in the view
        # (moved by hand, saved with the project) is used as it is below.
        columns = True
        places = view['pos']
        x = y = 0
        wide = 0
        new = self.stacked()
        # T30: without groups the steps stay in one column (flow.png), however many.
        limit = 1700 if detail else 900 if grouped else float('inf') if new else 1400
        mains = []
        for group, steps in blocks:
            nodes, w, h = self.group_box(group, steps) if group else self.step_box(steps[0])
            if columns:
                if y and y + h > limit:
                    x, y, wide = x + wide + 110, 0, 0
                if not new:
                    wide = max(wide, w, (GROUP_W + 110 + CARD_W) if group and not detail else 0)
            elif x and x + w > limit:
                x, y, wide = 0, y + wide + 84, 0
            lead = next(n for n in nodes if n.kind in ('group', 'frame')) if group else next(n for n in nodes if n.kind == 'step')
            spot = places.get(lead.id)
            if spot:
                dx, dy = spot[0] - lead.x, spot[1] - lead.y
            elif new:       # T30: every box on the same middle line
                dx, dy = x + AXIS / 2 - (lead.x + lead.w / 2), y
            else:
                dx, dy = x, y
            for n in nodes:
                n.x += dx
                n.y += dy
                self.nodes[n.id] = n
            if new and columns and not spot:
                wide = max(wide, max(n.x + n.w for n in nodes) - x, (GROUP_W + 110 + CARD_W) if group and not detail else 0)
            mains.append((lead, nodes))
            if columns:
                y += h + (26 if group and not detail else 60 if grouped or detail else 40)
            else:
                wide = max(wide, h)
                x += w + 76
        for n in self.nodes.values():        # a box moved on its own inside another one's box
            spot = places.get(n.id)
            if spot and n not in [m for m, _ in mains]:
                n.x, n.y = spot
        for n in list(self.nodes.values()):    # T30: a frame still holds its step and branch after one was moved by hand
            if n.kind == 'wrap':
                held = [self.nodes[i] for i in [n.step['id'], *self.inside(n.step)] if i in self.nodes and i != n.id]
                if held:
                    n.x, n.y = min(m.x for m in held) - WRAP_PAD, min(m.y for m in held) - WRAP_PAD
                    n.w = max(m.x + m.w for m in held) + WRAP_PAD - n.x
                    n.h = max(m.y + m.h for m in held) + WRAP_PAD - n.y
        self.numbers = self.number_steps()
        self.side_cards(mains, grouped and not detail)
        self.lines(mains, columns)
        for n in self.nodes.values():
            if n.kind == 'step':
                self.spot.setdefault(n.step['id'], (n.id, n.box()))
            at = n.y + n.data.get('top', 0)
            for row in n.rows:
                if row[1] == 'step':
                    self.spot.setdefault(row[2]['id'], (n.id, (n.x, at, n.x + n.w, at + row[0])))
                at += row[0]
        boxes = [n.box() for n in self.nodes.values()] or [(0, 0, 200, 100)]
        self.bounds = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)

    def number_steps(self):
        """T30: the numbers of the list (02, 2.1, 2.1.1) for every step."""
        out = {}

        def walk(items, base, start=1):
            for i, s in enumerate(items, start):
                no = f'{base}.{i}'
                out[s['id']] = no
                walk(s['children'], no)
                walk(s['otherwise'], no, len(s['children']) + 1)
        for i, s in enumerate(self.app.tab_steps, 1):
            out[s['id']] = f'{i:02}'
            walk(s['children'], str(i))
            walk(s['otherwise'], str(i), len(s['children']) + 1)
        return out

    def side_cards(self, mains, columns):
        """The chosen row of a group card shows its actions beside the card."""
        uid = self.app.main_selected()
        if not columns or uid is None:
            return
        entries = em.index(self.app.tab_steps)
        if uid not in entries:
            return
        top = em.top_of(entries, uid)
        s = entries[top].step
        node = self.nodes.get('g:' + str(s.get('group')))
        if node is None or node.kind != 'group' or node.data.get('closed') or s['kind'] not in em.CONTAINERS:
            return
        at = node.y + node.data['top'] + sum(r[0] for r in node.rows[:next(i for i, r in enumerate(node.rows) if r[2] is s)])
        cards = [(self.card(s, b, '실행할 행동' if p == 'yes' and len(self.branches(s)) == 1 else ''), p) for b, p in self.branches(s)]
        tall = sum(c.h for c, _ in cards) + 30 * (len(cards) - 1)
        y = max(node.y - 20, at + node.rows[0][0] / 2 - tall / 2)
        x0 = node.x + node.w + 110
        for card, port in cards:
            card.x, card.y = x0, y
            y += card.h + 30
            spot = self.view()['pos'].get(card.id)
            if spot:
                card.x, card.y = spot
            self.nodes[card.id] = card
            a = (node.x + node.w, at + node.rows[0][0] / 2)
            self.edges.append(Edge(port, curve(a, (card.x, card.y + card.h / 2)), {top}, (top, port),
                                   em.branch_names(s['kind'])[port == 'no'] if len(cards) > 1 else ''))
            if port == 'no' and s.get('retry_count'):
                self.edges.append(Edge('again', [(card.x + card.w / 2, card.y + card.h), (card.x + card.w / 2, card.y + card.h + 30),
                                                 (node.x + node.w + 30, card.y + card.h + 30), (node.x + node.w + 30, a[1] + 8),
                                                 (node.x + node.w + 2, a[1] + 8)], {top}, (top, 'again'), dashed=True))

    def lines(self, mains, columns):
        every = self.all_lines()
        chosen = self.app.selected
        order = not self.app.tab_options.get('board')
        # P0-03: a dashed line past steps that are off (where the run goes).
        self.skips = []
        on = [any(s['enabled'] for s in (m[0].data.get('steps') or [m[0].step])) for m in mains]
        for i in range(len(mains) - 1) if order else ():
            if on[i] and not on[i + 1]:
                j = next((k for k in range(i + 2, len(mains)) if on[k]), None)
                a, c = mains[i][0], mains[j][0] if j is not None else None
                if c is not None and columns and (abs(c.x - a.x) < 1 or abs(c.x + c.w / 2 - a.x - a.w / 2) < 1) and c.y > a.y:
                    # One below the other: round the left side, past the boxes that are off.
                    side = min(self.outer(m[0]).x for m in mains[i:j + 1]) - 30
                    ya, yc = a.y + a.h / 2, c.y + c.h / 2
                    self.skips.append([(self.outer(a).x, ya), (side, ya), (side, yc), (self.outer(c).x, yc)])
                elif c is not None:
                    self.skips.append(curve((a.x + a.w, a.y + a.h / 2 + 14), (c.x, c.y + c.h / 2 + 14)))
        for a, b in zip(mains, mains[1:]) if order else ():
            ids = {s['id'] for m in (a[0], b[0]) for s in (m.data.get('steps') or [m.step])}
            if not every and not ids & chosen:
                continue
            last = (a[0].data.get('steps') or [a[0].step])[-1]['id']
            self.edges.append(Edge('next', self.next_line(a, b[0], columns), ids, (last, 'next')))
        for node in list(self.nodes.values()):
            if node.kind != 'step':
                continue
            s, uid = node.step, node.step['id']
            if node.kind == 'step' and self.sides(s):
                both = s['kind'] in em.YES_NO and not self.app.no_other(s)       # as the points a line is pulled from
                for branch, port in self.branches(s):
                    target = self.nodes.get(('y:' if port == 'yes' else 'n:') + uid)
                    if target is None and s[branch]:
                        target = self.nodes.get(s[branch][0]['id'])
                    if target is None:
                        continue
                    label = '' if s['kind'] == 'loop' else em.branch_names(s['kind'])[port == 'no']
                    if node.data.get('stack'):      # T30: straight down to the branch in the same frame
                        points = [(node.x + node.w / 2, node.y + node.h), (target.x + target.w / 2, target.y)]
                    else:
                        points = curve(self.port_place(node, port, both), (target.x, target.y + target.h / 2))
                    self.edges.append(Edge(port, points, {uid}, (uid, port), label))
                if node.data.get('stack') and s['kind'] == 'loop':
                    # T30: back to the top along the left side, inside the frame.
                    end = self.nodes.get('y:' + uid)
                    if end is not None:
                        xl = min(end.x, node.x) - WRAP_PAD / 2
                        ye, yn = end.y + end.h - 22, node.y + node.h / 2
                        self.edges.append(Edge('back', [(end.x, ye), (xl, ye), (xl, yn), (node.x, yn)], {uid}, (uid, 'back'), dashed=True))
                elif s['kind'] == 'loop' or s.get('retry_count'):
                    branch = 'children' if s['kind'] == 'loop' else 'otherwise'
                    ends = [n for n in (self.nodes.get(('y:' if branch == 'children' else 'n:') + uid),) if n] or [
                        self.nodes[c['id']] for c in s[branch][-1:] if c['id'] in self.nodes]
                    for end in ends:
                        low = max(end.y + end.h, node.y + node.h) + 30
                        x0, x1 = end.x + end.w / 2, node.x + node.w / 4       # beside the line to the next step
                        self.edges.append(Edge('back' if s['kind'] == 'loop' else 'again',
                                               [(x0, end.y + end.h), (x0, low), (x1, low), (x1, node.y + node.h + 2)], {uid},
                                               (uid, 'back' if s['kind'] == 'loop' else 'again'), dashed=True))
            if self.view()['level'] == 'detail':
                for items in (s['children'], s['otherwise']):
                    for c, d in zip(items, items[1:]):
                        if c['id'] in self.nodes and d['id'] in self.nodes:
                            p, q = self.nodes[c['id']], self.nodes[d['id']]
                            right = max([p.x + p.w] + [self.nodes[k].x + self.nodes[k].w for k in self.inside(c)])
                            self.edges.append(Edge('next', curve((right, p.y + p.h / 2), (q.x, q.y + q.h / 2)),
                                                   {c['id'], d['id']}, (c['id'], 'next')))

    def inside(self, s):
        """Ids of the boxes that show what is in this step."""
        ids = ['w:' + s['id'], 'y:' + s['id'], 'n:' + s['id']] + [c['id'] for c in core.walk(s['children'] + s['otherwise'])]
        return [i for i in ids if i in self.nodes]

    def port_place(self, node, port, both=True):
        if port == 'next':
            o = self.outer(node)        # T30: below the frame, not inside it
            return node.x + node.w / 2, o.y + o.h
        if not both:
            return node.x + node.w, node.y + node.h / 2
        return node.x + node.w, node.y + node.h * (.36 if port == 'yes' else .72)

    def next_line(self, a, b, columns):
        (main, nodes) = a
        if columns:
            # T30: from below the frame of a loop to the top of the next frame.
            p, q = (main.x + main.w / 2, self.outer(main).y + self.outer(main).h), (b.x + b.w / 2, self.outer(b).y)
            if q[1] > p[1]:
                return [p, q] if abs(p[0] - q[0]) < 2 else [p, (p[0], (p[1] + q[1]) / 2), (q[0], (p[1] + q[1]) / 2), q]
            mid = max(max(n.x + n.w for n in nodes) + 40, b.x - 55 if b.x > main.x + main.w else 0)    # beside the cards, not through them
            return [p, (p[0], p[1] + 24), (mid, p[1] + 24), (mid, q[1] - 24), (q[0], q[1] - 24), q]
        right = max(n.x + n.w for n in nodes)
        p = (right, main.y + main.h / 2) if len(nodes) == 1 else (main.x + main.w / 2, main.y + main.h)
        q = (b.x, b.y + b.h / 2)
        if len(nodes) == 1:
            if q[0] > p[0]:
                return curve(p, q)
            low = max(n.y + n.h for n in nodes) + 36
            return [p, (p[0] + 28, p[1]), (p[0] + 28, low), (q[0] - 28, low), (q[0] - 28, q[1]), q]
        # After the branches: under them, then on to the next step.
        low = max(n.y + n.h for n in nodes) + (50 if main.step.get('retry_count') or main.step['kind'] == 'loop' else 24)
        turn = right + 30 if q[0] > right else q[0] - 28
        return [p, (p[0], low), (turn, low), (turn, q[1]), q]

    # -- canvas ------------------------------------------------------------------------------
    @property
    def z(self):
        return self.view()['zoom'] * t.SCALE[0]

    def refresh(self):
        app, view = self.app, self.view()
        self.build()
        self.tab_button.set(text=app.tab_title(app.active_tab))
        n = em.count_images(app.tab_steps)
        self.count.configure(text=f'이미지 {n}개' if n else f'{len(app.tab_steps)}단계')
        self.zoom_label.set(text=f'{view["zoom"] * 100:.0f}%')
        self.lines_button.set(kind='on' if self.all_lines() else 'ghost')
        self.level_button.set(text=dict(LEVELS)[view['level']])
        can = 'normal' if app.editable() else 'disabled'
        self.add_button.set(state=can)
        self.undo_button.set(state=can if app.undo_items else 'disabled')
        self.redo_button.set(state=can if app.redo_items else 'disabled')
        self.place_tools()
        self.region()
        boxes, self.boxes = getattr(self, 'boxes', None), (app.active_tab, set(self.nodes), self.bounds)
        if self.nodes and boxes and boxes[0] == app.active_tab and boxes != self.boxes and not self.in_sight():   # folded away from here
            view['pan'] = None
            self.region()
        self.redraw()

    def in_sight(self):
        c, z = self.canvas, self.z
        x0, y0 = c.canvasx(0) / z, c.canvasy(0) / z
        x1, y1 = x0 + c.winfo_width() / z, y0 + c.winfo_height() / z
        return c.winfo_width() < 50 or any(n.x < x1 and n.x + n.w > x0 and n.y < y1 and n.y + n.h > y0 for n in self.nodes.values())

    def region(self):
        z, c = self.z, self.canvas
        w, h = max(c.winfo_width(), 200), max(c.winfo_height(), 200)
        x0, y0, x1, y1 = (v * z for v in self.bounds)
        c.configure(scrollregion=(round(x0 - w * PAST), round(y0 - h * PAST), round(x1 + w * PAST), round(y1 + h * PAST)))
        pan = self.view().get('pan')
        if pan is None:
            # T30 (flow.png): the first box near the top, the boxes in the middle
            # across when they fit (before, a short flow stood low in the middle).
            x0, y0, x1, _ = self.bounds
            pan = (x0 - 34 if x1 - x0 + 68 > w / z else (x0 + x1 - w / z) / 2, y0 - 24)
            self.look_at(*pan)
            if c.winfo_width() < 50:            # not on the screen yet: placed when it is (12-27: kept, and the first press moved it)
                self.view()['pan'] = None
            return
        self.look_at(*pan)

    def look_at(self, x, y):
        """Put this place (logical) at the top left corner."""
        c, z = self.canvas, self.z
        a, b, d, e = (float(v) for v in c.cget('scrollregion').split())
        c.xview_moveto((x * z - a) / max(1, d - a))
        c.yview_moveto((y * z - b) / max(1, e - b))
        self.remember()

    def remember(self):
        z = self.z
        self.view()['pan'] = (self.canvas.canvasx(0) / z, self.canvas.canvasy(0) / z)

    def place_tools(self):
        """What does not fit gives way: below, two of the buttons go into the
        menu beside them; above, what is also told elsewhere."""
        p, w = t.px, self.winfo_width()
        if w < p(100):
            return
        tools = (self.move_button, self.align_button, self.lines_button, self.level_button)
        room = w - p(64) - sum(b.winfo_reqwidth() for b in (*self.floats[0].inner.pack_slaves(), self.level_button))
        for b in (self.align_button, self.move_button, self.lines_button):      # the last of these goes first
            room -= b.winfo_reqwidth()
            if room < 0:
                b.pack_forget()
            elif not b.winfo_manager():
                b.pack(side='left', before=next(q for q in tools[tools.index(b) + 1:] if q.winfo_manager()))
        room = w - self.back.winfo_reqwidth() - p(40) - self.tab_button.winfo_reqwidth()
        for part, pad in ((self.count, p(32)),):
            room -= part.winfo_reqwidth() + pad
            if room < 0:
                part.pack_forget()
            elif not part.winfo_manager():
                part.pack(side='left', padx=pad // 2)

    built_of = None         # the steps the boxes were laid out from

    def first_look(self):
        return False

    def resized(self, _=None):
        self.place_tools()
        if self.built_of is not self.app.tab_steps:     # another work is opened and refresh() follows: these boxes
            return                                      # are of steps that are gone (12-27, 새 작업 with a node open)
        if self.first_look():
            return
        pan = self.view().get('pan')
        self.region()
        if pan:
            self.look_at(*pan)
        # Another size moves no box: only what came into sight is drawn (all of it anew for every step of a window
        # being made wider took 21 ms, 18 of them for the dots).
        if self.canvas.find_withtag('grid'):
            self.draw_grid()
            self.draw_visible()
        else:
            self.redraw()

    def redraw(self):
        self.canvas.delete('all')
        self.drawn.clear()
        self.draw_grid()
        self.draw_visible()

    grid_size = None        # of the dots drawn now

    def draw_grid(self):
        c = self.canvas
        z = self.view()['zoom']
        step = max(8, round(t.px(22) * (z if z >= .6 else z * 2)))
        w, h = (-(-(v + 2 * step) // 512) * 512 for v in (c.winfo_width(), c.winfo_height()))      # one picture for many sizes

        def make():
            from PIL import Image, ImageDraw
            im = Image.new('RGB', (w, h), t.GRID)
            d = ImageDraw.Draw(im)
            r = max(1, t.px(1))
            for y in range(0, h, step):
                for x in range(0, w, step):
                    d.rectangle((x, y, x + r - 1, y + r - 1), fill=t.DOTS)
            return im
        if self.grid_size == (w, h, step, t.LOOK[0]) and c.find_withtag('grid'):
            self.place_grid()
            return
        self.grid_size = w, h, step, t.LOOK[0]
        c.delete('grid')
        self.grid_step = step
        self.grid_image = t.PICTURES.get(('grid', w, h, step), make)
        c.create_image(0, 0, image=self.grid_image, anchor='nw', tags='grid')
        c.tag_lower('grid')
        self.place_grid()

    def place_grid(self):
        c, s = self.canvas, getattr(self, 'grid_step', 20)
        c.coords('grid', c.canvasx(0) // s * s - s, c.canvasy(0) // s * s - s)

    def draw_visible(self):
        c, z = self.canvas, self.z
        x0, y0 = c.canvasx(0) / z - 40, c.canvasy(0) / z - 40
        x1, y1 = x0 + c.winfo_width() / z + 80, y0 + c.winfo_height() / z + 80
        want = {n.id for n in self.nodes.values() if n.x < x1 and n.x + n.w > x0 and n.y < y1 and n.y + n.h > y0}
        for i in self.drawn - want:
            c.delete('n:' + i)
        if not c.find_withtag('edge'):
            self.draw_edges()
        for n in self.nodes.values():
            if n.id in want - self.drawn:
                self.draw_node(n)
        self.drawn = want
        self.draw_ports()

    SKIP_WORDS = True

    def draw_edges(self):
        c, z = self.canvas, self.z
        c.delete('edge')
        chosen = self.app.selected
        self.labels = []
        for n, e in enumerate(self.edges):
            tag = ('edge', f'e{n}')
            near = bool(e.uids & chosen) or self.edge is e
            color = t.ACCENT if near or e.kind in ('yes', 'no') else t.FLOW_LINE
            pts = [v * z for p in e.points for v in p]
            c.create_line(*pts, fill=color, width=max(1, t.px(2.4 if self.edge is e else 1.8) * min(1, self.view()['zoom'] * 1.2)),
                          smooth=e.kind in ('yes', 'no', 'again', 'back') or len(e.points) == 4 and not e.ref[1] == 'next', splinesteps=24,
                          arrow='last', arrowshape=(9 * z, 10 * z, 4.5 * z), tags=tag, **(dict(dash=(5, 4)) if e.dashed else {}))
            x, y = e.points[0]
            if e.kind in ('yes', 'no'):
                r = 4.5 * z
                c.create_oval(x * z - r, y * z - r, x * z + r, y * z + r, fill=t.ACCENT, outline=t.WHITE, width=max(1, z), tags=tag)
            if e.label and z > .3:
                mx, my = middle(e.points)
                f = t.font(12.5 * self.view()['zoom'], True)
                w = self.measure(e.label, f) + 18 * z
                c.create_image(mx * z, my * z, image=t.round_rect(w, 24 * z, 12 * self.view()['zoom'], t.TINT2, back=None), tags=tag)
                c.create_text(mx * z, my * z, text=e.label, font=f, fill=t.INK, tags=tag)
        for pts in getattr(self, 'skips', ()):
            # Not an 'e<n>' line: it cannot be chosen or cut.
            c.create_line(*[v * z for p in pts for v in p], fill=t.FAINT, width=max(1, t.px(1.6)), dash=(6, 5),
                          smooth=True, splinesteps=24, arrow='last', arrowshape=(9 * z, 10 * z, 4.5 * z), tags=('edge', 'skipline'))
            if z > .3 and self.SKIP_WORDS:
                mx, my = middle(pts)
                if len(pts) == 4 and pts[1][0] == pts[2][0]:        # round the left side: the words left of the line
                    c.create_text((pts[1][0] - 6) * z, my * z, text='꺼진 단계 건너뜀', font=t.font(11.5 * self.view()['zoom']),
                                  fill=t.MUTED, anchor='e', tags=('edge', 'skipline'))
                    continue
                c.create_text(mx * z, my * z - 12 * z, text='꺼진 단계 건너뜀', font=t.font(11.5 * self.view()['zoom']),
                              fill=t.MUTED, tags=('edge', 'skipline'))
        self.draw_handle()

    def draw_handle(self):
        """What the chosen line offers: add a step in it, or take it away."""
        c, z, e = self.canvas, self.z, self.edge
        c.delete('handle')
        if e is None or e not in self.edges or not self.app.editable():
            return
        x, y = middle(e.points)
        if e.label:
            y += 28
        elif abs(e.points[0][1] - e.points[-1][1]) < 1:
            y += self.handle_off and self.handle_off + t.px(18) / z     # below the boxes: between them it lay on the arrow
        text, f = '단계 추가' if e.kind == 'next' else '연결 해제', t.font(13, True)
        c.create_image(x * z, y * z, image=t.round_rect(self.measure(text, f) + t.px(20), t.px(28), 6, t.ACCENT), tags='handle')
        c.create_text(x * z, y * z, text=text, font=f, fill=t.WHITE, tags='handle')

    def text(self, x, y, text, size=14, bold=False, fill=None, anchor='w', room=None, tags=()):
        zoom = self.view()['zoom']
        if size * zoom < 5:
            return 0
        f = t.font(size * zoom, bold)
        if room:
            text = self.measure.fit(text, f, room * self.z)
        self.canvas.create_text(x * self.z, y * self.z, text=text, font=f, fill=fill or t.INK, anchor=anchor, tags=tags)
        return self.measure(text, f) / self.z

    def picture(self, x, y, image, anchor='center', tags=()):
        self.canvas.create_image(round(x * self.z), round(y * self.z), image=image, anchor=anchor, tags=tags)

    def draw_node(self, n):
        tags = ('node', 'n:' + n.id)
        getattr(self, 'draw_' + n.kind)(n, tags)

    def shape(self, n, tags, fill='', outline='', line=1, radius=8):
        zoom = self.view()['zoom']
        self.picture(n.x, n.y, t.round_rect(n.w * self.z, n.h * self.z, max(2, radius * zoom), fill, t.NODE_EDGE if outline == '' else outline, max(1, round(line * t.SCALE[0]))),
                     'nw', tags)

    def halo(self, n, tags, by, fill):
        """A soft ground around a box: it runs, or it has just lit up."""
        around = Node('', '', None, n.w + 2 * by, n.h + 2 * by)
        around.x, around.y = n.x - by, n.y - by
        self.shape(around, tags, fill, None, radius=10 + by)

    def rule(self, n, y, tags):
        z = self.z
        self.canvas.create_line((n.x + 16) * z, y * z, (n.x + n.w - 16) * z, y * z, fill=t.LINE, tags=tags)

    def look_of(self, uid, inner=()):
        """(outline, width, colour, note) for a step's state."""
        app = self.app
        state, note = app.states.get(uid, ('', ''))
        if not state or state == 'done':
            for c in inner:
                if app.states.get(c['id'], ('',))[0] in LIVE:
                    state, note = app.states[c['id']]
                    break
        look = state_look(state)
        outline, width = (t.ACCENT, 2) if uid in app.selected else (t.NODE_EDGE, 1)
        if look and state != 'done':
            outline, width = look[1], 2
        return outline, width, look and look[1], note

    def draw_step(self, n, tags):
        s, app = n.step, self.app
        inner = list(core.walk(s['children'] + s['otherwise'])) if n.data['short'] else ()
        outline, width, color, note = self.look_of(s['id'], inner)
        state = app.states.get(s['id'], ('',))[0]
        if state in ('running', 'lit'):
            self.halo(n, tags, 6, t.LIT_GLOW if state == 'lit' else t.HALO)
        chosen = s['id'] in app.selected
        self.shape(n, tags, t.TINT2 if chosen else t.WHITE, outline, width)
        if chosen:      # P1-04: chosen as in the list, a bar of the accent at the left
            z = self.z
            self.canvas.create_rectangle(n.x * z + max(2, t.px(2)), (n.y + 8) * z, n.x * z + max(2, t.px(2)) + max(2, t.px(3) * self.view()['zoom']),
                                         (n.y + n.h - 8) * z, fill=t.ACCENT, outline='', tags=tags)
        ink = t.OFF_INK if not s['enabled'] else t.CHOSEN_INK if chosen else t.INK
        y = n.y + HEAD / 2 + 1
        title, _ = app.caption(s)
        keys = em.keys_of(s)
        if keys:
            title = '키 입력'
        top, x = app.top_numbers.get(s['id']), n.x + 16
        no = f'{top + 1:02}' if top is not None else getattr(self, 'numbers', {}).get(s['id'])
        if no:      # T30: a step inside another (하나씩) has its list number (2.1) too
            x += max(30, self.text(x, y, no, 13, fill=t.MUTED, tags=tags) + 10)
        self.text(x, y, title, 15, True, ink, room=n.x + n.w - 14 - x, tags=tags)
        y = n.y + HEAD
        mid, zoom = n.x + n.w / 2, self.view()['zoom']
        if n.data['art'] == 'image' and s['image'] not in app.project['images']:
            self.text(mid, y + 10, '이미지를 선택하세요', 13, fill=t.RED, anchor='center', tags=tags)
        elif n.data['art'] == 'image':
            w, h = n.w - 28, THUMB
            self.picture(n.x + 14, y, t.PICTURES.get(('check', round(w * self.z), round(h * self.z)),
                         lambda: t.draw_checker(round(w * self.z), round(h * self.z), max(3, round(7 * self.z)))), 'nw', tags)
            photo = app.thumb(s['image'], ((w - 40) * zoom, (h - 16) * zoom))
            if photo:
                self.picture(mid, y + h / 2, photo, tags=tags)
        elif n.data['art'] == 'keys':
            self.keys(s, mid, y + 18, tags, n.w - 24)
        elif n.data['art'] == 'path':
            size = ((n.w - 40) * zoom, 62 * zoom)
            photo = app.path_thumb(s, size) if path_group.is_path(s) else app.thumbnail(
                s['preview'], s['id'], (round(size[0] * t.SCALE[0]), round(size[1] * t.SCALE[0])))
            if photo:
                self.picture(mid, y + 32, photo, tags=tags)
        for i, (words, fill) in enumerate(n.data['words']):
            self.text(n.x + 16, y + 8 + 24 * i, words, 13, fill=fill, room=n.w - 30, tags=tags)
        if n.data['short'] or n.data['opened']:
            yy = n.y + n.h - 19
            self.rule(n, yy - 17, tags)
            if note and n.data['short']:
                self.text(n.x + 16, yy, note, 13, fill=color, room=n.w - 80, tags=tags)
            else:
                self.summary(s, n.x + 16, yy, n.w - 84, tags)
            self.text(n.x + n.w - 14, yy, '펼치기' if n.data['short'] else '접기', 13, fill=t.NAVY, anchor='e', tags=tags)
        if note and not n.data['short']:
            self.text(n.x + n.w - 4, n.y - 12, note, 13, True, color, anchor='e', tags=tags)
        if not s['enabled']:
            self.text(n.x + 16, n.y - 11, '꺼짐', 13, True, t.OFF_TAG_INK, tags=tags)

    def keys(self, s, mid, y, tags, room):
        (names, mode), note = em.keys_of(s), em.key_note(s)
        caps = [t.keycap(em.key_text(k), 28 * self.z, scaled=False) for k in names]
        tail = self.measure(note, t.font(13 * self.view()['zoom'])) / self.z + 10 if note else 0
        wide = lambda k: sum(c.width() / self.z for c in caps[:k]) + 18 * (k - 1) + tail
        show = len(caps)
        while show > 1 and wide(show) > room - (20 if show < len(caps) else 0):
            show -= 1
        x = mid - wide(show) / 2
        for n, cap in enumerate(caps[:show]):
            if n:
                self.text(x + 9, y, '+' if mode == 'chord' else '→', 13, fill=t.MUTED, anchor='center', tags=tags)
                x += 18
            self.picture(x, y, cap, 'w', tags)
            x += cap.width() / self.z
        if show < len(caps):
            self.text(x + 4, y, '…', 13, fill=t.MUTED, tags=tags)
        elif note:
            self.text(x + 10, y, note, 13, tags=tags)

    def summary(self, s, x, y, room, tags):
        """'왼쪽 클릭, 0.5초 대기 외 1개'"""
        f, parts = t.font(13 * self.view()['zoom']), em.summary(s)
        for k in range(len(parts), 0, -1):
            text = ', '.join(parts[:k]) + (f' 외 {len(parts) - k}개' if k < len(parts) else '')
            if self.measure(text, f) / self.z <= room or k == 1:
                self.text(x, y, text, 13, room=room, tags=tags)
                return

    def rows_of(self, n):
        """[(row, its top)] of a card or group."""
        y = n.y + n.data.get('top', 0)
        for row in n.rows:
            yield row, y
            y += row[0]

    def draw_card(self, n, tags):
        owner, app = n.step, self.app
        inside = {s['id'] for s in core.walk(owner[n.data['branch']])}
        self.shape(n, tags, outline=t.ACCENT if inside & app.selected else t.GROUP_EDGE, radius=12)
        if n.data['title']:
            self.text(n.x + 18, n.y + 25, n.data['title'], 16, True, tags=tags)
        for (h, kind, s, depth, label), y in self.rows_of(n):
            x, mid = n.x + 14 + depth * 18, y + h / 2
            if kind == 'step':
                self.draw_row(n, s, x, y, h, tags, label)
            elif kind == 'add':
                if len(n.rows) > 1:
                    self.rule(n, y + 3, tags)
                self.text(n.x + n.w / 2, mid + 2, '행동 추가', 15, True, t.ACCENT, anchor='center', tags=tags)
            else:
                text = f'{s.get("retry_wait", 1.):g}초 기다리기' if kind == 'wait' else f'다시 찾기 {s["retry_count"]}회까지'
                self.frame_row(n, x, y, h, tags)
                if label:
                    x += self.text(x + 12, mid, label, 12, True, t.ACCENT, tags=tags) + 8
                self.text(x + 14, mid, text, 14, tags=tags)

    def frame_row(self, n, x, y, h, tags, fill='', outline=''):
        """The box of one row in a card or a group."""
        self.picture(x, y + 3, t.round_rect((n.x + n.w - 14 - x) * self.z, (h - 6) * self.z, max(2, 5 * self.view()['zoom']), fill, t.LINE if outline == '' else outline), 'nw', tags)

    def draw_row(self, n, s, x, y, h, tags, label=''):
        app, mid = self.app, y + h / 2
        state, note = app.states.get(s['id'], ('', ''))
        look, chosen = state_look(state), s['id'] in app.selected
        self.frame_row(n, x, y, h, tags, t.TINT2 if chosen else look and look[0] or t.WHITE, None if chosen else look[1] if look else t.LINE)
        ink = t.INK if s['enabled'] else t.OFF_INK
        right = n.x + n.w - 26
        if look:
            right -= self.text(right, mid, note, 12, True, look[1], anchor='e', room=80, tags=tags) + 8
        elif not s['enabled']:
            right -= self.text(right, mid, '꺼짐', 12, True, t.OFF_TAG_INK, anchor='e', tags=tags) + 8
        x += 12
        no = getattr(self, 'numbers', {}).get(s['id'])
        if no:      # T30: the list's number (2.1) in the flow too
            x += self.text(x, mid, no, 12, fill=look[1] if look else t.MUTED, tags=tags) + 8
        if label:
            x += self.text(x, mid, label, 12, True, t.ACCENT, tags=tags) + 8
        title, desc = app.caption(s)
        if em.keys_of(s):
            title = em.key_words(s)
        elif s['kind'] == 'text' and desc:
            title = f'글자 입력 · {desc}'
        self.text(x, mid, title, 14, chosen, ink, room=right - x, tags=tags)

    def draw_group(self, n, tags):
        g, steps, app = n.data['group'], n.data['steps'], self.app
        any_chosen = any(s['id'] in app.selected for s in steps)
        closed = n.data.get('closed')
        self.shape(n, tags, outline=t.ACCENT if any_chosen and closed or app.group_shown == g['id'] else t.GROUP_EDGE, radius=12)
        self.group_head(n, g, steps, tags, not closed)
        zoom = self.view()['zoom']
        if closed:
            states = [app.states.get(s['id'], ('', ''))[0] for s in steps]
            live = next((s for s, q in zip(steps, states) if q in LIVE), None)
            if live is not None:
                q, note = app.states[live['id']]
                self.text(n.x + 20, n.y + 62, f'{app.caption(live)[0]} · {note}', 14, True, state_look(q)[1], room=n.w - 40, tags=tags)
            elif self.pictured(steps):
                for i, s in enumerate(steps[:15]):
                    x, y = n.x + 14 + (i % 5) * 61, n.y + 50 + (i // 5) * 50
                    self.picture(x, y, t.round_rect(56 * self.z, 42 * self.z, 5 * zoom, t.PICTURE_BG, t.LINE), 'nw', tags)
                    photo = app.thumb(s['image'], (46 * zoom, 30 * zoom)) if s['image'] in app.project['images'] else None
                    if i == 14 and len(steps) > 15:
                        self.text(x + 28, y + 21, f'외 {len(steps) - 14}', 12, fill=t.MUTED, anchor='center', tags=tags)
                    elif photo:
                        self.picture(x + 28, y + 21, photo, tags=tags)
                    else:
                        self.text(x + 28, y + 21, app.caption(s)[0], 11, anchor='center', room=48, tags=tags)
            else:
                for i, line in enumerate(self.name_lines(steps)):
                    self.text(n.x + 20, n.y + 60 + 22 * i, line, 14, fill=t.MUTED, room=n.w - 36, tags=tags)
            return
        for (h, _, s, _, _), y in self.rows_of(n):
            chosen = s['id'] in app.selected
            state, note = app.states.get(s['id'], ('', ''))
            for child in core.walk(s['children'] + s['otherwise']):
                if state in ('', 'done') and app.states.get(child['id'], ('',))[0] in LIVE:
                    state, note = app.states[child['id']]
            look, mid = state_look(state), y + h / 2
            self.frame_row(n, n.x + 14, y, h, tags, t.TINT2 if chosen else look and look[0] or t.WHITE, None if chosen else look[1] if look else t.LINE)
            ink = t.INK if s['enabled'] else t.OFF_INK
            self.text(n.x + 30, mid, f'{app.top_numbers.get(s["id"], 0) + 1:02}', 14, fill=look[1] if look else t.MUTED, tags=tags)
            x, right = n.x + 72, n.x + n.w - 26
            if s['image'] in app.project['images']:
                photo = app.thumb(s['image'], (50 * zoom, 28 * zoom))
                if photo:
                    self.picture(x + 25, mid, photo, tags=tags)
                    x += 60
            if look:
                right -= self.text(right, mid, note, 12, True, look[1], anchor='e', room=100, tags=tags) + 8
            elif not s['enabled']:
                right -= self.text(right, mid, '꺼짐', 12, True, t.OFF_TAG_INK, anchor='e', tags=tags) + 8
            elif len(s['children']) + len(s['otherwise']) > 1:
                right -= self.text(right, mid, f'행동 {len(s["children"]) + len(s["otherwise"])}개', 12, fill=t.MUTED, anchor='e', tags=tags) + 8
            self.text(x, mid, em.key_words(s) if em.keys_of(s) else app.caption(s)[0], 15, True, ink, room=right - x, tags=tags)
            if chosen and s['kind'] in em.CONTAINERS:
                r = 5 * self.z
                x0 = (n.x + n.w) * self.z
                self.canvas.create_oval(x0 - r, mid * self.z - r, x0 + r, mid * self.z + r, fill=t.ACCENT, outline=t.WHITE, tags=tags)

    def group_head(self, n, g, steps, tags, open_):
        y = n.y + 27
        on = 'off' not in g
        w = self.text(n.x + 20, y, g['name'], 16, True, t.INK if on else t.OFF_INK, room=n.w - 190, tags=tags)
        self.text(n.x + 34 + w, y, f'{len(steps)}개' + ('' if on else '  꺼짐'), 14, fill=t.MUTED, tags=tags)
        self.text(n.x + n.w - 18, y, '접기' if open_ else '펼치기', 14, fill=t.NAVY, anchor='e', tags=tags)
        if self.menu_shown(g['id'], steps):
            self.text(n.x + n.w - 74, y, '메뉴', 14, fill=t.NAVY, anchor='e', tags=tags)

    def menu_shown(self, gid, steps):
        app = self.app
        return app.editable() and (app.group_shown == gid or any(s['id'] in app.selected for s in steps))

    def draw_wrap(self, n, tags):
        """T30: the frame of a loop (or a one-branch condition) and its steps,
        behind everything else (drawn also when it comes into sight later)."""
        inside = {c['id'] for c in core.walk([n.step])}
        self.shape(n, tags, t.WHITE, t.ACCENT if inside & self.app.selected else t.GROUP_EDGE, radius=12)
        self.canvas.tag_lower('n:' + n.id)
        if self.canvas.find_withtag('grid'):
            self.canvas.tag_lower('grid')

    def draw_frame(self, n, tags):
        self.shape(n, tags, t.GROUP_BG, t.GROUP_EDGE, radius=12)
        self.group_head(n, n.data['group'], n.data['steps'], tags, True)

    def ports_of(self, n):
        """[(port, x, y)] where a line can be pulled from a step's box."""
        s = n.step
        out = []
        top = self.app.top_numbers.get(s['id']) is not None
        board = self.app.tab_options.get('board')
        if s['kind'] in em.CONTAINERS:
            both = s['kind'] in em.YES_NO and not self.app.no_other(s)
            out.append(('yes', *self.port_place(n, 'yes', both)))
            if both:
                out.append(('no', *self.port_place(n, 'no')))
        if not (board and top):
            out.append(('next', *self.port_place(n, 'next')))
        return out

    def draw_ports(self):
        c, z = self.canvas, self.z
        c.delete('port')
        self.ports = []
        if not self.app.editable() or self.view()['zoom'] < .4:
            return
        shown = {self.app.main_selected(), self.hover}
        for n in self.nodes.values():
            if n.kind != 'step' or n.step['id'] not in shown or n.id not in self.drawn:
                continue
            names = em.branch_names(n.step['kind'])
            for port, x, y in self.ports_of(n):
                self.ports.append((n.step['id'], port, x, y))
                r = 6 * z
                c.create_oval(x * z - r, y * z - r, x * z + r, y * z + r, fill=t.WHITE, outline=t.ACCENT, width=max(1, 2 * z), tags='port')
                if port != 'next' and not any(e.ref == (n.step['id'], port) for e in self.edges):
                    self.text(x + 12, y, names[port == 'no'], 11, fill=t.ACCENT, tags='port')
        c.tag_raise('handle')

    def paint(self, uid):
        """One step changed its look."""
        n = self.nodes.get(self.spot.get(uid, (None,))[0])
        entries = None
        if n is None:
            entries = em.index(self.app.tab_steps)
            for a, _ in em.ancestors(entries, uid):
                if a in self.spot:
                    n = self.nodes[self.spot[a][0]]
                    break
        if n is None:
            gid = next((s.get('group') for s in self.app.tab_steps if s['id'] == uid), None)
            n = self.nodes.get('g:' + str(gid))
        for node in {n, *(m for m in self.nodes.values() if m.kind == 'card' and m.step['id'] == uid)}:
            if node is not None and node.id in self.drawn:
                self.canvas.delete('n:' + node.id)
                self.draw_node(node)

    def repaint(self):
        """The selection changed: cards beside a group may change too."""
        self.refresh()

    def reveal(self, uid, center=False):
        entries = em.index(self.app.tab_steps)
        if uid not in entries:
            return
        if uid not in self.spot:
            gid = entries[em.top_of(entries, uid)].step.get('group')
            if gid in self.view()['closed']:
                self.view()['closed'].discard(gid)
                self.refresh()
        if uid not in self.spot and self.app.main_selected() == uid:
            around = [entries[a].step for a, _ in em.ancestors(entries, uid)]
            if any(self.folds(s) for s in around) and not any(s.get('group') for s in around):
                self.view()['open'].update({s['id']: True for s in around if self.folds(s)})
                self.refresh()
        place = self.spot.get(uid) or next((self.spot[a] for a, _ in em.ancestors(entries, uid) if a in self.spot), None)
        if place is None:
            return
        x0, y0, x1, y1 = place[1]
        c, z = self.canvas, self.z
        w, h = c.winfo_width() / z, c.winfo_height() / z
        left, top = c.canvasx(0) / z, c.canvasy(0) / z
        # The boxes that belong to it (its actions) come along when they fit.
        around = self.nodes.get(place[0])
        heads = [(around.x, around.y, around.x + around.w, around.y + 50)] if around is not None and around.kind == 'group' else []
        for box in heads + [self.nodes[i].box() for i in self.inside(entries[uid].step) if i in self.nodes]:
            wide = min(x0, box[0]), min(y0, box[1]), max(x1, box[2]), max(y1, box[3])
            if wide[2] - wide[0] < w - 80 and wide[3] - wide[1] < h - 60:
                x0, y0, x1, y1 = wide

        if 0 < x0 - self.bounds[0] < 150:       # the number before the first box of a line comes along
            x0 = self.bounds[0]

        b0, b1, b2, b3 = self.bounds
        if left <= b0 and top <= b1 and b2 <= left + w and b3 <= top + h:
            return                              # all of it is in sight: a running step moves nothing

        def near(a, b, at, size, before, after, first):
            if a < at + before or b > at + size - after:
                if center:          # in the middle, but no empty space before the first box
                    return min(a - before, max(first - before, (a + b - size) / 2))
                return a - before if a < at + before else min(a - before, b - size + after)
            return at
        go = near(x0, x1, left, w, 40, 40, self.bounds[0]), near(y0, y1, top, h, 30, 30, self.bounds[1])
        if go != (left, top):
            self.look_at(*go)
            self.moved()

    def shows(self, x, y, least=48):
        """Is some box to be seen with this place at the top left?"""
        w, h = self.canvas.winfo_width() / self.z, self.canvas.winfo_height() / self.z
        return any(min(n.x + n.w, x + w) - max(n.x, x) >= min(least, n.w) and min(n.y + n.h, y + h) - max(n.y, y) >= min(least, n.h)
                   for n in self.nodes.values())

    def moved(self):
        """The canvas was scrolled. Never so far that no box is left to be seen (12-27: an empty
        ground looked as if everything was gone)."""
        z, was = self.z, self.view().get('pan')
        if was and self.shows(*was) and not self.shows(self.canvas.canvasx(0) / z, self.canvas.canvasy(0) / z):
            self.look_at(*was)
        self.remember()
        self.place_grid()
        self.draw_visible()

    def restore_scroll(self):
        pass        # the place is part of the view (pan)

    # -- zoom and place --------------------------------------------------------------------
    def set_zoom(self, zoom, at=None):
        """Keep the place under `at` (canvas pixels; the middle) where it is."""
        c, old = self.canvas, self.z
        zoom = max(ZOOMS[0], min(ZOOMS[-1], zoom))
        ax, ay = at or (c.winfo_width() / 2, c.winfo_height() / 2)
        wx, wy = c.canvasx(ax) / old, c.canvasy(ay) / old
        self.view()['zoom'] = zoom
        self.view()['pan'] = (wx - ax / self.z, wy - ay / self.z)
        self.zoom_label.set(text=f'{zoom * 100:.0f}%')
        self.region()
        self.redraw()

    def zoom_menu(self, button):
        """Every size by a press too: larger was only Ctrl and the wheel (12-27)."""
        now = round(self.view()['zoom'], 2)
        self.app.popup_menu(button, [(f'{v * 100:.0f}%', lambda v=v: self.set_zoom(v), True, v == now) for v in (.5, .75, 1., 1.25, 1.5, 2.)]
                            + [('한눈에 보기', self.fit, True, False)])

    def step_zoom(self, d, at=None):
        now = self.view()['zoom']
        if d > 0:
            self.set_zoom(next((v for v in ZOOMS if v > now + .01), ZOOMS[-1]), at)
        else:
            self.set_zoom(next((v for v in reversed(ZOOMS) if v < now - .01), ZOOMS[0]), at)

    def wheel_zoom(self, e):
        self.step_zoom(1 if e.delta > 0 else -1, (e.x, e.y))
        return 'break'

    def wheel(self, e):
        """It ends where the boxes end, as in any list (dragging the ground goes further)."""
        c, n, k, room = self.canvas, -e.delta / 120 * t.px(72) / self.z, 0 if e.state & 1 else 1, (34, 24)
        place = [c.canvasx(0) / self.z, c.canvasy(0) / self.z]
        ends = self.bounds[k] - room[k], self.bounds[k + 2] + room[k] - (c.winfo_height() if k else c.winfo_width()) / self.z
        low, high = min(ends[0], place[k]), max(*ends, place[k])
        place[k] = max(low, min(high, place[k] + n))
        self.look_at(*place)
        self.moved()

    def fit(self):
        c = self.canvas
        x0, y0, x1, y1 = self.bounds
        w, h = c.winfo_width() / t.SCALE[0], c.winfo_height() / t.SCALE[0]
        zoom = min(1., (w - 60) / max(1, x1 - x0), (h - 50) / max(1, y1 - y0))
        # T30: never smaller than readable (20 steps and more); what is left
        # below is scrolled to, and the chosen step is brought into sight.
        zoom = max(self.fit_least, int(zoom * 20) / 20)
        self.view()['zoom'] = zoom
        across = (x0 + x1 - w / zoom) / 2 if x1 - x0 + 60 / zoom <= w / zoom else x0 - 30 / zoom
        self.view()['pan'] = (across, y0 - 24)
        self.zoom_label.set(text=f'{zoom * 100:.0f}%')
        self.region()
        self.redraw()
        uid = self.app.main_selected()
        if uid in self.spot and (x1 - x0 > w / zoom or y1 - y0 > h / zoom):
            self.reveal(uid)

    def align(self):
        """Forget the places set by hand (the steps stay as they are).
        T30: and lay the boxes out as flow.png (one middle line, frames)."""
        self.app.arrange(lambda: (self.view().update(stack=True), self.view()['pos'].clear()))
        self.view()['pan'] = None
        self.refresh()
        self.fit()

    def pan_start(self, e):
        self.canvas.scan_mark(e.x, e.y)
        self.canvas.configure(cursor='fleur')

    def pan_move(self, e):
        self.canvas.scan_dragto(e.x, e.y, gain=1)
        self.moved()

    def pan_end(self, _=None):
        self.canvas.configure(cursor='')

    # -- pointer ------------------------------------------------------------------------------
    def at(self, e):
        return self.canvas.canvasx(e.x) / self.z, self.canvas.canvasy(e.y) / self.z

    def node_at(self, x, y):
        for n in reversed(list(self.nodes.values())):
            if n.kind not in ('frame', 'wrap') and n.x <= x <= n.x + n.w and n.y <= y <= n.y + n.h:
                return n
        return next((n for n in self.nodes.values() if n.kind == 'frame' and n.x <= x <= n.x + n.w and n.y <= y <= n.y + 50), None)

    def row_in(self, n, y):
        return next(((row, top) for row, top in self.rows_of(n) if top <= y < top + row[0]), (None, 0))

    def step_at(self, x, y):
        """The step drawn at a place (a box, or a row of a card)."""
        n = self.node_at(x, y)
        if n is None:
            return None
        if n.kind == 'step':
            return n.step['id']
        row, _ = self.row_in(n, y)
        return row[2]['id'] if row and row[1] == 'step' else None

    def port_at(self, x, y):
        reach = 12 / self.view()['zoom'] if self.view()['zoom'] > 1 else 12
        return next(((uid, port) for uid, port, px, py in getattr(self, 'ports', ())
                     if abs(px - x) <= reach and abs(py - y) <= reach), None)

    def edge_at(self, x, y):
        c, z = self.canvas, self.z
        for item in c.find_overlapping(x * z - 5, y * z - 5, x * z + 5, y * z + 5):
            for tag in c.gettags(item):
                if tag[0] == 'e' and tag[1:].isdigit():
                    return self.edges[int(tag[1:])]
        return None

    def pointer(self, e):
        x, y = self.at(e)
        uid = self.step_at(x, y)
        if uid != self.hover and self.port_at(x, y) is None:
            self.hover = uid
            self.draw_ports()
        busy = self.port_at(x, y) or self.node_at(x, y) or self.edge_at(x, y)
        self.canvas.configure(cursor='hand1' if self.tool == 'hand' else 'hand2' if busy else '')

    def down(self, e):
        self.canvas.focus_set()
        app, (x, y) = self.app, self.at(e)
        self.press, self.drag = dict(x=e.x, y=e.y, wx=x, wy=y), None
        if self.tool == 'hand':
            self.press['what'] = 'pan'
            self.pan_start(e)
            return
        if self.edge is not None and self.canvas.find_withtag('handle'):
            a, b, c, d = self.canvas.bbox('handle')
            if a <= self.canvas.canvasx(e.x) <= c and b <= self.canvas.canvasy(e.y) <= d:
                self.press = None
                self.use_handle(e)
                return
        port = self.port_at(x, y)
        if port and app.editable():
            self.press.update(what='line', port=port)
            return
        n = self.node_at(x, y)
        if n is None:
            edge = self.edge_at(x, y)
            if edge is not self.edge:
                self.edge = edge
                self.draw_edges()
                for tag in ('node', 'brief', 'port', 'handle'):
                    self.canvas.tag_raise(tag)
            if edge is not None:
                self.press = None
                return
            self.press['what'] = 'band'
            return
        self.edge = None
        self.press.update(what='node', node=n)
        if n.kind in ('group', 'frame'):
            gid = n.data['group']['id']
            if y < n.y + 50:
                if n.x + n.w - 112 < x <= n.x + n.w - 68 and self.menu_shown(gid, n.data['steps']):
                    self.press = None
                    app.group_menu(gid, e.x_root, e.y_root)
                elif x > n.x + n.w - 66:
                    self.press = None
                    self.view()['closed'].symmetric_difference_update({gid})
                    self.refresh()
                else:
                    self.press['later'] = lambda: app.select_group_settings(gid)
                return
            if n.data.get('closed'):
                if self.pictured(n.data['steps']):
                    i = int((x - n.x - 14) // 61) + 5 * int((y - n.y - 50) // 50)
                    if 0 <= i < len(n.data['steps']):
                        self.choose(n.data['steps'][i]['id'], e)
                else:
                    self.press['later'] = lambda: app.select_group_settings(gid)
                return
        row, _ = self.row_in(n, y) if n.rows else (None, 0)
        if n.kind == 'card':
            owner, branch = n.step, n.data['branch']
            if row and row[1] == 'add':
                self.press = None
                items = owner[branch]
                app.add_menu(at=(items, len(items)), owner=owner, x=e.x_root, y=e.y_root)
                return
            if row is None or row[1] != 'step':
                self.choose(owner['id'], e)
                return
        uid = row[2]['id'] if row else n.step['id'] if n.step else None
        if n.kind == 'step' and self.folds(n.step) and not e.state & 5 and x > n.x + n.w - 64:
            if y > n.y + n.h - 38 and (n.data['short'] or n.data['opened']):
                self.press = None
                self.unfold(uid, n.data['short'])
                return
        if uid:
            if row:
                self.press['row'] = uid
            self.choose(uid, e)

    def choose(self, uid, e):
        if e.state & 5:
            self.app.toggle_select(uid)
        elif uid in self.app.selected and len(self.app.selected) > 1:
            if self.press is not None:
                self.press['later'] = lambda: self.app.select([uid])
        elif self.app.selected != {uid}:
            self.app.select([uid])

    def motion(self, e):
        if self.press is None:
            return
        p = self.press
        if self.drag is None:
            if abs(e.x - p['x']) + abs(e.y - p['y']) < t.px(5):
                return
            self.drag = p.get('what')
        x, y = self.at(e)
        c, z = self.canvas, self.z
        if self.drag == 'pan':
            self.pan_move(e)
        elif self.drag == 'band':
            c.delete('band')
            c.create_rectangle(p['wx'] * z, p['wy'] * z, x * z, y * z, outline=t.ACCENT, width=1, dash=(4, 3), tags='band')
        elif self.drag == 'line':
            uid, port = p['port']
            x0, y0 = next((px, py) for u, q, px, py in self.ports if (u, q) == p['port'])
            goal = self.step_at(x, y)
            c.delete('pull')
            c.create_line(x0 * z, y0 * z, x * z, y * z, fill=t.ACCENT, width=t.px(2), dash=(6, 4), arrow='last', tags='pull')
            if goal and goal != uid or (goal == uid and port == 'no'):
                a, b, d, f = self.spot[goal][1]
                c.create_rectangle(a * z - 3, b * z - 3, d * z + 3, f * z + 3, outline=t.ACCENT, width=t.px(2), tags='pull')
        elif self.drag == 'node' and self.app.editable():
            if p.get('row'):
                # A row of a card: to another place in this or another card.
                c.delete('pull')
                where = self.row_target(x, y, p['row'])
                p['where'] = where
                if where:
                    a, b, d = where['line']
                    c.create_line(a * z, b * z, d * z, b * z, fill=t.ACCENT, width=t.px(3), tags='pull')
                title = self.app.caption(em.index(self.app.tab_steps)[p['row']].step)[0]
                c.create_text(x * z + t.px(16), y * z, text=title, font=t.font(13, True), fill=t.ACCENT, anchor='w', tags='pull')
                return
            # A box: only its place changes, never the order.
            n = p['node']
            dx, dy = x - p.get('lx', p['wx']), y - p.get('ly', p['wy'])
            p['lx'], p['ly'] = x, y
            moving = self.with_box(n)
            for m in moving:
                m.x += dx
                m.y += dy
                c.move('n:' + m.id, dx * z, dy * z)
            c.delete('port', 'handle', 'brief')         # (what is told of the box lay on the box itself while it was dragged down, 12-27)
            p['moved'] = n

    def with_box(self, n):
        if n.kind == 'card':
            return [n]
        if n.kind == 'step':
            return [n] + [self.nodes[i] for i in self.inside(n.step)]
        out = [n]
        for s in n.data['steps']:
            out += [self.nodes[i] for i in [s['id'], *self.inside(s)] if i in self.nodes]
        return out

    def row_target(self, x, y, uid):
        """Where a dragged row would go: dict(items, pos, gid, line)."""
        n = self.node_at(x, y)
        if n is None or not n.rows:
            return None
        row, top = self.row_in(n, y)
        if row is None:
            row, top = n.rows[-1], n.y + n.h - 8 - n.rows[-1][0]
        line = (n.x + 10, top, n.x + n.w - 10)
        if row[1] != 'step':
            items = n.step[n.data['branch']] if n.kind == 'card' else self.app.tab_steps
            return dict(items=items, pos=len(items), gid=None, line=line)
        entries = em.index(self.app.tab_steps)
        e = entries[row[2]['id']]
        after = y > top + row[0] / 2
        if after:
            line = (line[0], top + row[0], line[2])
        return dict(items=e.items, pos=e.pos + after, gid=e.step.get('group'), line=line)

    def up(self, e):
        press, drag, self.press, self.drag = self.press, self.drag, None, None
        c = self.canvas
        c.delete('pull', 'band')
        if press is None:
            return
        x, y = self.at(e)
        if press.get('what') == 'pan':
            self.pan_end()
        elif drag is None:
            if press.get('what') == 'line':         # a circle just clicked: what comes there
                self.app.add_from(*press['port'], e.x_root, e.y_root)
            elif press.get('later'):
                press['later']()
            elif press.get('what') == 'band' and not e.state & 5:
                self.app.select([])
        elif drag == 'band':
            x0, x1 = sorted((press['wx'], x))
            y0, y1 = sorted((press['wy'], y))
            tops = {s['id'] for s in self.app.tab_steps}
            hit = [uid for uid, (_, (a, b, d, f)) in self.spot.items() if a < x1 and d > x0 and b < y1 and f > y0 and uid in tops]
            self.app.select(hit)
        elif drag == 'line':
            goal = self.step_at(x, y)
            uid, port = press['port']
            if goal:
                self.app.connect_steps(uid, port, goal)
            else:
                self.app.add_from(uid, port, e.x_root, e.y_root)
        elif drag == 'node':
            if press.get('where'):
                ids = self.app.selected if press['row'] in self.app.selected else {press['row']}
                self.app.move_steps(ids, press['where'])
            elif press.get('moved'):
                n = press['moved']
                self.app.arrange(lambda: self.view()['pos'].update({n.id: (round(n.x), round(n.y))}))

    def cancel(self, _=None):
        if self.press or self.edge:
            self.press = self.drag = self.edge = None
            self.refresh()
            return 'break'
        return None

    def use_handle(self, e):
        edge = self.edge
        uid, port = edge.ref
        if edge.kind == 'next':
            self.app.add_from(uid, 'next', e.x_root, e.y_root, before=getattr(edge, 'data', (None, None))[1])
        else:
            self.edge = None
            self.app.disconnect_steps(uid, port)

    def key_delete(self, _):
        if self.edge is not None and self.edge.kind != 'next':
            uid, port = self.edge.ref
            self.edge = None
            self.app.disconnect_steps(uid, port)
            return 'break'
        return None         # the window deletes the chosen steps

    def double(self, e):
        x, y = self.at(e)
        uid = self.step_at(x, y)
        if uid:
            self.app.open_step(uid)
        return 'break'

    def menu(self, e):
        x, y = self.at(e)
        n = self.node_at(x, y)
        if not self.app.editable():
            return
        uid = self.step_at(x, y)
        if uid:
            if uid not in self.app.selected:
                self.app.select([uid])
            self.app.step_menu(uid, e.x_root, e.y_root)
        elif n is not None and n.kind in ('group', 'frame'):
            self.app.group_menu(n.data['group']['id'], e.x_root, e.y_root)
        elif n is None:
            self.app.add_menu(x=e.x_root, y=e.y_root)

    def key_menu(self, _):
        uid = self.app.main_selected()
        if uid in self.spot:
            a, b, _, f = self.spot[uid][1]
            c, z = self.canvas, self.z
            self.app.step_menu(uid, int(c.winfo_rootx() + a * z - c.canvasx(0)), int(c.winfo_rooty() + f * z - c.canvasy(0)))
        return 'break'

    def key_move(self, d):
        order = [uid for uid in em.index(self.app.tab_steps) if uid in self.spot]
        if order:
            now = self.app.main_selected()
            uid = order[max(0, min(len(order) - 1, order.index(now) + d))] if now in order else order[0]
            self.app.select([uid])
            self.reveal(uid)
        return 'break'

    def help_spots(self):
        """[(control or box on the screen, words)] for the help."""
        c, z = self.canvas, self.z
        out = [(self.add_button, '여기에 다음 단계를 넣어요'), (self.move_button, '켜고 끌면 화면이 움직여요'),
               (self.fit_button, '전체를 한눈에 봐요'), (self.align_button, '상자를 다시 가지런히 놓아요'),
               (self.lines_button, '연결선을 모두 보여 줘요')]
        if self.ports:
            _, port, x, y = self.ports[-1]
            r = t.px(12)
            x, y = round(x * z - c.canvasx(0)), round(y * z - c.canvasy(0))
            if r < x < c.winfo_width() - r and r < y < c.winfo_height() - r:
                x, y = x + c.winfo_rootx(), y + c.winfo_rooty()
                out.insert(0, (lambda: (x - r, y - r, x + r, y + r), '점을 끌어 다음 단계에 이어요'))
        return out

    def file_target(self, x_root, y_root):
        c = self.canvas
        z = self.z
        where = self.row_target(c.canvasx(x_root - c.winfo_rootx()) / z, c.canvasy(y_root - c.winfo_rooty()) / z, None)
        steps = self.app.tab_steps
        return (where['items'], where['pos']) if where else (steps, len(steps))


def curve(p, q):
    """Points of an S-shaped line from p to q."""
    bend = max(30, abs(q[0] - p[0]) / 2)
    out = []
    for i in range(17):
        k = i / 16
        a, b, c, d = (1 - k) ** 3, 3 * (1 - k) ** 2 * k, 3 * (1 - k) * k * k, k ** 3
        out.append((a * p[0] + b * (p[0] + bend) + c * (q[0] - bend) + d * q[0],
                    a * p[1] + b * p[1] + c * q[1] + d * q[1]))
    return out


def middle(points):
    total = [0.]
    for (a, b), (c, d) in zip(points, points[1:]):
        total.append(total[-1] + ((a - c) ** 2 + (b - d) ** 2) ** .5)
    goal = total[-1] / 2
    for n in range(1, len(points)):
        if total[n] >= goal:
            k = (goal - total[n - 1]) / max(1e-6, total[n] - total[n - 1])
            (a, b), (c, d) = points[n - 1], points[n]
            return a + (c - a) * k, b + (d - b) * k
    return points[-1]
