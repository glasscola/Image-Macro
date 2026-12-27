"""Preview: the real search and the real order of steps, but every input only
drawn (screen 06). It runs a copy of the project with its own events, apart
from a real run, and can never start one."""
import copy
import queue
import threading
import time
import tkinter as tk

from PIL import Image, ImageTk

import core
import editor_model as em
import ui_theme as t
from editor_shell import RECORD_WORDS
from macro_tabs import tab_project

SECONDS, INPUTS = 60, 500            # a preview ends by itself
ONE_WAIT = 5.                        # how long one tested step looks for its image
ALIKE_LIMIT = 6
QUIET = 12.                          # nodes whose image does not come: how long nothing new may happen


class Refused(ValueError):
    """Why one step cannot be tried by itself."""


def picked(steps, chosen):
    """The chosen steps in their order, also those inside a node or a repeat."""
    out = []
    for s in steps:
        out += [s] if s['id'] in chosen else picked([*s.get('children', ()), *s.get('otherwise', ())], chosen)
    return out


def trial(project, tab, ids=None, one=None):
    """A one-tab copy to preview: the whole tab, some top-level steps, or one
    step inside the conditions it depends on. Nothing repeats for ever."""
    view = tab_project(copy.deepcopy(project), tab)
    for key in ('routes', 'ranges', 'repeat_enabled', 'repeat_on_reappear', 'saved_flow'):
        view.pop(key, None)
    view['workflow_repeats'] = 1
    if ids is not None:
        chosen = set(ids)
        if not chosen & {s['id'] for s in view['steps']}:
            view['board'] = False       # a box inside a node: its keys alone (12-27, '켜진 단계가 없어요')
        view['steps'] = picked(view['steps'], chosen)
    if one is not None:
        view['steps'] = alone(view['steps'], one)
        view['board'] = False
    for s in core.walk(view['steps']):
        s['repeat_while_visible'] = False       # a drawn click changes nothing: it would never end
        s['advance_on_next'] = False
        if s['kind'] == 'snap':
            s['snap'] = dict(s['snap'], preview=True)   # a test writes no file (T09 F3)
        if s['kind'] == 'loop' and s.get('end', 'count') != 'count':
            # A repeat that waits for the screen ends in a test anyway (P1-06).
            s['max_rounds'] = min(s.get('max_rounds') or TRIAL_ROUNDS, TRIAL_ROUNDS)
            s['max_seconds'] = min(s.get('max_seconds') or TRIAL_SECONDS, TRIAL_SECONDS)
    return view


TRIAL_ROUNDS, TRIAL_SECONDS = 20, 60.


def span(steps, uid, part):
    """P1-06: ids of the top-level steps 'from' the chosen one to the end,
    or from the start 'to' it (the step's outermost step counts)."""
    entries = em.index(steps)
    if uid not in entries:
        raise Refused('시험할 단계를 먼저 고르세요.')
    chain = em.ancestors(entries, uid)
    top = chain[-1][0] if chain else uid
    ids = [s['id'] for s in steps]
    at = ids.index(top)
    return ids[at:] if part == 'from' else ids[:at + 1]


def alone(steps, uid):
    """[the step inside copies of the steps around it, each with only this
    way in], so that the run's own rules decide whether it applies."""
    entries = em.index(steps)
    e = entries.get(uid)
    if e is None:
        raise Refused('단계를 찾을 수 없어요.')
    if not e.step['enabled']:
        raise Refused('꺼져 있는 단계예요. 켠 뒤 시험하세요.')
    chain = em.ancestors(entries, uid)
    inner = [e.step]
    if e.step['kind'] == 'click':
        source = e.step['source']
        if source not in [a for a, _ in chain]:
            if source not in entries:
                raise Refused('클릭할 이미지를 찾는 단계가 없어요.')
            if not entries[source].step['enabled']:
                raise Refused('클릭할 이미지를 찾는 단계가 꺼져 있어요.')
            inner.insert(0, dict(entries[source].step, children=[], otherwise=[]))
    for a, branch in chain:
        outer = entries[a].step
        if not outer['enabled']:
            raise Refused('꺼져 있는 단계 안에 있어요. 바깥 단계를 켠 뒤 시험하세요.')
        if outer['kind'] == 'value_if':
            raise Refused('‘횟수 조건’ 안의 단계는 앞에서 센 값이 있어야 해서 따로 시험할 수 없어요. 미리보기를 쓰세요.')
        if outer['kind'] == 'loop':
            outer.update(count=1, watch='')
        outer['children'], outer['otherwise'] = (inner, []) if branch == 'children' else ([], inner)
        inner = [outer]
    for s in core.walk(inner):
        if s['kind'] in em.RECOGNISE + ('combo',):
            s.update(wait_forever=False, timeout=min(s.get('timeout', ONE_WAIT), ONE_WAIT), retry_count=0)
    return inner


