"""How a node looks in the node view (12-27). Each node is one lane: its number and its name above, what it does
from left to right in it, and where nothing follows yet a dashed box that says what comes there ('다음 할 일').
Above them all a line says whose mouse the nodes click with: the user's one, in turns, or one for each node.
Mixed into RowView; only drawing and the places to press, every change goes through the editor."""
import math
import tkinter as tk

from PIL import Image, ImageDraw

import boxes
import core
import editor_model as em
import key_node
import mouse_overlay
import ui_theme as t
from fit_row import Words
from flow_view import Node

TITLE = 40                              # the line with the node's name, above its boxes
NEXT_W, NEXT_H, NEXT_OFF = 132, 60, 44  # the dashed box for what comes next, and how far behind the last box it stands
LOW = 32                                # below its boxes: room for the small button there
STRIP = 30                              # the line in a picture's box: what is done when it is seen
SMALL = 24                              # a small dashed button beside a box
WORDS = {'next': '다음 할 일', 'yes': '다음 할 일'}


def number_color(no):
    """The colour of a node's own mouse, the same here and on the screen while it runs."""
    return mouse_overlay.COLORS[(no - 1) % len(mouse_overlay.COLORS)]


def draw_dashed(w, h, r, fill, color, line):
    big = 3
    im = t.draw_round(w * big, h * big, round(r * big), fill)
    pen, r, off = ImageDraw.Draw(im), min(r, h / 2, w / 2) * big, line * big / 2
    at, dash = [], (5 if h > 40 else 3) * line * big
    for cx, cy, a in ((w * big - r, r, -90), (w * big - r, h * big - r, 0), (r, h * big - r, 90), (r, r, 180)):      # clockwise from the top right
        at += [(cx + (r - off) * math.cos(math.radians(a + k * 6)), cy + (r - off) * math.sin(math.radians(a + k * 6))) for k in range(16)]
    gone = 0.
    for (ax, ay), (bx, by) in zip(at, at[1:] + at[:1]):
        far = math.hypot(bx - ax, by - ay)
        for k in range(math.ceil(far)):
            if (gone + k) % (dash * 1.8) < dash:
                x, y = ax + (bx - ax) * k / far, ay + (by - ay) * k / far
                pen.ellipse((x - off, y - off, x + off, y + off), fill=color)
        gone += far
    return im.resize((w, h), Image.LANCZOS)


def inside_repeat(entries, uid):
    """In a repeat that has a frame of its own (a keyboard node has none)."""
    return any(entries[a].step['kind'] == 'loop' and not key_node.is_node(entries[a].step) for a, _ in em.ancestors(entries, uid))


