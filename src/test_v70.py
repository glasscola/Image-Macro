"""12-23 night regression tests: decisions on a screen read before the window
redrew, two nodes on one button, an image back right after its node ended.

Simulated screens and outputs only (no real input).
"""
import os
import sys
import threading
import time
import unittest
from collections import deque
from unittest import mock

import combo_watch
import core
import watch_board
from test_v67 import pattern, screen

REDRAW = .12       # s the made-up window needs to redraw after an input


def with_images(steps, board=False):
    p = core.project()
    for key, seed in (('a', 11), ('b', 12), ('c', 13)):
        p['images'][key] = dict(name=key, data=core.encode_image(pattern(seed)))
    p['steps'] = steps
    if board:
        p['board'] = True
        p['workflow_repeats'] = 1
    return p


def key(name):
    return dict(core.step('key'), key=name)


def shot(*places):
    frame = screen()
    for seed, at in places:
        frame.paste(pattern(seed), at)
    return frame


class Window:
    """A window that shows `after` REDRAW s after its first input."""

    def __init__(self, before, after):
        self.before, self.after, self.at, self.sent = before, after, None, []

    def capture(self, roi):
        drawn = self.at is not None and time.monotonic() - self.at >= REDRAW
        frame = self.after if drawn else self.before
        return frame if roi is None else frame.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))

    def output(self, kind, *args):
        self.at = self.at or time.monotonic()
        self.sent.append(args[0] if kind == 'key' else kind)

    def run(self, steps):
        core.Runner(with_images(steps), lambda *_: None, capture=self.capture, output=self.output).run()
        return self.sent


class OldScreen(unittest.TestCase):
    """N08 pressed F7 on the laptop: the group was judged once, on a screen
    read 0 ms after the click (nothing drawn yet); judging took longer than
    the step's time, so no newer screen was looked at. N04 clicked '+' under
    a warning: its condition read the screen the same way."""

    def group(self, **values):
        return dict(core.step('combo'), conditions=[dict(image='a', state='on'), dict(image='b', state='off')],
                    failure='skip', children=[key('f5')], otherwise=[key('f7')], **values)

    def test_a_group_never_ends_on_a_screen_from_before_its_time_limit(self):
        real, first = combo_watch.ComboWatch.evaluate, [1]

        def slow(watch, *args, **kw):
            result = real(watch, *args, **kw)
            if first:
                first.clear()
                time.sleep(.8)          # longer than the step's time
            return result
        shown = time.monotonic() + .4   # drawn while the first read is judged
        w = Window(shot(), shot())
        w.capture = lambda roi: shot((11, (40, 40))) if time.monotonic() >= shown else shot()
        with mock.patch.object(combo_watch.ComboWatch, 'evaluate', slow):
            self.assertEqual(w.run([self.group(timeout=.5)]), ['f5'])

    def test_a_group_really_not_met_still_runs_its_otherwise(self):
        both = shot((11, (40, 40)), (12, (200, 40)))
        self.assertEqual(Window(both, both).run([self.group(timeout=.5)]), ['f7'])

    def test_a_group_right_after_an_input_waits_for_the_redraw(self):
        # 'b' absent holds only until the window shows it.
        gone = dict(core.step('combo'), conditions=[dict(image='b', state='off')], timeout=.8, failure='skip',
                    children=[key('f5')], otherwise=[key('f7')])
        w = Window(shot(), shot((12, (200, 40))))
        self.assertEqual(w.run([key('f1'), gone]), ['f1', 'f7'])

    def test_a_condition_right_after_an_input_waits_for_the_redraw(self):
        asks = dict(core.step('condition'), image='a', children=[key('esc')], otherwise=[key('f7')])
        w = Window(shot(), shot((11, (40, 40))))
        self.assertEqual(w.run([key('f1'), asks]), ['f1', 'esc'])
        w = Window(shot((11, (40, 40))), shot())
        self.assertEqual(w.run([key('f1'), asks]), ['f1', 'f7'])

    def test_an_image_looked_for_once_right_after_an_input_waits_for_the_redraw(self):
        once = dict(core.step('image'), image='a', image_mode='once', image_action='actions', children=[key('esc')],
                    otherwise=[key('f7')])
        w = Window(shot(), shot((11, (40, 40))))
        self.assertEqual(w.run([key('f1'), once]), ['f1', 'esc'])

    def test_a_condition_with_no_input_before_it_does_not_wait(self):
        asks = dict(core.step('condition'), image='a', children=[key('esc')], otherwise=[key('f7')])
        one = shot((11, (40, 40)))
        with mock.patch.object(core.Runner, 'sleep', side_effect=lambda s, monitor=True: self.assertLess(s, .05)):
            self.assertEqual(Window(one, one).run([asks]), ['esc'])

    def test_a_loop_that_ends_when_an_image_appears_does_not_go_round_once_more(self):
        loop = dict(core.step('loop'), end='appear', watch='a', watch_timing='after', max_rounds=5,
                    children=[key('f2')])
        w = Window(shot(), shot((11, (40, 40))))
        self.assertEqual(w.run([loop]), ['f2'])

    def test_an_image_steps_otherwise_never_rests_on_a_screen_from_before_its_time_limit(self):
        real, first = core.Runner.probe, [1]

        def slow(runner, *args, **kw):
            result = real(runner, *args, **kw)
            if first:
                first.clear()
                time.sleep(.8)
            return result
        shown = time.monotonic() + .4
        w = Window(shot(), shot())
        w.capture = lambda roi: shot((11, (40, 40))) if time.monotonic() >= shown else shot()
        waits = dict(core.step('image'), image='a', image_action='actions', timeout=.5, children=[key('f5')],
                     otherwise=[key('f7')])
        with mock.patch.object(core.Runner, 'probe', slow):
            self.assertEqual(w.run([waits]), ['f5'])


