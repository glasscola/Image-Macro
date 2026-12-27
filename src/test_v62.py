"""v62: search scope, changed-area search, control lookup and saved surroundings."""
import threading
import unittest
from unittest.mock import Mock
import numpy
from PIL import Image
import core
import dirty_tiles
import search_scope
from recognition_features import Model
from test_accuracy import button, screen
from test_v61 import label, project

DISPLAYS = [dict(device='\\\\.\\DISPLAY1', rect=[0, 0, 1920, 1080], dpi=96),
            dict(device='\\\\.\\DISPLAY2', rect=[1920, 0, 1280, 1024], dpi=96)]
DESKTOP = (0, 0, 3200, 1080)


def runner_for(s, window=None):
    runner = core.Runner.__new__(core.Runner)
    runner.scope_override, runner.scope_notes, runner.emit = set(), set(), Mock()
    runner.layout = lambda: (DESKTOP, DISPLAYS, lambda spec: window)
    runner.p = {}
    return runner


class ScopeTest(unittest.TestCase):
    def test_monitor_scope_and_missing_monitor(self):
        s = core.step('image')
        search_scope.apply(s, 'monitor', monitor='\\\\.\\DISPLAY2')
        self.assertEqual(search_scope.label(s), '모니터 2')
        self.assertTrue(core.scoped(s))
        self.assertEqual(core.Runner.area(runner_for(s), s), (1920, 0, 1280, 1024))
        s['monitor'] = '\\\\.\\DISPLAY7'
        # P0-01: a missing monitor never widens the search to every monitor.
        runner = runner_for(s)
        with self.assertRaises(core.WindowMissing):
            core.Runner.area(runner, s)

    def test_drawn_boundary_follows_its_window(self):
        s = core.step('image')
        s['window'] = dict(title='t', cls='c', exe='e.exe')
        search_scope.apply(s, 'rect', roi=(300, 200, 400, 100), window_rect=(100, 100, 800, 600))
        self.assertEqual(s['roi_rel'], [200, 100, 400, 100])
        self.assertEqual(core.Runner.area(runner_for(s, (150, 120, 800, 600)), s), (350, 220, 400, 100))
        # Window gone: the boundary where it was drawn.
        self.assertEqual(core.Runner.area(runner_for(s, None), s), (300, 200, 400, 100))

    def test_boundary_outside_its_window_is_absolute(self):
        s = core.step('image')
        s['window'] = dict(title='t', cls='c', exe='e.exe')
        search_scope.apply(s, 'rect', roi=(1000, 900, 50, 50), window_rect=(100, 100, 300, 300))
        self.assertIsNone(s['roi_rel'])

    def test_scope_round_trips_through_validation(self):
        p, s = project(dict(a=button('확인', (40, 110, 200))), 'a', monitor='\\\\.\\DISPLAY2',
                       scope_auto=True, roi_rel=[1, 2, 30, 40])
        self.assertEqual(p['steps'][0]['monitor'], '\\\\.\\DISPLAY2')
        with self.assertRaises(ValueError):
            project(dict(a=button('확인', (40, 110, 200))), 'a', roi_rel=[1, 2])

    def test_contains(self):
        self.assertTrue(search_scope.contains((0, 0, 100, 100), (40, 40, 10, 10)))
        self.assertFalse(search_scope.contains((0, 0, 100, 100), (140, 40, 10, 10)))
        self.assertTrue(search_scope.contains(None, (140, 40, 10, 10)))


class DirtyTest(unittest.TestCase):
    def setUp(self):
        self.base = numpy.full((300, 500, 3), 40, numpy.uint8)

    def test_identical_and_small_change(self):
        new = self.base.copy()
        self.assertEqual(dirty_tiles.changed_rects(self.base, new, 0), [])
        new[100:110, 200:230] = 255
        rects = dirty_tiles.changed_rects(self.base, new, 0)
        self.assertEqual(rects, [(192, 96, 64, 32)])
        grown = dirty_tiles.changed_rects(self.base, new, 40)
        x, y, w, h = grown[0]
        self.assertTrue(x <= 160 and y <= 64 and x+w >= 270 and y+h >= 142)

    def test_large_change_means_full_search(self):
        new = self.base.copy()
        new[:200] = 255
        self.assertIsNone(dirty_tiles.changed_rects(self.base, new, 0))

    def test_regions_are_cut_per_monitor(self):
        regions = [dict(rect=(0, 0, 250, 300), dpi=96, device='a'), dict(rect=(250, 0, 250, 300), dpi=96, device='b')]
        cut = dirty_tiles.regions_for([(10, 10, 40, 40), (300, 200, 30, 30), (100, 100, 20, 20)], regions, (0, 0))
        self.assertEqual([c['rect'] for c in cut], [(10, 10, 110, 110), (300, 200, 30, 30)])

    def test_changed_search_matches_full_search(self):
        target = button('보상받기', (30, 140, 90))
        empty = screen((label('대기 중'), (60, 60)))
        appeared = empty.copy()
        appeared.paste(target, (420, 260))
        holder = type('R', (), {})()
        holder.unread = lambda *a: core.Runner.unread(holder, *a)
        holder.probe_cache = threading.local()
        regions = [dict(rect=(0, 0, empty.width, empty.height), dpi=96, device='t')]
        s = dict(scales=[.8, .9, 1., 1.1, 1.2], threshold=.9, offset=[.5, .5])
        options = dict(budget=1, quick=True, fast=True, color=True, heavy=True)
        model = Model(target)
        first = core.Runner.search_changed(holder, empty, model, regions, (0, 0), s, 96, 'k', None, options)
        self.assertTrue(dirty_tiles.empty(first), first)
        again = core.Runner.search_changed(holder, empty.copy(), model, regions, (0, 0), s, 96, 'k', None, options)
        self.assertEqual(again['status'], first['status'])
        found = core.Runner.search_changed(holder, appeared, model, regions, (0, 0), s, 96, 'k', None, options)
        self.assertTrue(found['found'], found)
        self.assertLessEqual(abs(found['point'][0]-(420+target.width/2)), 3)


