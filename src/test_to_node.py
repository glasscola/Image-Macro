"""'만들어 둔 매크로 넣기' (12-27): a macro becomes a node or steps of one, or the user is told why not."""
import copy
import unittest

import core
import key_node
import editor_model as em
import to_node
from app import App
from test_key_node import PLACE, key


def picture(uid='p', **values):
    s = core.step('image')
    s.update(dict(image=uid, image_action='actions', wait_forever=True, window=dict(title='창', cls='c', exe='e')), **values)
    return s


def click(source):
    return dict(core.step('click'), source=source['id'], image_action='actions')


class Window:
    """What to_node needs of the program; no window is opened. Work 0 is the macro, work 1 the nodes."""
    default_scope = App.default_scope
    address, at_address = App.address, App.at_address
    making = None

    def __init__(self, steps, kind='image', nodes=()):
        self.project = dict(core.project(), first_tab_name='내 매크로', steps=list(steps), tabs=[dict(id='n', name='노드', steps=list(nodes), board=True)])
        self.kind, self.active_tab, self.told, self.asked, self.shown = kind, 1, [], 0, None

    nodes = property(lambda self: self.project['tabs'][0]['steps'])
    tab_options = property(lambda self: self.project['tabs'][0])
    refuse = say = lambda self, text, *_: self.told.append(text)
    work_kind = lambda self, i=1: 'nodes' if i else self.kind
    caption = lambda self, s: (s['name'], '')
    reveal = lambda self, uid: setattr(self, 'shown', uid)

    def edit(self, fn, select=None):
        return fn() is None

    def pick_key_place(self, fn):
        self.asked += 1
        fn(dict(PLACE))

    def as_node(self):
        to_node.as_node(self, 0, (self.nodes, len(self.nodes)))


class ToNode(unittest.TestCase):
    def test_pictures_become_one_node_with_the_rest_inside(self):
        first = picture()
        app = Window([dict(core.step('delay'), enabled=False), first, click(first), core.step('delay'), picture('q')], nodes=[picture('old')])
        before = copy.deepcopy(app.project['steps'])
        self.assertEqual(to_node.works(app), [(0, '내 매크로')])
        app.as_node()
        self.assertEqual(app.project['steps'], before)              # the macro itself stays
        old, node = app.nodes
        self.assertEqual((old['image'], app.shown), ('old', node['id']))
        self.assertEqual([s['kind'] for s in node['children']], ['click', 'delay', 'image'])
        self.assertEqual(node['children'][0]['source'], node['id'])
        self.assertFalse({s['id'] for s in core.walk([node])} & {s['id'] for s in core.walk(before)})
        self.assertTrue(node['window_scope'] and node['children'][2]['window_scope'])   # a node looks after its own window
        app.project['images'] = {u: {} for u in ('p', 'q', 'old')}
        self.assertEqual(em.problems(app.project), set())

    def test_steps_go_into_a_node_at_their_place(self):
        node = picture('old', children=[key('a'), key('b')])
        first = picture()
        app = Window([first, click(first), core.step('delay')], nodes=[node])
        to_node.into_node(app, 0, (node['children'], 1), node)
        self.assertEqual([s['kind'] for s in node['children']], ['key', 'image', 'click', 'delay', 'key'])
        self.assertEqual(node['children'][2]['source'], node['children'][1]['id'])
        self.assertIn('그대로', app.told[-1])

    def test_keys_ask_for_the_window_once(self):
        record = dict(core.step('record'), events=[dict(type='key', key='a', down=d, delay=0) for d in (True, False)])
        record['events'][0]['target'] = dict(PLACE)
        app = Window([key('q'), record], 'keys')
        app.as_node()
        node, = app.nodes
        self.assertEqual((app.asked, node['keys_to'], len(node['children'])), (1, PLACE, 2))
        self.assertNotIn('target', node['children'][1]['events'][0])
        self.assertIn('target', record['events'][0])
        self.assertEqual(em.problems(app.project), set())
        to_node.into_node(app, 0, (node['children'], 0), node)
        self.assertEqual(len(node['children']), 4)
        self.assertEqual(em.problems(app.project), set())

    def test_what_does_not_fit_is_said_and_nothing_is_made(self):
        first, other = picture(), core.step('delay')
        for steps, kind, words in (
                ([core.step('delay'), picture()], 'image', '이미지로 시작'),
                ([picture(repeat_while_visible=True), core.step('delay')], 'image', '보이는 동안 반복'),
                ([picture(otherwise=[core.step('delay')]), core.step('delay')], 'image', '없을 때'),
                ([dict(first, failure='goto', fail_target=other['id']), other], 'image', '다른 단계로')):
            app = Window(steps, kind)
            app.as_node()
            self.assertIn(words, app.told[-1])
            self.assertEqual((app.nodes, app.asked), ([], 0))
        keys = dict(core.step('loop'), keys_to=dict(PLACE), keys_gap=.1, children=[])
        app = Window([picture()], nodes=[keys])
        to_node.into_node(app, 0, (keys['children'], 0), keys)
        self.assertEqual((keys['children'], len(app.told)), ([], 1))

    def test_a_macro_with_the_mouse_or_keys_for_two_windows(self):
        """12-27: a node as well. The window is asked for only when a key would come before any click."""
        two = [dict(core.step('record'), events=[dict(type='key', key='a', down=True, delay=0, target=dict(PLACE, handle=h))]) for h in (1, 2)]
        for steps, asked in (([core.step('point'), key()], 0), ([key(), core.step('point')], 1), (two, 1)):
            app = Window(steps, 'keys')
            app.as_node()
            self.assertEqual((len(app.nodes), app.asked, app.nodes[0]['with_mouse']), (1, asked, True))
            self.assertEqual(key_node.wrong(app.nodes[0]), '')
        self.assertEqual([e['target']['handle'] for s in app.nodes[0]['children'] for e in s['events']], [1, 2])     # each key keeps its window

    def test_a_jump_between_steps_that_stay_together(self):
        b = core.step('delay')
        a = dict(core.step('delay'), failure='goto', fail_target=b['id'])
        node = to_node.image_node([picture(), a, b])
        self.assertEqual(node['children'][0]['fail_target'], node['children'][1]['id'])


if __name__ == '__main__':
    unittest.main()