class Board(unittest.TestCase):
    def play(self, steps, frame_at, seconds):
        """frame_at(now, clicks) -> the screen; returns [(time, point)]."""
        clicks, began = [], time.monotonic()

        def capture(roi):
            frame = frame_at(time.monotonic() - began, clicks)
            return frame if roi is None else frame.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))

        def output(kind, *args):
            if kind == 'configured_click':
                clicks.append((time.monotonic() - began, tuple(args[:2])))
        r = watch_board.BoardRunner(with_images(steps, board=True), lambda *_: None, capture=capture, output=output)
        thread = threading.Thread(target=r.run)
        thread.start()
        time.sleep(seconds)
        r.cancel.set()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        return clicks

    @staticmethod
    def node(image, **values):
        return dict(core.step('image'), image=image, image_action='click', **values)


class OneButtonTwoNodes(Board):
    """The user's rule (12-23): two nodes find the same button: the first to
    take it clicks, the upper one when both wait equally; the other does not."""

    def test_only_one_of_two_nodes_clicks_a_button_that_stays(self):
        stays = shot((11, (40, 40)))
        self.assertEqual(len(self.play([self.node('a'), self.node('a')], lambda *_: stays, 2.)), 1)

    def test_each_new_showing_is_clicked_once(self):
        on, off = shot((11, (40, 40))), shot()
        clicks = self.play([self.node('a'), self.node('a')],
                           lambda now, _: off if 1.4 <= now < 2.4 else on, 4.)
        self.assertEqual(len(clicks), 2, clicks)

    def test_the_same_picture_at_two_places_is_not_one_button(self):
        # Each node has its own area, so its own button.
        both = shot((11, (40, 40)), (11, (240, 40)))
        nodes = [self.node('a', roi=[0, 0, 150, 200]), self.node('a', roi=[200, 0, 150, 200])]
        self.assertEqual(len(self.play(nodes, lambda *_: both, 2.)), 2)

    def test_another_picture_that_takes_the_place_is_clicked(self):
        # Play turns into Pause: the second node's own picture, seen new.
        def frame(now, clicks):
            return shot((12, (40, 40))) if clicks and now - clicks[0][0] > .3 else shot((11, (40, 40)))
        self.assertEqual(len(self.play([self.node('a'), self.node('b')], frame, 3.)), 2)

    def test_a_node_that_only_reacts_to_the_picture_leaves_the_click_to_the_other(self):
        # T107 #3: the first node presses F5 when it sees the picture.
        stays = shot((11, (40, 40)))
        first = dict(self.node('a', children=[key('f5')]), image_action='actions')
        self.assertEqual(len(self.play([first, self.node('a')], lambda *_: stays, 2.)), 1)

    def test_an_interval_node_does_not_keep_a_new_showing_from_the_other(self):
        # T107 #4: gone 1.4 s, back: the upper node waits for its 60 s.
        on, off = shot((11, (40, 40))), shot()
        nodes = [self.node('a', rearm='interval', rearm_seconds=60.), self.node('a')]
        clicks = self.play(nodes, lambda now, _: off if 1.2 <= now < 2.6 else on, 4.)
        self.assertEqual(len(clicks), 2, clicks)

    def test_the_first_picture_elsewhere_does_not_block_the_place(self):
        # T107 #5: Play becomes Pause, another Play stays on the screen.
        def frame(now, clicks):
            here = 12 if clicks and now - clicks[0][0] > .3 else 11
            return shot((here, (40, 40)), (11, (240, 40)))
        nodes = [self.node('a', roi=[0, 0, 150, 200]), self.node('b')]
        nodes[0]['roi'] = None
        nodes[0]['alternates'] = []
        def single(now, clicks):
            return frame(now, clicks) if clicks else shot((11, (40, 40)))
        points = [p for _, p in self.play(nodes, single, 3.5)]
        self.assertEqual(sum(p[0] < 150 for p in points), 2, points)

    def test_a_flicker_while_the_first_node_runs_is_not_a_new_showing(self):
        # T107 #6: the pressed look hides the button for .2 s.
        def frame(now, clicks):
            return shot() if clicks and .1 < now - clicks[0][0] < .3 else shot((11, (40, 40)))
        first = dict(self.node('a'), children=[dict(core.step('delay'), seconds=1.2)])
        self.assertEqual(len(self.play([first, self.node('a')], frame, 1.2)), 1)

    def two(self, **gate):
        board = watch_board.BoardRunner(with_images([self.node('a')], board=True), lambda *_: None,
                                        capture=lambda roi: shot((11, (40, 40))), output=lambda *_: None)
        one, two = watch_board.CardRun.of(board), watch_board.CardRun.of(board)
        one.start_places(None)
        two.start_places(None)
        self.keep = board                 # contexts hold it weakly
        return one, two

    FOUND = dict(found=True, status='found', box=(40, 40, 40, 28), point=(60, 54), score=1., scale=1.)

    def test_a_click_inside_a_node_takes_the_place_first(self):
        one, two = self.two()
        for gate in (None, object()):
            with self.subTest(gate=gate), mock.patch.object(two, 'take_place', side_effect=RuntimeError('asked')):
                two.input_gate = gate
                with self.assertRaisesRegex(RuntimeError, 'asked'):
                    two.click_detected_image(self.node('a'), self.FOUND, self.node('a'))
        two.input_gate = None
        with mock.patch.object(two, 'take_place', side_effect=RuntimeError('asked')):
            with self.assertRaisesRegex(RuntimeError, 'asked'):      # T107 #10
                two.locate_click(self.node('a'), self.FOUND, core.step('click'), False)

    def test_waiting_for_a_place_ends_at_the_steps_time(self):
        # T107 #2: also when the search answers 'found' at once each time.
        one, two = self.two()
        step = self.node('a', timeout=.4)
        self.assertEqual(one.take_place(step, self.FOUND), self.FOUND)
        began = time.monotonic()
        with mock.patch.object(two, 'wait_image', return_value=self.FOUND):
            with self.assertRaises(RuntimeError):
                two.take_place(step, self.FOUND)
        self.assertLess(time.monotonic() - began, 1.)
        with mock.patch.object(watch_board, 'PLACE_KEEP', -.01):
            one.release_places()
        with mock.patch.object(two, 'wait_image', return_value=self.FOUND):
            self.assertEqual(two.take_place(step, self.FOUND), self.FOUND)

    def test_waiting_for_a_place_lets_its_holder_send(self):
        # T107 #1 (P0): the waiting node had the input turn, the holder of the
        # place waited for that turn: every input of the board stopped.
        from input_gate import InputGate
        one, two = self.two()
        gate = one.card_gate = two.card_gate = InputGate()
        self.assertIs(one.gate(), gate)
        one.claim(self.FOUND['box'])
        done = []

        def holder():
            with one.input_bundle():
                done.append(time.monotonic())
            with mock.patch.object(watch_board, 'PLACE_KEEP', -.01):
                one.release_places()

        with two.input_bundle():
            thread = threading.Thread(target=holder)
            thread.start()
            time.sleep(.05)
            self.assertFalse(done)
            with mock.patch.object(two, 'wait_image', return_value=self.FOUND):
                two.take_place(self.node('a', timeout=3.), self.FOUND)
            self.assertTrue(done)
        thread.join(2)

    def test_after_giving_way_the_place_is_confirmed_with_the_turn_back(self):
        # T108 N1 (P0): confirmed first, then waited for the turn while
        # another node changed the screen: the old point was clicked.
        for step in (core.step('click'), self.node('a')):
            with self.subTest(kind=step['kind']):
                _, two = self.two()
                order = []
                two.yielded = True
                two.card_gate = mock.Mock()

                def back(gate):
                    order.append('turn')
                    two.yielded = False
                with mock.patch.object(two, 'take_back', side_effect=back), \
                        mock.patch.object(two, 'confirm_target', side_effect=lambda *a, **k: order.append('look')):
                    with self.assertRaises((RuntimeError, core.ImageLeft)):
                        two.locate_click(self.node('a'), self.FOUND, step, False)
                self.assertEqual(order[:2], ['turn', 'look'])

    def test_a_long_node_that_only_reacts_does_not_hold_the_button(self):
        # T108 N2: it waits for what the other node's click brings.
        stays = shot((11, (40, 40)))
        first = dict(self.node('a', children=[key('f5'), dict(core.step('delay'), seconds=4.)]), image_action='actions')
        clicks = self.play([first, self.node('a')], lambda *_: stays, 2.)
        self.assertEqual(len(clicks), 1, clicks)

    def test_the_next_button_at_the_same_place_is_clicked_while_the_first_node_waits(self):
        # T108 N3: Next -> Finish; the first node waits for what Finish brings.
        def frame(now, clicks):
            return shot((12, (40, 40))) if clicks and now - clicks[0][0] > .2 else shot((11, (40, 40)))
        first = dict(self.node('a'), children=[dict(core.step('delay'), seconds=5.)])
        clicks = self.play([first, self.node('b')], frame, 3.5)
        self.assertEqual(len(clicks), 2, clicks)

    def test_a_flicker_after_the_first_node_ended_is_not_a_new_showing(self):
        # (the place is free again: only the rule on the absence itself is left)
        def frame(now, clicks):
            return shot() if clicks and .9 < now - clicks[0][0] < 1.2 else shot((11, (40, 40)))
        nodes = [self.node('a', rearm='interval', rearm_seconds=60.), self.node('a')]
        clicks = self.play(nodes, frame, 2.5)
        self.assertEqual(len(clicks), 1, clicks)

    def test_a_new_showing_is_clicked_once_also_when_the_first_node_starts_late(self):
        # T109 #1 (P0): handed over, its thread not started yet: the click of
        # the LAST showing was still noted, and both nodes took the new one.
        real = watch_board.CardRun.run_card

        def late(ctx, *args):
            time.sleep(.15)
            return real(ctx, *args)
        on, off = shot((11, (40, 40))), shot()
        with mock.patch.object(watch_board.CardRun, 'run_card', late):
            clicks = self.play([self.node('a'), self.node('a')],
                               lambda now, _: off if 1.4 <= now < 2.8 else on, 4.5)
        self.assertEqual(len(clicks), 2, clicks)

    def test_a_button_clicked_by_an_inner_step_at_the_start_place_is_taken(self):
        # T109 #2: Play, then Pause at the same place by an inner step.
        one, two = self.two()
        one.start_places(self.FOUND['box'])
        self.assertTrue(two.take_start(self.FOUND['box']))       # only where it started
        two.drop_places()
        self.assertTrue(one.take_free(self.FOUND['box']))
        self.assertFalse(two.take_start(self.FOUND['box']))

    def test_a_place_the_node_already_clicks_stays_its_own(self):
        one, two = self.two()
        self.assertTrue(one.take_free(self.FOUND['box']))
        self.assertTrue(two.take_start((0, 0, 400, 300)))     # a larger picture around it
        self.assertTrue(one.take_free(self.FOUND['box']))
        self.assertFalse(two.take_free(self.FOUND['box']))

    def test_a_button_another_node_works_on_is_not_handed_over(self):
        # T107 #7: an inner step of another node has just taken the second
        # node's own image: that node stays armed until the place is free.
        one, two = self.two()
        self.assertTrue(one.take_free(self.FOUND['box']))
        self.assertFalse(two.take_start(self.FOUND['box']))
        self.assertTrue(two.take_start((0, 0, 400, 300)))        # a large picture around it is another thing
        with mock.patch.object(watch_board, 'PLACE_KEEP', -.01):
            one.release_places()
        self.assertTrue(two.take_start(self.FOUND['box']))
        refused = []

        def busy(ctx, box):
            refused.append(time.monotonic())
            return len(refused) > 3
        with mock.patch.object(watch_board.CardRun, 'take_start', busy):
            stays = shot((11, (40, 40)))
            self.assertEqual(len(self.play([self.node('a')], lambda *_: stays, 1.5)), 1)
        self.assertEqual(len(refused), 4)


