"""F4 mouse path cards: recorder grouping, merge/split, preview, speed."""
import json
import math
import os
import tempfile
import time
import unittest
from unittest import mock

import core
import path_group as pg


def s_curve(n=400, at=(400, 300)):
    pts = []
    for i in range(n):
        t = i / (n - 1)
        pts.append((round(at[0] + 160 * math.sin(t * 2 * math.pi)), round(at[1] + 300 * t)))
    return pts


def path_step(pts, delay=.01):
    s = core.step('record')
    s.update(name='경로', events=[dict(type='move', x=x, y=y, delay=0 if i == 0 else delay)
                                 for i, (x, y) in enumerate(pts)])
    return s


class RecorderGroupingTest(unittest.TestCase):
    """The real Recorder.move with listeners and windows replaced."""

    def recorder(self):
        import recording
        emitted = []
        with mock.patch.object(recording, 'KeyboardListener'), mock.patch.object(recording, 'MouseListener'):
            r = recording.Recorder(lambda *a: emitted.append(a))
        return r, emitted

    def feed(self, r, pts, clock, dt=.01):
        import recording
        with mock.patch.object(recording, 'pointer_window', return_value=None), \
                mock.patch.object(recording.time, 'monotonic', side_effect=lambda: clock[0]):
            for x, y in pts:
                clock[0] += dt
                r.move(x, y)

    def test_s_with_short_stop_and_over_300_points_is_one_card(self):
        r, emitted = self.recorder()
        clock = [1000.]
        pts = s_curve(700)
        self.feed(r, pts[:350], clock, .02)
        clock[0] += .3                       # a 0.3 s stop inside the S (old rule: new card)
        self.feed(r, pts[350:], clock, .02)
        r.flush_path()
        self.assertEqual(len(emitted), 1)
        events = emitted[0][1]
        self.assertEqual(len(events), 700)
        self.assertEqual([(e['x'], e['y']) for e in events], pts)
        self.assertTrue(emitted[0][0].startswith('마우스 경로'))

    def test_a_long_pause_stays_inside_the_card(self):
        """12-24: one recording without a click came out as five cards."""
        r, emitted = self.recorder()
        clock = [1000.]
        self.feed(r, s_curve(50), clock, .02)
        clock[0] += 4.
        self.feed(r, s_curve(50, (900, 300)), clock, .02)
        r.flush_path()
        self.assertEqual(len(emitted), 1)
        events = emitted[0][1]
        self.assertEqual(len(events), 100)
        self.assertAlmostEqual(events[50]['delay'], 4.02, places=3)

    def over_own_window(self, r, pts, clock, dt=.02):
        import os
        import recording
        with mock.patch.object(recording, 'pointer_window', return_value=dict(pid=os.getpid(), title='')), \
                mock.patch.object(recording.time, 'monotonic', side_effect=lambda: clock[0]):
            for x, y in pts:
                clock[0] += dt
                r.move(x, y)

    def test_over_our_own_window_the_path_goes_on(self):
        r, emitted = self.recorder()
        clock = [1000.]
        over = [(100 + n, 100) for n in range(10)]
        self.feed(r, s_curve(30), clock, .02)
        self.over_own_window(r, over, clock)
        self.feed(r, s_curve(30, (900, 300)), clock, .02)
        self.assertEqual(emitted, [])
        r.flush_path()
        self.assertEqual(len(emitted), 1)
        events = emitted[0][1]
        self.assertEqual([(e['x'], e['y']) for e in events], s_curve(30) + over + s_curve(30, (900, 300)))
        self.assertAlmostEqual(sum(e['delay'] for e in events[1:]), .02 * 69, places=3)

    def test_the_way_to_our_own_button_is_not_recorded(self):
        r, emitted = self.recorder()
        clock = [1000.]
        self.over_own_window(r, [(5, 5), (6, 6)], clock)          # nothing begins there either
        self.feed(r, s_curve(30), clock, .02)
        self.over_own_window(r, [(100, 100), (90, 90)], clock)
        r.flush_path()
        self.assertEqual([(e['x'], e['y']) for e in emitted[0][1]], s_curve(30))
        self.feed(r, s_curve(30, (900, 300)), clock, .02)
        r.flush_path()
        self.assertEqual(len(emitted[1][1]), 30)


