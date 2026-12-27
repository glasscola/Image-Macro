"""Multi-area change detection: synthetic 400x300 frames only (no screen)."""
import itertools
import unittest

import numpy as np

import area_change as ac

O = (0, 0)
FAR = (1000, 0)          # origin that puts every area outside the frame


def blank(v=0):
    return np.full((300, 400, 3), v, np.uint8)


def paint(frame, rect, v):
    x, y, w, h = rect
    frame[y:y + h, x:x + w] = v
    return frame


def area(aid, rect, **kw):
    return dict(kw, id=aid, rect=list(rect))


ABC = {'A': [20, 20, 60, 60], 'B': [120, 20, 60, 60], 'C': [220, 20, 60, 60]}


def run(watch, on_at, steps, dt=.1, rects=ABC, origin_at=None):
    """Feed `steps` frames; on_at(i) -> names painted white. Returns fire times
    and the list of results."""
    fires, results = [], []
    for i in range(steps):
        t = i * dt
        f = blank()
        for name in on_at(i):
            paint(f, rects[name], 255)
        r = watch.update(f, origin_at(i) if origin_at else O, t)
        results.append(r)
        if r['fire']:
            fires.append(t)
    return fires, results


def abc_watch(**kw):
    w = ac.AreaWatch([area(k, v) for k, v in ABC.items()], **kw)
    w.set_base(blank(), O, 'step', 0)
    return w


class NormalizeTest(unittest.TestCase):
    def test_defaults(self):
        a = ac.normalize_area({'id': 'a', 'rect': [0, 0, 10, 10]})
        self.assertEqual(a, {'id': 'a', 'name': 'a', 'rect': [0, 0, 10, 10], 'kind': 'any',
                             'sense': 'normal', 'ignore': [], 'hold': 0.0, 'base': 'step',
                             'want': 'changed'})
        c = ac.normalize_area({'id': 'c', 'rect': [0, 0, 8, 8], 'kind': 'color', 'color': [1, 2, 3]})
        self.assertEqual(c['color'], [1, 2, 3])
        self.assertNotIn('color', ac.normalize_area({'id': 'd', 'rect': [0, 0, 8, 8], 'color': [1, 2, 3]}))

    def test_errors(self):
        ok = {'id': 'a', 'rect': [0, 0, 10, 10]}
        bad = [
            {'rect': [0, 0, 10, 10]},
            dict(ok, id=''),
            dict(ok, rect=[0, 0, 3, 10]),
            dict(ok, rect=[0, 0, 10]),
            dict(ok, rect=[0, 0, 10.5, 10]),
            dict(ok, rect=[0, 0, True, 10]),
            dict(ok, kind='flash'),
            dict(ok, sense='max'),
            dict(ok, base='yesterday'),
            dict(ok, want='maybe'),
            dict(ok, hold=-1),
            dict(ok, hold=4000),
            dict(ok, hold=float('nan')),
            dict(ok, ignore=[[0, 0, 0, 5]]),
            dict(ok, ignore='all'),
            dict(ok, kind='color'),
            dict(ok, kind='color', color=[0, 0, 300]),
            'not a dict',
        ]
        for d in bad:
            with self.assertRaises(ValueError, msg=repr(d)):
                ac.normalize_area(d)

    def test_watch_errors(self):
        a = [area('a', [0, 0, 10, 10]), area('b', [20, 0, 10, 10])]
        with self.assertRaises(ValueError):
            ac.AreaWatch([])
        with self.assertRaises(ValueError):
            ac.AreaWatch([a[0], a[0]])
        with self.assertRaises(ValueError):
            ac.AreaWatch(a, match='most')
        with self.assertRaises(ValueError):
            ac.AreaWatch(a, match='atleast')
        with self.assertRaises(ValueError):
            ac.AreaWatch(a, match='atleast', count=3)
        with self.assertRaises(ValueError):
            ac.AreaWatch(a, timing='later')
        with self.assertRaises(ValueError):
            ac.AreaWatch(a, timing='order', order=['a', 'x'])