class BackAfterTheNode(unittest.TestCase):
    """nodes358 n8-check: N04's last click (Save) at 47.77 s, its own image
    new on the screen at 48.07 s: never clicked for 42 s. The busy board had
    no look in between, so only this rule could arm it again."""

    def armed(self, back_at, ended_at=47.77, input_at=47.77, gone_at=44., own_click=None):
        from types import SimpleNamespace
        board = watch_board.BoardRunner.__new__(watch_board.BoardRunner)
        target = watch_board.Target(dict(core.step('image'), image='a'), 0)
        target.armed, target.gone_in_run, target.back_at = False, (10, gone_at), back_at
        took = None if own_click is None else ((40, 40, 40, 28), (60, 54), own_click)
        board.contexts = {target.step['id']: SimpleNamespace(input_at=input_at, ended_at=ended_at, took=took)}
        board.back_after_run(target, back_at + .1, 20, back_at)
        return target.armed

    def test_play_shown_again_by_its_own_click_on_a_slow_window_is_not(self):
        # T107 #8: Play, Pause at the same place, end; Play drawn .5 s later.
        self.assertFalse(self.armed(48.3, own_click=47.77))

    def test_new_after_the_node_ended_is_clicked(self):
        self.assertTrue(self.armed(48.07))

    def test_new_right_after_its_last_key_is_clicked(self):
        # tr/F2 (old code), N15: F5 at 48.05, shown again at 48.17, never clicked.
        self.assertTrue(self.armed(48.17, ended_at=48.05, input_at=48.05, gone_at=45.83, own_click=45.8))

    def test_back_at_once_by_its_own_click_on_that_place_is_not(self):
        self.assertFalse(self.armed(47.83, own_click=47.77))

    def test_back_while_it_still_runs_keeps_the_longer_rule(self):
        self.assertFalse(self.armed(48.3, ended_at=49.))

    def test_a_running_node_has_no_end_time(self):
        # the end of its LAST activation must not excuse the input of this one
        ctx = watch_board.CardRun.__new__(watch_board.CardRun)
        ctx.ended_at, seen = 10., []
        ctx.results, ctx.fail_tries = {}, {}       # v69: cleared at each activation
        for name in ('release_places', 'gate', 'close_card'):
            setattr(ctx, name, lambda: None)
        ctx.run_card(lambda: seen.append(ctx.ended_at))
        self.assertEqual(seen, [None])
        self.assertIsNotNone(ctx.ended_at)

    def looked(self, changes, gone_read, back_at, gone_seq=20, seen=-1, box=(40, 40, 40, 28), screens=()):
        """The trigger was clicked and left its place; a busy board looked
        late (gone_read); shown again at back_at. Is it a new button?"""
        from types import SimpleNamespace
        board = watch_board.BoardRunner.__new__(watch_board.BoardRunner)
        board.seq, board.epoch, board.emit = gone_seq, 0, lambda *_: None
        target = watch_board.Target(dict(core.step('image'), image='a'), 0)
        target.armed, target.running, target.quick_found = False, True, True
        target.acted_box, target.acted_point = (40, 40, 40, 28), (60, 54)
        target.left_seq, target.still_seq = changes[0][0], changes[0][0] - 1
        target.place_changes.extend((number, at, at) for number, at in changes)
        board.contexts = {target.step['id']: SimpleNamespace(
            input_at=changes[0][1] + .3, ended_at=changes[0][1] + .3,
            took=((40, 40, 40, 28), (60, 54), changes[0][1] - .02))}
        target.seen_seq = seen
        target.area_changes = deque(screens)
        gone = dict(found=False, status='incomplete', code='quick_done', reason='', point=None)
        board.update(target, gone, gone_read + .1, gone_seq, 0, gone_read)
        board.back_after_run(target, back_at + .1, gone_seq + 5, back_at, box)
        return target.armed

    def test_the_time_it_was_gone_starts_when_its_place_changed_not_at_a_late_look(self):
        # 12-24, 8-node check, N03: gone 1.17 s, looked at .3 s late: counted
        # as .99 s, never clicked for 25 s.
        self.assertTrue(self.looked([(15, 37.56)], 37.87, 38.86))
        self.assertFalse(self.looked([(15, 37.96)], 38.2, 38.86))          # really gone .9 s

    def test_a_place_that_changed_twice_counts_from_the_last_change_before_the_look(self):
        # a pressed look for a second, then gone for .3 s: no new button
        self.assertFalse(self.looked([(12, 37.), (18, 38.56)], 38.6, 38.86))
        # the place changed again after the screen that was looked at: it can
        # have been back since then (T110 A)
        self.assertFalse(self.looked([(15, 37.56), (22, 38.5)], 37.87, 38.86))

    def test_a_button_seen_elsewhere_since_was_not_gone_since(self):
        # T110 B: it moved to B at 37.0, seen there (screen 17), blinked at 38.3
        self.assertFalse(self.looked([(15, 37.)], 38.3, 38.4, seen=17))
        self.assertFalse(self.looked([(15, 37.)], 38.3, 38.4, seen=17, box=(240, 40, 40, 28)))

    def test_back_at_another_place_counts_only_the_time_it_was_proven_gone(self):
        # T110 B-2: its own place never changed again. It can have come there
        # on the first new screen after the look that found it nowhere.
        there = dict(box=(240, 40, 40, 28))
        self.assertFalse(self.looked([(15, 37.2)], 37.5, 38.6, screens=[(20, 37.5), (21, 37.6), (25, 38.6)], **there))
        self.assertFalse(self.looked([(15, 37.2)], 37.5, 38.6, **there))           # not known any more
        self.assertTrue(self.looked([(15, 37.2)], 37.5, 38.6, screens=[(20, 37.5), (21, 38.6)], **there))

    def test_more_changes_than_are_kept_never_arm_it(self):
        self.assertFalse(self.looked([(21 + i, 37.9 + i / 10) for i in range(9)], 37.8, 39.5))

    def test_a_short_gap_is_not_leaving(self):
        self.assertFalse(self.armed(48.07, gone_at=47.6))


