"""v69: a mouse per node, a line per window, and the repeat / overload fixes.
Nothing here moves the real mouse; no posted message leaves the test."""
import threading
import time
import unittest
from unittest import mock

import core
import node_mouse
import settings
from automation_errors import DirectInputUnavailable, Halt
from input_gate import InputGate, LaneBundle, RealMouse, WindowGates


def mouse(down, x=10, y=10):
    return dict(type='mouse', button='left', down=down, x=x, y=y, delay=0)


def key(name, down=True, **more):
    return dict(type='key', key=name, down=down, delay=0, **more)


class Gate(unittest.TestCase):
    def test_a_better_priority_never_enters_a_turn_in_use(self):
        gate, cancel, seen = InputGate(), threading.Event(), []

        def other():
            with gate.turn(cancel, priority=1):
                seen.append(time.monotonic())
        with gate.turn(cancel, priority=5):
            thread = threading.Thread(target=other)
            thread.start()
            time.sleep(.15)
            self.assertFalse(seen)
        thread.join(2)
        self.assertEqual(len(seen), 1)

    def test_a_round_takes_a_new_place_also_for_what_comes_after(self):
        gate, cancel, owner = InputGate(), threading.Event(), object()
        with gate.bundle(cancel, 5, owner):
            first = gate.started[id(owner)]
            gate.waiters.append((9., 99, time.monotonic()))      # someone waits
            gate.boundary(cancel, 5, owner)
            self.assertNotEqual(gate.started[id(owner)], first)


class Node:
    """The least of a runner a lane needs."""
    def __init__(self, gates):
        self.input_gate, self.manual = gates, True
        self.cancel, self.lane, self.lane_depth, self.yielded = threading.Event(), None, 0, False
        self.gesture_held = set()

    def gate_priority(self):
        return 5
    enter_window = core.Runner.enter_window


class Lanes(unittest.TestCase):
    def test_two_windows_at_once_one_window_in_turn(self):
        gates = WindowGates()
        a, b, c = Node(gates), Node(gates), Node(gates)
        a.enter_window(1), b.enter_window(2), c.enter_window(1)
        done = []

        def same_window():
            with LaneBundle(c):
                done.append('c')
        with LaneBundle(a):
            with LaneBundle(b):                  # another window: does not wait
                thread = threading.Thread(target=same_window)
                thread.start()
                time.sleep(.1)
                self.assertEqual(done, [])
        thread.join(2)
        self.assertEqual(done, ['c'])

    def test_going_to_another_window_lets_the_first_one_go(self):
        gates = WindowGates()
        a = Node(gates)
        a.enter_window(1)
        with LaneBundle(a):
            first = a.lane
            a.enter_window(2)
            self.assertIsNone(first.owner)
            self.assertIs(a.lane.owner, a)
        self.assertIsNone(a.lane.owner)


