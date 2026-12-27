"""v68 (P0, P1): rows top first, a failed row skips its run, lines between
rows, one straight repeat band, the node view's model.

Before: two cards ready on the same screen went in the order their search
threads finished (seen_at, then the gate's arrival order), a card's failure
ended the whole board (the 26.4-minute soak end), and nothing joined the end
of one row to another row.
"""
import threading
import time
import unittest

import core
import editor_model as em
from input_gate import InputGate
from test_complex import board_inputs, image_card, step
from test_release import project


class RowsTopFirst(unittest.TestCase):
    def first_card(self, order):
        a = image_card('a', step('key', key='f1'))
        b = image_card('b', step('key', key='f2'))
        cards = [a, b] if order == 'ab' else [b, a]
        _, sent = board_inputs(cards, 1.6)
        keys = [args[0] for _, kind, args in sent if kind == 'key']
        self.assertGreaterEqual(len(keys), 2, sent)
        return keys[0]

    def test_the_upper_row_goes_first_and_moving_it_changes_that(self):
        for _ in range(3):              # never by the threads' luck
            self.assertEqual(self.first_card('ab'), 'f1')
            self.assertEqual(self.first_card('ba'), 'f2')


class Reservations(unittest.TestCase):
    def test_reserved_order_beats_arrival(self):
        gate, cancel, order = InputGate(), threading.Event(), []
        upper, lower = object(), object()
        gate.reserve(upper, 5.)
        gate.reserve(lower, 5.25)

        def go(owner, name, wait):
            time.sleep(wait)
            with gate.bundle(cancel, 5., owner):
                order.append(name)
                time.sleep(.02)
        ts = [threading.Thread(target=go, args=(lower, 'lower', 0)), threading.Thread(target=go, args=(upper, 'upper', .03))]
        for th in ts:
            th.start()
        for th in ts:
            th.join(3)
        self.assertEqual(order, ['upper', 'lower'])

    def test_a_reservation_never_used_lapses(self):
        gate, cancel = InputGate(), threading.Event()
        gate.reserve(object(), 1.)          # a card that waits before its first input
        began = time.monotonic()
        with gate.bundle(cancel, 5., object()):
            waited = time.monotonic() - began
        self.assertLess(waited, gate.RESERVE + .2)
        self.assertFalse(gate.reserved)

    def test_released_at_once(self):
        gate, cancel, owner = InputGate(), threading.Event(), object()
        gate.reserve(owner, 1.)
        gate.release(owner)
        began = time.monotonic()
        with gate.bundle(cancel, 5., object()):
            self.assertLess(time.monotonic() - began, .1)


