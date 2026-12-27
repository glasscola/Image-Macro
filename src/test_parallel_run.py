import threading
import unittest

from PIL import Image

import core
from parallel_run import ParallelRun


class ParallelRunTests(unittest.TestCase):
    def test_recorded_chord_keeps_input_until_key_release_and_other_tab_completes(self):
        project = core.project()
        record = core.step('record')
        record['events'] = [
            dict(type='key', key='ctrl', down=True, delay=0),
            dict(type='key', key='c', down=True, delay=.01),
            dict(type='key', key='c', down=False, delay=0),
            dict(type='key', key='ctrl', down=False, delay=0),
        ]
        other = core.step('key')
        other['key'] = 'x'
        project['steps'] = [record]
        project['tabs'] = [dict(name='Other', steps=[other])]
        pressed = threading.Event()
        attempting = threading.Event()
        actions = []

        def output(kind, *args):
            if kind == 'event':
                event = args[0]
                actions.append((event['key'], event['down']))
                if event['key'] == 'ctrl' and event['down']:
                    pressed.set()
                    if not attempting.wait(2):
                        raise AssertionError('second workflow did not reach its input')
            else:
                actions.append(args[0])

        def emit(kind, payload):
            if kind == 'tab_event' and payload == (1, 'active', other['id']):
                if not pressed.wait(2):
                    raise AssertionError('first workflow did not begin its chord')
                attempting.set()

        parallel = ParallelRun(project, [0, 1], emit, editor_at=None,
                               capture=lambda _: Image.new('RGB',(100,100)), output=output)
        parallel.run()
        self.assertEqual(actions, [('ctrl',True),('c',True),('c',False),('ctrl',False),'x'])
        self.assertEqual(parallel.states, {0:'완료',1:'완료'})


def _card(keys, image='pic', gap=0.):
    """An image card whose actions are keys (a delay between them)."""
    card = dict(core.step('image'), image=image, image_action='actions', timeout=2.)
    children = []
    for n, key in enumerate(keys):
        if n and gap:
            children.append(dict(core.step('delay'), seconds=gap))
        children.append(dict(core.step('key'), key=key))
    card['children'] = children
    return card


class InputBundleTests(unittest.TestCase):
    """12-22 (P0): one card's actions are one turn among tabs. Before, the
    turn was one input long: tab B's keys landed between tab A's keys."""

    def run_tabs(self, tabs, slow=None):
        project = core.project()
        picture = Image.new('RGB', (24, 16), 'white')
        picture.paste(Image.new('RGB', (8, 8), 'red'), (4, 4))
        project['images']['pic'] = dict(name='pic', data=core.encode_image(picture))
        screen = Image.new('RGB', (120, 80), 'black')
        screen.paste(picture, (40, 30))
        project['steps'] = tabs[0]
        project['tabs'] = [dict(name=f'T{n}', steps=steps) for n, steps in enumerate(tabs[1:], 1)]
        sent, lock = [], threading.Lock()

        def output(kind, *args):
            if kind == 'key':
                with lock:
                    sent.append(args[0])
                if slow and args[0] in slow:
                    threading.Event().wait(slow[args[0]])

        parallel = ParallelRun(project, list(range(len(tabs))), lambda *_: None, editor_at=None,
                               capture=lambda _: screen.copy(), output=output)
        parallel.run()
        self.assertEqual(set(parallel.states.values()), {'완료'}, parallel.states)
        return sent

    def test_a_card_finishes_before_another_tab_sends(self):
        for gap in (0., .05):
            with self.subTest(gap=gap):
                a = ['a1', 'a2', 'a3', 'a4']
                b = ['b1', 'b2', 'b3']
                c = ['c1', 'c2']
                sent = self.run_tabs([[_card(a, gap=gap)], [_card(b, gap=gap)], [_card(c, gap=gap)]],
                                     slow={'a1': .15, 'b1': .15, 'c1': .15})
                self.assertEqual(sorted(sent), sorted(a + b + c))
                runs = [k[0] for n, k in enumerate(sent) if n == 0 or k[0] != sent[n - 1][0]]
                self.assertEqual(sorted(runs), ['a', 'b', 'c'], sent)   # each card in one piece

    def test_a_repeat_group_lets_a_waiting_tab_go_between_rounds_only(self):
        loop = dict(core.step('loop'), count=3)
        loop['children'] = [dict(core.step('key'), key='r1'), dict(core.step('key'), key='r2')]
        card = dict(core.step('image'), image='pic', image_action='actions', timeout=2., children=[loop])
        sent = self.run_tabs([[card], [_card(['b1', 'b2'])]], slow={'r1': .1})
        self.assertEqual(sent.count('r1'), 3)
        for n, key in enumerate(sent):
            if key == 'r1':
                self.assertEqual(sent[n + 1], 'r2', sent)       # never inside a round
        self.assertEqual(sent.index('b2'), sent.index('b1') + 1, sent)
