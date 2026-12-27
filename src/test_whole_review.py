"""Errors found by reading the whole program (reviews T131, T133, T134; 12-27 00:00). No real input."""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

import core
import editor_model as em
import text_ocr
import watch_board
from automation_errors import ImageLeft, LeftAtClick, PointerMoved, TargetUnavailable
from recognition import Model, search_regions
from test_v67 import pattern
import test_v70
from test_v70 import key, shot, with_images

ALL = shot((11, (40, 40)), (12, (240, 40)))


class LostInside(unittest.TestCase):
    """A picture inside a node that left at its click: what follows it is not sent."""
    node = staticmethod(test_v70.Board.node)
    FOUND = test_v70.OneButtonTwoNodes.FOUND

    def run_node(self, first, away, seconds=2., **inner):
        """What was sent; away(n): whether the n-th confirmation of the inner picture finds it gone."""
        sent, asked, real = [], [], watch_board.CardRun.confirm_target

        def confirm(card, image, previous, *a, **k):
            if image.get('image') == 'b':
                asked.append(1)
                if away(len(asked)):
                    return None
            return real(card, image, previous, *a, **k)
        inside = dict(self.node('b', **inner), children=[key('f5')])
        node = dict(self.node('a'), image_action=first, children=[inside, key('f6')])
        project = with_images([node], board=True)
        project['card_failure'] = 'skip_run'
        runner = watch_board.BoardRunner(project, lambda *_: None, output=lambda kind, *a: sent.append(a[0] if kind == 'key' else kind),
                                         capture=lambda roi: ALL if roi is None else ALL.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3])))
        with mock.patch.object(watch_board.CardRun, 'confirm_target', confirm):
            thread = threading.Thread(target=runner.run)
            thread.start()
            time.sleep(seconds)
            runner.cancel.set()
            thread.join(4)
        self.assertFalse(thread.is_alive())
        self.assertTrue(asked)
        return sent

    def test_nothing_after_it_is_sent(self):
        for first in ('click', 'actions'):
            with self.subTest(first=first):
                sent = self.run_node(first, lambda n: True, timeout=.6, wait_forever=False)
                self.assertNotIn('f5', sent)
                self.assertNotIn('f6', sent)

    def test_it_is_looked_for_again(self):
        for first in ('click', 'actions'):
            with self.subTest(first=first):
                sent = self.run_node(first, lambda n: n == 1, seconds=3.)
                self.assertEqual(['f5', 'f6'], [s for s in sent if s.startswith('f')], sent)

    def test_a_pause_is_no_waiting(self):
        me = SimpleNamespace(continuous=False, sent_inputs=1, paused_time=100.)
        step = dict(core.step('image'), image_mode='wait', wait_forever=False, timeout=5.)
        core.Runner.may_look_again(me, step, 1, time.monotonic() - 102.)
        for sent, since in ((1, 106.), (0, 100.)):          # its time is over; something was sent for it
            with self.assertRaises(RuntimeError):
                core.Runner.may_look_again(me, step, sent, time.monotonic() - since)

    def test_only_the_nodes_own_picture_ends_it_quietly(self):
        one = SimpleNamespace(own_step='x')
        ends = lambda uid, kind='image': type(core.Runner.left_at_click(one, dict(id=uid, kind=kind)))
        self.assertEqual((ImageLeft, LeftAtClick, RuntimeError), (ends('x'), ends('y'), ends('y', 'find')))

    def test_two_nodes_that_wait_for_each_other(self):
        one, two = test_v70.OneButtonTwoNodes.two(self)
        here = dict(self.FOUND)
        there = dict(here, box=(240, 40, 40, 28), point=(260, 54))
        step, said = self.node('a', wait_forever=True), []
        self.assertTrue(one.take_free(here['box']) and two.take_free(there['box']))

        def wait(card, other):
            try:
                with mock.patch.object(card, 'wait_image', return_value=other):
                    card.take_place(step, other)
            except RuntimeError as error:
                said.append(str(error))
            with mock.patch.object(watch_board, 'PLACE_KEEP', -.01):
                card.release_places()
        both = [threading.Thread(target=wait, args=q, daemon=True) for q in ((one, there), (two, here))]
        for thread in both:
            thread.start()
        for thread in both:
            thread.join(3)
        self.assertEqual((False, 1), (any(q.is_alive() for q in both), len(said)), said)