class CardFailure(unittest.TestCase):
    def board(self, policy):
        from watch_board import BoardRunner, Target
        p = project([image_card('a')])
        if policy:
            p['card_failure'] = policy
        r = BoardRunner(p, lambda *_: None, capture=lambda roi: None, output=lambda *a: None)
        from collections import deque
        r.failures, r.contexts, r.started_at = deque(maxlen=3), {}, time.monotonic()
        return r, Target(r.p['steps'][0], 0)

    def test_new_boards_skip_the_row_old_ones_stop(self):
        r, target = self.board('skip_run')
        self.assertTrue(r.skip_card_run(target, RuntimeError('이미지를 찾지 못했어요')))
        self.assertEqual(r.failures[-1]['policy'], 'skip_run')
        self.assertEqual(r.failures[-1]['row'], 1)
        r, target = self.board(None)                 # saved before v68: stops as before
        self.assertFalse(r.skip_card_run(target, RuntimeError('x')))
        self.assertTrue(r.failures[-1]['global_stop'])

    def test_safety_still_stops_everything(self):
        from automation_errors import CaptureError, Halt, InputBlocked, OutOfScope
        r, target = self.board('skip_run')
        for error in (Halt(), OutOfScope('밖'), InputBlocked('x'), CaptureError('x')):
            self.assertFalse(r.skip_card_run(target, error), error)

    def test_the_trace_is_bounded(self):
        r, target = self.board('skip_run')
        for n in range(10):
            r.skip_card_run(target, RuntimeError(str(n)))
        self.assertEqual(len(r.failures), 3)
        self.assertEqual(r.failures[-1]['reason'], '9')

    def test_a_skipped_row_lets_the_others_go_on(self):
        a = image_card('a', step('image', image='zz_missing', timeout=.2))
        b = image_card('b', step('key', key='f2'))
        p = project([a, b])
        p['images']['zz_missing'] = dict(p['images']['a'], name='없음')
        from test_v67 import pattern
        p['images']['zz_missing']['data'] = core.encode_image(pattern(99))
        p['card_failure'] = 'skip_run'
        from watch_board import BoardRunner
        from test_complex import capture
        sent, logs = [], []
        r = BoardRunner(p, lambda *e: logs.append(e), capture=capture, output=lambda kind, *x: sent.append(kind))
        th = threading.Thread(target=r.run)
        th.start()
        time.sleep(1.5)
        r.cancel.set()
        th.join(5)
        self.assertIn('key', sent)
        self.assertTrue(r.failures)
        self.assertNotIn(('state', '오류'), logs)

    def test_engine_safety_stops_are_global_too(self):
        # T10: an input already sent, a loop of jumps, the pointer taken, the
        # input target changed: never only this row's run.
        from automation_errors import InputTargetChanged, PointerMoved, SafetyStop, TargetUnavailable
        r, target = self.board('skip_run')
        for error in (SafetyStop('x'), PointerMoved('x'), InputTargetChanged(), TargetUnavailable('x')):
            self.assertFalse(r.skip_card_run(target, error), error)

    def test_a_safety_check_failing_in_a_step_stays_a_safety_stop(self):
        from automation_errors import PointerMoved, SafetyStop
        r = core.Runner(project([image_card('a')]), lambda *_: None, capture=lambda roi: None)
        r.failed_error = PointerMoved('x')
        self.assertIsInstance(r.step_failed('x'), SafetyStop)
        r.failed_error = LookupError('x')
        self.assertNotIsInstance(r.step_failed('x'), SafetyStop)

    def test_a_combination_group_failing_is_traced(self):
        # T10: a combo card has no order, ran_at or shown; its failure was an AttributeError.
        from watch_board import ComboCard
        r, _ = self.board('skip_run')
        group = type('Watch', (), {'group': r.p['steps'][0]})()
        self.assertTrue(r.skip_card_run(ComboCard(group), RuntimeError('x')))
        self.assertEqual(r.failures[-1]['row'], 1)

    def test_validation(self):
        p = project([image_card('a')])
        p['card_failure'] = 'whatever'
        with self.assertRaises(ValueError):
            core.validate(p)
        self.assertEqual(core.public_failure('ambiguous'), core.AMBIGUOUS_TEXT)


def rows(n=3):
    p = project([image_card('a', step('key', key='f%d' % (i + 1))) for i in range(n)], board=False)
    for i, s in enumerate(p['steps']):
        s['id'] = 'r%d' % i
    return p