class PathTest(unittest.TestCase):
    def test_summary_and_preview_of_shapes(self):
        shapes = {
            's': s_curve(),
            'circle': [(round(500 + 100 * math.cos(a / 50 * 2 * math.pi)), round(400 + 100 * math.sin(a / 50 * 2 * math.pi)))
                       for a in range(51)],
            'zigzag': [(300 + i * 10, 300 + (40 if i % 2 else 0)) for i in range(30)],
        }
        for name, pts in shapes.items():
            st = path_step(pts)
            info = pg.summary(st)
            self.assertEqual(info['start'], pts[0])
            self.assertEqual(info['end'], pts[-1])
            self.assertEqual(info['points'], len(pts))
            im = pg.preview(st)
            self.assertEqual(im.size, (96, 64))
        self.assertEqual(pg.summary(path_step(shapes['circle']))['direction'], '제자리로 돌아옴')
        self.assertEqual(pg.summary(path_step(shapes['s']))['direction'], '아래 방향')

    def test_s_preview_shows_s(self):
        """Row by row the drawn line swings right, then left, then right
        again: two turns for an S; a straight line only bends at its arrowhead."""
        import numpy as np

        def turns(pts):
            im = np.asarray(pg.preview(path_step(pts), size=(96, 96)))
            blue = (im[:, :, 2] > 150) & (im[:, :, 0] < 90)
            xs = [np.where(row)[0].mean() for row in blue if row.any()]
            xs = np.convolve(xs, np.ones(5) / 5, mode='valid')
            d = np.sign(np.diff(xs)[np.abs(np.diff(xs)) > .3])
            return int((np.diff(d) != 0).sum())
        self.assertGreaterEqual(turns(s_curve()), 2)
        self.assertLessEqual(turns([(300 + i, 300 + 2 * i) for i in range(100)]), 1)   # arrowhead only

    def test_merge_and_split_keep_everything(self):
        pts = s_curve(301)
        a, b = path_step(pts[:150]), path_step(pts[150:])
        b['events'][0]['delay'] = .4        # the pause between the cards
        merged = pg.merge([a, b])
        self.assertEqual([(e['x'], e['y']) for e in merged['events']], pts)
        self.assertEqual([e['delay'] for e in merged['events']], [e['delay'] for e in a['events'] + b['events']])
        x, y = pg.split(merged, 150)
        self.assertEqual(x['events'], a['events'])
        self.assertEqual(y['events'], b['events'])
        self.assertAlmostEqual(pg.duration(merged['events']), pg.duration(a['events']) + pg.duration(b['events']) + .4, 6)

    def test_merge_refuses_other_inputs(self):
        click = core.step('record')
        click['events'] = [dict(type='mouse', button='left', down=True, x=1, y=1, delay=0),
                           dict(type='mouse', button='left', down=False, x=1, y=1, delay=.05)]
        drag = core.step('record')
        drag['events'] = click['events'][:1] + [dict(type='move', x=5, y=5, delay=.1)] + click['events'][1:]
        for other in (click, drag):
            with self.assertRaises(ValueError):
                pg.merge([path_step(s_curve(10)), other])
        with self.assertRaises(ValueError):
            pg.split(drag, 1)

    def test_saved_and_reopened(self):
        p = core.project()
        st = path_step(s_curve(500))
        st['speed'] = 2.
        p['steps'] = [st]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'p.imacro')
            core.save(p, path)
            back = core.load(path)
        self.assertEqual(back['steps'][0]['events'], st['events'])
        self.assertEqual(pg.speed_of(back['steps'][0]), 2.)

    def test_nearest_index(self):
        st = path_step(s_curve(101))
        self.assertEqual(pg.nearest_index(st, .5), 50)



class SpeedTest(unittest.TestCase):
    def test_a_path_card_plays_faster_with_the_same_points(self):
        import core
        p = core.project()
        s = core.step('record')
        s['events'] = [dict(type='move', x=i * 10, y=i * 5, delay=.2) for i in range(5)]
        s['speed'] = 2.
        p['steps'] = [s]
        core.validate(p)
        sent, slept = [], []
        r = core.Runner(p, lambda *a: None, output=lambda *a: sent.append(a))
        r.sleep = lambda seconds: slept.append(seconds)
        r.run()
        moves = [a for a in sent if a[0] == 'event']
        self.assertEqual([(a[1]['x'], a[1]['y']) for a in moves], [(i * 10, i * 5) for i in range(5)])
        self.assertAlmostEqual(sum(x for x in slept if x == .1), .5)   # 5 delays of .2 s at 2x
        for bad in (0, 11, 'fast'):
            s['speed'] = bad
            with self.assertRaises(ValueError):
                core.validate(p)


if __name__ == '__main__':
    unittest.main()