class Inputs(unittest.TestCase):
    def runner(self, **options):
        runner = core.Runner(dict(core.project(), **options), mock.Mock())
        runner.guard_elevated = lambda *a: None
        runner.input = mock.Mock()
        return runner

    def test_a_drag_never_starts_where_the_pointer_did_not_get(self):
        runner = self.runner()
        runner.input.move_to.side_effect = PointerMoved('0, 0')
        with self.assertRaises(PointerMoved):
            runner.send('drag', 5000, 10, 5100, 10, .1)
        runner.input.mouse_button.assert_not_called()

    def test_a_drag_goes_on_when_the_user_moves_the_mouse_in_that_moment(self):
        """12-27: 2 of 659 recorded drags were let go halfway, because the pointer was read just as the user moved it."""
        runner, button = self.runner(), dict(type='mouse', button='left', delay=0)
        runner.sleep = lambda s: None
        runner.input.move_to.side_effect = [None, PointerMoved('user'), PointerMoved('user'), None, None]
        path = [dict(button, down=True, x=1, y=1), dict(type='move', x=5, y=1, delay=0), dict(button, down=False, x=9, y=1)]
        runner.replay_events(path, 's')
        self.assertEqual([c.args for c in runner.input.move_to.call_args_list], [(1, 1), (5, 1), (5, 1), (5, 1), (9, 1)])
        self.assertEqual([c.args[1] for c in runner.input.mouse_button.call_args_list], [True, False])

    def test_the_press_itself_is_not_made_where_the_pointer_did_not_get(self):
        runner, button = self.runner(), dict(type='mouse', button='left', delay=0)
        runner.sleep = lambda s: None
        runner.input.move_to.side_effect = PointerMoved('user')
        with self.assertRaises(PointerMoved):
            runner.replay_events([dict(button, down=True, x=1, y=1), dict(button, down=False, x=9, y=1)], 's')
        self.assertEqual(runner.input.move_to.call_count, 1)
        runner.input.mouse_button.assert_not_called()

    def test_a_button_let_go_in_the_middle_is_not_pressed_again(self):
        runner = self.runner()
        runner.continuous, runner.sleep = True, lambda s: None
        real = runner.send

        def send(kind, e):
            if e['type'] == 'move':
                raise TargetUnavailable('closed')
            return real(kind, e)
        runner.send = send
        button = dict(type='mouse', button='left', delay=0)
        self.assertIs(runner.replay_events([dict(button, down=True), dict(type='move', x=1, y=1, delay=0), dict(button, down=False)], 's'), False)
        self.assertFalse(list(runner.pressed))
        self.assertIsNone(runner.suspend_inputs())

    def test_the_speed_never_shortens_what_is_held(self):
        press = lambda kind, name, down, wait: dict(type=kind, down=down, delay=wait, **{'button' if kind == 'mouse' else 'key': name})
        cases = (
            ([press('mouse', 'left', True, 0), press('mouse', 'left', False, 2.)], [0, 2.]),
            ([press('key', 'w', True, 0), dict(type='move', x=1, y=1, delay=1.), press('key', 'w', False, 1.)], [0, 1., 1.]),
            ([press('key', 'w', True, 0), press('key', 'a', True, 1.), press('key', 'a', False, .5), press('key', 'w', False, 1.),
              press('key', 'b', True, 3.)], [0, 1., .5, 1., 2.]))
        for events, waits in cases:
            runner, seen = self.runner(run_speed=1.5), []
            runner.sleep, runner.send = seen.append, lambda *a: None
            runner.replay_events(events)
            self.assertEqual(waits, [round(s, 6) for s in seen])


class Tabs(unittest.TestCase):

    def test_speed_and_stop(self):
        from parallel_run import StopAll
        everyone = StopAll()
        one, two = everyone.one(), everyone.one()
        one.set()
        self.assertEqual((False, False), (two.is_set(), everyone.is_set()))
        everyone.set()
        self.assertTrue(two.is_set())

    def test_speed_reaches_every_tab(self):
        from parallel_run import ParallelRun
        run = ParallelRun.__new__(ParallelRun)
        run.runners = {n: core.Runner(core.project(), lambda *_: None) for n in range(2)}
        run.set_speed(1.5)
        self.assertEqual([1.5, 1.5], [r.speed for r in run.runners.values()])


