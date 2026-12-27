"""Complex 20-node check (12-22): cards of a board run at once, a chord is
one input, a combination's absence is proven.

Before: one input thread ran one card at a time, so a card waiting (a delay,
an image it waited 20 s for) held every other card; 5 of 64 appearances acted
in 90 s on the 20-card stage (benchmarks/app/complex20).
"""
import threading
import time
import unittest
from unittest import mock

import core
from automation_errors import Halt
from input_gate import InputGate
from test_release import project
from test_v67 import pattern, screen

FRAME = screen()
FRAME.paste(pattern(11), (50, 40))
FRAME.paste(pattern(12), (200, 120))


def capture(roi):
    return FRAME if roi is None else FRAME.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))


def image_card(key, *children):
    s = dict(core.step('image'), image=key, image_action='click')
    s['children'] = list(children)
    return s


def step(kind, **values):
    return dict(core.step(kind), **values)


def board_inputs(steps, seconds):
    from watch_board import BoardRunner
    sent = []
    r = BoardRunner(project(steps), lambda *_: None, capture=capture,
                    output=lambda kind, *a: sent.append((time.monotonic(), kind, a)))
    thread = threading.Thread(target=r.run)
    thread.start()
    time.sleep(seconds)
    r.cancel.set()
    thread.join(5)
    return r, sent


class FirstInput(unittest.TestCase):
    def test_what_comes_first_after_a_wait(self):
        first = core.first_input_of
        self.assertIs(first([step('click')]), True)
        self.assertIs(first([step('delay'), step('key')]), False)
        self.assertIs(first([step('delay'), step('click', enabled=False), step('text')]), False)
        self.assertIsNone(first([step('delay')]))
        branch = step('condition', children=[step('click')], otherwise=[step('key')])
        self.assertIs(first([branch]), False)          # either may come: not safe


class CardsAtOnce(unittest.TestCase):
    def test_a_card_in_a_delay_lets_another_card_click(self):
        # a: its image, 1.5 s, a click at a place. b: its image. b's click
        # comes during a's delay, not after it.
        a = image_card('a', step('delay', seconds=1.5), step('point', x=5, y=5))
        b = image_card('b')
        r, sent = board_inputs([a, b], 2.6)
        clicks = [(at, args) for at, kind, args in sent if kind in ('click', 'configured_click')]
        self.assertGreaterEqual(len(clicks), 3, sent)
        first, second = clicks[0][0], [at for at, args in clicks if args[:2] == (5, 5)]
        self.assertTrue(second, clicks)
        between = [at for at, args in clicks if first < at < second[0]]
        self.assertTrue(between, 'b waited for the whole of a\'s delay')

    def test_a_key_after_the_delay_keeps_the_turn(self):
        # A key goes to the focused window: another card's click meanwhile
        # could move the focus, so a keeps its turn until its key is sent.
        a = image_card('a', step('delay', seconds=1.), step('key', key='f5'))
        b = image_card('b')
        r, sent = board_inputs([a, b], 2.2)
        kinds = [(kind, args) for _, kind, args in sent]
        keys = [i for i, (kind, args) in enumerate(kinds) if kind == 'key']
        self.assertTrue(keys, kinds)
        clicks = [i for i, (kind, _) in enumerate(kinds) if kind in ('click', 'configured_click')]
        mine = [i for i in clicks if kinds[i][1][:2] == (70, 54)]     # a's image
        self.assertTrue(mine, kinds)
        # a's click, then its key: no other card's click between
        self.assertFalse([i for i in clicks if mine[0] < i < keys[0]], kinds)

    def test_each_card_counts_its_own_inputs_the_board_all(self):
        from watch_board import BoardRunner, CardRun
        board = BoardRunner(project([image_card('a')]), lambda *_: None, capture=capture,
                            output=lambda *_: None)
        one, two = CardRun.of(board), CardRun.of(board)
        one.epoch += 1
        one.sent_inputs += 1
        self.assertEqual((board.epoch, two.epoch), (1, 1))
        self.assertEqual((one.sent_inputs, two.sent_inputs), (1, 0))
        one.paused_time += 2.
        self.assertEqual(two.paused_time, 2.)