class AnotherTabClearsIt(unittest.TestCase):
    def test_a_peer_that_forgets_the_absence_meanwhile_stops_nothing(self):
        # T110: read twice, None the second time: TypeError ended the run.
        from types import SimpleNamespace
        now = time.monotonic()

        class Peer(watch_board.Target):
            reads = 0

            @property
            def gone_in_run(self):
                self.reads += 1
                return (3, now - 5) if self.reads == 1 else None

            @gone_in_run.setter
            def gone_in_run(self, value):
                pass
        box, point = (40, 40, 40, 28), (60, 54)
        board = watch_board.BoardRunner.__new__(watch_board.BoardRunner)
        mine = watch_board.Target(dict(core.step('image'), image='a', image_action='click'), 0)
        other = Peer(dict(core.step('image'), image='b', image_action='click'), 1)
        mine.armed, mine.result, other.armed = True, dict(box=box, point=point), False
        board.targets, board.peers = [mine, other], ()
        board.contexts = {other.step['id']: SimpleNamespace(took=(box, point, now - 6))}
        self.assertFalse(board.taken(mine))


class BackWhileItRuns(Board):
    """The same rule through the real loop: the node clicks, then works on for
    2.4 s; its image leaves at 1.0 s. `late`: search results of these seconds
    are handed over only at the end of them (a busy board)."""

    def clicks(self, back, late=None, then=(40, 40)):
        on, off = shot((11, (40, 40))), shot()
        # something else on the screen keeps moving: new screens all the time
        again = [shot((11, then), (13, (300, 130 + 4 * i))) for i in range(5)]
        node = dict(self.node('a'), children=[dict(core.step('delay'), seconds=2.4)])
        real, began = watch_board.BoardRunner.collect, []

        def collect(board, now):
            began.append(now)
            if late is None or not late[0] <= now - began[0] < late[1]:
                real(board, now)
        with mock.patch.object(watch_board.BoardRunner, 'collect', collect):
            return self.play([node], lambda now, _: on if now < 1. else off if now < back
                             else again[int(now * 10) % 5], 4.2)

    def test_gone_long_enough_is_a_new_button(self):
        self.assertEqual(len(self.clicks(2.3)), 2)

    def test_gone_shortly_is_the_same_button(self):
        self.assertEqual(len(self.clicks(1.4)), 1)

    def test_gone_shortly_and_handed_over_late_is_the_same_button(self):
        # T110 A: gone .4 s; the look that missed it came in at 2.2 s, when it
        # was long back: timed 1.0 -> 2.2 s it was clicked twice.
        self.assertEqual(len(self.clicks(1.4, late=(1., 2.2))), 1)

    def test_back_at_another_place_shortly_after_is_the_same_button(self):
        self.assertEqual(len(self.clicks(1.4, late=(1., 2.2), then=(240, 40))), 1)

    def test_back_at_another_place_after_long_enough_is_a_new_button(self):
        self.assertEqual(len(self.clicks(2.6, then=(240, 40))), 2)