class Search(unittest.TestCase):
    def test_a_strip_of_a_few_pixels(self):
        noise = np.random.default_rng(3).integers(0, 255, (120, 1920, 3), np.uint8)
        for high in (2, 3, 4, 5, 9):
            for size in ((30, 100), (120, 120), (400, 300)):
                needle = Model(Image.fromarray(np.random.default_rng(4).integers(0, 255, (size[1], size[0], 3), np.uint8)))
                for quick in (True, False):
                    found = search_regions(Image.fromarray(noise[:high]), needle, [dict(rect=(0, 0, 1920, high), dpi=96, device='x')], (0, 0),
                                           [1.], 96, .9, [0, 0], lambda: None, quick=quick, fast=True)
                    self.assertFalse(found['found'])

    def test_no_answer_of_the_reader_is_no_proof(self):
        runner = SimpleNamespace()
        gone = dict(found=False, status='not_found', reason='x', code='none')
        before = text_ocr.missed()
        self.assertIs(gone, core.Runner.unread(runner, gone, before))
        with mock.patch.object(text_ocr, '_missed', before + 1):
            held = core.Runner.unread(runner, gone, before)
            self.assertIs(core.Runner.unread(runner, dict(found=True), before)['found'], True)
        self.assertEqual(('incomplete', 'text_unread'), (held['status'], held['code']))
        self.assertIn('text_unread', core.UNPROVEN_CODES)
        from dirty_tiles import empty
        self.assertFalse(empty(held))

    def test_a_busy_reader_does_not_switch_a_check_off(self):
        from recognition_text import _bare_label
        from test_one_changed import button
        if not text_ocr.available():
            self.skipTest('no OCR')
        picture = Image.fromarray(button('Mail')[10:34, 25:75])
        usual, busy = _bare_label(Model(picture)), Model(picture)
        with mock.patch.object(text_ocr, 'read_text', return_value=None):
            _bare_label(busy)
        self.assertNotIn('_bare_label', busy.__dict__)
        self.assertEqual(usual, _bare_label(busy))

    def test_a_reader_that_hangs_once_reads_the_next(self):
        if not text_ocr.available():
            self.skipTest('no OCR')
        from test_one_changed import button
        import asyncio
        real, first = text_ocr._recognize, [1]

        async def hang(bitmap):
            if first:
                first.clear()
                async with text_ocr._serial or asyncio.Lock():
                    await asyncio.sleep(60)
            return await real(bitmap)
        text_ocr.read_text(button('First'))             # (the lock is there)
        before = text_ocr.missed()
        with mock.patch.object(text_ocr, '_recognize', hang), mock.patch.object(text_ocr, 'TIMEOUT', .3):
            self.assertIsNone(text_ocr.read_text(button('Hangs')))
        self.assertEqual(before + 1, text_ocr.missed())
        self.assertEqual('nextone', text_ocr.read_text(button('Next one')))

    def test_what_is_kept_of_flat_pictures_has_a_limit(self):
        import recognition_search as rs
        for n in range(80):
            rs.flat(np.zeros((1000, 1000), np.uint8) + n)
        held = sum(a.nbytes for a, _ in rs._FLAT.values())
        self.assertLessEqual(held, rs.FLAT_BYTES + 1_000_000)


class Copies(unittest.TestCase):
    def test_what_points_to_a_copied_step_points_to_its_copy(self):
        a, b = dict(key('a'), id='a', failure='goto', fail_target='b', then='b'), dict(key('b'), id='b', failure='goto', fail_target='away')
        made = em.clone(dict(core.step('loop'), children=[a, b]))['children']
        self.assertEqual((made[1]['id'],) * 2, (made[0]['fail_target'], made[0]['then']))
        self.assertEqual('away', made[1]['fail_target'])

    def test_double_clicks_in_a_row(self):
        from quick_input_ui import mouse_values
        raw = dict(x='10', y='20', count='3', interval='1')
        made = mouse_values('double', raw)
        downs = [e for e in made['events'] if e['down']]
        self.assertEqual(('record', 6), (made['kind'], len(downs)))
        self.assertEqual([0, .05, 1., .05, 1., .05], [e['delay'] for e in downs])
        project = core.project()
        project['steps'] = [dict(core.step('record'), **made)]
        core.validate(project)
        self.assertEqual(100, len([e for e in mouse_values('double', dict(raw, count='50'))['events'] if e['down']]))

    def test_a_favourite_leaves_the_list_too(self):
        import start_page
        me = SimpleNamespace(settings=dict(recent=['C:/a.json', 'C:/b.json'], favorites=['C:/a.json']), render=lambda: None)
        with mock.patch.object(start_page.stored, 'save'):
            start_page.forget(me, start_page.Path('C:/a.json'))
        self.assertEqual((['C:/b.json'], []), (me.settings['recent'], me.settings['favorites']))

    def test_a_menu_is_only_for_the_work_that_is_shown(self):
        import sidebar
        me = SimpleNamespace(app=mock.Mock())
        me.app.select_tab.return_value = False
        with mock.patch.object(sidebar, 'open_menu_at') as shown:
            sidebar.Sidebar.tab_menu(me, 1, 0, 0)
        shown.assert_not_called()


if __name__ == '__main__':
    unittest.main()