class Trial:
    """One preview run on its own threads; everything goes to self.events."""

    def __init__(self, view, capture=None, seconds=SECONDS, inputs=INPUTS):
        from watch_board import make_runner
        self.events = queue.Queue()
        self.limit, self.count, self.left = inputs, 0, seconds
        self.why = ''
        self.step = None
        self.nodes = {s['id']: n for n, s in enumerate(view['steps'], 1) if s['enabled']} if view.get('board') else {}
        self.waiting, self.fresh = set(self.nodes), time.monotonic()
        self.runner = make_runner(view, self.emit, capture, self.output, editor_at=lambda *_: False)
        self.timer = None

    def start(self):
        self.timer = threading.Timer(self.left, self.stop, ('정해 둔 시간이 지나 멈췄어요.',))
        self.timer.daemon = True
        self.timer.start()
        threading.Thread(target=self.runner.run, daemon=True, name='Image Macro preview').start()

    def stop(self, why='멈췄어요.'):
        if not self.runner.cancel.is_set():
            self.why = why
            self.runner.cancel.set()

    def screen(self, args=()):
        """The picture a decision was made on, where it begins, and what was found on it.
        Nodes share the board's newest screen (12-27: their preview showed no picture)."""
        r = self.runner
        if getattr(r, 'last_frame', None) is not None:
            return r.last_frame, tuple(getattr(r, 'last_origin', (0, 0))), dict(getattr(r, 'last_detection', None) or {})
        latest, at = getattr(r, 'latest', None), args
        boxes = [q.acted_box for q in getattr(r, 'targets', ()) if q.acted_box is not None and len(at) > 1 and all(
            q.acted_box[i] <= at[i] <= q.acted_box[i] + q.acted_box[i + 2] for i in (0, 1))]
        return getattr(latest, 'image', None), tuple(getattr(latest, 'origin', (0, 0))), dict(found=bool(boxes), box=boxes[0] if boxes else None)

    def over(self):
        """Why a preview of nodes has nothing more to show, or ''. A drawn click changes
        nothing on the screen, so no image leaves and comes back: once each is all there is."""
        if not self.nodes:
            return ''
        if not self.waiting:
            return f'노드마다 한 번씩 해 봤어요 · 보낼 예정이던 입력 {self.count}개'
        if time.monotonic() - self.fresh < QUIET:
            return ''
        return f'{", ".join(f"{self.nodes[n]}번" for n in sorted(self.waiting, key=self.nodes.get))} 노드가 찾는 이미지는 지금 화면에 없어요'

    def emit(self, kind, value):
        if kind in ('active', 'step_done'):
            self.fresh = time.monotonic()
        if kind == 'step_done':
            self.waiting.discard(value)
        if kind == 'active':
            self.step = value
        if kind == 'done' and self.timer:
            self.timer.cancel()
        self.events.put((kind, value))

    def output(self, kind, *args):
        """Instead of an input. The picture it was decided on goes along."""
        if kind == 'raw':
            return
        self.count += 1
        self.events.put(('input', (kind, args, self.step, *self.screen(args if kind in ('click', 'configured_click') else ()))))
        if self.count >= self.limit:
            self.stop(f'입력 {self.limit}개를 넘어 멈췄어요.')