class SurroundingsTest(unittest.TestCase):
    def setUp(self):
        self.delete = button('삭제', (200, 50, 50))
        self.frame = screen((label('홍길동'), (40, 100)), (self.delete, (300, 96)),
                            (label('김철수'), (40, 200)), (self.delete, (300, 196)),
                            (label('이영희'), (40, 300)), (self.delete, (300, 296)))

    def test_registration_saves_a_landmark_that_leads_back(self):
        from anchor_setup import auto_landmark
        selection = dict(frame=self.frame, origin=(0, 0), rect=(300, 196, self.delete.width, self.delete.height),
                         displays=[dict(rect=(0, 0, self.frame.width, self.frame.height), dpi=96, device='t')])
        found = auto_landmark(selection, self.delete, 96, core.step('image'))
        self.assertIsNotNone(found)
        image, rect, point = found
        self.assertLessEqual(abs(point[1]-(196+self.delete.height/2)), 3)
        x, y, w, h = rect
        p, s = project(dict(delete=self.delete, near=image), 'delete',
                       context=dict(image='near', dx=point[0]-(x+w/2), dy=point[1]-(y+h/2)))
        runner = core.Runner(p, Mock(), lambda _: self.frame, Mock())
        r = runner.probe(dict(core.step('image'), **s))
        self.assertTrue(r['found'], r)
        self.assertLessEqual(abs(r['point'][1]-(196+self.delete.height/2)), 3)

    def test_without_surroundings_the_repeat_is_held(self):
        p, s = project(dict(delete=self.delete), 'delete')
        runner = core.Runner(p, Mock(), lambda _: self.frame, Mock())
        self.assertFalse(runner.probe(dict(core.step('image'), **s))['found'])


class ControlTest(unittest.TestCase):
    def test_control_description_is_validated(self):
        target = button('확인', (40, 110, 200))
        p, s = project(dict(a=target), 'a', uia=dict(type=50000, name='확인', aid='', frac=[0, 0, 1, 1]))
        self.assertEqual(p['steps'][0]['uia']['name'], '확인')
        with self.assertRaises(ValueError):
            project(dict(a=target), 'a', uia=dict(type='button', name='확인'))

    def test_image_search_runs_without_a_window(self):
        target = button('확인', (40, 110, 200))
        frame = screen((target, (200, 150)))
        p, s = project(dict(a=target), 'a', uia=dict(type=50000, name='확인', aid='', frac=[0, 0, 1, 1]))
        runner = core.Runner(p, Mock(), lambda _: frame, Mock())
        r = runner.probe(dict(core.step('image'), **s))
        self.assertTrue(r['found'])
        self.assertNotEqual(r.get('method'), 'uia')


if __name__ == '__main__':
    unittest.main()


class LearningTest(unittest.TestCase):
    def test_found_look_is_learned_and_matched_exactly(self):
        target = button('다음 단계', (40, 110, 200))
        bigger = target.resize((round(target.width*1.25), round(target.height*1.25)), Image.Resampling.LANCZOS)
        frame = screen((bigger, (320, 220)))
        p, s = project(dict(a=target), 'a')
        runner = core.Runner(p, Mock(), lambda roi: frame if roi is None else frame.crop(
            (roi[0], roi[1], roi[0]+roi[2], roi[1]+roi[3])), Mock())
        runner.native_capture = True  # learning only runs on the real screen
        step = dict(core.step('image'), **s)
        r = dict(found=True, status='found', box=(320, 220, bigger.width, bigger.height),
                 point=(320+bigger.width//2, 220+bigger.height//2), scale=1.25, method='pose')
        runner.learn(step, r)
        self.assertEqual(len(runner.learned[step['id']]), 1)
        hit = runner.probe_learned(step, frame, (0, 0), lambda: None)
        self.assertTrue(hit['found'])
        self.assertEqual(hit['box'][:2], (320, 220))
        # Exact matches teach nothing new.
        runner.learn(step, dict(r, method='exact_rgb'))
        self.assertEqual(len(runner.learned[step['id']]), 1)
