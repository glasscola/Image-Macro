"""A box dragged onto a line of the node view goes in between there (12-27); put
down anywhere else only its place on the screen changes, as before. And finding a
box by its words. Both are mixed into RowView."""
import tkinter as tk

import boxes
import core
import editor_model as em
import ui_theme as t

NEAR = 44                   # how far beside a line the pointer still means it
AFTER = 90                  # how far behind the last box still means 'after it'


class Dropping:
    def drop_place(self, x, y, node):
        """dict(items, pos, line) for the dragged box, or None: it is only put down."""
        app = self.app
        ids = {s['id'] for s in node.data.get('steps', [node.step])}
        if ids & set(app.top_numbers) or not app.editable():
            return None                     # a whole node: its number is dragged for its order
        entries = em.index(app.tab_steps)
        own = {s['id'] for u in ids for s in core.walk([entries[u].step])}
        for e in self.edges:
            data = getattr(e, 'data', None)
            if data is None or own & set(data):
                continue
            for (x0, y0), (x1, y1) in zip(e.points, e.points[1:]):
                if min(x0, x1) - 6 <= x <= max(x0, x1) + 6 and min(y0, y1) - NEAR <= y <= max(y0, y1) + NEAR:
                    b = entries[data[1]]
                    return dict(items=b.items, pos=b.pos, line=((x0 + x1) / 2, (y0 + y1) / 2, y0 == y1))
        for n in self.nodes.values():
            if n.id not in self.open_ends or n is node or n.kind != 'box' or not (
                    n.x + n.w <= x <= n.x + n.w + AFTER and abs(y - n.y - n.h / 2) <= n.h / 2):
                continue
            last = entries[n.data['steps'][-1]['id']]
            if last.step['id'] in own:
                continue
            at = dict(items=last.step['children'], pos=len(last.step['children'])) if last.step['kind'] in em.CONTAINERS else dict(
                items=last.items, pos=last.pos + 1)
            return dict(at, line=(n.x + n.w + 24, n.y + n.h / 2, True))
        return None

    def show_drop(self, where):
        """A thick line where it would stand, and in words what happens."""
        c, z = self.canvas, self.z
        c.delete('pull')
        if where is None:
            return
        x, y, level = where['line']
        a, b = ((x, y - 62), (x, y + 62)) if level else ((x - 62, y), (x + 62, y))
        c.create_line(a[0] * z, a[1] * z, b[0] * z, b[1] * z, fill=t.ACCENT, width=t.px(4), tags='pull')
        f = t.font(13, True)
        w = self.measure('여기에 끼워 넣기', f) + t.px(20)
        c.create_image(x * z, a[1] * z - t.px(18), image=t.round_rect(w, t.px(28), 6, t.ACCENT), tags='pull')
        c.create_text(x * z, a[1] * z - t.px(18), text='여기에 끼워 넣기', font=f, fill=t.WHITE, tags='pull')

    def put_between(self, node, where):
        """True when the order changed; refused by the editor it stands where it was."""
        ids = [s['id'] for s in node.data.get('steps', [node.step])]
        self.view()['pos'].pop(node.id, None)
        if self.app.move_steps(ids, dict(items=where['items'], pos=where['pos'], gid=None)):
            self.app.say('여기에 끼워 넣었어요. 이제 이 순서로 실행해요.')
        else:
            self.refresh()


class Finding:
    """'찾기' in the node view (Ctrl+F): the boxes with these words are marked, one after the other is shown."""
    found = ()
    find_at = 0

    def build_find(self):
        p = t.px
        row = self.find_row = tk.Frame(self, bg=t.WHITE)
        self.find_field = t.Field(row, width=22, hint='단계 찾기', on_key=self.search, size=14)
        self.find_field.pack(side='left', padx=(p(14), p(8)), pady=p(6))
        self.find_field.entry.bind('<Return>', lambda _: (self.find_next(), 'break')[1])
        self.find_field.entry.bind('<Escape>', lambda _: (self.toggle_find(False), 'break')[1])
        self.find_told = tk.Label(row, bg=t.WHITE, fg=t.MUTED, font=t.font(14))
        self.find_told.pack(side='left', padx=(0, p(8)))
        self.find_more = t.Btn(row, '다음', self.find_next, 'plain', height=32, size=14, pad=12, tip='다음 상자로 가요 (Enter)')
        self.find_more.set(state='disabled')        # until something is found
        self.find_more.pack(side='left')
        t.Btn(row, '닫기', lambda: self.toggle_find(False), 'ghost', height=32, size=14, pad=10).pack(side='left', padx=p(4))

    def toggle_find(self, on=None):
        on = not self.find_row.winfo_manager() if on is None else on
        if on:
            self.find_row.pack(side='top', fill='x', before=self.canvas)
            self.find_field.entry.focus_set()
            self.find_field.entry.select_range(0, 'end')
        else:
            self.find_field.var.set('')
            self.find_row.pack_forget()
            self.canvas.focus_set()

    def words_of(self, s):
        return (' '.join(self.app.caption(s)) + ' ' + (boxes.word(s) if boxes.fits(s) else '')).lower()

    def search(self, text):
        text = text.strip().lower()
        self.found = [n.id for n in self.nodes.values() if n.kind in ('box', 'band') and text and any(
            text in self.words_of(s) for s in n.data.get('steps', [n.step]))]
        self.find_at = 0
        self.show_found(text)

    def find_next(self):
        if self.found:
            self.find_at = (self.find_at + 1) % len(self.found)
            self.show_found(True)

    def show_found(self, text):
        self.find_told.configure(text='' if not text else f'{self.find_at + 1}/{len(self.found)}' if self.found else '찾는 단계가 없어요')
        self.find_more.set(state='normal' if len(self.found) > 1 else 'disabled')
        node = self.nodes.get(self.found[self.find_at]) if self.found else None
        if node is not None:
            self.reveal(node.step['id'], True)
        self.redraw()

    def draw_found(self):
        """Around the boxes with these words; a thicker line around the one that is shown."""
        c, z = self.canvas, self.z
        c.delete('found')
        for k, uid in enumerate(self.found):
            n = self.nodes.get(uid)
            if n is not None and n.id in self.drawn:
                c.create_rectangle((n.x - 5) * z, (n.y - 5) * z, (n.x + n.w + 5) * z, (n.y + n.h + 5) * z, outline=t.LIT_EDGE,
                                   width=t.px(4 if k == self.find_at else 2), tags='found')