class Looking:
    hot = None              # the button under the pointer: (step, port)
    needs = ()              # nodes whose window is still to be chosen: (lane, x0, x1)

    # -- whose mouse --------------------------------------------------------------------------------
    def build_mouse_line(self):
        p = t.px
        row = self.mouse_row = tk.Frame(self, bg=t.WHITE)
        tk.Label(row, text='클릭하는 마우스', bg=t.WHITE, fg=t.INK, font=t.font(14, True)).pack(side='left', padx=(p(16), p(10)), pady=p(5))
        self.mouse_pick = t.Segment(row, tuple(mouse_overlay.WORDS.items()), self.app.settings['mouse_mode'],
                                    self.pick_mouse, height=34, size=14)
        self.mouse_pick.pack(side='left')
        self.mouse_told = Words(row, bg=t.WHITE, fg=t.MUTED, font=t.font(14))
        self.mouse_told.pack(side='left', fill='x', expand=True, padx=(p(12), p(8)))
        self.mouse_under = tk.Frame(self, bg=t.LINE, height=1)

    def pick_mouse(self, mode):
        if self.app.runner:
            self.app.refuse('실행 중에는 바꿀 수 없어요. 정지한 뒤 고르세요.')
            return False
        mouse_overlay.choose(self.app, mode)
        self.after_idle(self.refresh)
        return None

    def show_mouse_line(self):
        """Only where nodes run side by side; what is said fits how many there are."""
        here = bool(self.app.tab_options.get('board')) and bool(self.app.tab_steps)
        if here != bool(self.mouse_row.winfo_manager()):
            if here:
                self.mouse_row.pack(side='top', fill='x', before=self.canvas)
                self.mouse_under.pack(side='top', fill='x', before=self.canvas)
            else:
                self.mouse_row.pack_forget()
                self.mouse_under.pack_forget()
        mode = self.app.settings['mouse_mode']
        if mode != self.mouse_pick.value:
            self.mouse_pick.show(mode)
        self.mouse_told.configure(text=mouse_overlay.told(mode, sum(s['enabled'] for s in self.app.tab_steps)))

    # -- places ---------------------------------------------------------------------------------------
    def build_lanes(self):
        """The ground of every node, and where its dashed box stands. Every other box has its place already."""
        entries = em.index(self.app.tab_steps)
        self.nexts, lanes = {}, {}
        joined = set(self.goes_on)
        others = [n for n in self.nodes.values() if n.kind == 'box']
        repeats = [n for n in self.nodes.values() if n.kind == 'band' and not key_node.is_node(n.step)]
        for n in [*others, *(n for n in self.nodes.values() if n.kind == 'band')]:
            root, last = self.row_of[n.id], n.step['id'] if n.kind == 'band' else n.data['steps'][-1]['id']
            if root in joined or inside_repeat(entries, last) or not (self.ends_here(n) if n.kind == 'band' else n.id in self.open_ends):
                continue
            if not any(port in WORDS for port, *_ in self.ports_of(n)):
                continue
            x, y = n.x + n.w + NEXT_OFF, n.y + n.h / 2
            if n.kind == 'band':
                y = next(y for port, _, y in self.ports_of(n) if port == 'next')
            if not any(m is not n and m.x < x + NEXT_W and x < m.x + m.w and m.y < y + NEXT_H / 2 and y - NEXT_H / 2 < m.y + m.h
                       for m in (*others, *(b for b in repeats if not (b.x <= n.x and n.x + n.w <= b.x + b.w)))):      # (it lay under an empty repeat)
                self.nexts[n.id] = x, y
        for top in self.app.tab_steps:
            uid = top['id']
            number = self.nodes['row:' + uid]
            held = [number, *(n for n in self.nodes.values() if n.kind != 'number' and self.row_of.get(n.id) == uid)]
            x0, y0 = min(n.x for n in held) - 6, min(n.y for n in held) - TITLE - 8
            x1, y1 = max(n.x + n.w for n in held) + 18, max(n.y + n.h for n in held) + LOW
            x1 = max([x1, *(self.nexts[n.id][0] + NEXT_W + 18 for n in held if n.id in self.nexts)])
            lane = Node('lane:' + uid, 'lane', top, x1 - x0, y1 - y0, dict(no=number.data['no']))
            lane.x, lane.y = x0, y0
            lanes[lane.id] = lane
        self.nodes = {**lanes, **self.nodes}        # first: drawn under what stands in it

    def ends_here(self, n):
        """Nothing follows this repeat: what is in it leads to nothing outside."""
        if key_node.is_node(n.step) or not n.step['children'] or n.step['id'] in self.app.top_numbers:
            return False
        inner = {s['id'] for s in core.walk([n.step])}
        return not any(e.data[0] in inner and e.data[1] not in inner for e in self.edges if getattr(e, 'data', None))

    def lane_at(self, x, y, title=False):
        return next((n for n in reversed(list(self.nodes.values())) if n.kind == 'lane' and n.x <= x <= n.x + n.w
                     and n.y <= y <= n.y + (TITLE if title else n.h)), None)

    def on_screen(self, box):
        """A place in this view (its own units) on the screen, or None when it is out of sight."""
        c, z = self.canvas, self.z
        x, y = c.canvasx(0), c.canvasy(0)
        x0, y0, x1, y1 = (round(q * z - k) for q, k in zip(box, (x, y, x, y)))
        if x0 < 0 or y0 < 0 or x1 > c.winfo_width() or y1 > c.winfo_height():
            return None
        return x0 + c.winfo_rootx(), y0 + c.winfo_rooty(), x1 + c.winfo_rootx(), y1 + c.winfo_rooty()

    def place_spots(self):
        """[(a function that gives the place, words)] of what is drawn, for the help."""
        out = []
        say = lambda box, words: out.append((lambda: self.on_screen(box), words))
        words = {'next': '누르면 이어서 할 일을 넣어요. 여기서 다른 단계로 끌면 그 단계로 이어져요', 'no': '이미지가 없거나 조건이 아닐 때 할 일을 넣어요',
                 'row': '다른 노드까지 끌어다 놓으면, 이 노드가 끝난 뒤에 그 노드를 해요'}
        words['yes'] = words['next']
        for (_, port), box in self.port_boxes.items():
            say(box, words[port])
        for n in self.nodes.values():
            if n.kind == 'number':
                say((n.x + 6, n.y + 30, n.x + n.w - 4, n.y + n.h - 30), '노드의 번호예요. 위아래로 끌면 순서가 바뀌고, 겹칠 때는 위에 있는 노드가 먼저 해요')
            elif n.kind == 'lane' and n.data.get('need'):
                say((n.data['need'][0], n.y + 11, n.data['need'][1], n.y + 37), '이 노드가 누르는 키를 받을 창을 골라요')
            elif n.kind == 'box':
                say(n.box(), '두 번 누르면 설정이 열려요. 다른 자리로 끌면 순서가 바뀌어요')
        return out

    # -- drawing ----------------------------------------------------------------------------------------
    def dashed(self, x, y, w, h, r, fill, tags):
        """A box that is not there yet: a round dashed line around its middle."""
        z = self.z
        w, h, line = round(w * z), round(h * z), max(1, t.px(1.4))
        self.picture(x, y, t.PICTURES.get(('dashed', w, h, round(r * z), fill, line), lambda: draw_dashed(w, h, r * z, fill, t.ACCENT, line)), tags=tags)

    def draw_lane(self, n, tags):
        top, app = n.step, self.app
        inner = {top['id'], *(s['id'] for m in self.nodes.values() if m.kind == 'box' and self.row_of.get(m.id) == top['id'] for s in m.data['steps'])}
        chosen, z = bool(inner & app.selected), self.z
        self.shape(n, tags + ('lanebox',), t.WHITE if top['enabled'] else t.SOFT, t.ACCENT if chosen else t.GROUP_EDGE, 1.6 if chosen else 1.2, radius=14)
        x, y, end = n.x + 18, n.y + TITLE / 2 + 4, n.x + n.w - 18
        state = app.states.get(top['id'], ('', ''))[0]
        word = '꺼짐' if not top['enabled'] else self.live_words.get(state, '')
        if word:
            end -= self.text(end, y, word, 13, True, t.OFF_TAG_INK if not top['enabled'] else t.RED if state == 'error' else t.ACCENT, anchor='e', tags=tags) + 12
        name, more = self.name_of(top)
        ink = t.INK if top['enabled'] else t.OFF_INK
        wide = 0
        if top['enabled'] and key_node.is_node(top) and key_node.missing(top) and self.view()['zoom'] >= .4:
            wide = self.measure('키를 받을 창 고르기', t.font(13 * self.view()['zoom'], True)) / z + 24
        x += self.text(x, y, name, 16, True, ink, room=max(20, end - x - (wide and wide + 10)), tags=tags) + 10      # the button first: it stood outside
        if wide:
            self.picture(x, y, t.round_rect(wide * z, 26 * z, max(2, 13 * self.view()['zoom']), t.AMBER_BG, t.AMBER), 'w', tags)
            self.text(x + wide / 2, y, '키를 받을 창 고르기', 13, True, t.AMBER, anchor='center', tags=tags)
            n.data['need'] = x, x + wide
            x += wide + 10
        if end - x > 40:
            self.text(x, y, more, 13, fill=t.MUTED, room=end - x, tags=tags)

    def name_of(self, top):
        """(name, what it is) of a node, for its title."""
        if key_node.is_node(top):
            to = top['keys_to']
            state, note = self.app.states.get(top['id'], ('', ''))
            often = note if state == 'running' and note else em.loop_words(top)
            keys = [boxes.word(s) for s in core.walk(top['children']) if s['enabled'] and (em.keys_of(s) or s['kind'] == 'text')]
            told = ', '.join(keys[:3]) + (' …' if len(keys) > 3 else '')          # several of them all read '키보드' (12-27)
            return (to['title'] if to else '키보드' + (f' · {told}' if told else '') if not key_node.uses_mouse(top) else '키와 마우스'), often + (' · 이 창에 키를 보내요' if to else '')
        name = self.app.caption(top)[0]
        if top['kind'] in em.RECOGNISE:
            return name, '이 이미지를 찾으면 시작해요' if self.app.tab_options.get('board') else ''
        return name, ''

    def draw_number(self, n, tags):
        """The node's number; with a mouse for each node, on that mouse (as it is seen on the screen while it runs)."""
        top, c, z, no = n.step, self.canvas, self.z, n.data['no']
        own = self.app.settings.get('mouse_mode') == 'manual' and self.app.tab_options.get('board')
        color = t.OFF_INK if not top['enabled'] else number_color(no) if own else t.ACCENT
        mid, y = n.x + n.w / 2, n.y + n.h / 2
        ink = '#FFFFFF' if own or not top['enabled'] else t.WHITE
        if own:
            tip = [(v * 1.5 + a) * z for a, v in zip((mid - 20, y - 26) * 7, (0, 0, 0, 17, 4, 13, 7, 20, 10, 19, 7, 12, 13, 12))]
            c.create_polygon(tip, fill=color, outline='', tags=tags)
            y += 8
            mid += 6
        r = 15 if own else 19
        self.picture(mid, y, t.round_rect(2 * r * z, 2 * r * z, r * self.view()['zoom'], color, t.WHITE if own else None), tags=tags)
        self.text(mid, y, str(no), 15 if own else 18, True, ink, anchor='center', tags=tags)
        if top['id'] in self.app.selected or self.hover == 'row:' + top['id']:
            for k, words in enumerate(('위아래로 끌어', '순서 바꾸기')):
                self.text(n.x + n.w / 2 + 4, n.y + n.h / 2 + 34 + 14 * k, words, 10.5, fill=t.MUTED, anchor='center', tags=tags)

    def seen_words(self, s):
        """What is done when the picture is found, in the line under it."""
        first = s['children'][0] if s['children'] else None
        if first is not None and self.is_folded(s, first):
            return '찾으면 ' + em.short(first)
        return '찾으면 다음으로' if s['children'] else '찾기만 해요'

    def draw_strip(self, n, live, tags):
        z, zoom, y = self.z, self.view()['zoom'], n.y + n.h - STRIP
        self.picture(n.x + 3, y, t.round_rect((n.w - 6) * z, (STRIP - 3) * z, max(2, 7 * zoom), t.SUMMARY_BG if live else t.LINE), 'nw', tags)
        self.text(n.x + n.w / 2, y + STRIP / 2 - 1, self.seen_words(n.step), 13, True, t.INK if live else t.OFF_INK, anchor='center', room=n.w - 16, tags=tags)

    def draw_tag(self, n, words, ink, ground, size, tags):
        """A word on the upper edge of a box: it runs, it waits, it is off."""
        zoom, z = self.view()['zoom'], self.z
        if size * zoom < 5:
            return
        wide = self.measure(words, t.font(size * zoom, True)) / z + 16
        self.picture(n.x + 8, n.y, t.round_rect(wide * z, (size + 10) * z, max(2, (size + 10) / 2 * zoom), ground, ink), 'w', tags)
        self.text(n.x + 8 + wide / 2, n.y, words, size, True, ink, anchor='center', tags=tags)

    # -- the places to press ------------------------------------------------------------------------------
    def draw_ports(self):
        c = self.canvas
        c.delete('port')
        self.ports, self.port_boxes = [], {}
        if not self.app.editable() or self.view()['zoom'] < .4:
            return
        shown = {self.home.get(uid, uid) for uid in (self.app.main_selected(), self.hover)}
        for n in list(self.nodes.values()):
            if n.kind not in ('box', 'band') or n.id not in self.drawn and not (n.id in self.nexts and 'lane:' + self.row_of[n.id] in self.drawn):
                continue
            near = n.id in shown or n.step['id'] in shown
            for port, x, y in self.ports_of(n):
                empty = n.kind == 'band' and port == 'yes'
                # Where nothing follows yet is always seen; the rest only for the box that is looked at.
                if not near and not (port in WORDS and (n.id in self.nexts or n.id in self.open_ends) or empty):
                    continue
                uid = n.step['id'] if port in ('yes', 'no') or n.kind == 'band' else n.data['steps'][-1]['id']
                self.draw_port(n, (uid, port), x, y, empty)
        c.tag_raise('port')

    def draw_port(self, n, which, x, y, empty):
        port, hot = which[1], which == self.hot
        if empty or n.id in self.nexts and port in WORDS:
            w, h = NEXT_W, NEXT_H
            if empty:
                w, words = min(n.w - 24, 200), '누를 키나 글자 넣기' if key_node.is_node(n.step) and key_node.only_keys(n.step) else '반복할 일 넣기'
            else:
                x, y = self.nexts[n.id][0] + w / 2, self.nexts[n.id][1]
                words = WORDS[port]
                self.canvas.create_line((n.x + n.w) * self.z, y * self.z, (x - w / 2 - 3) * self.z, y * self.z, fill=t.FLOW_LINE, dash=(4, 4),
                                        width=max(1, t.px(1.4)), tags='port')
            self.button(which, x, y, w, h, '+ ' + words, 14, hot, 10)
        elif port == 'no' and not n.step['otherwise']:
            self.small(which, n.x + self.wide_of(self.no_words(n.step)) / 2, n.y + n.h + 17, self.no_words(n.step), hot)
        elif port == 'row':
            words = '끝나면 다른 노드로'
            if n.id in self.nexts:
                x, y = self.nexts[n.id][0] + NEXT_W / 2, self.nexts[n.id][1] + NEXT_H / 2 + 20
            else:
                x, y = n.x + n.w + 14 + self.wide_of(words) / 2, n.y + n.h - 4
            self.small(which, x, y, words, hot)
        else:
            z, r = self.z, 11 * self.z
            self.canvas.create_oval(x * z - r, y * z - r, x * z + r, y * z + r, fill=t.TINT if hot else t.WHITE, outline=t.ACCENT, width=max(1, 2 * z), tags='port')
            for a, b in ((5, 0), (0, 5)):
                self.canvas.create_line((x - a) * z, (y - b) * z, (x + a) * z, (y + b) * z, fill=t.ACCENT, width=max(1, 2 * z), tags='port')
            self.keep(which, x, y, 24, 24)

    @staticmethod
    def no_words(s):
        return '+ 없으면 할 일' if s['kind'] in em.RECOGNISE else '+ 아닐 때 할 일'

    def wide_of(self, words, size=12):
        return self.measure(words, t.font(size * self.view()['zoom'], True)) / self.z + 20

    def small(self, which, x, y, words, hot):
        self.button(which, x, y, self.wide_of(words), SMALL, words, 12, hot, SMALL / 2)

    def button(self, which, x, y, w, h, words, size, hot, r):
        self.dashed(x, y, w, h, r, t.TINT if hot else t.WHITE, 'port')
        self.text(x, y, words, size, True, t.ACCENT, anchor='center', tags='port')
        self.keep(which, x, y, w, h)

    def keep(self, which, x, y, w, h):
        self.ports.append((*which, x, y))
        self.port_boxes[which] = x - w / 2, y - h / 2, x + w / 2, y + h / 2

    def port_at(self, x, y):
        return next((which for which, (x0, y0, x1, y1) in reversed(list(getattr(self, 'port_boxes', {}).items()))
                     if x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2), None)

    def pointer(self, e):
        x, y = self.at(e)
        port, n = self.port_at(x, y), self.node_at(x, y)
        uid = n.step['id'] if n is not None and n.kind in ('box', 'band') else 'row:' + n.step['id'] if n is not None else None
        if port is not None or uid is None and self.hover and self.lane_at(x, y) is self.lane_of(self.hover):
            uid = self.hover                # on the way to a button beside the box these stay
        if uid != self.hover or port != self.hot:
            before, self.hover, self.hot = self.hover, uid, port
            for row in {before, uid}:
                if row and row.startswith('row:'):
                    self.again(self.nodes.get(row))
            self.draw_ports()
        busy = port or n or self.edge_at(x, y) or self.on_first(e)
        self.canvas.configure(cursor='hand1' if self.tool == 'hand' else 'hand2' if busy else '')

    def lane_of(self, uid):
        uid = uid.removeprefix('row:')
        return self.nodes.get('lane:' + self.row_of.get(self.home.get(uid, 'band:' + uid), uid))

    def again(self, n):
        """One box or number drawn anew where it stands."""
        if n is not None and n.id in self.drawn:
            self.canvas.delete('n:' + n.id)
            self.draw_node(n)
            self.canvas.tag_raise('n:' + n.id)
            self.canvas.tag_raise('port')