class MeasureTest(unittest.TestCase):
    BIG = {'id': 'a', 'rect': [0, 0, 200, 200]}

    def crop(self, v=0):
        return np.full((200, 200, 3), v, np.uint8)

    def test_cursor_sized_change_does_not_count(self):
        now = paint(self.crop(), [50, 50, 16, 16], 255)
        for x in (50, 53):                                   # aligned and straddling cells
            now = paint(self.crop(), [x, x, 16, 16], 255)
            m = ac.measure(self.crop(), now, ac.normalize_area(self.BIG))
            self.assertFalse(m['changed'])
            self.assertGreater(m['diff'], 0)
        window = paint(self.crop(), [40, 40, 100, 100], 255)
        self.assertTrue(ac.measure(self.crop(), window, ac.normalize_area(self.BIG))['changed'])

    def test_cursor_in_tracker(self):
        w = ac.AreaWatch([area('a', [100, 50, 200, 200])])
        w.set_base(blank(), O, 'step', 0)
        r = w.update(paint(blank(), [150, 100, 16, 16], 255), O, .1)
        self.assertEqual(r['states'], {'a': 'unchanged'})
        self.assertIs(r['verdict'], False)

    def test_ignore_mask(self):
        now = paint(self.crop(), [10, 10, 80, 80], 255)
        masked = ac.normalize_area(dict(self.BIG, ignore=[[0, 0, 100, 100]]))
        self.assertFalse(ac.measure(self.crop(), now, masked)['changed'])
        self.assertTrue(ac.measure(self.crop(), now, ac.normalize_area(self.BIG))['changed'])
        everything = ac.normalize_area(dict(self.BIG, ignore=[[0, 0, 200, 200]]))
        self.assertFalse(ac.measure(self.crop(), now, everything)['valid'])

    def test_brighter_darker(self):
        up = ac.normalize_area(dict(self.BIG, kind='brighter'))
        down = ac.normalize_area(dict(self.BIG, kind='darker'))
        self.assertTrue(ac.measure(self.crop(128), self.crop(200), up)['changed'])
        self.assertFalse(ac.measure(self.crop(128), self.crop(200), down)['changed'])
        self.assertTrue(ac.measure(self.crop(200), self.crop(128), down)['changed'])
        self.assertFalse(ac.measure(self.crop(200), self.crop(128), up)['changed'])

    def test_color(self):
        a = ac.normalize_area(dict(self.BIG, kind='color', color=[250, 10, 10]))
        red = paint(self.crop(), [0, 0, 100, 200], (255, 0, 0))
        blue = paint(self.crop(), [0, 0, 100, 200], (0, 0, 255))
        m = ac.measure(self.crop(), red, a)
        self.assertTrue(m['changed'])
        self.assertAlmostEqual(m['color_gain'], .5, places=3)
        self.assertFalse(ac.measure(self.crop(), blue, a)['changed'])
        self.assertTrue(ac.measure(self.crop(), blue, ac.normalize_area(self.BIG))['changed'])

    def test_appear_needs_one_solid_object(self):
        a = ac.normalize_area(dict(self.BIG, kind='appear'))
        dots = self.crop()
        for x in range(2, 200, 16):
            for y in range(2, 200, 16):
                paint(dots, [x, y, 3, 3], 255)
        self.assertTrue(ac.measure(self.crop(), dots, ac.normalize_area(self.BIG))['changed'])
        self.assertFalse(ac.measure(self.crop(), dots, a)['changed'])
        solid = paint(self.crop(), [40, 40, 80, 80], 255)
        self.assertTrue(ac.measure(self.crop(), solid, a)['changed'])

    def test_size_mismatch(self):
        with self.assertRaises(ValueError):
            ac.measure(self.crop(), np.zeros((10, 10, 3), np.uint8), ac.normalize_area(self.BIG))


