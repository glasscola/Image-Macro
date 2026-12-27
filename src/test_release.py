"""A finished run lets go of its memory at once (12-22, T70).

Phase 5 of the soak (stop, start, two tabs) piled up screens: finished runs
sat in reference cycles (a two-tab run and its tabs, a combination watch and
its runner) and were freed only by Python's full collection. These tests run
with the collector off: what is left must be freed by reference counting.
"""
import gc
import threading
import time
import unittest
import weakref

import core
from test_v67 import pattern, screen


def card(key):
    return dict(core.step('image'), image=key, image_action='click')


def combo(*keys):
    s = core.step('combo')
    s.update(conditions=[dict(image=k, state='on') for k in keys], timeout=1.)
    s['children'] = [dict(core.step('key'), key='f6')]
    return s


def project(steps, tabs=None, board=True):
    p = core.project()
    p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
    p['images']['b'] = dict(name='b', data=core.encode_image(pattern(12)))
    p['steps'] = steps
    p['board'] = board
    if tabs:
        p['tabs'] = tabs
    return p


FRAME = screen()
FRAME.paste(pattern(11), (50, 40))


def capture(roi):
    return FRAME if roi is None else FRAME.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))


class FreedWithoutCollector(unittest.TestCase):
    def setUp(self):
        gc.collect()
        gc.disable()
        self.addCleanup(gc.enable)

    def run_for(self, run, seconds=1.2):
        thread = threading.Thread(target=run.run)
        thread.start()
        time.sleep(seconds)
        run.cancel.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        time.sleep(.2)                     # pool threads let go of their work items

    def test_a_board_with_a_combination_card_is_freed(self):
        from watch_board import BoardRunner
        r = BoardRunner(project([card('a'), combo('a', 'b')]), lambda *_: None, capture=capture,
                        output=lambda *a: None)
        self.run_for(r)
        self.assertTrue(r.combos)
        ref = weakref.ref(r)
        del r
        self.assertIsNone(ref())

    def test_a_two_tab_run_and_its_tabs_are_freed(self):
        from parallel_run import ParallelRun
        tabs = [dict(name='2', steps=[card('b')], board=True)]
        par = ParallelRun(project([card('a')], tabs), [0, 1], lambda *a: None, editor_at=None,
                          capture=capture, output=lambda *a: None)
        self.run_for(par)
        refs = [weakref.ref(par)] + [weakref.ref(r) for r in par.runners.values()]
        del par
        self.assertEqual([x() for x in refs], [None, None, None])

    def test_an_ordered_run_waiting_on_a_combination_is_freed(self):
        r = core.Runner(project([combo('a', 'b')], board=False), lambda *_: None, capture=capture,
                        output=lambda *a: None)
        self.run_for(r, .8)
        ref = weakref.ref(r)
        del r
        self.assertIsNone(ref())


class ScreensDroppedAtTheEnd(unittest.TestCase):
    def test_cards_keep_no_screen_after_the_run_but_the_last_frame_stays(self):
        from watch_board import BoardRunner
        clicks = []
        r = BoardRunner(project([card('a')]), lambda *_: None, capture=capture,
                        output=lambda kind, *a: clicks.append(kind))
        thread = threading.Thread(target=r.run)
        thread.start()
        time.sleep(1.2)
        r.cancel.set()
        thread.join(5)
        self.assertIn('configured_click', clicks)          # it did find and act
        self.assertIsNone(r.latest)
        self.assertIsNone(r.first_input)
        for t in r.targets:
            self.assertIsNone(t.found_pixels)
            self.assertIsNone(t.acted_pixels)
            self.assertIsNone(t.future)

    def test_a_watch_whose_run_is_gone_stops_instead_of_searching(self):
        import combo_watch
        r = core.Runner(project([combo('a')], board=False), lambda *_: None, capture=capture,
                        output=lambda *a: None)
        watch = combo_watch.ComboWatch(r, r.p['steps'][0])
        del r
        with self.assertRaises(core.Halt):
            watch.runner


if __name__ == '__main__':
    unittest.main()