class LeftInStepsOrBackInAPause(Board):
    """12-24: through the real loop, the node working on for 2.8 s."""

    def clicks(self, frame, seconds, pause=None, **values):
        real, boards = watch_board.BoardRunner.collect, []

        def collect(board, now):
            boards.append(board)
            real(board, now)

        def hold():
            time.sleep(pause[0])
            boards[0].paused.set()
            time.sleep(pause[1] - pause[0])
            boards[0].paused.clear()
        if pause:
            threading.Thread(target=hold, daemon=True).start()
        node = dict(self.node('a', **values), children=[dict(core.step('delay'), seconds=2.8)])
        with mock.patch.object(watch_board.BoardRunner, 'collect', collect):
            return self.play([node], frame, seconds)

    def test_a_button_whose_place_shows_two_other_things_meanwhile_is_clicked(self):
        # T111: 'Save' 1.0 -> 'saving' 2.2 -> 'done' 2.5 -> 'Save': gone 1.5 s, timed as .3 s
        saving, done = shot((12, (40, 40))), shot((14, (40, 40)))
        clicks = self.clicks(lambda now, _: self.on if now < 1. else saving if now < 2.2 else done if now < 2.5
                             else self.again[int(now * 10) % 5], 4.2)
        self.assertEqual(len(clicks), 2, clicks)

    def test_a_button_back_at_another_place_while_something_outside_its_area_moves_is_clicked(self):
        # T111: every new screen counted as its possible return, also when
        # nothing in the area of this node had changed; looks are late here.
        away = [shot((13, (300, 130 + 4 * i))) for i in range(5)]
        back = [shot((11, (140, 40)), (13, (300, 130 + 4 * i))) for i in range(5)]
        real, began = watch_board.BoardRunner.schedule, []

        def schedule(board, now):
            began.append(now)
            if not 1.3 <= now - began[0] < 2.6:
                real(board, now)
        with mock.patch.object(watch_board.BoardRunner, 'schedule', schedule):
            clicks = self.clicks(lambda now, _: self.on if now < 1. else (away if now < 2.6 else back)[int(now * 10) % 5],
                                 4.2, roi=[0, 0, 260, 200])
        self.assertEqual(len(clicks), 2, clicks)

    def setUp(self):
        self.on, self.off = shot((11, (40, 40))), shot()
        self.again = [shot((11, (40, 40)), (13, (300, 130 + 4 * i))) for i in range(5)]

    def test_a_button_that_leaves_in_two_steps_and_comes_back_is_clicked(self):
        # its second step was taken for its return: never clicked again
        half = self.on.copy()
        half.paste(self.off.crop((40, 40, 60, 80)), (40, 40))
        clicks = self.clicks(lambda now, _: self.on if now < 1. else half if now < 1.5 else self.off if now < 2.9
                             else self.again[int(now * 10) % 5], 4.2)
        self.assertEqual(len(clicks), 2, clicks)

    def test_a_button_back_during_a_pause_was_not_gone_for_the_whole_pause(self):
        # gone .4 s, back at 1.4 s, seen only when the pause ended at 3.0 s: clicked twice
        clicks = self.clicks(lambda now, _: self.on if now < 1. else self.off if now < 1.4
                             else self.again[int(now * 10) % 5], 6., pause=(1.3, 3.))
        self.assertEqual(len(clicks), 1, clicks)


