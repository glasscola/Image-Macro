"""v68: the node view across: one row per start step, the path left to right.

Rows stand top to bottom in the order of the steps (on a watch board the
upper row goes first when several are ready at once). A row that another one
leads to goes on in the same line, to its right (12-26: under it, the line
went down and back for every one). Dragging a row's number
moves the row (its priority); moving a box, panning, zooming, aligning or
fitting never does. A box shows the step's picture (or a short word: Q + E,
0.5초 대기, 왼쪽 클릭); its settings are in the panel on the right.

Only the picture lives here: every change goes through the editor (the same
project as the list), so both views always show the same steps.
"""
import time
import tkinter as tk

import boxes
import core
import editor_model as em
import key_node
import node_make
import ui_theme as t
from fit_row import GiveWay
from flow_view import ZOOMS, Edge, FlowView, Node
from list_head import REDO_TIP, SPEED_TIP, UNDO_TIP, speed_words
from node_drop import Dropping, Finding
from node_look import LOW, SMALL, STRIP, TITLE, Looking, draw_dashed

BOX_W, BOX_H, GAP = 176, 112, 64          # a box, the space for the arrow between two
ROW_GAP, LANE, NUMBER_W = 34, 150, 76     # between nodes, a branch's boxes below, the numbers
PAD, HEAD = 16, 34                        # a repeat band around its steps, its title
STATE_WORDS = {'board': '감시 중', 'board_rearm': '감시 중', 'waiting': '차례 기다림', 'queued': '차례 기다림',
               'running': '실행 중', 'error': '실패', 'paused': '일시정지'}
RUN_LOOK = {'running': ('ACCENT', 'WHITE', 3), 'lit': ('LIT_EDGE', 'LIT', 4), 'done': ('GREEN', 'GREEN_BG', 2),
            'error': ('RED', 'WHITE', 3)}         # edge, ground, width of a box while the work runs


class Link(Edge):
    """A line between two boxes: data is (from, to), its points come once all are placed."""
    __slots__ = ('data',)

    def __init__(self, kind, a, b, ref, label='', dashed=False):
        super().__init__(kind, [], {a, b}, ref, label, dashed)
        self.data = (a, b)


def folded(owner, s, first):
    """The click on what its image found, as the image's own box (not a box of its own)."""
    return (first and owner is not None and owner['kind'] == 'image' and s['kind'] == 'click'
            and s.get('source') == owner['id'] and s['enabled'])


def folded_only(s):
    """An image inside a node with nothing but its own click: what is added goes after it."""
    return s['kind'] == 'image' and all(folded(s, c, n == 0) for n, c in enumerate(s['children']))


def on(node):
    """Something in this box is done when it runs."""
    return any(s['enabled'] for s in node.data['steps'])