class RowLinks(unittest.TestCase):
    def test_link_and_refusals(self):
        p = rows()
        em.link_rows(p, 0, 'r0', 'r2')
        self.assertEqual(p['steps'][0]['then'], 'r2')
        with self.assertRaises(ValueError):
            em.link_rows(p, 0, 'r2', 'r0')          # a circle
        self.assertNotIn('then', p['steps'][2])
        with self.assertRaises(ValueError):
            em.link_rows(p, 0, 'r1', 'r1')
        inner = p['steps'][1]['children'][0]['id']
        with self.assertRaises(ValueError):
            em.link_rows(p, 0, 'r1', inner)         # never into the middle of a row
        core.validate(p)

    def test_a_deleted_row_takes_its_lines(self):
        p = rows()
        em.link_rows(p, 0, 'r0', 'r2')
        em.remove(p, 0, {'r2'})
        self.assertNotIn('then', p['steps'][0])

    def drawn(self, p, pos=None):
        """The node view's layout alone: no window."""
        from types import SimpleNamespace

        from row_view import RowView
        v = RowView.__new__(RowView)
        v.app = SimpleNamespace(tab_steps=p['steps'], tab_view=lambda: dict(pos=pos or {}, zoom=1.), tab_options=dict(board=True),
                                top_numbers={s['id']: i for i, s in enumerate(p['steps'])}, no_other=lambda s: False)
        v.build()
        return v

    def test_every_node_stands_in_a_lane_of_its_own(self):
        # 12-27 (user): the nodes looked strange. A lane holds all of its node and nothing of another one, and
        # where nothing follows yet there is one place for what comes next that lies on no box.
        p = rows(5)
        em.link_rows(p, 0, 'r0', 'r2')
        v = self.drawn(p)
        lanes = [n for n in v.nodes.values() if n.kind == 'lane']
        self.assertEqual({n.step['id'] for n in lanes}, {'r%d' % i for i in range(5)})
        whole = lambda a, b: a.x <= b.x and a.y <= b.y and b.x + b.w <= a.x + a.w and b.y + b.h <= a.y + a.h
        apart = lambda a, b: a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y
        for a in lanes:
            for b in lanes:
                self.assertTrue(a is b or apart(a, b), (a.id, b.id))
            for n in v.nodes.values():
                if n.kind in ('box', 'number'):
                    mine = v.row_of.get(n.id, n.step['id']) == a.step['id']
                    self.assertTrue(whole(a, n) if mine else apart(a, n), (a.id, n.id))
        self.assertEqual({v.row_of[i] for i in v.nexts}, {'r1', 'r2', 'r3', 'r4'})      # after r0 comes r2 already
        for uid, (x, y) in v.nexts.items():
            lane = v.nodes['lane:' + v.row_of[uid]]
            self.assertLess(x + 132, lane.x + lane.w)
            self.assertFalse(any(n.kind == 'box' and n.x < x + 132 and x < n.x + n.w and n.y < y + 30 and y - 30 < n.y + n.h for n in v.nodes.values()))

    def test_linked_rows_stand_in_one_straight_line(self):
        # 12-26, the user's drawing: every next node under the one before, its line went down and back to the left.
        p = rows(6)
        for a, b in (('r0', 'r3'), ('r3', 'r1'), ('r1', 'r5')):
            em.link_rows(p, 0, a, b)
        v = self.drawn(p)
        line = [v.nodes['b:' + u] for u in ('r0', 'r3', 'r1', 'r5')]
        self.assertEqual(len({n.y for n in line}), 1)
        for a, b in zip(line, line[1:]):
            self.assertGreater(b.x, a.x + a.w)
        links = [e for e in v.edges if e.kind == 'row']
        self.assertEqual(len(links), 3)
        for e in links:
            self.assertEqual(len({y for _, y in e.points}), 1, e.points)        # not one bend
            self.assertLess(e.points[0][0], e.points[-1][0])
        self.assertEqual({v.nodes['b:' + u].x for u in ('r0', 'r2', 'r4')}, {0})      # the others keep rows of their own
        self.assertEqual(len({v.nodes['b:' + u].y for u in ('r0', 'r2', 'r4')}), 3)
        self.assertEqual([v.nodes['row:r%d' % i].data['no'] for i in range(6)], [1, 2, 3, 4, 5, 6])
        boxes = [n.box() for n in v.nodes.values() if n.kind in ('box', 'number')]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3], (a, b))
        n = v.nodes['row:r2']
        self.assertEqual(v.row_place(n.y)[0], 2)                                 # dropped above the third row: before it

    def test_a_row_that_starts_on_its_own_keeps_its_line(self):
        p = rows(3)
        em.link_rows(p, 0, 'r0', 'r1')
        p['steps'][0]['enabled'] = False                                         # off: r1 runs by itself (linked_rows)
        v = self.drawn(p)
        self.assertEqual({v.nodes['b:r%d' % i].x for i in range(3)}, {0})
        p['steps'][0]['enabled'] = True
        em.link_rows(p, 0, 'r2', 'r1')                                           # led to by two: in the first one's line
        v = self.drawn(p)
        self.assertEqual(v.nodes['b:r1'].y, v.nodes['b:r0'].y)
        self.assertEqual(sum(e.kind == 'row' for e in v.edges), 2)

    def test_a_box_put_a_little_beside_its_line_stays_on_it(self):
        from row_view import BOX_H, NUMBER_W
        p = rows(2)
        em.link_rows(p, 0, 'r0', 'r1')
        free = self.drawn(p).nodes['b:r1']
        near = self.drawn(p, {'b:r1': (free.x + 40, free.y + 30)})
        self.assertEqual((near.nodes['b:r1'].x, near.nodes['b:r1'].y), (free.x + 40, free.y))
        far = self.drawn(p, {'b:r1': (free.x, free.y + 300)})
        self.assertEqual(far.nodes['b:r1'].y, free.y + 300)
        links = [e for e in far.edges if e.kind == 'row']
        self.assertEqual(len(links), 1)                                            # still joined
        number = far.nodes['row:r1']
        self.assertEqual((number.x + NUMBER_W, number.y), (free.x, free.y + 300))  # 12-26: it stayed behind in the line
        first = far.nodes['b:r0']
        for back in (dict(x=first.x, y=first.y + 300), dict(x=first.x, y=first.y - 300), dict(x=free.x, y=first.y + 300)):
            v = self.drawn(p, {'b:r1': (back['x'], back['y'])})
            e, a, b = next(e for e in v.edges if e.kind == 'row'), v.nodes['b:r0'], v.nodes['b:r1']
            for x, y in e.points:                                                  # never round the outside
                self.assertGreaterEqual(y, min(a.y, b.y))
                self.assertLessEqual(y, max(a.y, b.y) + BOX_H)

    def test_a_node_with_its_own_click_only_can_lead_to_another(self):
        # 12-27: the most usual node ('찾으면 클릭' and nothing else) had no place to draw the line from.
        p = rows(2)
        for s in p['steps']:
            s['children'] = [step('click', source=s['id'])]
        v = self.drawn(p)
        self.assertTrue(any(port == 'row' for port, *_ in v.ports_of(v.nodes['b:r0'])))
        em.link_rows(p, 0, 'r0', 'r1')
        self.assertEqual(sum(e.kind == 'row' for e in self.drawn(p).edges), 1)

    def test_the_numbers_of_one_line_move_together(self):
        # 12-26: the number of a joined node dragged to the bottom: the line read 01 07 02 03.
        p = rows(5)
        em.link_rows(p, 0, 'r0', 'r1')
        em.link_rows(p, 0, 'r1', 'r2')
        v = self.drawn(p)
        for u in ('r0', 'r1', 'r2'):
            self.assertEqual(v.whole_line(u), {'r0', 'r1', 'r2'})
        self.assertEqual(v.whole_line('r4'), {'r4'})
        em.move(p, 0, v.whole_line('r1'), p['steps'], 5)
        self.assertEqual([s['id'] for s in p['steps']], ['r3', 'r4', 'r0', 'r1', 'r2'])

    def test_the_view_turns_like_pages(self):
        # 12-26 (user): 1 2 3 4 in sight, then 5 6 7 8 with 5 at the left; never step by step to the middle.
        from types import SimpleNamespace

        import row_view
        from row_view import BOX_W, NUMBER_W
        p = project([image_card('a', *(step('key', key='f%d' % (i + 1), box=str(i)) for i in range(7))), image_card('a', step('key', key='x'))])
        top, other = p['steps']
        ids = [top['id'], *(c['id'] for c in top['children'])]          # each key a box of its own
        v = self.drawn(p)
        wide = v.nodes['b:' + ids[3]].x + BOX_W + 30 + NUMBER_W + 8          # just the first four, with the number
        at, runner = [-NUMBER_W - 8, -20], object()
        v.app.runner, v.app.page, v.app.top_numbers = runner, None, {top['id']: 0, other['id']: 1}
        v.app.main_selected = lambda: None
        v.led, v.to_show, v.turning, v.turned, v.press = None, None, None, 0., None
        z = v.z
        v.canvas = SimpleNamespace(winfo_width=lambda: wide * z, winfo_height=lambda: 700 * z, canvasx=lambda _: at[0] * z, canvasy=lambda _: at[1] * z)
        v.look_at, v.moved = lambda x, y: at.__setitem__(slice(None), [x, y]), lambda: None
        jobs = []
        v.after = lambda ms, fn: jobs.append((ms, fn)) or 'job'

        def go(uid):
            v.follow(uid)
            while jobs:
                jobs.pop()[1]()
            return at[0]
        first = at[0]
        self.assertEqual([go(u) for u in ids[:4]], [first] * 4)
        second = go(ids[4])
        self.assertAlmostEqual(v.nodes['b:' + ids[4]].x - second, 24)                 # the fifth stands at the left
        self.assertEqual([go(u) for u in ids[5:]], [second] * 3)
        self.assertEqual(go(ids[2]), first)                                           # round again: the first page, whole
        go(ids[5])
        self.assertEqual(go(other['id']), second)                                     # another line at the same time does not lead
        v.app.main_selected = lambda: other['id']
        self.assertEqual(go(other['id']), first)                                      # the chosen node's line does
        v.app.main_selected = lambda: None
        v.follow(ids[5]); v.follow(ids[0]); v.follow(ids[1])
        self.assertEqual(len(jobs), 1)                                                # quick steps: one turn at most
        self.assertGreater(jobs[0][0], 200)
        self.assertTrue(all(b.x >= s for s in v.pages(0, 10) for b in [v.nodes['b:' + ids[7]]]))        # a very narrow view ends too
        self.assertIs(row_view.RowView.follow, type(v).follow)

    def test_a_page_begins_with_a_whole_node(self):
        # 12-26, seen in the real window: the second page began in the middle of the third node.
        p = rows(7)
        for i in range(6):
            em.link_rows(p, 0, 'r%d' % i, 'r%d' % (i + 1))
        v = self.drawn(p)
        x = [v.nodes['row:r%d' % i].x - 8 for i in range(7)]
        one = x[1] - x[0]
        self.assertEqual(v.pages(0, one * 2.5), [x[0], x[2], x[4], x[6]])
        self.assertEqual(v.pages(0, one * 4.1), [x[0], x[4]])
        self.assertEqual(v.pages(0, one * 9), [x[0]])
        narrow = v.pages(0, 330)                     # a node does not fit: each box on its own page
        self.assertEqual(len(narrow), 14)

    def test_saved_circles_are_refused(self):
        p = rows()
        p['steps'][0]['then'], p['steps'][1]['then'] = 'r1', 'r0'
        with self.assertRaises(ValueError):
            core.validate(p)

    def test_a_linked_row_runs_after_the_row(self):
        from test_complex import capture
        p = rows(3)
        p['steps'][2]['image'] = 'b'
        p['steps'][0]['then'] = 'r2'
        for s in p['steps']:
            s['image_action'] = 'actions'
        p['steps'][1]['enabled'] = False
        keys = []
        r = core.Runner(p, lambda *_: None, capture=capture, output=lambda kind, *a: kind == 'key' and keys.append(a[0]))
        r.run()
        self.assertEqual(keys, ['f1', 'f3'])     # row 1, then row 3 by its line only (never twice, T10)


    def test_a_linked_row_is_not_a_card_of_its_own(self):
        from watch_board import board_targets
        p = rows(3)
        p['steps'][0]['then'] = 'r2'
        self.assertEqual([s['id'] for s in board_targets(p['steps'])], ['r0', 'r1'])
        p['steps'][0]['enabled'] = False            # the line is off with its row
        self.assertEqual([s['id'] for s in board_targets(p['steps'])], ['r1', 'r2'])

    def test_a_linked_rows_failure_is_its_own(self):
        # T10: row 3's failure was handled by row 1's setting (row 1 skip hid it).
        from test_complex import capture
        p = rows(3)
        p['steps'][2]['children'] = [step('image', image='zz', timeout=.1)]
        p['images']['zz'] = dict(p['images']['a'])
        from test_v67 import pattern
        p['images']['zz']['data'] = core.encode_image(pattern(98))
        p['steps'][0]['then'] = 'r2'
        p['steps'][0]['failure'] = 'skip'
        p['steps'][1]['enabled'] = False
        errors = []
        r = core.Runner(p, lambda kind, value=None: kind == 'step_error' and errors.append(value[0]),
                        capture=capture, output=lambda *a: None)
        r.run()
        self.assertIn('r2', errors)                  # row 3 failed and stopped the run by its own setting
        self.assertNotIn('r0', errors)