class HoldAndFireTest(unittest.TestCase):
    def test_window_with_hold_fires_once_after_hold(self):
        w = ac.AreaWatch([area('a', [100, 100, 100, 80], hold=.3)])
        w.set_base(blank(), O, 'step', 0)
        fires = []
        for i in range(60):
            t = i * .05
            f = blank()
            if i >= 20:
                paint(f, [120, 110, 60, 50], 255)
            r = w.update(f, O, t)
            if i == 25:
                self.assertIs(r['verdict'], False)           # 0.25 s: not yet
            if r['fire']:
                fires.append(t)
        self.assertEqual(len(fires), 1)
        self.assertAlmostEqual(fires[0], 1.3, places=6)

    def test_one_frame_flicker_never_fires(self):
        w = ac.AreaWatch([area('a', [100, 100, 100, 80], hold=.2)])
        w.set_base(blank(), O, 'step', 0)
        flicker = {10, 20, 30, 31}
        fires = []
        for i in range(40):
            f = paint(blank(), [100, 100, 100, 80], 255) if i in flicker else blank()
            fires += [i] if w.update(f, O, i * .05)['fire'] else []
        self.assertEqual(fires, [])
        for i in range(40, 60):                                # steady: fires once
            fires += [i] if w.update(paint(blank(), [100, 100, 100, 80], 255), O, i * .05)['fire'] else []
        self.assertEqual(fires, [44])

    def test_unknown_never_fires_or_rearms(self):
        w = ac.AreaWatch([area('a', ABC['A'])])
        w.set_base(blank(), O, 'step', 0)
        plan = [(False, O)] + [(True, O)] + [(True, FAR)] * 9 + [
            (True, O), (False, O), (True, FAR), (False, O), (False, O), (True, O),
            (False, O), (False, O), (False, O), (False, O), (False, O), (True, O)]
        fires = []
        for i, (white, origin) in enumerate(plan):
            t = round(i * .1, 6)
            f = paint(blank(), ABC['A'], 255) if white else blank()
            r = w.update(f, origin, t)
            if origin == FAR:
                self.assertIsNone(r['verdict'])
                self.assertEqual(r['states'], {'a': 'unknown'})
                self.assertFalse(r['fire'])
            if r['fire']:
                fires.append(t)
        self.assertEqual(fires, [.1, 2.2])

    def test_rect_outside_frame_is_unknown(self):
        w = ac.AreaWatch([area('a', [380, 10, 60, 60]), area('b', ABC['A'])])
        w.set_base(blank(), O, 'step', 0)
        fires, results = run(w, lambda i: {'A'}, 10)
        self.assertEqual(fires, [])
        self.assertTrue(all(r['verdict'] is None for r in results))
        self.assertTrue(all(r['states']['a'] == 'unknown' for r in results))

    def test_missing_baseline_is_unknown(self):
        w = ac.AreaWatch([area('a', ABC['A'])])
        r = w.update(blank(), O, 0)
        self.assertEqual(r['states'], {'a': 'unknown'})
        self.assertIsNone(r['verdict'])