class PreviewPage(tk.Frame):
    name = 'preview'

    def __init__(self, parent, app):
        super().__init__(parent, bg=t.WHITE)
        self.app, self.trial, self.job = app, None, None
        self.what = (None, None)
        self.records, self.frame, self.origin = [], None, (0, 0)
        self.marks, self.box_, self.alike = [], None, None
        self.note = ''
        p = t.px
        head = self.head = tk.Frame(self, bg=t.TINT)
        head.pack(fill='x', padx=p(16), pady=(p(14), p(10)))
        tk.Label(head, text='미리보기', bg=t.TINT, fg=t.INK, font=t.font(16, True)).pack(side='left', padx=p(16), pady=p(11))
        self.close = t.Btn(head, '닫기', app.leave_page, 'plain', height=36, size=14)
        self.close.pack(side='right', padx=(p(3), p(8)))
        self.one = t.Btn(head, '고른 단계만', lambda: self.start(None, app.main_selected()), kind='plain', height=36, size=14,
                         tip='선택한 단계만 시험')
        self.one.pack(side='right', padx=p(3))
        self.part_button = t.Btn(head, '일부만', None, kind='select', height=36, size=14, tip='고른 단계의 앞이나 뒤만 시험')
        self.part_button.configure(command=lambda: app.popup_menu(self.part_button, [
            ('처음부터 고른 단계까지', lambda: self.start_span('to'), bool(app.selected), False),
            ('고른 단계부터 끝까지', lambda: self.start_span('from'), bool(app.selected), False)]))
        self.part_button.pack(side='right', padx=p(3))
        self.again = t.Btn(head, '처음부터 다시', lambda: self.start(), 'plain', height=36, size=14)
        self.again.pack(side='right', padx=p(3))
        self.promise = tk.Label(head, text='클릭과 키는 보내지 않아요', bg=t.TINT, fg=t.MUTED, font=t.font(14))
        head.bind('<Configure>', lambda _: self.room())
        self.halt = t.Btn(head, '정지', lambda: self.stop(), 'danger', height=36, size=14)
        self.canvas = tk.Canvas(self, bg=t.PICTURE_BG, highlightthickness=0, width=10, height=10)
        self.canvas.pack(fill='both', expand=True, padx=p(16), pady=(0, p(12)))
        self.canvas.bind('<Configure>', lambda _: self.draw())
        self.side_box = None

    def room(self):
        """The words beside the title only where they are whole: they pushed a button out (12-27)."""
        head = self.head
        used = sum(w.winfo_reqwidth() + t.px(8) for w in head.winfo_children() if w is not self.promise and w.winfo_manager())
        fits = used + self.promise.winfo_reqwidth() + t.px(40) <= head.winfo_width()
        if fits != bool(self.promise.winfo_manager()):
            self.promise.pack(side='left') if fits else self.promise.pack_forget()

    # -- running ------------------------------------------------------------------------
    def start_span(self, part):
        try:
            ids = span(self.app.tab_steps, self.app.main_selected(), part)
        except Refused as error:
            self.app.refuse(str(error))
            return
        self.start(ids)

    def start(self, ids=None, one=None):
        app = self.app
        if self.trial is not None:
            self.stop()
            self.after(120, lambda: self.winfo_exists() and self.start(ids, one))
            return
        self.what = (ids, one)
        self.records, self.marks, self.box_, self.alike, self.frame, self.note = [], [], None, None, None, ''
        try:
            bad = [x for x in em.run_problems(app.project, [app.active_tab])]
            view = trial(app.project, app.active_tab, ids, one)
            inside = {s['id'] for s in core.walk(view['steps'])}
            bad = [x for x in bad if x[1] in inside or x[1] is None]
            if bad:
                raise Refused(bad[0][2])
            if not any(s['enabled'] for s in view['steps']):
                raise Refused('켜진 단계가 없어요.')
            self.trial = Trial(view)
        except ValueError as error:
            self.note = str(error)
            app.refuse(self.note)
            self.draw()
            self.fill_side()
            return
        self.hidden = not app.keep_out(True)
        if self.hidden:
            from screen_ui import hide
            hide(app)
        app.set_busy('미리보기 중', self.stop)
        app.say('미리보기 중. 클릭과 키는 보내지 않아요')
        self.began = time.monotonic()
        self.buttons()
        self.draw()
        self.after(250 if self.hidden else 90, self.trial.start)
        self.poll()

    def stop(self, why='멈췄어요.'):
        if self.trial is not None:
            self.trial.stop(why)

    def buttons(self):
        on = self.trial is not None
        (self.halt.pack if on else self.halt.pack_forget)(**(dict(side='right', padx=t.px(3)) if on else {}))
        self.room()
        self.again.set(state='disabled' if on else 'normal')
        self.part_button.set(state='disabled' if on else 'normal')
        self.one.set(state='normal' if not on and self.app.selected else 'disabled')

    def poll(self):
        run = self.trial
        if run is None or not self.winfo_exists():
            return
        changed, ended = False, False
        for _ in range(200):
            try:
                kind, value = run.events.get_nowait()
            except queue.Empty:
                break
            changed = True
            ended = kind == 'done' or ended
            self.take(kind, value)
        if ended:
            self.finish()
        elif changed:
            self.draw()
            self.fill_side()
        if self.trial is not None:
            why = self.trial.over()
            if why:
                self.stop(why)
            self.after(60, self.poll)

    def finish(self):
        run, self.trial = self.trial, None
        from frame_hub import HUB
        HUB.clear()             # T84: a finished trial keeps no shared screen preparations
        app = self.app
        app.keep_out(False)
        if self.hidden:
            app.deiconify()
        app.set_busy('')
        ids, one = self.what
        acted = any(kind == 'done' and uid == one for kind, uid, *_ in self.records)
        if self.frame is None:
            self.look(run)
        if run.why:
            self.note = run.why
        elif self.failed:
            self.note = '비슷한 곳이 여러 개라 누르지 않았어요' if self.alike else self.failed
        elif one and not acted:
            self.note = '위 조건이 맞지 않아 이 단계까지 가지 않았어요.'
        else:
            self.note = f'끝났어요 · 보낼 예정이던 입력 {run.count}개' if run.count else '끝났어요 · 보낼 입력이 없었어요.'
        app.say(self.note)
        self.buttons()
        self.draw()
        self.fill_side()

    failed = ''

    def look(self, run):
        frame, origin, seen = run.screen()
        if frame is not None:
            self.frame, self.origin = frame, origin
            self.box_ = seen.get('box') if seen.get('found') else self.box_ if run.nodes else None

    def record(self, kind, uid, text):
        line = (kind, uid, text, time.strftime('%H:%M:%S'))
        if self.records and self.records[-1][1] == uid and self.records[-1][0] in ('wait', 'hold'):
            self.records[-1] = line
        elif not self.records or self.records[-1][:3] != line[:3]:
            self.records.append(line)
            del self.records[:-60]

    def take(self, kind, value):
        run = self.trial
        if kind == 'active':
            self.failed = ''
            entries = em.index(run.runner.p['steps'])
            if value in entries and entries[value].step['kind'] in em.RECOGNISE + ('combo',):
                if not run.nodes:          # nodes work side by side: the marks of all stay
                    self.marks = []
                    self.box_ = None
                self.record('wait', value, '찾는 중')
        elif kind == 'waiting':
            uid, _, status, _ = value
            if status in ('ambiguous',):
                self.record('hold', uid, '누르지 않음')
                self.look(run)
                self.find_alike(uid)
            elif status not in ('board', 'board_rearm'):
                self.record('wait', uid, '화면이 멈추기를 기다리는 중' if status == 'snap' else '찾는 중')
                self.look(run)
        elif kind == 'step_done':
            self.record('done', value, '완료')
            if self.frame is None or not self.marks:
                self.look(run)
        elif kind == 'step_skipped':
            self.record('hold', value, '건너뜀')
        elif kind == 'step_error':
            self.record('error', value[0], '멈춤')
            self.failed = str(value[1])[:160]
        elif kind == 'input':
            what, args, uid, frame, origin, seen = value
            if frame is not None:
                self.frame, self.origin = frame, tuple(origin)
                self.box_ = seen.get('box') if seen.get('found') else self.box_
            self.marks.append(mark_of(what, args, uid))
            self.marks = [m for m in self.marks if m][-400:]

    def find_alike(self, uid):
        """The places that made the search hold back, cut from the same read."""
        if self.alike and self.alike[0] == uid:
            return
        import capture_mode
        found = em.index(self.trial.runner.p['steps']).get(uid)
        images = self.trial.runner.p['images']
        if self.frame is None or not found or found.step.get('image') not in images:
            return
        asset = images[found.step['image']]
        places, _ = capture_mode.alike_places(self.frame, core.decode_image(asset['data']), core.decode_mask(asset.get('mask')), ALIKE_LIMIT)
        if len(places) > 1:
            self.alike = (uid, [(box, self.frame.crop((box[0], box[1], box[0] + box[2], box[1] + box[3]))) for box in places])

    # -- the picture --------------------------------------------------------------------------
    def part(self):
        """What of the screen is shown: the monitor the found place is on."""
        import desktop
        im, (ox, oy) = self.frame, self.origin
        if self.box_:
            x, y, w, h = self.box_
            try:
                for m in desktop.monitors():
                    a, b, c, d = m['rect']
                    if a <= x + w / 2 < a + c and b <= y + h / 2 < b + d:
                        left, top = max(0, a - ox), max(0, b - oy)
                        right, low = min(im.width, a + c - ox), min(im.height, b + d - oy)
                        if right - left > 20 and low - top > 20:
                            return left, top, right, low
            except Exception:
                pass
        return 0, 0, im.width, im.height

    def draw(self):
        c, p = self.canvas, t.px
        c.delete('all')
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40:
            return
        if self.frame is None:
            text = self.note or ('화면을 읽는 중' if self.trial else '표시할 화면이 없어요.')
            c.create_text(w / 2, h / 2, text=text, font=t.font(15), fill=t.MUTED, width=w - p(60), justify='center')
            return
        a, b, right, low = self.part()
        k = min((w - 2) / (right - a), (h - 2) / (low - b), 2)
        size = max(1, round((right - a) * k)), max(1, round((low - b) * k))
        key = (id(self.frame), a, b, size)
        if getattr(self, 'shown', (None,))[0] != key:
            im = self.frame.crop((a, b, right, low)).resize(size, Image.Resampling.BILINEAR)
            self.shown = (key, ImageTk.PhotoImage(im, master=self))
        x0, y0 = (w - size[0]) / 2, (h - size[1]) / 2
        c.create_image(x0, y0, image=self.shown[1], anchor='nw')
        ox, oy = self.origin
        at = lambda x, y: (x0 + (x - ox - a) * k, y0 + (y - oy - b) * k)
        if self.alike:
            for box, _ in self.alike[1]:
                q = at(box[0] + ox, box[1] + oy)
                c.create_rectangle(*q, q[0] + box[2] * k, q[1] + box[3] * k, outline=t.AMBER, width=p(2), dash=(5, 3))
        if self.box_:
            x, y, bw, bh = self.box_
            q = at(x, y)
            e = q[0] + bw * k, q[1] + bh * k
            c.create_rectangle(*q, *e, outline=t.ACCENT, width=p(2))
            for cx in (q[0], e[0]):
                for cy in (q[1], e[1]):
                    c.create_rectangle(cx - p(3), cy - p(3), cx + p(3), cy + p(3), fill=t.ACCENT, outline=t.WHITE)
        last = None
        row = []
        for m in merge_events(self.marks):
            if m[0] == 'line' and len(m[1]) > 1:
                pts = [v for q in m[1] for v in at(*q)]
                c.create_line(*pts, fill=t.WHITE, width=p(5), joinstyle='round')
                c.create_line(*pts, fill=t.ACCENT, width=p(3), arrow='last', joinstyle='round')
                last = at(*m[1][-1])
            elif m[0] == 'click':
                x, y = at(*m[1])
                r = p(11)
                for color, wide in ((t.WHITE, p(5)), ('#FF9F0A', p(2.4))):
                    c.create_line(x - r, y, x + r, y, fill=color, width=wide)
                    c.create_line(x, y - r, x, y + r, fill=color, width=wide)
                last = (x, y)
            elif m[0] in ('keys', 'text'):
                row.append(m)
        if row:
            self.draw_keys(row[-4:], last or (w / 2, h - p(60)), w, h, last is not None)
        if self.note and not self.trial:
            width = min(w - p(40), t.text_width(self.note, p(14)) + p(40))
            c.create_image(w / 2, h - p(26), image=t.round_rect(width, p(36), 8, t.NOTE_BG))
            c.create_text(w / 2, h - p(26), text=self.note, font=t.font(14), fill=t.ON_DARK, width=width - p(20))

    def draw_keys(self, row, last, w, h, linked):
        c, p = self.canvas, t.px
        parts = []
        for n, m in enumerate(row):
            if n:
                parts.append(('t', '→'))
            if m[0] == 'text':
                parts.append(('b', m[1]))
            else:
                for i, key in enumerate(m[1]):
                    if i:
                        parts.append(('t', '+'))
                    parts.append(('k', key))
        pics = [(kind, t.keycap(em.key_text(v), 34) if kind == 'k' else v) for kind, v in parts]
        wide = sum(v.width() if kind == 'k' else p(22) if kind == 't' else t.text_width(v, p(14)) + p(24) for kind, v in pics) + p(8) * len(pics)
        x = min(max(p(10), last[0] + p(70)), max(p(10), w - wide - p(10)))
        y = min(last[1] + p(58), h - p(70))
        if linked and x > last[0]:
            c.create_line(*last, last[0] + p(6), y, x - p(8), y, smooth=True, fill=t.ON_DARK, width=p(3), dash=(2, 5), arrow='last')
        for kind, v in pics:
            if kind == 'k':
                c.create_image(x, y, image=v, anchor='w')
                x += v.width() + p(8)
            elif kind == 't':
                c.create_text(x + p(11), y, text=v, font=t.font(18, True), fill=t.ON_DARK)
                x += p(30)
            else:
                width = t.text_width(v, p(14)) + p(24)
                c.create_image(x, y, image=t.round_rect(width, p(32), 7, t.WHITE, t.EDGE), anchor='w')
                c.create_text(x + p(12), y, text=v, font=t.font(14), fill=t.INK, anchor='w')
                x += width + p(8)

    # -- right side ------------------------------------------------------------------------------
    def side(self, panel):
        panel.title.configure(text='미리보기 기록')
        self.side_box = tk.Frame(panel.box, bg=t.WHITE)
        self.side_box.pack(fill='x')
        self.side_seen = None
        self.fill_side()

    def fill_side(self):
        box = self.side_box
        if box is None or not box.winfo_exists():
            return
        rows = self.records[-9:]
        seen = (tuple(rows), self.alike and self.alike[0], self.trial is None)
        if seen == self.side_seen:
            return
        self.side_seen = seen
        for w in box.winfo_children():
            w.destroy()
        p, app = t.px, self.app
        if not rows:
            tk.Label(box, text=self.note or '아직 기록이 없어요.', bg=t.WHITE, fg=t.MUTED, font=t.font(13), anchor='w', justify='left',
                     wraplength=p(290)).pack(fill='x')
        for kind, uid, text, when in rows:
            line = tk.Frame(box, bg=t.WHITE)
            line.pack(fill='x', pady=p(5))
            word, color = RECORD_WORDS[kind][0], t.color(RECORD_WORDS[kind][1])
            tk.Label(line, text=word, bg=t.WHITE, fg=color, font=t.font(13, True)).pack(side='left')
            tk.Label(line, text=when, bg=t.WHITE, fg=t.MUTED, font=t.font(12)).pack(side='right')
            found = app.step_of(uid)
            name = app.caption(found[1])[0] if found else ''
            name = name if len(name) < 13 else name[:12] + '…'
            tk.Label(line, text=f'{name} · {text}', bg=t.WHITE, fg=t.INK, font=t.font(14), anchor='w').pack(side='left', padx=p(9))
            tk.Frame(box, bg=t.LINE, height=1).pack(fill='x')
        if self.alike:
            self.draw_alike(box)

    def draw_alike(self, box):
        p = t.px
        uid, places = self.alike
        tk.Label(box, text=f'비슷한 곳을 {len(places)}개 찾았어요', bg=t.WHITE, fg=t.INK, font=t.font(16, True), anchor='w').pack(fill='x', pady=(p(18), p(4)))
        tk.Label(box, text='어느 쪽인지 정하지 못해 누르지 않았어요.\n찾을 범위를 좁히면 한 곳만 찾아요.', bg=t.WHITE, fg=t.MUTED,
                 font=t.font(13), anchor='w', justify='left').pack(fill='x')
        row = tk.Frame(box, bg=t.WHITE)
        row.pack(fill='x', pady=p(10))
        self.alike_photos = []
        for n, (_, im) in enumerate(places[:4]):
            k = min(p(128) / im.width, p(64) / im.height, 2 * t.SCALE[0])
            photo = ImageTk.PhotoImage(im.resize((max(1, round(im.width * k)), max(1, round(im.height * k)))), master=self)
            self.alike_photos.append(photo)
            tk.Label(row, image=photo, bg=t.PICTURE_BG, width=p(136), height=p(72)).grid(row=n // 2, column=n % 2, padx=(0, p(10)), pady=(0, p(8)))
        t.Btn(box, '찾을 범위 지정', lambda: self.narrow(uid), 'plain', width=296, height=44, size=15,
              state='normal' if self.trial is None else 'disabled').pack(anchor='w')
        if self.trial is not None:
            tk.Label(box, text='멈춘 뒤 지정할 수 있어요.', bg=t.WHITE, fg=t.MUTED, font=t.font(12), anchor='w').pack(fill='x')

    def narrow(self, uid):
        """Draw the area for that step, then look again."""
        found = self.app.step_of(uid)
        if not found:
            return
        from screen_ui import select_screen

        def drawn(_, roi):
            self.app.set_scope([self.app.step_of(uid)[1]], 'rect', roi=list(roi))
            if self.winfo_exists():
                self.start(*self.what)
        select_screen(self.app, 'image', drawn)

    # -- page ----------------------------------------------------------------------------------------
    def refresh(self):
        self.buttons()

    def leave(self, away=False):
        if self.trial is not None:
            run, self.trial = self.trial, None
            run.stop()
            self.app.keep_out(False)
            if self.hidden:
                self.app.deiconify()
            self.app.set_busy('')
        self.app.say('준비')
        return True


def mark_of(kind, args, uid):
    """What one input would have been: ('click', point), ('line', points),
    ('keys', names) or ('text', words)."""
    if kind in ('click', 'configured_click'):
        return 'click', (int(args[0]), int(args[1]))
    if kind == 'drag':
        return 'line', [(int(args[0]), int(args[1])), (int(args[2]), int(args[3]))]
    if kind in ('key', 'hold'):
        return 'keys', [k for k in str(args[0]).split('+') if k]
    if kind == 'text':
        words = str(args[0]).replace('\n', ' ')
        return 'text', words if len(words) < 22 else words[:21] + '…'
    if kind == 'scroll':
        return 'text', f'휠 {args[0]}칸' if args else '휠'
    if kind == 'event' and args:
        return ('event', dict(args[0]), uid)
    return None


def merge_events(marks):
    """Recorded events in a row become one path, one click, one key group."""
    out, path, held, down = [], [], set(), None
    for m in marks:
        if m[0] != 'event':
            if path:
                out.append(('line', path))
                path = []
            out.append(m)
            continue
        e = m[1]
        if e['type'] == 'move':
            path.append((int(e['x']), int(e['y'])))
        elif e['type'] == 'mouse':
            spot = (int(e['x']), int(e['y']))
            if e['down']:
                down = spot
                if not path:
                    path = [spot]
            else:
                if down is not None and abs(spot[0] - down[0]) + abs(spot[1] - down[1]) < 6:
                    path = []
                    out.append(('click', spot))
                down = None
        elif e['type'] == 'scroll':
            out.append(('text', f'휠 {e["dy"]}칸'))
        elif e['type'] == 'key':
            name = e.get('key') or f'vk:{e.get("vk")}'
            if not e.get('down'):
                held.discard(name)
            elif held and out and out[-1][0] == 'keys':       # pressed while another is down: together
                out[-1][1].append(name)
                held.add(name)
            else:
                out.append(('keys', [name]))
                held = {name}
    if path:
        out.append(('line', path))
    return out
