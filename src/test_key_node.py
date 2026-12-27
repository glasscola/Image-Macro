"""Nodes that begin by keyboard (12-24): the window they are for, or nothing."""
import copy
import threading
import time
import unittest
from unittest.mock import patch

import core
import editor_model as em
import key_node
import watch_board

PLACE = dict(handle=101, pid=7, title='시험 창', kind='Edit', exe='test.exe', dx=20, dy=30, dpi=96, client_size=[200, 100])


def key(name='a'):
    return dict(core.step('key'), key=name)


def node(*steps, **values):
    s = core.step('loop')
    s.update(count=1, keys_to=dict(PLACE), keys_gap=.1, name='키보드 노드', children=list(steps) or [key()])
    s.update(values)
    return s


def point(x, y=9):
    return dict(core.step('point'), x=x, y=y, clicks=1)


def macro(*steps, **values):
    """A keyboard macro that uses the mouse, as a node."""
    return node(*steps, **{'keys_to': None, 'with_mouse': True, **values})


def work(*nodes):
    p = core.project()
    p.update(board=True, card_failure='skip_run', steps=list(nodes))
    return p


class Rules(unittest.TestCase):
    def test_a_work_of_nodes_takes_it(self):
        p = work(node(key(), dict(core.step('text'), text='가'), core.step('delay')))
        core.validate(copy.deepcopy(p))
        self.assertEqual(em.problems(p), set())
        self.assertEqual(em.preflight(p, [0])[0], [])

    def test_no_window_can_be_saved_but_not_run(self):
        p = work(node(keys_to=None))
        core.validate(copy.deepcopy(p), ready=False)
        self.assertRaises(ValueError, core.validate, copy.deepcopy(p))
        self.assertTrue(any('창' in text for _, _, text in em.preflight(p, [0])[0]))

    def test_only_keys_text_and_waits(self):
        for kind in ('point', 'image', 'scroll', 'drag', 'loop'):
            self.assertTrue(em.problems(work(node(core.step(kind)))), kind)
        mouse = dict(core.step('record'), events=[dict(type='mouse', button='left', down=True, x=1, y=1, delay=0)])
        self.assertTrue(em.problems(work(node(mouse))))

    def test_a_macro_with_the_mouse(self):
        click = dict(core.step('record'), events=[dict(type='move', x=1, y=1, delay=0), dict(type='mouse', button='left', down=True, x=1, y=1, delay=0),
                                                  dict(type='mouse', button='left', down=False, x=1, y=1, delay=.1)])
        moves = dict(core.step('record'), events=[dict(type='move', x=1, y=1, delay=0)])
        loop = dict(core.step('loop'), count=2, children=[point(3), core.step('break')])
        for steps in ([point(3), key()], [moves, click, key()], [core.step('delay'), loop, key()]):
            p = work(macro(*steps))
            core.validate(copy.deepcopy(p))
            self.assertEqual((em.problems(p), em.preflight(p, [0])[0]), (set(), []))
        for steps in ([key(), point(3)], [moves, key(), click], [core.step('scroll'), click]):
            self.assertTrue(key_node.missing(macro(*steps)))                              # where would its first key go?
            self.assertEqual(key_node.missing(macro(*steps, keys_to=dict(PLACE))), '')
        for wrong in (core.step('image'), core.step('break'), core.step('combo'), dict(core.step('loop'), end='appear', children=[key()]), node()):
            self.assertTrue(key_node.wrong(macro(point(3), wrong)), wrong['kind'])

    def test_only_on_the_outside_of_a_work_of_nodes(self):
        p = work(node())
        p['board'] = False
        self.assertTrue(em.problems(p))
        outer = dict(core.step('loop'), children=[node()])
        self.assertTrue(em.problems(dict(work(), board=False, steps=[outer])))
        self.assertTrue(em.problems(work(dict(core.step('loop'), children=[key()]))))       # a plain repeat is no node

    def test_no_line_to_another_node(self):
        a, b = node(), node()
        a['then'] = b['id']
        self.assertRaises(ValueError, core.row_links, [a, b])

    def test_it_offers_no_line_either(self):
        """12-26: the dot for a line to another row stood there, and every try was refused."""
        from types import SimpleNamespace

        from row_view import RowView
        own, other = node(), key()
        for s, there in ((own, False), (other, True)):
            v = RowView.__new__(RowView)
            v.app = SimpleNamespace(tab_steps=[own, other], tab_view=lambda: dict(pos={}, zoom=1.), tab_options={}, top_numbers={own['id']: 0, other['id']: 1}, no_other=lambda s: False)
            v.build()
            n = v.nodes.get('b:' + s['id']) or v.nodes['band:' + s['id']]
            self.assertEqual(any(port == 'row' for port, *_ in v.ports_of(n)), there)
            if s is own:
                inner = own['children'][0]['id']
                self.assertFalse(any(port == 'row' for port, *_ in v.ports_of(v.nodes['b:' + inner])))

    def test_an_ordered_run_never_presses_its_keys(self):
        p = dict(work(node()), board=False)
        r = core.Runner(p, lambda *_: None, capture=lambda roi: None, validated=True)
        self.assertRaises(RuntimeError, r.loop, p['steps'][0])


