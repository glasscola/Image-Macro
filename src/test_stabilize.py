"""Stabilisation P0·P1 (2026-12-21): fixed reproductions on the board.

Each scenario is a timeline of screens; a card is clicked once per
appearance and never twice while it stays. Inputs are recorded only.
"""
import threading
import time
import unittest

import numpy as np
from PIL import Image

import core


def pattern(seed, size=(40, 28)):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8), 'RGB')


P, Q = (40, 40), (300, 200)          # two places of the same image
CENTRE_P, CENTRE_Q = (60, 54), (320, 214)


def scene(*items, size=(400, 300), noise=None):
    im = Image.new('RGB', size, (240, 240, 240))
    for seed, at in items:
        im.paste(pattern(seed), at)
    if noise is not None:
        # A band at the bottom that changes on every read (its colour, and a
        # block moving along it), like a progress bar or a video strip.
        band = Image.new('RGB', (size[0], 16), (noise * 7 % 200 + 30, 120, 160))
        band.paste((20, 20, 20), ((noise * 9) % (size[0] - 30), 2, (noise * 9) % (size[0] - 30) + 30, 14))
        im.paste(band, (0, size[1] - 16))
    return im


class Timeline(unittest.TestCase):
    """frames: [(seconds, items)], items as for scene(); busy: a strip at the
    bottom changes on every read, as in the soak's phase 4."""

    def run_timeline(self, frames, cards=('a',), extra_cards=0, busy=False):
        from watch_board import BoardRunner
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        steps = [dict(core.step('image'), image='a', image_action='click')]
        for n in range(extra_cards):
            key = f'x{n}'
            p['images'][key] = dict(name=key, data=core.encode_image(pattern(100 + n)))
            steps.append(dict(core.step('image'), image=key, image_action='click'))
        p['steps'], p['board'], p['workflow_repeats'] = steps, True, 1
        ends, t = [], 0.
        for seconds, items in frames:
            t += seconds
            ends.append((t, items))
        clicks, started = [], time.monotonic()
        reads = [0]

        def capture(roi):
            now = time.monotonic() - started
            items = next((it for end, it in ends if now < end), ends[-1][1])
            reads[0] += 1
            frame = scene(*items, noise=reads[0] if busy else None)
            return frame if roi is None else frame.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))
        r = BoardRunner(p, lambda *_: None, capture=capture,
                        output=lambda kind, *args: clicks.append((round(time.monotonic() - started, 2), kind, args[:2])))
        thread = threading.Thread(target=r.run)
        thread.start()
        time.sleep(t + .6)
        r.cancel.set()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        return [c for c in clicks if c[1] == 'configured_click']

    def points(self, clicks):
        return [c[2] for c in clicks]


class Reappearance(Timeline):
    def test_same_screen_kept_is_clicked_once(self):
        clicks = self.run_timeline([(.3, ()), (3., ((11, P),))])
        self.assertEqual(self.points(clicks), [CENTRE_P])

    def test_moving_without_a_gap_is_not_a_new_appearance(self):
        clicks = self.run_timeline([(.3, ()), (1.2, ((11, P),)), (1.5, ((11, Q),))])
        self.assertEqual(self.points(clicks), [CENTRE_P])

    def test_two_copies_are_never_clicked_twice(self):
        # Two identical candidates: the board may hold both (ambiguous) or
        # click one; never both and never again while they stay.
        clicks = self.run_timeline([(.3, ()), (2.5, ((11, P), (11, Q)))])
        self.assertLessEqual(len(clicks), 1, clicks)

    def gap(self, gap, busy=False, extra=0, same_place=False):
        back = P if same_place else Q
        return self.run_timeline([(.3, ()), (1.2, ((11, P),)), (gap, ()), (1.8, ((11, back),))],
                                 extra_cards=extra, busy=busy)

    def test_gone_one_second_or_more_then_back_elsewhere_is_clicked_again(self):
        for gap in (1., 1.2, 1.5, 2.):
            with self.subTest(gap=gap):
                self.assertEqual(self.points(self.gap(gap)), [CENTRE_P, CENTRE_Q])

    def test_gone_then_back_in_the_same_place_is_clicked_again(self):
        for gap in (1., 1.5):
            with self.subTest(gap=gap):
                self.assertEqual(self.points(self.gap(gap, same_place=True)), [CENTRE_P, CENTRE_P])

    def test_busy_screen_with_more_cards(self):
        # A strip changing on every read and 30 more cards (none shown): the
        # card's place changes for other reasons while it stays, then it
        # leaves for 1.2 s and comes back elsewhere.
        clicks = self.gap(1.2, busy=True, extra=30)
        self.assertEqual(self.points(clicks), [CENTRE_P, CENTRE_Q])

    def test_short_gaps_are_reported_not_required(self):
        # 0.3 / 0.5 s gaps: a click again is allowed, a second click while it
        # stays is not (at most one per appearance).
        for gap in (.3, .5):
            with self.subTest(gap=gap):
                points = self.points(self.gap(gap))
                self.assertEqual(points[:1], [CENTRE_P])
                self.assertLessEqual(points.count(CENTRE_Q), 1)
                self.assertEqual(points.count(CENTRE_P), 1)