class GiveWay(unittest.TestCase):
    def test_given_way_then_taken_back_after_the_other(self):
        gate, cancel, order = InputGate(), threading.Event(), []
        a, b = object(), object()
        with gate.bundle(cancel, 5, a):
            done = threading.Event()

            def other():
                with gate.turn(cancel, 5, b):
                    order.append('b')
                    time.sleep(.1)
                done.set()
            threading.Thread(target=other).start()
            time.sleep(.1)
            self.assertTrue(gate.give_way(a))
            time.sleep(.02)
            gate.reclaim(cancel, 5, a)
            order.append('a')
            self.assertTrue(done.wait(2))
        self.assertEqual(order, ['b', 'a'])

    def test_no_way_given_without_waiters(self):
        gate, cancel = InputGate(), threading.Event()
        owner = object()
        with gate.bundle(cancel, 5, owner):
            self.assertFalse(gate.give_way(owner))
            self.assertIs(gate.owner, owner)

    def test_a_key_after_others_inputs_is_refused(self):
        from automation_errors import InputTargetChanged
        r = core.Runner(project([]), lambda *_: None, capture=capture, output=lambda *_: None)
        r.disturbed = True
        with self.assertRaises(InputTargetChanged):
            r.guard_disturbed('key', ('f5',))
        r.guard_disturbed('click', (5, 5, 'left'))       # finds its place: allowed
        self.assertFalse(r.disturbed)