class RowView(Dropping, Finding, Looking, FlowView):
    name = 'flow'
    live_words = STATE_WORDS
    handle_off = BOX_H / 2

    def __init__(self, parent, app):
        self.home, self.open_ends = {}, set()        # step: the box it stands in; boxes nothing follows
        super().__init__(parent, app)
        self.canvas.bind('<Return>', lambda _: (app.open_step(app.main_selected()) if app.chosen_box() else app.focus_inspector(), 'break')[1])
        self.foot.pack_forget()          # zoom and the rest are in the line above
        self.build_bar()
        self.build_find()
        self.build_mouse_line()
        self.links = []
        self.led = None                  # (run, line) the view goes along with
        self.to_show = self.turning = None
        self.turned = 0.

    # -- the line above the canvas (03-inspector.png) ---------------------------------------------
    def build_bar(self):
        p = t.px
        bar = self.bar = tk.Frame(self, bg=t.WHITE)
        bar.pack(side='top', fill='x', before=self.canvas)
        tk.Frame(self, bg=t.LINE, height=1).pack(side='top', fill='x', before=self.canvas)
        look = dict(kind='ghost', height=36, size=15, pad=12)
        left = tk.Frame(bar, bg=t.WHITE)
        left.pack(side='left', padx=(p(10), 0), pady=p(4))
        # The left side is hidden here, so the works and this one's settings are in this line.
        self.work_button = t.Btn(left, '', lambda: self.app.tab_switcher(self.work_button), kind='select', height=36, size=15, bold=True,
                                 tip='작업 바꾸기')
        self.work_button.pack(side='left', padx=(p(4), p(10)))
        self.capture_button = t.Btn(left, '노드 추가', self.new_node, 'on', height=36, size=15, pad=14, tip='이미지나 키보드로 시작하는 새 노드를 만들어요')
        self.add_row_button = t.Btn(left, '단계 추가', self.add_inside, 'plain', height=36, size=15, pad=12, tip='고른 노드 안에 할 일을 넣어요')
        self.band_button = t.Btn(left, '반복으로 묶기', self.app.wrap_repeat, tip='이어진 단계를 골라 되풀이하게 묶어요', **look)
        for b in (self.capture_button, self.add_row_button, self.band_button):
            b.pack(side='left', padx=(0, p(6)))
        tk.Frame(left, bg=t.LINE, width=max(1, p(1)), height=p(20)).pack(side='left', padx=p(8))
        self.bar_undo = t.Btn(left, '실행 취소', self.app.undo, icon='undo', tip=UNDO_TIP, **look)
        self.bar_redo = t.Btn(left, '다시 실행', self.app.redo, icon='redo', tip=REDO_TIP, **look)
        self.bar_undo.pack(side='left')
        self.bar_redo.pack(side='left')
        right = tk.Frame(bar, bg=t.WHITE)
        right.pack(side='right', padx=(0, p(10)), pady=p(4))
        self.speed = t.Btn(right, '', lambda: self.app.popup_menu(self.speed, self.app.speed_entries()), 'select', height=34, size=14, pad=10,
                           tip=SPEED_TIP)
        self.speed.pack(side='right', padx=(p(6), 0))
        self.bar_zoom = t.Btn(right, '100%', lambda: self.zoom_menu(self.bar_zoom), width=64, tip='크기 고르기', **dict(look, pad=4))
        self.bar_zoom.pack(side='right')
        self.bar_fit = t.Btn(right, '전체 맞춤', self.fit_all, tip='모든 노드가 한눈에 들어오게 해요', **look)
        self.bar_fit.pack(side='right')
        self.bar_align = t.Btn(right, '자동 정렬', self.align, **look)
        self.bar_align.pack(side='right')
        self.bar_find = t.Btn(right, '찾기', self.toggle_find, tip='단계를 이름이나 키로 찾아요 (Ctrl+F)', **look)
        self.bar_find.pack(side='right')
        self.bar_more = t.Btn(right, '더 보기', None, tip='자리가 좁아 넣어 둔 버튼이에요', **look)
        self.bar_more.pack(side='right')
        self.bar_row = GiveWay(self.app, bar, (self.bar_align, self.bar_find, self.bar_fit, self.bar_redo, self.band_button, self.bar_undo, self.bar_zoom),
                               self.bar_more)
        bar.bind('<Configure>', lambda _: self.fit_bar())

    def fit_bar(self):
        if self.bar.winfo_width() > t.px(100):
            self.bar_row.fit(self.bar.winfo_width())

    def new_node(self):
        """A new node always goes under the last one."""
        steps = self.app.tab_steps
        self.app.add_menu(button=self.capture_button, at=(steps, len(steps)))

    def add_inside(self):
        """A step for the chosen node: into it, or after the chosen step of it."""
        app = self.app
        e = em.index(app.tab_steps).get(app.main_selected())
        if e is None:
            app.refuse('먼저 노드를 고르세요. 아직 없으면 ‘노드 추가’를 누르세요.' if app.tab_steps else '‘노드 추가’로 첫 노드를 만드세요.')
            return
        inside = e.step['kind'] in em.CONTAINERS and (e.depth == 0 or not folded_only(e.step))
        at = (e.step['children'], len(e.step['children'])) if inside else (e.items, e.pos + 1)
        owner = e.step if inside else e.parent
        found = inside and e.step['kind'] in em.RECOGNISE
        title = '노드에서 할 일' if e.step['kind'] == 'loop' and inside else node_make.title_of(e.step, 'yes' if inside else 'next')
        node_make.choose(app, at, owner, title, e.step['id'], near=found, anchor=self.add_row_button)

    def all_in_sight(self):
        (x0, y0, x1, y1), z, c = self.bounds, self.z, self.canvas
        x, y = self.view().get('pan') or (x0, y0)
        return x <= x0 and y <= y0 and x1 <= x + c.winfo_width() / z and y1 <= y + c.winfo_height() / z

    def refresh(self):
        whole = self.of == self.app.active_tab and self.nodes and self.all_in_sight()
        super().refresh()
        self.of = self.app.active_tab
        if whole and self.nodes and self.press is None and not self.all_in_sight():
            self.view()['pan'] = None           # what was all in sight has grown: placed anew, not off the edge
            self.region()
            self.redraw()
            if self.app.main_selected() in self.spot:
                self.reveal(self.app.main_selected())
        self.first_look()
        app = self.app
        can = 'normal' if app.editable() else 'disabled'
        for b in (self.capture_button, self.add_row_button, self.band_button):
            b.set(state=can)
        self.paint_speed()
        self.show_mouse_line()
        self.work_button.set(text=app.tab_title(app.active_tab))
        self.bar_undo.set(state=can if app.undo_items else 'disabled')
        self.bar_redo.set(state=can if app.redo_items else 'disabled')
        self.bar_zoom.set(text=f'{self.view()["zoom"] * 100:.0f}%')
        self.fit_bar()

    of = None           # the work that was shown last
    SKIP_WORDS = False  # a repeat that is off says so in its title; the words lay on the node's name (12-27)

    def first_look(self):
        """Everything in sight, once, as soon as the view has its size (12-27: at the first press, and the node went away from under it)."""
        if self.view().get('fitted') or self.canvas.winfo_width() < 50 or not self.nodes:
            return False
        self.view()['fitted'] = True
        self.fit()
        return True

    def paint_speed(self):
        """Also changed while it runs (F11)."""
        app = self.app
        self.speed.set(text=speed_words(app.project.get('run_speed', 1.)), state='normal' if app.editable() or app.runner else 'disabled')

    def set_zoom(self, zoom, at=None):
        super().set_zoom(zoom, at)
        self.bar_zoom.set(text=f'{self.view()["zoom"] * 100:.0f}%')

    def fit(self):
        super().fit()
        self.bar_zoom.set(text=f'{self.view()["zoom"] * 100:.0f}%')

    def fit_all(self):
        """The button: all of it, however small. By itself (first look, 자동 정렬) it stays readable."""
        self.fit_least = ZOOMS[0]
        try:
            self.fit()
        finally:
            del self.fit_least

    # -- layout -----------------------------------------------------------------------------------
    def build(self):
        app, view = self.app, self.view()
        self.nodes, self.edges, self.spot, self.skips, self.links, self.home = {}, [], {}, [], [], {}
        self.built_of = app.tab_steps
        self.ends, self.spans, self.on_line, self.row_of = {}, {}, {}, {}
        places = view['pos']
        y = 0
        for count, line in enumerate(self.in_lines()):
            self.on_line.update((s['id'], count) for s in core.walk([top for _, top in line]))
            self.row_of.update((kind + s['id'], top['id']) for _, top in line for s in core.walk([top]) for kind in ('b:', 'band:'))
            self.lane_low = x = 0.
            deep = max(self.depth_of(top) for _, top in line)
            mid = y + TITLE + 8 + (deep and PAD + HEAD * deep) + BOX_H / 2
            for i, top in line:
                number = Node('row:' + top['id'], 'number', top, NUMBER_W - 16, BOX_H, data=dict(no=i + 1))
                number.x, number.y = x - NUMBER_W, mid - BOX_H / 2
                self.nodes[number.id] = number
                x, self.ends[top['id']] = self.lay([top], None, x, mid, [])
                x += NUMBER_W
            bottom = max(mid + BOX_H / 2, self.lane_low) + (deep and PAD) + LOW
            self.spans.update((top['id'], (y, bottom)) for _, top in line)        # the node's room, its title and repeats included
            y = bottom + ROW_GAP
        for n in self.nodes.values():
            spot = places.get(n.id)
            if spot and n.kind == 'box':        # put a little beside its line by hand: still on it
                n.x, n.y = spot[0], n.y if abs(spot[1] - n.y) < BOX_H / 2 else spot[1]
                number = self.nodes.get('row:' + n.step['id'])
                if number is not None and n.step['id'] in self.goes_on.values():
                    number.x, number.y = n.x - NUMBER_W, n.y        # joined to the one before: its number goes with it
        self.join_lines()
        self.build_lanes()
        self.row_lines()
        for n in self.nodes.values():
            if n.kind == 'box':
                self.spot.update((s['id'], (n.id, n.box())) for s in n.data['steps'])
            elif n.kind == 'band':
                a = self.nodes['lane:' + n.step['id']] if key_node.is_node(n.step) else n
                self.spot.setdefault(n.step['id'], (n.id, (a.x, a.y, a.x + a.w, a.y + (TITLE if a is not n else HEAD))))
        boxes = [n.box() for n in self.nodes.values()] or [(0, 0, 200, 100)]
        self.bounds = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)

    # -- along with the run --------------------------------------------------------------------------
    def follow(self, uid):
        """12-26: while it runs the view turns like the pages of a book: 1 2 3 4, and when 5 comes, 5 6 7 8 with 5 at the left.
        Never step by step to the middle. Of several lines at once only one leads: the chosen node's, or the first that ran."""
        line = self.on_line.get(uid)
        if line is None:
            return
        run = id(self.app.runner)
        if self.led is None or self.led[0] != run:
            self.led = run, line
        lead = self.on_line.get(self.app.main_selected(), self.led[1])
        alone = {self.on_line[s['id']] for s in self.app.tab_steps if s['enabled']} == {line}
        if line != lead and not alone:
            return
        self.to_show = uid
        if self.turning is None:             # what comes in between is passed over: the pages do not flutter
            self.turning = self.after(round(max(60, 400 - (time.monotonic() - self.turned) * 1000)), self.turn)

    def turn(self):
        self.turning = None
        uid, app = self.to_show, self.app
        if not app.runner or app.page is not None or self.press is not None or uid not in self.on_line:
            return
        entries = em.index(app.tab_steps)
        place = self.spot.get(uid) or next((self.spot[a] for a, _ in em.ancestors(entries, uid) if a in self.spot), None)
        if place is None:
            return
        (x0, y0, x1, y1), c, z = place[1], self.canvas, self.z
        w, h, left, top = c.winfo_width() / z, c.winfo_height() / z, c.canvasx(0) / z, c.canvasy(0) / z
        x, y = left, top
        if x0 < left - 1 or x1 > left + w + 1:
            x = max((s for s in self.pages(self.on_line[uid], w) if s <= x0), default=x0 - 24)
        if y0 < top - 1 or y1 > top + h + 1:
            y = min(self.spans[em.top_of(entries, uid)][0] - 24, y0 - 24)
        if (x, y) != (left, top):
            self.turned = time.monotonic()
            self.look_at(x, y)
            self.moved()

    def pages(self, line, w):
        """Where the pages of a line begin (x), for a view w wide: a node is whole on one of them, or where it is
        wider than the view, each of its boxes."""
        out, rows = [], {}
        for n in self.nodes.values():
            if n.kind == 'box' and self.on_line.get(n.step['id']) == line:
                rows.setdefault(self.row_of[n.id], []).append(n)
        for start, boxes in sorted(((self.nodes['row:' + top].x - 8, boxes) for top, boxes in rows.items()), key=lambda r: r[0]):
            if not out or max(n.x + n.w for n in boxes) > out[-1] + w - 8:
                out.append(start)
            for n in sorted(boxes, key=lambda n: n.x):
                if n.x + n.w > out[-1] + w - 8:
                    out.append(n.x - 24)
        return out

    def in_lines(self):
        """The rows as they stand: [[(place among the steps, start step), ...], ...]. One that runs only after another
        (imacro_flow.linked_rows) goes on in that one's line; led to by several, in the first one's."""
        places = {s['id']: (i, s) for i, s in enumerate(self.app.tab_steps)}
        self.goes_on = {}
        for s in self.app.tab_steps:
            goal = s.get('then')
            if s['enabled'] and goal in places and goal not in self.goes_on.values():
                self.goes_on[s['id']] = goal
        led, lines = set(self.goes_on.values()), []
        for uid, place in places.items():
            if uid not in led:
                lines.append([place])
                while uid in self.goes_on:
                    uid = self.goes_on[uid]
                    lines[-1].append(places[uid])
        return lines

    def depth_of(self, s):
        """How many repeat bands stand above this row's line (their titles need room)."""
        inner = [self.depth_of(c) for c in s['children']]
        return (s['kind'] == 'loop' and not key_node.is_node(s)) + max(inner, default=0)

    def lay(self, items, owner, x, y, before):
        """Boxes of `items` on the line y from x. before: the boxes that lead
        into the first. Returns (end x, the boxes that lead out of the last)."""
        exits = before
        for k, part in enumerate(boxes.parts(items)):
            s = part[0]
            if folded(owner, s, k == 0):
                continue
            if s['kind'] == 'loop':
                x, exits = self.band(s, x, y, exits)
                continue
            node = Node('b:' + s['id'], 'box', s, BOX_W, BOX_H, dict(steps=part))
            self.home.update((q['id'], node.id) for q in part)
            node.x, node.y = x, y - BOX_H / 2
            self.nodes[node.id] = node
            for e in exits:
                self.edges.append(Link('next', e, s['id'], (e, 'next'), dashed=not on(node)))
            x += BOX_W + GAP
            if s['kind'] not in em.CONTAINERS:
                exits = [part[-1]['id']]
                continue
            x, exits = self.branches(s, x, y, node)
        return x, exits

    def branches(self, s, x, y, node):
        """맞을 때 along the line, 아닐 때 on a lane below; both lead on to what follows."""
        yes, no = s['children'], s['otherwise']
        words = ('찾으면', '없으면') if s['kind'] in em.RECOGNISE else ('맞을 때', '아닐 때')        # as in node_make.title_of
        end_yes, out_yes = self.lay(yes, s, x, y, [s['id']])
        if out_yes == [s['id']] and yes:     # only the folded click
            out_yes = [s['id']]
        exits = list(out_yes)
        if no:
            low = y + LANE * (1 + self.lanes_below(s))
            self.lane_low = max(self.lane_low, low + BOX_H / 2)
            end_no, out_no = self.lay(no, s, x, low, [])
            first = next((c for c in no if self.box_of(c['id'])), None)
            if first is not None:
                self.edges.append(Link('no', s['id'], first['id'], (s['id'], 'no'), label=words[1]))
            if out_yes and yes:
                for e in self.edges:
                    if e.data[0] == s['id'] and e.kind == 'next':
                        e.kind, e.label, e.ref = 'yes', words[0], (s['id'], 'yes')
                        break
            exits += out_no
            x = max(end_yes, end_no)
        else:
            x = end_yes
        return x, exits

    def lanes_below(self, s):
        return sum(1 for c in core.walk(s['children']) if c['otherwise'])

    def band(self, s, x, y, before):
        """A repeat: its steps on the same line in one band (02-nodes.png). A keyboard node is the whole
        lane itself, so it has no second frame."""
        x0, pad = x, 0 if key_node.is_node(s) else PAD
        band = Node('band:' + s['id'], 'band', s, 0, 0)
        self.nodes[band.id] = band          # first: drawn under its steps
        end, exits = self.lay(s['children'], s, x + pad, y, before)
        if end == x + pad:                  # an empty repeat: room to choose it by
            end += BOX_W + GAP
        depth = self.depth_of(s)
        band.w = end - GAP + pad - x0
        band.x, band.y = x0, y - BOX_H / 2 - pad - HEAD * depth - (PAD if depth and not pad else 0)
        band.h = BOX_H / 2 + y - band.y + pad
        if not s['enabled'] and s['id'] not in self.app.top_numbers:        # (a whole node that is off is passed over by its number)
            self.skips.append([(x0 - GAP / 2, y), (x0 - GAP / 2, band.y - 14), (band.x + band.w + GAP / 2, band.y - 14),
                               (band.x + band.w + GAP / 2, y)])
        return end + 2 * pad, exits or before

    # -- lines --------------------------------------------------------------------------------------
    def box_of(self, uid):
        return self.nodes.get(self.home.get(uid))

    def join_lines(self):
        """Edges get their points now that every box is placed."""
        kept = []
        for e in self.edges:
            a, b = (self.box_of(u) for u in e.data)
            if a is None or b is None:
                continue
            if e.kind == 'no':
                e.points = [(a.x + a.w / 2, a.y + a.h), (a.x + a.w / 2, b.y + b.h / 2), (b.x, b.y + b.h / 2)]
            elif abs((a.y + a.h / 2) - (b.y + b.h / 2)) < 1:
                e.points = [(a.x + a.w, a.y + a.h / 2), (b.x, b.y + b.h / 2)]
            elif b.x < a.x + a.w and b.y > a.y + a.h:       # placed by hand further down and back: between the two lines
                low = (a.y + a.h + b.y) / 2
                e.points = [(a.x + a.w / 2, a.y + a.h), (a.x + a.w / 2, low), (b.x + b.w / 2, low), (b.x + b.w / 2, b.y)]
            else:                           # back from a lane below: up into what follows
                e.points = [(a.x + a.w, a.y + a.h / 2), (b.x - GAP / 2, a.y + a.h / 2),
                            (b.x - GAP / 2, b.y + b.h / 2), (b.x, b.y + b.h / 2)]
            kept.append(e)
        self.edges = kept
        led = {self.home[e.data[0]] for e in kept if e.kind != 'no'}
        self.open_ends = {n.id for n in self.nodes.values() if n.kind == 'box' and n.id not in led}

    def row_lines(self):
        """v68: a line from the end of a row to the start of another row."""
        for top in self.app.tab_steps:
            goal = top.get('then')
            ends = [self.box_of(u) for u in self.ends.get(top['id'], ()) if self.box_of(u)]
            b = self.box_of(goal) if goal else None
            if top['id'] in self.goes_on and self.straight_on(top, ends, b):
                continue
            if not ends or b is None:
                continue
            a = max(ends, key=lambda n: n.x)
            down = b.y > a.y
            y0 = a.y + a.h if down else a.y
            y1 = b.y if down else b.y + b.h
            # Across in the gap before the target's row (above its repeat
            # bands), never through a band's title.
            span = self.spans.get(goal, (b.y, b.y + b.h))
            mid = span[0] - ROW_GAP / 2 if down else span[1] + ROW_GAP / 2
            if goal in self.goes_on.values():       # put elsewhere by hand: its row's room is not where it is
                mid = (a.y + a.h + b.y) / 2 if down else (b.y + b.h + a.y) / 2
            pts = [(a.x + a.w / 2, y0), (a.x + a.w / 2, mid), (b.x + b.w / 2, mid), (b.x + b.w / 2, y1)]
            e = Edge('row', pts, {top['id'], goal}, (top['id'], 'row'), dashed=not b.step['enabled'])
            self.edges.append(e)

    def straight_on(self, top, ends, b):
        """The lines to the number of the row that goes on in the same line. False: a box was put elsewhere by hand."""
        number = self.nodes['row:' + self.goes_on[top['id']]]
        mid, x = number.y + number.h / 2, number.x
        ends = [a for a in ends if a.x + a.w <= x - GAP / 2]
        if not ends or b is not None and (abs(b.y + b.h / 2 - mid) >= 1 or b.x < x + number.w):
            return False
        for a in ends:
            y = a.y + a.h / 2
            bend = [] if abs(y - mid) < 1 else [(x - GAP / 2, y), (x - GAP / 2, mid)]        # from the lane below
            self.edges.append(Edge('row', [(a.x + a.w, y), *bend, (x + 8, mid)], {top['id'], number.step['id']}, (top['id'], 'row'),
                                   dashed=not number.step['enabled']))
        return True

    # -- drawing ------------------------------------------------------------------------------------
    def draw_edges(self):
        super().draw_edges()
        c, z = self.canvas, self.z
        self.lower()
        for n, e in enumerate(self.edges):     # straight lines across, round only at their corners
            for item in c.find_withtag(f'e{n}'):
                if c.type(item) == 'line':
                    c.itemconfigure(item, smooth=False)

    def lower(self):
        """What is drawn under what: the dots, the lanes, the repeats, the lines, the boxes."""
        for tag in ('edge', 'bandbox', 'lanebox', 'grid'):
            self.canvas.tag_lower(tag)

    @staticmethod
    def is_folded(owner, s):
        return folded(owner, s, True)

    def draw_band(self, n, tags):
        s, app = n.step, self.app
        if key_node.is_node(s):
            return                          # its lane shows it all
        chosen = s['id'] in app.selected
        z = self.z
        self.picture(n.x, n.y, t.round_rect(n.w * z, n.h * z, max(2, 12 * self.view()['zoom']),
                                            t.SUMMARY_BG if s['enabled'] else t.SOFT, t.ACCENT if chosen else t.GROUP_EDGE,
                                            max(1, round((2 if chosen else 1.4) * t.SCALE[0]))),
                     'nw', tags + ('bandbox',))
        state, note = app.states.get(s['id'], ('', ''))
        title = (note if '반복' in note else f'반복 {note}') if state == 'running' and note else em.loop_words(s)
        if not s['enabled']:
            title += ' · 꺼짐'
        self.text(n.x + 16, n.y + HEAD / 2 + 2, title, 15, True, t.CHOSEN_INK if s['enabled'] else t.OFF_INK, room=n.w - 30, tags=tags)

    def draw_box(self, n, tags):
        s, app = n.step, self.app
        part, live = n.data['steps'], on(n)
        state, note = boxes.state_of(part, app.states, app.runner is not None)
        chosen = s['id'] in app.selected
        outline, width = (t.ACCENT, 3) if chosen else (t.NODE_EDGE, 1)
        if state in RUN_LOOK:
            edge, ground, width = RUN_LOOK[state]
            outline, fill = t.color(edge), t.color(ground)
        else:
            fill = t.WHITE if live else t.SOFT
        if state == 'lit':
            self.halo(n, tags, 14, t.LIT_GLOW)
        self.shape(n, tags, fill, outline, width, radius=10)
        mid, zoom = n.x + n.w / 2, self.view()['zoom']
        photo = None
        if s['kind'] in em.RECOGNISE and s.get('image') in app.project['images']:
            photo = app.thumb(s['image'], ((n.w - 20) * zoom, (n.h - STRIP - 16) * zoom), grow=2.)
        if photo:
            self.picture(mid, n.y + (n.h - STRIP) / 2 + 2, photo, tags=tags)
            self.draw_strip(n, live, tags)
        elif len(part) > 1:
            self.draw_keys_in(n, part, live, tags)
        else:
            words, kind = self.label(s), {'key': '키 누르기', 'text': '글자 입력'}.get(s['kind'], '')
            kind = '' if kind == words else kind
            self.text(mid, n.y + n.h / 2 - (10 if kind else 0), words, 22 if len(words) <= 9 else 16, True, t.INK if s['enabled'] else t.OFF_INK,
                      anchor='center', room=n.w - 16, tags=tags)
            if kind:
                self.text(mid, n.y + n.h / 2 + 22, kind, 13, fill=t.MUTED, anchor='center', tags=tags)
        tag = '꺼짐' if not live else note if state == 'lit' else STATE_WORDS.get(state, '')
        if tag != note and s['id'] in app.top_numbers and (not live or state != 'lit'):
            tag = ''                        # said in the node's title already
        if tag:
            ink = t.RED if state == 'error' else t.OFF_TAG_INK if not live else t.LIT_INK if state == 'lit' else t.ACCENT
            words = tag + (f' · {note}' if note not in ('', tag) and (state == 'running' or len(part) > 1) else '')
            below = words, ink, t.LIT_GLOW if state == 'lit' else t.WHITE, 15 if state == 'lit' else 12
        if not live:
            z = self.z
            self.canvas.create_rectangle(n.x * z + 2, n.y * z + 2, (n.x + n.w) * z - 2, (n.y + n.h) * z - 2,
                                         outline=t.OFF_INK, dash=(6, 4), tags=tags)
        if tag:
            self.draw_tag(n, *below, tags)

    def draw_keys_in(self, n, part, live, tags):
        """Several keys in one box: what it is, how many, and the first of them."""
        mid, off = n.x + n.w / 2, sum(not s['enabled'] for s in part)
        ink = t.INK if live else t.OFF_INK
        self.text(mid, n.y + 26, boxes.TITLE, 16, True, ink, anchor='center', tags=tags)
        self.text(mid, n.y + 50, f'{len(part)}단계' + (f' · 꺼짐 {off}개' if off and live else ''), 14, fill=t.MUTED, anchor='center', tags=tags)
        z = self.z
        self.canvas.create_line((n.x + 16) * z, (n.y + 68) * z, (n.x + n.w - 16) * z, (n.y + 68) * z, fill=t.LINE, tags=tags)
        self.text(mid, n.y + 88, ', '.join(boxes.word(s) for s in part[:6]), 14, fill=ink, anchor='center', room=n.w - 24, tags=tags)

    def paint(self, uid):
        super().paint(uid)
        c, lane = self.canvas, self.nodes.get('lane:' + uid)
        if lane is not None and lane.id in self.drawn:      # the state of a node is said in its title
            c.delete('n:' + lane.id)
            self.draw_node(lane)
        bands = sorted((n for n in self.nodes.values() if n.kind == 'band' and n.id in self.drawn), key=lambda n: n.w * n.h)
        for n in bands:         # the ground of a repeat drawn anew lay over its boxes until each was drawn again (12-26)
            for item in c.find_withtag('n:' + n.id):
                if 'bandbox' in c.gettags(item):
                    c.tag_lower(item)
        for tag in ('lanebox', 'grid'):
            c.tag_lower(tag)
        for tag in ('found', 'brief', 'port'):
            c.tag_raise(tag)

    def label(self, s):
        """A short word for a step without a picture: Q + E, 0.5초 대기, 왼쪽 클릭."""
        if s['kind'] in em.RECOGNISE:
            return '이미지를 고르세요'
        if s['kind'] == 'text':
            text = ' '.join(s['text'].split())
            return f'“{text[:10]}{"…" if len(text) > 10 else ""}”' if text else '글자 입력'
        return em.short(s).replace('[', '').replace(']', '').replace('  ', ' ').strip()

    # -- a box chosen: a few words below it, never moving anything ----------------------------------
    def draw_visible(self):
        super().draw_visible()
        c = self.canvas
        self.lower()
        self.draw_found()
        self.draw_brief()
        self.draw_empty()

    def draw_empty(self):
        """Before the first node: what a node is, and the place where the first one comes."""
        c = self.canvas
        c.delete('empty')
        if self.app.tab_steps:
            return
        x, y, p = c.canvasx(c.winfo_width() / 2), c.canvasy(c.winfo_height() * .34), t.px
        for dy, text, size, bold, color in ((0, '노드 하나가 창 하나를 맡아서 일해요', 20, True, t.INK),
                                            (36, '여러 개를 만들면 모두 함께 지켜보다가, 이미지가 나타난 노드부터 움직여요.', 15, False, t.MUTED)):
            c.create_text(x, y + p(dy), text=text, font=t.font(size, bold), fill=color, tags='empty')
        w, h, y = p(300), p(84), y + p(120)
        c.create_image(x, y, image=t.PICTURES.get(('dashed', w, h, 'first', t.TINT), lambda: draw_dashed(w, h, p(14), t.TINT, t.ACCENT, max(1, p(1.6)))),
                       tags=('empty', 'first'))
        c.create_text(x, y, text='+ 첫 노드 만들기', font=t.font(18, True), fill=t.ACCENT, tags=('empty', 'first'))

    def on_first(self, e):
        """The pointer is on '첫 노드 만들기'."""
        a = None if self.app.tab_steps else self.canvas.bbox('first')
        return bool(a) and a[0] <= self.canvas.canvasx(e.x) <= a[2] and a[1] <= self.canvas.canvasy(e.y) <= a[3]

    def draw_brief(self):
        c, z, app = self.canvas, self.z, self.app
        c.delete('brief')
        uid = app.main_selected()
        box = app.chosen_box()
        n = self.box_of(uid) or self.nodes.get('band:' + uid) if uid and (box or len(app.selected) == 1) else None
        if n is None or n.id not in self.drawn or getattr(app, 'node_panel', False) or self.view()['zoom'] < .4:
            return
        s = n.step
        lines = [app.caption(s)[0] if not box or len(box) == 1 else boxes.title(box)]
        acts = em.summary(s) if s['kind'] in em.CONTAINERS else []
        if acts:
            lines.append(', '.join(acts[:3]) + (f' 외 {len(acts) - 3}개' if len(acts) > 3 else ''))
        elif s['kind'] == 'loop' and not s['children']:
            lines.append('점선 상자를 눌러 누를 키나 글자를 넣으세요' if key_node.is_node(s) else '점선 상자를 눌러 반복할 일을 넣으세요')
        if box:
            lines.append('‘수정’을 누르면 바꾸거나 이어서 더 넣어요' if len(box) == 1 else '‘수정’을 누르면 여러 개를 이어서 넣거나 나눠요')
        beside = ''             # two lines at most: a third lay on the title of the node below (12-27)
        if s['kind'] in em.RECOGNISE:
            lines.append(f'일치율 {s["threshold"] * 100:.0f}% · {"그린 곳 안" if s.get("roi") or s.get("roi_rel") else "캡처한 창 안" if s.get("window_scope") else "전체 화면"}')
            beside = lines.pop() if len(lines) > 2 else ''
        zoom = self.view()['zoom']
        f = t.font(13 * zoom)
        ahead = self.measure(lines[0], t.font(13 * zoom, True)) / z + 14
        w = max(ahead + self.measure(beside, f) / z, *(self.measure(line, f) / z for line in lines)) + 156
        edge = (self.canvas.canvasx(0) + self.canvas.winfo_width()) / z
        left = n.x
        if any(port == 'no' for port, *_ in self.ports_of(n)) and not s['otherwise']:
            left += self.wide_of(self.no_words(s)) + 8      # beside the button for what comes when it is not seen
        x, y = max(min(left, edge - w - 8), self.canvas.canvasx(0) / z + 8), n.y + n.h + 8       # its buttons are never past the edge
        if n.x < left and x < left:
            y += SMALL + 4        # no room beside that button: under it, not on it (12-27)
        h = 14 + 22 * len(lines)
        self.picture(x, y, t.round_rect(w * z, h * z, max(2, 8 * zoom), t.WHITE, t.LINE, 1), 'nw', ('brief',))
        for i, line in enumerate(lines):
            self.text(x + 12, y + 18 + 22 * i, line, 13, i == 0, t.INK if i == 0 else t.MUTED, tags=('brief',))
        if beside:
            self.text(x + 12 + ahead, y + 18, beside, 13, fill=t.MUTED, tags=('brief',))
        self.brief_spots = [(x + w - 130, x + w - 72, y + 6, y + 34, lambda e: app.open_step(uid)),
                            (x + w - 66, x + w - 8, y + 6, y + 34, lambda e: app.step_menu(uid, e.x_root, e.y_root))]
        for left, word, fill, ink, edge in ((x + w - 130, '수정', t.ACCENT, t.WHITE, None), (x + w - 66, '메뉴', t.WHITE, t.INK, t.EDGE)):
            self.picture(left, y + 6, t.round_rect(58 * z, 28 * z, max(2, 6 * zoom), fill, edge), 'nw', ('brief',))
            self.text(left + 29, y + 20, word, 13, True, ink, anchor='center', tags=('brief',))

    # -- finding what is under the pointer -----------------------------------------------------------
    def node_at(self, x, y):
        for n in reversed(list(self.nodes.values())):
            if n.kind in ('box', 'number') and n.x <= x <= n.x + n.w and n.y <= y <= n.y + n.h:
                return n
        return next((n for n in reversed(list(self.nodes.values())) if n.kind == 'band' and not key_node.is_node(n.step)
                     and n.x <= x <= n.x + n.w and n.y <= y <= n.y + HEAD), None) or self.lane_at(x, y, title=True)

    def step_at(self, x, y):
        n = self.node_at(x, y)
        return n.step['id'] if n is not None and n.kind != 'number' else None

    def menu(self, e):
        """Its number stands for the node: the same menu as on the node itself (12-27, nothing came there)."""
        n = self.node_at(*self.at(e))
        if n is None or n.kind != 'number' or not self.app.editable():
            super().menu(e)
            return
        uid = n.step['id']
        if uid not in self.app.selected:
            self.app.select([uid])
        self.app.step_menu(uid, e.x_root, e.y_root)

    def double(self, e):
        """On the number too: the settings of the node (12-27, nothing came)."""
        n = self.node_at(*self.at(e))
        if n is not None and n.kind == 'number':
            self.app.open_step(n.step['id'])
            return 'break'
        return super().double(e)

    def with_box(self, n):
        return [n]

    def ports_of(self, n):
        s = n.step
        out = []
        cy = n.y + n.h / 2
        if n.kind == 'band':                # an empty one: into it; a repeat in a node: what comes after it
            if not s['children']:
                out.append(('yes', n.x + n.w / 2, n.y + n.h - BOX_H / 2 - (0 if key_node.is_node(s) else PAD)))
            if not key_node.is_node(s) and s['id'] not in self.app.top_numbers:
                out.append(('next', n.x + n.w, n.y + n.h - BOX_H / 2 - PAD))
            return out
        if s['kind'] in em.CONTAINERS and s['kind'] != 'loop':
            out.append(('yes', n.x + n.w, cy))
            if s['kind'] in em.YES_NO and not self.app.no_other(s):
                out.append(('no', n.x + n.w / 2, n.y + n.h))
        elif not (self.app.tab_options.get('board') and s['id'] in self.app.top_numbers):
            out.append(('next', n.x + n.w, cy))
        top = self.app.top_numbers.get(s['id'])
        if top is None:
            entries = em.index(self.app.tab_steps)
            root = em.top_of(entries, s['id'])
            if n.data['steps'][-1]['id'] in self.ends.get(root, ()) and not key_node.is_node(entries[root].step):
                out.append(('row', n.x + n.w - 14, n.y + n.h))
        elif not s['otherwise'] and (not s['children'] or folded_only(s)) and not key_node.is_node(s):
            out.append(('row', n.x + n.w - 14, n.y + n.h))      # 12-27: also with its own click only, the most usual node
        return out

    # -- pointer ------------------------------------------------------------------------------------
    def down(self, e):
        x, y = self.at(e)
        if self.on_first(e):
            self.press = None
            c, a = self.canvas, self.canvas.bbox('first')
            self.app.add_menu(at=(self.app.tab_steps, 0), x=c.winfo_rootx() + (a[0] + a[2]) / 2 - c.canvasx(0), y=c.winfo_rooty() + a[3] - c.canvasy(0) + t.px(6), middle=True)
            return
        spots = getattr(self, 'brief_spots', ()) if self.canvas.find_withtag('brief') else ()
        hit = next((fn for x0, x1, y0, y1, fn in spots if x0 <= x <= x1 and y0 <= y <= y1), None)
        if hit:
            self.press = None
            hit(e)
            return
        n = self.node_at(x, y)
        if n is not None and n.kind in ('number', 'lane') and self.tool != 'hand' and self.port_at(x, y) is None:
            self.canvas.focus_set()
            need = n.data.get('need')
            if need and need[0] <= x <= need[1]:            # the window its keys go to is still to be chosen
                self.press = None
                self.app.open_step(n.step['id'])
                return
            self.press, self.drag = dict(x=e.x, y=e.y, wx=x, wy=y, what='row', row=n.step['id']), None
            self.choose(n.step['id'], e)
            return
        super().down(e)

    def motion(self, e):
        p = self.press
        if p is None or p.get('what') != 'row':
            super().motion(e)
            if p is not None and self.drag == 'node' and p.get('moved'):
                p['into'] = self.drop_place(*self.at(e), p['moved'])
                self.show_drop(p['into'])
            return
        if self.drag is None:
            if abs(e.x - p['x']) + abs(e.y - p['y']) < t.px(5):
                return
            self.drag = 'row'
        c, z = self.canvas, self.z
        _, y = self.at(e)
        pos, line = self.row_place(y)
        p['pos'] = pos
        c.delete('pull')
        x0, x1 = self.bounds[0], self.bounds[2]
        top = c.canvasy(0)
        at = max(line * z, top + t.px(3))
        c.create_line(x0 * z, at, x1 * z, at, fill=t.ACCENT, width=t.px(3), tags='pull')
        words = at - t.px(12) if at - t.px(24) > top else at + t.px(14)     # above the first node they were behind the bar (12-27)
        c.create_text(x0 * z, words, text='여기에 놓으면 이 순서로 바뀌어요', font=t.font(13, True),
                      fill=t.ACCENT, anchor='w', tags='pull')

    def row_place(self, y):
        """(position among the rows, y of the line drawn) for a row dragged to y."""
        led = set(self.goes_on.values())
        tops = [(k, self.nodes['row:' + s['id']]) for k, s in enumerate(self.app.tab_steps) if s['id'] not in led and 'row:' + s['id'] in self.nodes]
        for k, n in tops:
            if y < n.y + n.h / 2:
                return k, n.y - TITLE - 8 - ROW_GAP / 2
        last = tops[-1][1] if tops else None
        return len(self.app.tab_steps), (last.y + last.h + LOW + ROW_GAP / 2) if last else 0

    def whole_line(self, uid):
        """The rows joined in one line with this one: they run one after another, so their numbers move together
        (one alone went to 7 and the line read 01 07 02 03)."""
        return {s['id'] for s in self.app.tab_steps if self.on_line.get(s['id']) == self.on_line.get(uid)}

    def up(self, e):
        p, drag = self.press, self.drag
        if p is not None and p.get('what') == 'row':
            self.press = self.drag = None
            self.canvas.delete('pull')
            if drag == 'row' and 'pos' in p:
                self.app.move_steps(self.whole_line(p['row']), dict(items=self.app.tab_steps, pos=p['pos'], gid=None))
            return
        if p is not None and p.get('what') == 'line' and p['port'][1] == 'row':
            self.press = self.drag = None
            self.canvas.delete('pull')
            if drag != 'line':
                self.app.say('다른 노드까지 끌어다 놓으면 이 노드가 끝난 뒤에 그 노드를 해요.')
                return
            x, y = self.at(e)
            at = self.node_at(x, y)
            entries = em.index(self.app.tab_steps)
            root, goal = ((uid if uid in self.app.top_numbers else em.top_of(entries, uid)) if uid else None
                          for uid in (p['port'][0], at and at.step['id']))       # its number and anything in it stand for the node
            if goal:
                self.app.link_rows(root, goal)
            return
        if drag == 'node' and p is not None and p.get('into'):
            self.press = self.drag = None
            self.canvas.delete('pull')
            self.put_between(p['moved'], p['into'])
            return
        if drag == 'line' and p is not None:
            goal = self.step_at(*self.at(e))
            if goal and self.home.get(goal, goal) == self.home.get(p['port'][0]) and p['port'][1] == 'next':
                self.press = self.drag = None       # back on its own box: nothing meant
                self.canvas.delete('pull')
                return
        node = p['moved'] if drag == 'node' and p is not None and not p.get('where') else None
        if node is not None and any(m.kind == 'box' and m.id != node.id and m.x < node.x + node.w and node.x < m.x + m.w and m.y < node.y + node.h and node.y < m.y + m.h
                                    for m in self.nodes.values()):
            self.press = self.drag = None                 # 12-27: left on top of another box, which could not be read any more
            self.canvas.delete('pull')
            self.refresh()
            self.app.say('제자리로 돌려놓았어요. 선 위에 놓으면 그 사이로 들어가요.')
            return
        super().up(e)

    def use_handle(self, e):
        edge = self.edge
        if edge is not None and edge.kind == 'row':
            self.edge = None
            self.app.unlink_rows(edge.ref[0])
            return
        super().use_handle(e)

    def key_delete(self, _):
        if self.edge is not None and self.edge.kind == 'row':
            uid = self.edge.ref[0]
            self.edge = None
            self.app.unlink_rows(uid)
            return 'break'
        return super().key_delete(_)

    def align(self):
        """Boxes back on their lines (rows keep their order: priority never changes here)."""
        self.app.arrange(self.view()['pos'].clear)
        self.view()['pan'] = None
        self.refresh()
        self.fit()

    def help_spots(self):
        out = [*self.place_spots(),
               (self.mouse_pick, '실행할 때 누구 마우스로 클릭할지 골라요. ‘내 마우스로’는 차례대로, ‘노드마다 따로’는 동시에 클릭해요'),
               (self.work_button, '다른 작업으로 바꾸거나 새로 만들어요'), (self.capture_button, '창 하나를 맡을 새 노드를 만들어요'),
               (self.add_row_button, '고른 노드가 할 일을 넣어요'), (self.band_button, '이어진 단계를 골라 되풀이하게 묶어요'),
               (self.bar_undo, '방금 한 편집을 되돌려요'), (self.bar_redo, '되돌린 편집을 다시 해요'), (self.bar_align, '노드를 다시 가지런히 놓아요'),
               (self.bar_find, '단계를 이름이나 키로 찾아요'), (self.bar_more, '자리가 좁아 넣어 둔 버튼이 있어요'), (self.bar_fit, '전체를 한눈에 봐요'),
               (self.bar_zoom, '크게 보거나 작게 볼 크기를 골라요'), (self.speed, '기다리는 시간을 빠르거나 느리게 해요')]
        c, z = self.canvas, self.z
        for spot, words in zip(self.brief_spots if c.find_withtag('brief') else (), ('이 상자를 고쳐요. 두 번 눌러도 돼요', '복제하거나 지우거나 반복으로 묶어요')):
            a, b, y0, y1 = spot[:4]
            out.append((lambda box=(a, y0, b, y1): self.on_screen(box), words))
        if not self.app.tab_steps:
            out.append((lambda: self.on_screen(tuple(v / z for v in c.bbox('first') or (-9, -9, -9, -9))), '누르면 첫 노드를 만들어요. 이미지로 시작할지 키보드로 시작할지 골라요'))
        return out