class Lent(unittest.TestCase):
    """12-27 (user): one node drags while another one clicks."""

    def setUp(self):
        class Real:
            made = []

            def __init__(self):
                self.mouse, self.let_go = node_mouse._Pointer(), 0
                self.mouse.position = (500, 500)
                Real.made.append(self)

            def release(self):
                self.let_go += 1
        self.Real = Real
        patch = mock.patch('desktop.Input', Real)
        patch.start()
        self.addCleanup(patch.stop)
        self.waited = []
        for name, value in (('input_gate.wait_for_hand', self.waited.append), ('front_window.give_back', lambda *a: self.waited.append(a))):
            patch = mock.patch(name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def node(self, gates):
        n = Node(gates)
        n.input = node_mouse.NodeMouse()
        n.input.field = 77
        return n

    def test_the_real_mouse_is_given_back(self):
        a = self.node(WindowGates())
        own = a.input
        with RealMouse(a):
            self.assertFalse(a.manual)
            self.assertTrue(a.borrowed)
            self.assertIs(a.input.stop, a.cancel)
            a.input.mouse.position = (90, 20)
        real = self.Real.made[0]
        self.assertEqual((a.manual, a.borrowed, a.input, real.let_go, real.mouse.position), (True, False, own, 1, (500, 500)))
        self.assertEqual((own.mouse.position, own.field), ((90, 20), None))          # no text to a field that may have lost the keys
        with self.assertRaises(Halt):
            with RealMouse(a):
                a.input.mouse.position = (70, 20)
                raise Halt()
        self.assertEqual((a.manual, a.input, self.Real.made[1].let_go), (True, own, 1))
        with RealMouse(self.node(a.input_gate)):                                       # free again for the next one
            pass

    def test_all_checks_of_a_drag_come_after_the_wait_for_the_hand(self):
        order = []
        r = core.Runner(core.project(), mock.Mock())
        r.manual, r.input = True, node_mouse.NodeMouse()
        r.check_first = lambda: order.append(('checked', r.manual, len(self.waited)))
        r._send_input = lambda *a, **k: order.append(('sent', r.manual))
        r.send_input('drag', 1, 2, 3, 4, .1)
        self.assertEqual(order, [('checked', False, 1), ('sent', False)])

    def test_one_drags_the_others_click_on(self):
        gates = WindowGates()
        a, b, c = (self.node(gates) for _ in range(3))
        a.enter_window(1), b.enter_window(2), c.enter_window(3)
        order = []

        def second():
            with LaneBundle(c), RealMouse(c):
                order.append('c drags')
        with LaneBundle(a), RealMouse(a):
            thread = threading.Thread(target=second)
            thread.start()
            with LaneBundle(b):                          # another window: does not wait for the drag
                order.append('b clicks')
            time.sleep(.1)
            order.append('a dragged')
        thread.join(2)
        self.assertEqual(order, ['b clicks', 'a dragged', 'c drags'])                  # one real mouse: two drags take turns

    def test_with_the_real_mouse_it_gives_no_window_away(self):
        a = self.node(WindowGates())
        a.enter_window(1)
        a.may_yield = a.yield_ok = True
        a.pressed, a.gate = [], lambda: a.lane
        with LaneBundle(a):
            a.lane.waiters.append((5., 9, time.monotonic()))
            with RealMouse(a):
                core.Runner.give_way(a)
                self.assertFalse(a.yielded)
            a.lane.waiters.clear()


class WhatItCanDo(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(node_mouse.plan_key(['enter']), ('named', 'enter'))
        self.assertEqual(node_mouse.plan_key(['a']), ('char', 'a'))
        self.assertEqual(node_mouse.plan_key(['ctrl_l', 'v'])[0], 'edit')
        for names in (['ctrl', 's'], ['alt', 'f4'], ['f10'], ['ctrl', 'shift', 'a']):
            self.assertIsNone(node_mouse.plan_key(names), names)

    def test_a_path_is_played_whole_or_not_at_all(self):
        node_mouse.check_path([mouse(True), mouse(False, 12, 11)])
        for events in ([mouse(True), dict(type='move', x=90, y=10, delay=0), mouse(False, 90, 10)],
                       [mouse(True), dict(type='move', x=90, y=10, delay=0), mouse(False)],
                       [key('a', korean_mode=True)], [key('ctrl_l'), key('s')]):
            with self.assertRaises(DirectInputUnavailable):
                node_mouse.check_path(events)

    def test_the_first_step_that_cannot_be_done_is_named(self):
        drag = dict(core.step('drag'), id='d')
        path = [mouse(True), dict(type='move', x=90, y=10, delay=0), mouse(False, 90, 10)]
        alone, typed = dict(core.step('record'), id='r', events=path), dict(core.step('record'), id='t', events=[*path, key('a'), key('a', False)])
        self.assertIsNone(node_mouse.first_impossible([core.step('point'), drag, alone]))      # 12-27: with the real mouse, lent
        self.assertEqual(node_mouse.first_impossible([drag, typed])[0], 't')                  # keys would go to the user's window
        self.assertIsNone(node_mouse.first_impossible([dict(typed, enabled=False), core.step('point')]))

    def test_text_needs_a_field_of_its_own(self):
        with self.assertRaises(DirectInputUnavailable):
            node_mouse.NodeMouse().key_target(text=True)


class Repeats(unittest.TestCase):
    def runner(self, steps):
        p = core.project()
        p['steps'] = steps
        return core.Runner(p, lambda *_: None, capture=lambda roi: None, output=lambda *_: None)

    def test_every_round_has_its_retries(self):
        s = dict(core.step('key'), key='f5', failure='retry', fail_retries=1)
        r = self.runner([s])
        r.step_sent = False
        for _ in range(2):
            self.assertEqual(r.on_failure(s, [s], 'x'), 0)
            with self.assertRaises(RuntimeError):
                r.on_failure(s, [s], 'x')

    def test_a_failed_search_leaves_no_older_place_to_click(self):
        s = dict(core.step('find'), failure='skip')
        r = self.runner([])
        r.results[s['id']] = (s, dict(found=True, point=(1, 1)))
        with mock.patch.object(r, 'wait_image', side_effect=RuntimeError('못 찾음')):
            r.execute([s])
        self.assertNotIn(s['id'], r.results)


class Settings(unittest.TestCase):
    def test_the_mouse_choice_is_kept_and_checked(self):
        self.assertEqual(settings._clean({})['mouse_mode'], 'auto')
        self.assertEqual(settings._clean(dict(mouse_mode='manual'))['mouse_mode'], 'manual')
        self.assertEqual(settings._clean(dict(mouse_mode=3))['mouse_mode'], 'auto')


if __name__ == '__main__':
    unittest.main()