class Chord(unittest.TestCase):
    """win_input's records are replaced by (key, down) pairs: what is sent,
    in which order, in how many SendInput calls."""

    def setUp(self):
        from desktop import Input
        self.inp = Input.__new__(Input)
        self.inp.held, self.inp.held_buttons, self.inp.stop = {}, set(), threading.Event()
        self.calls = []
        for name, fake in (('win_input.key_inputs', lambda key, down: [(key, down)]),
                           ('win_input.send', lambda *items: self.calls.append(items) or len(items))):
            patcher = mock.patch(name, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_chord_is_one_send_ups_reversed(self):
        self.inp.chord(['ctrl', 'shift', 's'], True)
        self.inp.chord(['ctrl', 'shift', 's'], False)
        self.assertEqual(self.calls, [(('ctrl', True), ('shift', True), ('s', True)),
                                      (('s', False), ('shift', False), ('ctrl', False))])
        self.assertEqual(self.inp.held, {})

    def test_stopped_before_a_chord_sends_nothing(self):
        self.inp.stop.set()
        with self.assertRaises(Halt):
            self.inp.chord(['alt', 'f4'], True)
        self.assertEqual(self.calls, [])

    def test_release_lets_go_in_reverse(self):
        self.inp.keys = mock.Mock()
        self.inp.chord(['ctrl', 's'], True)
        self.inp.release()
        self.assertEqual([c.args[0] for c in self.inp.keys.release.call_args_list], ['s', 'ctrl'])

class ReviewT92(unittest.TestCase):
    """Review T92: where a card may give way, and what follows it."""

    def runner(self, cls=None):
        r = (cls or core.Runner)(project([]), lambda *_: None, capture=capture, output=lambda *_: None)
        return r

    def test_an_inner_bundle_after_giving_way_keeps_the_cards_turn(self):
        from watch_board import BoardRunner, CardRun
        board = self.runner(BoardRunner)
        board.card_gate = InputGate()
        ctx = CardRun.of(board)
        gate = board.card_gate
        with ctx.input_bundle():                      # the card's own bundle
            gate.owner, ctx.yielded = None, True      # it gave way, nobody took it
            with ctx.input_bundle():                  # an image card inside it
                self.assertIs(gate.owner, ctx)
            self.assertIs(gate.owner, ctx)            # still the card's turn
        self.assertIsNone(gate.owner)

    def test_a_tabs_runner_never_gives_way(self):
        r = self.runner()
        r.card_gate, r.yield_ok = InputGate(), True
        r.card_gate.waiters.append((5, 1, time.monotonic()))
        with _owned(r.card_gate, r):
            r.give_way()
            self.assertIs(r.card_gate.owner, r)
        self.assertFalse(r.may_give_way(step('delay')))

    def test_a_move_does_not_clear_the_guard(self):
        from automation_errors import InputTargetChanged
        r = self.runner()
        r.disturbed = True
        r.guard_disturbed('event', (dict(type='move', x=5, y=5),))
        with self.assertRaises(InputTargetChanged):
            r.guard_disturbed('event', (dict(type='key', key='a', down=True),))
        r.guard_disturbed('event', (dict(type='mouse', button='left', down=True, x=5, y=5),))
        self.assertFalse(r.disturbed)

    def test_a_record_moving_then_typing_is_not_positioned(self):
        moved = step('record', events=[dict(type='move', x=1, y=1, delay=0), dict(type='key', key='a', down=True, delay=0)])
        pressed = step('record', events=[dict(type='move', x=1, y=1, delay=0),
                                         dict(type='mouse', button='left', down=True, x=1, y=1, delay=0)])
        self.assertIs(core.first_input_of([moved]), False)
        self.assertIs(core.first_input_of([pressed]), True)

    def test_after_a_loop_its_exit_counts(self):
        from watch_board import BoardRunner, CardRun
        ctx = CardRun.of(self.runner(BoardRunner))
        loop_body = [step('point'), step('delay')]
        ctx.frames = [[[step('loop'), step('key')], 1, False], [loop_body, 2, True]]
        self.assertIs(ctx.first_after(), False)       # the key after the loop
        ctx.frames = [[[step('loop'), step('point')], 1, False], [loop_body, 2, True]]
        self.assertIs(ctx.first_after(), True)

    def test_an_image_click_not_found_then_a_key(self):
        from watch_board import BoardRunner, CardRun
        ctx = CardRun.of(self.runner(BoardRunner))
        ctx.frames = [[[step('image'), step('key')], 1, False]]
        self.assertFalse(ctx.may_give_way(step('image', image_action='click')))
        ctx.frames = [[[step('image'), step('point')], 1, False]]
        self.assertTrue(ctx.may_give_way(step('image', image_action='click')))

    def test_a_card_keeps_no_screen_of_the_board(self):
        import numpy as np
        from watch_board import BoardRunner, CardRun
        board = self.runner(BoardRunner)
        board.last_pixels = board.detect_ref = np.zeros((10, 10), np.uint8)
        ctx = CardRun.of(board)
        self.assertNotIn('last_pixels', ctx.__dict__)
        self.assertNotIn('detect_ref', ctx.__dict__)

    def test_resume_presses_in_the_order_held(self):
        r, done = self.runner(), []
        r.press = lambda kind, name, down: done.append((kind, name))
        r.press_keys = lambda keys: done.append(('chord', tuple(keys)))
        r.guard_focus = r.guard_point = lambda *a: None
        r.resume_inputs(([('key', 'ctrl'), ('button', 'left'), ('key', 'a'), ('key', 'b')], None))
        self.assertEqual(done, [('chord', ('ctrl',)), ('button', 'left'), ('chord', ('a', 'b'))])


from contextlib import contextmanager


@contextmanager
def _owned(gate, owner):
    gate.owner = owner
    try:
        yield
    finally:
        gate.owner = None


class LoopBoundary(unittest.TestCase):
    def test_a_card_loop_that_may_end_in_a_key_keeps_its_turn(self):
        from watch_board import BoardRunner, CardRun
        board = BoardRunner(project([]), lambda *_: None, capture=capture, output=lambda *_: None)
        ctx = CardRun.of(board)
        loop = step('loop', children=[step('point'), step('delay')])
        ctx.frames = [[[loop, step('key')], 1, False]]
        self.assertFalse(ctx.round_may_give_way(loop))
        ctx.frames = [[[loop, step('point')], 1, False]]
        self.assertTrue(ctx.round_may_give_way(loop))
        breaking = step('loop', children=[step('condition', children=[step('break')]), step('point')])
        self.assertFalse(ctx.round_may_give_way(breaking))
        self.assertTrue(board.round_may_give_way(breaking))     # tabs: as before


class FirstInputAfterAWait(unittest.TestCase):
    def test_a_card_that_waited_for_its_turn_checks_again(self):
        from automation_errors import LeftBeforeInput
        r = core.Runner(project([]), lambda *_: None, capture=capture, output=lambda *_: None)
        r.card_gate = InputGate()
        r.guard_first('x', lambda: False)          # its image has left meanwhile
        r.first_input = r.first_input[:5] + (time.monotonic() - 1.,)
        with self.assertRaises(LeftBeforeInput):
            r.check_first()

    def test_at_once_no_check(self):
        r = core.Runner(project([]), lambda *_: None, capture=capture, output=lambda *_: None)
        r.card_gate = InputGate()
        r.guard_first('x', lambda: False)
        r.check_first()                             # no other input, no wait: as before
        self.assertIsNone(r.first_input)


if __name__ == '__main__':
    unittest.main()