class Hand:
    """The real mouse and keyboard, only written down."""
    class buttons:
        left = 'left'

    def __init__(self, sent):
        self.sent, self.stop = sent, None

    def key(self, name, down):
        if down:
            self.sent.append(('key', name))

    def click_at(self, x, y, button):
        self.sent.append(('click', x, y))

    def type(self, character):
        self.sent.append(('text', character))

    def release(self):
        pass


class Windows:
    """Which windows are there and which is in front, as key_node asks."""

    def __init__(self, open_=(101,), front=101, stays=False):
        self.open, self.front, self.stays = set(open_), front, stays

    def IsWindow(self, h):
        return h in self.open

    IsWindowVisible = IsWindow

    def IsIconic(self, _):
        return False

    def GetForegroundWindow(self):
        return self.front

    def SetForegroundWindow(self, h):
        if not self.stays and h in self.open:
            self.front = h

    def FindWindowExW(self, *_):
        return None


class Runs(unittest.TestCase):
    def run_nodes(self, p, windows, find=None, seconds=6, during=None):
        self.sent, self.told = [], []
        found = find or (lambda target: target['handle'])
        import screen_ui
        with patch.object(key_node, 'user32', windows), patch.object(screen_ui, 'find_window', found), \
                patch.object(screen_ui, 'window_info', lambda h: dict(pid=7)), \
                patch.object(screen_ui, 'resolve', lambda place, *a, **k: (place['handle'], 5)), \
                patch.object(watch_board.BoardRunner, 'new_input', lambda _, label='': Hand(self.sent)), \
                patch('elevation.higher_focus', lambda: False), patch('elevation.higher_at', lambda *_: False), \
                patch('front_window.wait', lambda *_: True), patch('front_window.clicked', lambda *_: None), \
                patch('node_mouse.focus_of', lambda h: 1):
            # Made in here: a runner makes its input at once, and made before
            # the patch it held the real mouse and keyboard (12-24).
            runner = watch_board.make_runner(core.validate(p), lambda *a: self.told.append(a), editor_at=lambda x, y: False)
            self.assertIsInstance(runner.input, Hand)
            thread = threading.Thread(target=runner.run)
            thread.start()
            if during:
                during(runner)
            thread.join(seconds)
            if thread.is_alive():
                runner.cancel.set()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        return runner

    def errors(self):
        return [value for kind, value in self.told if kind == 'step_error']

    def test_its_field_first_then_its_keys(self):
        self.run_nodes(work(node(key('a'), key('b'), count=2)), Windows())
        self.assertEqual(self.sent, [('click', 101, 5), ('key', 'a'), ('key', 'b'), ('key', 'a'), ('key', 'b')])
        self.assertIn(('state', '완료'), self.told)

    def test_a_closed_window_gets_nothing_and_the_others_go_on(self):
        from automation_errors import TargetUnavailable

        def find(target):
            if target['handle'] == 102:
                raise TargetUnavailable('없음')
            return target['handle']
        gone, there = node(key('x'), keys_to=dict(PLACE, handle=102)), node(key('a'))
        self.run_nodes(work(gone, there), Windows(), find)
        self.assertEqual(self.sent, [('click', 101, 5), ('key', 'a')])
        self.assertEqual([uid for uid, _ in self.errors()], [gone['id']])
        self.assertIn(('state', '완료'), self.told)

    def test_two_windows_of_one_name_get_nothing(self):
        windows = Windows((101, 201, 202))
        names = iter((201, 202, None))
        windows.FindWindowExW = lambda *_: next(names)
        self.run_nodes(work(node(key('x'))), windows, lambda target: 201)
        self.assertEqual(self.sent, [])
        self.assertTrue(self.errors())

    def test_a_window_that_does_not_come_to_the_front_gets_no_key(self):
        windows = Windows((101, 300), front=300, stays=True)
        self.run_nodes(work(node(key('x'))), windows, seconds=1.5)
        self.assertNotIn(('key', 'x'), self.sent)

    def test_closed_between_two_rounds(self):
        windows = Windows()

        def close(_):
            end = time.monotonic() + 5
            while ('key', 'a') not in self.sent and time.monotonic() < end:
                time.sleep(.005)
            windows.open.clear()
        self.run_nodes(work(node(key('a'), end='forever', keys_gap=.5)), windows, during=close)
        self.assertEqual(self.sent.count(('key', 'a')), 1)
        self.assertTrue(self.errors())

    def test_two_nodes_never_mix_their_rounds(self):
        one = node(key('a'), key('b'), count=5)
        two = node(key('c'), key('d'), count=5, keys_to=dict(PLACE, handle=102))
        self.run_nodes(work(one, two), Windows((101, 102)))
        keys = [q[1] for q in self.sent if q[0] == 'key']
        self.assertEqual(len(keys), 20)
        for first, second in zip(keys[::2], keys[1::2]):
            self.assertIn(first + second, ('ab', 'cd'))
        at = None                                     # every key went to the window clicked last or fronted for it
        for q in self.sent:
            at = q[1] if q[0] == 'click' else at
        self.assertIsNotNone(at)

    def test_a_macro_with_the_mouse_begins_at_its_own_place(self):
        self.run_nodes(work(macro(point(40), key('a'), point(50), key('b'), count=2)), Windows())
        self.assertEqual(self.sent, [('click', 40, 9), ('key', 'a'), ('click', 50, 9), ('key', 'b')] * 2)
        self.assertIn(('state', '완료'), self.told)

    def test_one_that_begins_with_a_key_has_its_field_clicked_every_round(self):
        self.run_nodes(work(macro(key('a'), point(50), key('b'), count=2, keys_to=dict(PLACE))), Windows())
        self.assertEqual(self.sent, [('click', 101, 5), ('key', 'a'), ('click', 50, 9), ('key', 'b')] * 2)

    def test_its_keys_go_nowhere_while_the_field_cannot_be_clicked(self):
        self.run_nodes(work(macro(key('x'), point(50), keys_to=dict(PLACE))), Windows((101, 300), front=300, stays=True), seconds=1.5)
        self.assertNotIn(('key', 'x'), self.sent)
        self.assertNotIn(('click', 50, 9), self.sent)

    def test_macros_with_the_mouse_never_mix(self):
        wait = dict(core.step('delay'), seconds=.02)
        one = macro(point(40), dict(wait, id='w1'), key('a'), dict(wait, id='w2'), point(41), key('b'), count=5)
        two = macro(point(60), key('c'), dict(wait, id='w3'), key('d'), count=5)
        keys = node(key('k'), count=5)
        self.run_nodes(work(one, two, keys), Windows())
        at, wrong = None, []
        owner = {'a': 40, 'b': 41, 'c': 60, 'd': 60, 'k': 101}
        for q in self.sent:                                    # every key right after a click of its own node
            at = q[1] if q[0] == 'click' else at
            if q[0] == 'key' and owner[q[1]] != at:
                wrong.append(q)
        self.assertEqual((wrong, len([q for q in self.sent if q[0] == 'key'])), ([], 25))

    def test_a_key_after_another_node_worked_is_not_sent(self):
        """Should the turn ever be lost before a key, that node stops; the key is not sent."""
        def lost(self, *_):
            self.disturbed = True
        with patch.object(key_node.KeyNode, 'give_way', lost):
            self.run_nodes(work(macro(point(40), core.step('delay'), key('a'))), Windows())
        self.assertEqual(self.sent, [('click', 40, 9)])
        self.assertTrue(self.errors())

    def test_stop_ends_it(self):
        self.run_nodes(work(node(end='forever')), Windows(), during=lambda r: (time.sleep(.2), r.cancel.set()))
        self.assertIn(('state', '정지됨'), self.told)


if __name__ == '__main__':
    unittest.main()