class StraightRepeat(unittest.TestCase):
    def test_one_two_three_four_twice_more_then_five(self):
        p = project([], board=False)
        keys = [step('key', key=k) for k in ('f1', 'f2', 'f3', 'f4', 'f5')]
        p['steps'] = keys
        loop = em.repeat(p, 0, keys[1]['id'], keys[3]['id'], count=3)
        sent = []
        core.Runner(p, lambda *_: None, capture=lambda roi: None,
                    output=lambda kind, *a: kind == 'key' and sent.append(a[0])).run()
        self.assertEqual(sent, ['f1', 'f2', 'f3', 'f4', 'f2', 'f3', 'f4', 'f2', 'f3', 'f4', 'f5'])
        em.unwrap(p, 0, loop)                          # 반복 해제 keeps the steps
        self.assertEqual([s['key'] for s in p['steps']], ['f1', 'f2', 'f3', 'f4', 'f5'])

    def test_steps_of_two_branches_are_never_one_band(self):
        p = project([], board=False)
        cond = step('condition', image='a', children=[step('key', key='f1')], otherwise=[step('key', key='f2')])
        p['steps'] = [cond]
        with self.assertRaises(ValueError):
            em.repeat(p, 0, cond['children'][0]['id'], cond['otherwise'][0]['id'])