class CombinationTest(unittest.TestCase):
    RECTS = [[10 + 76 * i, 20, 60, 60] for i in range(5)]

    def test_all_any_atleast_exactly_over_32_combinations(self):
        configs = [('all', None, lambda n: n == 5), ('any', None, lambda n: n >= 1),
                   ('atleast', 3, lambda n: n >= 3), ('exactly', 3, lambda n: n == 3)]
        for bits in range(32):
            on = [(bits >> i) & 1 for i in range(5)]
            f = blank()
            for i, flag in enumerate(on):
                if flag:
                    paint(f, self.RECTS[i], 255)
            for match, count, expect in configs:
                w = ac.AreaWatch([area(str(i), r) for i, r in enumerate(self.RECTS)],
                                 match=match, count=count)
                w.set_base(blank(), O, 'step', 0)
                r = w.update(f, O, .1)
                want = expect(sum(on))
                self.assertIs(r['verdict'], want, (bits, match))
                self.assertIs(r['fire'], want, (bits, match))
                self.assertEqual(r['counts'], (sum(on), 5))

    def test_some_changed_some_unchanged_and_ignored(self):
        rects = [[5 + 65 * i, 20, 55, 55] for i in range(6)]
        wants = ['changed', 'unchanged', 'changed', 'unchanged', 'changed', 'ignore']
        areas = [area(str(i + 1), r, want=wv) for i, (r, wv) in enumerate(zip(rects, wants))]
        for match in ('all', 'any'):
            for on in itertools.product((0, 1), repeat=6):
                w = ac.AreaWatch(areas, match=match)
                w.set_base(blank(), O, 'step', 0)
                f = blank()
                for i, flag in enumerate(on):
                    if flag:
                        paint(f, rects[i], 255)
                core = (on[0] and on[2] and on[4]) if match == 'all' else (on[0] or on[2] or on[4])
                expect = bool(core and not on[1] and not on[3])
                r = w.update(f, O, .1)
                self.assertIs(r['verdict'], expect, (match, on))
                self.assertEqual(r['counts'][1], 5)


class TimingTest(unittest.TestCase):
    def test_within_accumulates_but_now_does_not(self):
        def on(i):
            s = set()
            if 0 <= i < 2:
                s.add('A')
            if 10 <= i < 12:
                s.add('B')
            if i >= 15:
                s.add('C')
            return s
        fires, _ = run(abc_watch(timing='within', within=2.), on, 26)
        self.assertEqual(len(fires), 1)
        self.assertAlmostEqual(fires[0], 1.5, places=6)
        fires, _ = run(abc_watch(timing='now'), on, 26)
        self.assertEqual(fires, [])

    def test_within_too_far_apart(self):
        def on(i):
            s = set()
            if 0 <= i < 2:
                s.add('A')
            if 10 <= i < 12:
                s.add('B')
            if i >= 30:
                s.add('C')
            return s
        fires, _ = run(abc_watch(timing='within', within=2.), on, 36)
        self.assertEqual(fires, [])

    def test_same_area_twice_counts_once(self):
        twice = lambda i: {'A'} if (0 <= i < 2 or 5 <= i < 7) else set()
        fires, results = run(abc_watch(timing='within', within=2., match='atleast', count=2), twice, 30)
        self.assertEqual(fires, [])
        both = lambda i: twice(i) | ({'B'} if 10 <= i < 12 else set())
        fires, _ = run(abc_watch(timing='within', within=2., match='atleast', count=2), both, 30)
        self.assertEqual(len(fires), 1)
        self.assertAlmostEqual(fires[0], 1.0, places=6)

    def test_order(self):
        def series(first, second, third):
            return lambda i: ({first} if i >= 2 else set()) | ({second} if i >= 5 else set()) | (
                {third} if i >= 10 else set())
        w = abc_watch(timing='order', order=['A', 'B', 'C'])
        fires, _ = run(w, series('A', 'B', 'C'), 21)
        self.assertEqual(len(fires), 1)
        self.assertAlmostEqual(fires[0], 1.0, places=6)
        w = abc_watch(timing='order', order=['A', 'B', 'C'])
        fires, _ = run(w, series('C', 'B', 'A'), 21)
        self.assertEqual(fires, [])
        w = abc_watch(timing='order', order=['A', 'B', 'C'])
        fires, _ = run(w, lambda i: {'A', 'B', 'C'} if i >= 3 else set(), 21)
        self.assertEqual(fires, [])                      # same moment: no known order

    def test_quiet(self):
        w = ac.AreaWatch([area('a', ABC['A'])], timing='quiet', within=10.)
        fires, results = run(w, lambda i: {'A'} if i >= 24 else set(), 51, dt=.5)
        self.assertEqual(fires, [10., 22.])
        self.assertIs(results[19]['verdict'], False)     # 9.5 s
        self.assertIs(results[24]['verdict'], False)     # the change itself

    def test_settled(self):
        w = ac.AreaWatch([area('a', ABC['A'])], timing='settled', within=1.)
        w.set_base(blank(), O, 'step', 0)
        fires = []
        for i in range(41):
            t = i / 10
            f = blank()
            if i in (10, 11):
                paint(f, ABC['A'], 255)
            elif i >= 12:
                paint(f, ABC['A'], 200)
            r = w.update(f, O, t)
            if i == 21:
                self.assertIs(r['verdict'], False)
            if r['fire']:
                fires.append(t)
        self.assertEqual(len(fires), 1)
        self.assertAlmostEqual(fires[0], 2.2, places=6)