class KeptPlaceOnly(Board):
    """12-24 (anywhere check): a found button that was not clicked keeps only
    its own place of the screen, not all of it. The next look compared that
    part as a whole screen and failed, each time: the node never clicked."""

    def test_a_kept_place_leads_to_a_full_search_not_to_an_error(self):
        import numpy as np
        from types import SimpleNamespace
        image = shot((11, (100, 100)))
        pixels = np.asarray(image)
        board = watch_board.BoardRunner.__new__(watch_board.BoardRunner)
        step = dict(core.step('image'), image='a')
        project = with_images([step], board=True)
        board.p, board.templates = project, {'a': core.model_for(project['images']['a'])}
        board.board_dpi, board.stats, board.probe_cache = 96, dict(kept=0), threading.local()
        w, h = board.templates['a'].width, board.templates['a'].height
        result = dict(found=True, status='found', image='a', box=(100, 100, w, h), point=(100 + w // 2, 100 + h // 2))
        frame = SimpleNamespace(image=image, origin=(0, 0), cache={('rgb', id(image)): (image, pixels)})
        kept = watch_board.patch(pixels, result['box'], (0, 0))
        self.assertIsInstance(kept, watch_board.Patch)
        self.assertIsNone(board.still_valid(step, frame, (result, kept), lambda: None))
        self.assertTrue(board.still_valid(step, frame, (result, pixels), lambda: None)['found'])


class StageCount(unittest.TestCase):
    """The 8-node check counted an attempt still open at the end as nothing."""

    def test_an_attempt_open_at_the_end_is_a_failure_and_a_stopped_one_is_not(self):
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'benchmarks', 'app', 'complex20')
        if not os.path.isdir(here):
            self.skipTest('the test tools are not part of this copy')
        sys.path.insert(0, here)
        try:
            import stage
            s = stage.Stage(3)
        finally:
            sys.path.remove(here)
        a, b, c = s.lanes[0], s.lanes[2], s.lanes[3]
        for lane in (a, b):
            lane.start(1.)
        b.got(2.)
        s.finish_all(30.)
        self.assertEqual((a.stats['missed'], b.stats['incomplete'], a.stats['episodes']), (1, 1, 1))
        c.start(31.)
        s.abort_all(32.)
        self.assertEqual((c.stats['aborted'], c.stats['missed'], c.stats['episodes']), (1, 0, 0))

    def test_the_judge_fails_a_board_that_missed_much_ended_or_left_a_key_held(self):
        # 12-24: a run that clicked nothing passed when nothing else was wrong.
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
        if not os.path.isfile(os.path.join(root, 'benchmarks', 'verify', 'catalog.py')):
            self.skipTest('the test tools are not part of this copy')
        sys.path.insert(0, root)
        try:
            from benchmarks.verify import catalog
        finally:
            sys.path.remove(root)
        good = dict(totals=dict(success=96.), nodes=[], stuck_stop=[False], board_ends=[[60., '정지됨']])
        for kind in ('sim', 'real'):
            for change, status in (({}, 'passed'), (dict(totals=dict(success=94.9)), 'failed'),
                                   (dict(totals=dict(success=None)), 'failed'),
                                   (dict(board_ends=[[2., '오류']]), 'failed'),
                                   (dict(held_at_end=['f5']), 'failed'), (dict(held_after_stop=['f5']), 'failed')):
                with self.subTest(kind=kind, change=change):
                    self.assertEqual(catalog.judge_board(kind, dict(good, **change))[0], status)


if __name__ == '__main__':
    unittest.main()