def button(text, size=(72, 38)):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new('RGB', size, '#1f62cf')
    d = ImageDraw.Draw(im)
    d.text((size[0] // 2, size[1] // 2), text, font=ImageFont.truetype('malgunbd.ttf', 20), fill='white', anchor='mm')
    return im


class LookAlikes(unittest.TestCase):
    """N01 of the 20-node check: '0K' (a zero) clicked for 'OK' at 86%, 0.941."""

    def clicks(self, second):
        from PIL import Image
        ok = button('OK')
        p = core.project()
        p['images']['ok'] = dict(name='OK', data=core.encode_image(ok))
        a = step('image', image='ok', timeout=.6, image_mode='once')
        b = step('image', image='ok', timeout=.6, image_mode='once', failure='skip')
        p['steps'] = [a, b]
        first = Image.new('RGB', (480, 300), '#f4f5f7')
        first.paste(ok, (100, 100))
        later = Image.new('RGB', (480, 300), '#f4f5f7')
        later.paste(second, (300, 150))
        frames, sent = [first, later], []
        now = {'n': 0}

        def out(*x):
            sent.append(x)
            now['n'] = 1

        def capture(roi):
            f = frames[now['n']]
            return f if roi is None else f.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))
        core.Runner(p, lambda *_: None, capture=capture, output=out).run()
        return [x[1:3] for x in sent]

    def board_clicks(self, second):
        from PIL import Image
        from watch_board import BoardRunner
        ok = button('OK')
        p = core.project()
        p['images']['ok'] = dict(name='OK', data=core.encode_image(ok))
        p['steps'] = [step('image', image='ok', image_action='click')]
        p['board'] = True
        first = Image.new('RGB', (480, 300), '#f4f5f7')
        first.paste(ok, (100, 100))
        blank = Image.new('RGB', (480, 300), '#f4f5f7')
        later = blank.copy()
        later.paste(second, (300, 150))
        sent, clock = [], {}

        def out(kind, *x):
            sent.append(x[:2])
            clock.setdefault('at', time.monotonic())

        def capture(roi):
            at = clock.get('at')
            f = first if at is None else blank if time.monotonic() - at < .6 else later
            return f if roi is None else f.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))
        r = BoardRunner(p, lambda *_: None, capture=capture, output=out)
        th = threading.Thread(target=r.run)
        th.start()
        time.sleep(2.4)
        r.cancel.set()
        th.join(5)
        return sent

    def test_on_a_board_the_look_alike_is_not_clicked(self):
        self.assertEqual(self.board_clicks(button('0K')), [(136, 119)])

    def test_on_a_board_the_same_picture_again_is(self):
        self.assertEqual(len(self.board_clicks(button('OK'))), 2)

    def test_a_look_alike_at_another_size_is_not_clicked(self):
        self.assertEqual(self.clicks(button('0K')), [(136, 119)])

    def test_the_same_picture_at_its_size_still_is(self):
        self.assertEqual(len(self.clicks(button('OK'))), 2)


if __name__ == '__main__':
    unittest.main()