class KindTest(unittest.TestCase):
    def test_back_to_original(self):
        w = ac.AreaWatch([area('a', ABC['A'], kind='back')])
        w.set_base(blank(), O, 'step', 0)
        seq = [False, False, True, True, False, False]
        verdicts = [w.update(paint(blank(), ABC['A'], 255) if white else blank(), O, i * .1)['verdict']
                    for i, white in enumerate(seq)]
        self.assertEqual(verdicts, [False, False, False, False, True, True])

    def test_brighter_and_darker_in_tracker(self):
        up = ac.AreaWatch([area('a', ABC['A'], kind='brighter')])
        down = ac.AreaWatch([area('a', ABC['A'], kind='darker')])
        for w in (up, down):
            w.set_base(blank(128), O, 'step', 0)
        self.assertIs(up.update(blank(200), O, .1)['verdict'], True)
        self.assertIs(down.update(blank(200), O, .1)['verdict'], False)
        self.assertIs(down.update(blank(60), O, .2)['verdict'], True)

    def test_slow_change_seen_against_step_baseline(self):
        step = ac.AreaWatch([area('a', [50, 50, 100, 100])])
        prev = ac.AreaWatch([area('a', [50, 50, 100, 100], base='previous')])
        step.set_base(blank(100), O, 'step', 0)
        first, prev_states = None, set()
        for i in range(1, 61):
            f = blank(100 + i)
            r = step.update(f, O, i * .05)
            if r['verdict'] and first is None:
                first = i
            prev_states.add(prev.update(f, O, i * .05)['states']['a'])
        self.assertIsNotNone(first)
        self.assertLessEqual(first, 20)
        self.assertNotIn('changed', prev_states)

    def test_motion_and_still(self):
        moving = ac.AreaWatch([area('a', ABC['A'], kind='motion')])
        still = ac.AreaWatch([area('a', ABC['A'], kind='still', hold=.2)])
        values = [0, 0, 255, 0, 0, 0, 0, 0]
        m = [moving.update(blank(v), O, i * .1)['states']['a'] for i, v in enumerate(values)]
        s = [still.update(blank(v), O, i * .1)['states']['a'] for i, v in enumerate(values)]
        self.assertEqual(m, ['unknown', 'unchanged', 'changed', 'changed', 'unchanged',
                             'unchanged', 'unchanged', 'unchanged'])
        self.assertEqual(s[0], 'unknown')
        self.assertEqual(s[2:4], ['unchanged', 'unchanged'])
        self.assertEqual(s[4:], ['unchanged', 'unchanged', 'changed', 'changed'])

    def test_start_baseline_kept_and_chosen_by_id(self):
        w = ac.AreaWatch([area('s', ABC['A'], base='start'), area('c', ABC['B'], base='chosen')])
        self.assertEqual(w.set_base(blank(), O, 'start', 0), 1)
        self.assertEqual(w.set_base(blank(255), O, 'step', 0), 0)          # does not touch 'start'
        self.assertEqual(w.set_base(blank(255), O, 'chosen', 0, ids=['x']), 0)
        self.assertEqual(w.set_base(blank(255), O, 'chosen', 0, ids=['c']), 1)
        r = w.update(blank(255), O, .1)
        self.assertEqual(r['states'], {'s': 'changed', 'c': 'unchanged'})
        with self.assertRaises(ValueError):
            w.set_base(blank(), O, 'previous', 0)


if __name__ == '__main__':
    unittest.main()