class StillInPlace(unittest.TestCase):
    """P0-01: a card seen still where it acted takes that screen as the new
    reference, so the place changing afterwards is flagged again."""

    def test_seen_still_in_place_moves_the_reference(self):
        from concurrent.futures import Future
        import collections
        from watch_board import BoardRunner, Target
        r = BoardRunner.__new__(BoardRunner)
        r.emit, r.area = (lambda *a: None), (lambda step: None)
        r.stats = collections.defaultdict(int)
        r.seq, r.epoch = 9, 0
        r.latest = type('F', (), dict(origin=(0, 0)))()
        t = Target(dict(core.step('image'), image='a'), 0)
        t.armed = False
        t.acted_box, t.acted_seq, t.still_seq, t.left_seq = (40, 40, 40, 28), 5, 5, 7
        r.targets = [t]
        pixels = np.zeros((300, 400, 3), np.uint8)
        f = Future()
        f.set_result((dict(found=True, status='found', point=(60, 54), box=(40, 40, 40, 28), reused=True),
                      8, 0, 1., 1., False, pixels, time.monotonic()))
        t.future = f
        r.collect(time.monotonic())
        self.assertEqual(t.still_seq, 8)
        # Only the place it acted at is kept, not the whole screen (P0-03).
        self.assertEqual(t.acted_pixels.shape, pixels.shape)
        self.assertLess(t.acted_pixels.pixels.nbytes, pixels.nbytes // 10)
        self.assertFalse(t.armed)
        self.assertFalse(r.wants_search(t) and t.left_seq > t.still_seq)
        # Found somewhere else: not 'still in place'.
        f2 = Future()
        f2.set_result((dict(found=True, status='found', point=(320, 214), box=(300, 200, 40, 28)),
                       9, 0, 1., 1., False, pixels, time.monotonic()))
        t.future = f2
        r.collect(time.monotonic())
        self.assertEqual(t.still_seq, 8)
        self.assertFalse(t.armed)


class PlaceChangedIsSearched(unittest.TestCase):
    """B1 (2026-12-21): the acted place changed while the screen was busy
    (the change counted as volatile): it is still searched once."""

    def test_left_place_asks_for_a_look(self):
        from watch_board import BoardRunner, Target
        r = BoardRunner.__new__(BoardRunner)
        t = Target(dict(core.step('image'), image='a'), 0)
        t.armed, t.future = False, None
        t.acted_box, t.still_seq, t.left_seq, t.checked_seq = (40, 40, 40, 28), 5, 7, 5
        t.changed_seq, t.needs = 0, False
        self.assertTrue(r.wants_search(t))
        t.checked_seq = 7          # looked at since: no more reason
        self.assertFalse(r.wants_search(t))
        t.left_seq = 5             # place unchanged since it was seen there
        t.checked_seq = 3
        self.assertFalse(r.wants_search(t))

    def test_a_change_during_the_look_is_looked_at_too(self):
        # 12-25: a dot fades (screen 7), is looked at and still there, and is
        # gone on screen 8 before that look ends; nothing changes afterwards.
        from watch_board import BoardRunner, Target
        r = BoardRunner.__new__(BoardRunner)
        t = Target(dict(core.step('image'), image='a'), 0)
        t.armed, t.future, t.needs, t.changed_seq = False, None, False, 0
        t.acted_box, t.still_seq = (40, 40, 40, 28), 5
        t.place_changed(7)
        t.place_changed(8)
        self.assertEqual(t.left_seq, 7)
        t.checked_seq = 7
        t.seen_still(7)
        self.assertTrue(r.wants_search(t))
        self.assertEqual(t.left_seq, 8)
        t.checked_seq = 8          # and only once
        t.seen_still(8)
        self.assertFalse(r.wants_search(t))


class OnePauseClock(unittest.TestCase):
    """F7: several threads waiting in one pause count it once."""

    def runner(self):
        p = core.project()
        p['steps'] = []
        return core.Runner(p, lambda *a: None, capture=lambda roi: Image.new('RGB', (10, 10)),
                           output=lambda *a: None)

    def pause(self, r, seconds, threads=3):
        r.paused.set()
        workers = [threading.Thread(target=r.check, kwargs=dict(monitor=False)) for _ in range(threads)]
        for w in workers:
            w.start()
        time.sleep(seconds)
        r.paused.clear()
        for w in workers:
            w.join(2)

    def test_one_pause_counted_once(self):
        r = self.runner()
        self.pause(r, .5)
        self.assertGreater(r.paused_time, .45)
        self.assertLess(r.paused_time, .7)

    def test_three_pauses(self):
        r = self.runner()
        for _ in range(3):
            self.pause(r, .3)
            time.sleep(.05)
        self.assertGreater(r.paused_time, .85)
        self.assertLess(r.paused_time, 1.2)

    def test_time_limit_extended_by_the_pauses(self):
        # A loop's time limit runs on for exactly the time paused (x1 and x3).
        for times in (1, 3):
            r = self.runner()
            w = dict(started=time.monotonic(), paused=r.paused_time, deadline=1.)
            for _ in range(times):
                self.pause(r, .4)
            wall = time.monotonic() - w['started']
            # Each waiter leaves the pause up to one poll (.05 s) after it ends,
            # and that much is counted as paused (it was): .05 s per pause more.
            self.assertAlmostEqual(r.loop_elapsed(w), wall - .4 * times, delta=.12 + .05 * times)
            self.assertFalse(r.loop_over(w) and wall - .4 * times < .9)


class ScopeRecheckedWhileRunning(unittest.TestCase):
    """F8: the run scope is worked out again before every input. A monitor
    unplugged, a window moved or a DPI change after a preset was applied
    stops input; nothing is widened or moved onto another monitor."""
    LEFT = dict(device='\\\\.\\DISPLAY2', rect=[-1920, 0, 1920, 1080])
    MAIN = dict(device='\\\\.\\DISPLAY1', rect=[0, 0, 2560, 1440])

    def run_points(self, xs, scope, layouts):
        p = core.project()
        p['steps'] = [dict(core.step('point'), x=x, y=20) for x in xs]
        p['run_scope'] = scope
        sent, logs = [], []
        state = dict(n=0)

        def output(*a):
            sent.append(a)
            state['n'] += 1
        r = core.Runner(p, lambda *a: logs.append(a), capture=lambda roi: Image.new('RGB', (40, 40)),
                        output=output)
        r.layout = lambda: layouts[min(state['n'], len(layouts) - 1)]
        t = threading.Thread(target=r.run, daemon=True)
        t.start()
        t.join(5)
        self.assertFalse(t.is_alive())
        return [a[1] for a in sent], logs

    def test_negative_monitor_then_unplugged(self):
        scope = {'kind': 'monitor', 'monitor': self.LEFT['device']}
        both = (None, [self.MAIN, self.LEFT], None)
        only_main = (None, [self.MAIN], None)
        xs, logs = self.run_points([-1500, -1400, -1300], scope, [both, only_main])
        self.assertEqual(xs, [-1500])
        self.assertFalse(any(a == ('state', '완료') for a in logs))

    def test_dpi_change_shrinks_the_monitor(self):
        scope = {'kind': 'monitor', 'monitor': self.LEFT['device']}
        before = (None, [self.MAIN, self.LEFT], None)
        after = (None, [self.MAIN, dict(self.LEFT, rect=[-1280, 0, 1280, 720])], None)
        xs, _ = self.run_points([-1500, -1500, -100], scope, [before, after])
        self.assertEqual(xs, [-1500])          # not rescaled onto the smaller monitor

    def test_window_moved_or_gone(self):
        scope = {'kind': 'window', 'window': {'title': '시험 창', 'cls': '', 'exe': ''}}
        at = lambda rect: (None, [self.MAIN], lambda w: rect)
        xs, _ = self.run_points([150, 160], scope, [at((100, 0, 400, 300)), at((600, 0, 400, 300))])
        self.assertEqual(xs, [150])            # the old point is not shifted with the window
        xs, _ = self.run_points([150, 160], scope, [at((100, 0, 400, 300)), at(None)])
        self.assertEqual(xs, [150])

    def test_negative_drag_middle_points(self):
        import run_scope
        from automation_errors import OutOfScope
        limit = (-1920, 0, 1920, 1080)
        run_scope.check_points(limit, run_scope.points_of('drag', (-1800, 10, -100, 900, .1)))
        with self.assertRaises(OutOfScope):
            run_scope.check_points(limit, run_scope.points_of('drag', (-200, 10, 200, 10, .1)))


class AreaWordsMatchTheRun(unittest.TestCase):
    """P0-05: the words shown (list, flow, settings, preview: all use
    editor_model.area_words) name exactly the areas the run judges as
    'must change' and 'must stay', for all 32 choices over 5 areas."""

    def parse(self, words):
        import re
        got = {}
        for key, name in (('변화', 'changed'), ('유지', 'unchanged'), ('무시', 'ignore')):
            m = re.search(key + r' ([0-9·]+)', words)
            got[name] = m.group(1).split('·') if m else []
        return got

    def test_32_choices(self):
        import itertools
        import editor_model as em
        for wants in itertools.product(('changed', 'unchanged'), repeat=5):
            for match, count in (('all', 1), ('any', 1), ('atleast', 2), ('exactly', 2)):
                step = dict(kind='area', areas=[dict(want=w) for w in wants],
                            area_match=match, area_count=count, area_timing='now')
                words = em.area_words(step)
                got = self.parse(words)
                want_changed = [str(i) for i, w in enumerate(wants, 1) if w == 'changed']
                want_same = [str(i) for i, w in enumerate(wants, 1) if w == 'unchanged']
                self.assertEqual(got['changed'], want_changed, words)
                self.assertEqual(got['unchanged'], want_same, words)
                if len(want_changed) > 1 and match == 'any':
                    self.assertIn('중 하나', words)
                if len(want_changed) > 1 and match == 'atleast':
                    self.assertIn('중 2곳 이상', words)
                if len(want_changed) > 1 and match == 'exactly':
                    self.assertIn('중 정확히 2곳', words)
        self.assertEqual(em.area_words(dict(areas=[dict(want=w) for w in
                         ('changed', 'unchanged', 'changed', 'unchanged', 'changed')])), '변화 1·3·5  유지 2·4')

    def test_short_title_does_not_claim_all_change(self):
        import editor_model as em
        step = dict(core.step('area'), areas=[dict(want='changed'), dict(want='unchanged')])
        self.assertNotIn('곳 변화', em.short(step))


class SpeedChangedWhileRunning(unittest.TestCase):
    """F11: the speed chosen during a run applies from the next wait, once;
    a wait already begun keeps its length."""

    def test_next_wait_uses_new_speed(self):
        p = core.project()
        p['steps'] = [dict(core.step('delay'), seconds=.6), dict(core.step('delay'), seconds=.6)]
        r = core.Runner(p, lambda *a: None, capture=lambda roi: Image.new('RGB', (10, 10)), output=lambda *a: None)
        started = time.monotonic()
        threading.Timer(.1, lambda: r.set_speed(1.5)).start()     # during the first wait
        r.run()
        took = time.monotonic() - started
        self.assertAlmostEqual(took, .6 + .4, delta=.15)          # first .6 s as begun, then .6/1.5
        with self.assertRaises(ValueError):
            r.set_speed(3)


if __name__ == '__main__':
    unittest.main()
