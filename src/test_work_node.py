"""What is made in a keyboard or image macro is a node of the 노드 매크로 at once, and goes with it (12-27)."""
import gc
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import core
import key_node
import node_make
import work_node
from test_key_node import key
from test_to_node import click, picture


class WorkNode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = os.environ.get('IMAGEMACRO_SETTINGS_DIR')
        os.environ['IMAGEMACRO_SETTINGS_DIR'] = tempfile.mkdtemp(prefix='im-test-')
        from app import App
        cls.app = App()
        cls.app.geometry('1200x760')
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.making, cls.app.dirty = None, False
        cls.app.destroy()
        cls.app = None
        gc.collect()
        os.environ.pop('IMAGEMACRO_SETTINGS_DIR')
        if cls.before:
            os.environ['IMAGEMACRO_SETTINGS_DIR'] = cls.before

    def begin(self, kind):
        a = self.app
        a.making, a.dirty = None, False
        a.new()
        a.start_empty(kind)
        a.update()

    def put(self, step, at=None):
        self.app.insert(step, at)
        self.app.update()
        return step

    def captured(self, color='navy', **values):
        """As capture_page.apply puts one in."""
        a, made = self.app, []

        def fn():
            s = picture(a.asset(Image.new('RGB', (40, 20), color), color), **values)
            a.tab_steps.append(s)
            made.append(s['id'])
        self.assertTrue(a.edit(fn, lambda _: made))
        a.update()
        return made[0]

    def nodes(self):
        p = self.app.project
        return next((t['steps'] for t in (p, *p.get('tabs', [])) if t.get('board')), None)

    def to(self, kind):
        self.app.open_work(kind)
        self.app.update()

    def kinds(self, steps):
        return [(s['kind'], self.kinds(s['children'])) if s['children'] else s['kind'] for s in steps]

    def test_a_captured_picture_is_a_node_and_the_nodes_are_shown(self):
        a = self.app
        self.begin('image')
        uid = self.captured()
        self.assertEqual(self.kinds(self.nodes()), ['image'])
        self.assertEqual(a.work_kind(), 'nodes')                                     # it goes over there
        self.assertEqual(a.selected, {self.nodes()[0]['id']})
        self.assertIn('노드로 만들었어요', a.status.cget('text'))
        self.assertEqual([s['id'] for s in a.project['steps']], [uid])               # and stays where it was made
        a.undo()
        self.assertEqual((a.project['steps'], self.nodes()), ([], None))             # one undo for both
        a.redo()
        self.assertEqual(len(self.nodes()), 1)

    def test_the_next_picture_follows_in_the_same_node(self):
        self.begin('image')
        self.captured()
        self.to('image')
        self.captured('red')
        self.assertEqual(self.kinds(self.nodes()), [('image', ['image'])])
        self.assertEqual(self.app.selected, {self.nodes()[0]['children'][0]['id']})

    def test_a_picture_repeated_is_a_node_too(self):
        """'다음' again and again until '완료' (12-27: 'cannot be a node')."""
        a = self.app
        self.begin('image')
        uid = self.captured()
        self.to('image')
        a.select([uid])
        a.wrap_repeat()
        a.update()
        self.assertNotIn('못했어요', a.status.cget('text'))
        node, loop = self.nodes()[0], a.project['steps'][0]
        self.assertEqual(self.kinds([node]), [('image', [('loop', ['image'])])])
        self.assertEqual((node['image'], node['image_action']), (loop['children'][0]['image'], 'actions'))
        core.validate(a.project)
        a.edit(lambda: loop.update(count=7))
        self.assertEqual(self.nodes()[0]['children'][0]['count'], 7)                  # and still goes along
        self.assertEqual(self.nodes()[0]['id'], node['id'])

    def test_changed_and_removed_together(self):
        a = self.app
        self.begin('image')
        uid = self.captured()
        node = self.nodes()[0]['id']
        self.to('image')
        a.change(a.step_of(uid)[1], threshold=.95)
        first = a.step_of(uid)[1]
        a.insert(dict(click(first), id='hit'), (first['children'], 0))
        a.update()
        made = self.nodes()[0]
        self.assertEqual((made['id'], made['threshold']), (node, .95))
        self.assertEqual((made['children'][0]['kind'], made['children'][0]['source']), ('click', node))
        a.remove_steps({uid})
        a.update()
        self.assertEqual((a.project['steps'], self.nodes()), ([], []))

    def test_keys_are_one_node_and_the_screen_stays(self):
        a = self.app
        self.begin('keys')
        for k in 'abc':
            self.put(dict(key(k), id=k))
        self.assertEqual(a.work_kind(), 'keys')
        self.assertEqual(self.kinds(self.nodes()), [('loop', ['key'] * 3)])
        self.assertEqual(len({s['box'] for s in self.nodes()[0]['children']}), 1)     # one box
        self.assertIsNone(self.nodes()[0]['keys_to'])
        self.assertIn('키를 받을 창', a.status.cget('text'))
        a.remove_steps({'b'})
        self.assertEqual(len(self.nodes()[0]['children']), 2)
        a.remove_steps({'a', 'c'})
        a.update()
        self.assertEqual(self.nodes(), [])
        self.assertIn('함께 지웠어요', a.status.cget('text'))

    def test_keys_and_pictures_are_two_nodes(self):
        self.begin('keys')
        self.put(dict(key('a'), id='a'))
        self.to('image')
        self.captured()
        self.assertEqual(self.kinds(self.nodes()), [('loop', ['key']), 'image'])

    def test_what_was_done_in_the_node_stays(self):
        a = self.app
        self.begin('image')
        uid = self.captured()
        first = self.nodes()[0]
        a.insert(dict(key('n'), id='n'), (first['children'], 0))                      # put in in the node view
        self.to('image')
        a.change(a.step_of(uid)[1], threshold=.9)
        self.captured('red')
        made = self.nodes()[0]
        self.assertEqual((self.kinds([made]), made['threshold']), ([('image', ['key', 'image'])], .9))
        self.to('image')
        a.remove_steps({s['id'] for s in a.project['steps']})
        self.assertEqual(self.kinds(self.nodes()), [('image', ['key', 'image'])])     # not thrown away with the macro
        self.assertNotIn('made_from', self.nodes()[0])

    def test_the_window_chosen_for_the_keys_is_kept(self):
        from test_key_node import PLACE
        a = self.app
        self.begin('keys')
        self.put(dict(key('a'), id='a'))
        self.to('nodes')
        a.change(self.nodes()[0], keys_to=dict(PLACE))
        self.to('keys')
        self.put(dict(key('b'), id='b'))
        self.assertEqual((self.nodes()[0]['keys_to'], len(self.nodes()[0]['children'])), (dict(PLACE), 2))

    def test_a_macro_with_the_mouse_is_a_node_too(self):
        a = self.app
        self.begin('keys')
        self.put(dict(core.step('point'), id='p'))
        self.put(dict(key('a'), id='a'))
        made = self.nodes()[0]
        self.assertEqual((self.kinds([made]), made['with_mouse'], key_node.missing(made)), ([('loop', ['point', 'key'])], True, ''))
        self.assertEqual(len({s['box'] for s in made['children']}), 1)                # one box
        self.assertEqual(a.work_kind(), 'keys')
        a.remove_steps({'p'})
        self.assertNotIn('with_mouse', self.nodes()[0])                               # only keys now: they need a window
        self.assertTrue(key_node.missing(self.nodes()[0]))
        a.undo()
        self.assertEqual(self.kinds(self.nodes()), [('loop', ['point', 'key'])])

    def test_the_mouse_added_to_a_node_changed_over_there(self):
        a = self.app
        self.begin('keys')
        self.put(dict(key('a'), id='a'))
        a.insert(dict(key('n'), id='n'), (self.nodes()[0]['children'], 1))
        self.put(dict(core.step('point'), id='p'), (a.tab_steps, 1))
        self.assertEqual((self.kinds(self.nodes()), self.nodes()[0]['with_mouse']), ([('loop', ['key', 'point', 'key'])], True))

    def test_a_picture_after_a_click_is_told_and_the_macro_is_kept(self):
        a = self.app
        self.begin('image')
        self.put(dict(core.step('point'), id='p'))
        self.captured()
        self.assertEqual([s['kind'] for s in a.project['steps']], ['point', 'image'])
        self.assertIn('이미지를 맨 앞으로', a.status.cget('text'))

    def test_a_step_no_node_can_hold_is_told_by_its_name(self):
        a = self.app
        self.begin('image')
        self.put(dict(core.step('area'), id='c'))
        self.assertFalse(self.nodes())
        self.assertIn('화면 변화 조건', a.status.cget('text'))
        self.assertNotIn('맨 앞으로', a.status.cget('text'))

    def test_a_box_with_the_mouse_opens_and_takes_more(self):
        a = self.app
        self.begin('keys')
        self.put(dict(core.step('point'), id='p'))
        self.put(dict(key('a'), id='a'))
        self.to('nodes')
        node_make.open_box(a, self.nodes()[0]['children'][0]['id'])
        a.update()
        self.assertEqual((a.making.keys_only, a.making.of_keys, len(a.tab_steps)), (False, True, 2))
        self.put(dict(core.step('drag'), id='d'))
        self.assertTrue(node_make.back(a))
        a.update()
        self.assertEqual(self.kinds(self.nodes()), [('loop', ['point', 'key', 'drag'])])

    def test_four_works_and_none_of_nodes(self):
        a = self.app
        self.begin('image')
        a.edit(lambda: a.project.setdefault('tabs', []).extend(dict(id=f't{n}', name=f'작업 {n}', steps=[dict(key('z'), id=f'z{n}')]) for n in (2, 3, 4)))
        self.captured()
        self.assertEqual((len(a.project['tabs']), len(a.project['steps'])), (3, 1))
        self.assertIn('작업이 4개', a.status.cget('text'))

    def test_a_macro_changed_while_the_nodes_are_shown(self):
        """The reference point of a capture is chosen after the screen went over."""
        a = self.app
        self.begin('image')
        uid = self.captured()
        self.assertEqual(a.work_kind(), 'nodes')
        a.change(a.step_of(uid)[1], threshold=.93)
        self.assertEqual((self.nodes()[0]['threshold'], a.work_kind()), (.93, 'nodes'))

    def test_a_deleted_macro_takes_its_node_along(self):
        import tab_editor
        from unittest.mock import patch
        a = self.app
        for changed in (False, True):
            self.begin('keys')
            self.put(dict(key('a'), id='a'))
            self.to('image')
            self.captured()
            self.assertEqual(self.kinds(self.nodes()), [('loop', ['key']), 'image'])
            if changed:
                a.insert(dict(key('n'), id='n'), (self.nodes()[0]['children'], 1))
            self.to('keys')
            with patch.object(tab_editor.messagebox, 'askyesno', lambda *_, **k: True):
                a.remove_tab()
            a.update()
            self.assertEqual(self.kinds(self.nodes()), ([('loop', ['key', 'key'])] if changed else []) + ['image'])
            self.assertEqual('함께 지웠어요' in a.status.cget('text'), not changed)
            self.assertEqual(['made_from' in s for s in self.nodes()], ([False] if changed else []) + [True])
            a.undo()
            self.assertEqual((len(self.nodes()), all('made_from' in s for s in self.nodes())), (2, True))

    def test_a_step_moved_to_another_macro(self):
        a = self.app
        self.begin('image')
        uid = self.captured()
        self.to('image')
        self.captured('red')
        self.to('image')
        second = a.project['steps'][1]['id']
        self.assertEqual(self.kinds(self.nodes()), [('image', ['image'])])
        a.move_stage_to_tab(a.step_of(second)[1], len(a.project['tabs']) + 1)
        a.update()
        self.assertEqual((self.kinds(self.nodes()), a.project['steps'][0]['id']), (['image', 'image'], uid))

    def test_a_recording_is_one_box_in_a_node(self):
        a = self.app
        self.begin('keys')
        a.snapshot()
        for n in 'xy':
            a.tab_steps.append(dict(core.step('record'), id=n, events=[dict(type='key', key=n, action='down', delay=0.), dict(type='key', key=n, action='up', delay=.1)]))
        a.record_ids = ['x', 'y']
        a.settle_recording()
        a.render()
        a.update()
        self.assertEqual(self.kinds(self.nodes()), [('loop', ['record', 'record'])])

    def worked(self, *names):
        """Keys, and one more put into their node over there: from now on only changes are brought over."""
        a = self.app
        self.begin('keys')
        for k in names:
            self.put(dict(key(k), id=k))
        a.insert(dict(core.step('text'), id='own', text='mine'), (self.nodes()[0]['children'], len(names)))
        from test_key_node import PLACE
        a.change(self.nodes()[0], keys_to=dict(PLACE))
        self.to('keys')
        return self.nodes()[0]['id']

    def keys(self, steps=None):
        return [self.keys(s['children']) if s['kind'] == 'loop' else s['key'] if s['kind'] == 'key' else s['kind']
                for s in (self.nodes()[0]['children'] if steps is None else steps)]

    def test_wrapped_moved_and_first_in_a_node_worked_on(self):
        """Tester 3 (12-27): what was wrapped was there twice, the order stayed, a new first one came last."""
        a = self.app
        node = self.worked('a', 'b', 'c')
        a.select(['a', 'b'])
        a.wrap_repeat()
        a.update()
        self.assertEqual(self.keys(), [['a', 'b'], 'c', 'text'])
        loop = next(s['id'] for s in a.tab_steps if s['kind'] == 'loop')
        a.disconnect_steps(loop, 'back')                                             # and taken out again
        a.update()
        self.assertEqual(self.keys(), ['a', 'b', 'c', 'text'])
        a.move_steps({'c'}, dict(items=a.tab_steps, pos=0))
        a.update()
        self.assertEqual([s['id'] for s in a.tab_steps], ['c', 'a', 'b'])
        self.assertEqual(self.keys(), ['c', 'a', 'b', 'text'])
        self.put(dict(key('z'), id='z'), (a.tab_steps, 0))
        self.assertEqual(self.keys(), ['z', 'c', 'a', 'b', 'text'])
        self.assertEqual(self.nodes()[0]['id'], node)
        core.validate(a.project)

    def test_recorded_again_in_a_node_worked_on(self):
        a = self.app
        self.worked('a', 'b')
        a.snapshot()
        a.tab_steps.insert(1, dict(core.step('record'), id='r', events=[dict(type='key', key='x', action='down', delay=0.), dict(type='key', key='x', action='up', delay=.1)]))
        a.record_ids, a.record_instead = ['r'], 'a'
        a.settle_recording()
        a.update()
        self.assertEqual(self.keys(), ['record', 'b', 'text'])

    def test_all_steps_off_and_on_again(self):
        """The node went with them, and with it the window that was chosen (12-27)."""
        from test_key_node import PLACE
        a = self.app
        for own in (False, True):
            if own:
                node = self.worked('a')
            else:
                self.begin('keys')
                self.put(dict(key('a'), id='a'))
                node = self.nodes()[0]['id']
            a.change(self.nodes()[0], keys_to=dict(PLACE))
            self.to('keys')
            a.toggle_steps({'a'})
            a.update()
            self.assertEqual([(s['id'], s['enabled'], s['keys_to']) for s in self.nodes()], [(node, False, dict(PLACE))])
            self.assertIn('꺼 두었어요', a.status.cget('text'))
            a.change(a.step_of('a')[1], key='q')
            a.toggle_steps({'a'})
            a.update()
            self.assertEqual([(s['id'], s['enabled'], s['keys_to']) for s in self.nodes()], [(node, True, dict(PLACE))])
            self.assertEqual(self.keys(), ['q', 'text'] if own else ['q'])
            self.assertIn('다시 켰어요', a.status.cget('text'))
            core.validate(a.project)

    def test_the_first_picture_changes_in_a_node_worked_on(self):
        a = self.app
        self.begin('image')
        one = self.captured()
        self.to('image')
        two = self.captured('red')
        a.insert(dict(key('n'), id='n'), (self.nodes()[0]['children'], 1))
        self.assertEqual(self.kinds(self.nodes()), [('image', ['image', 'key'])])
        images = {s['id']: s['image'] for s in a.project['steps']}
        self.to('image')
        a.move_steps({two}, dict(items=a.tab_steps, pos=0))                                   # the other one is first
        a.update()
        self.assertEqual((self.nodes()[0]['image'], self.nodes()[0]['children'][0]['image']), (images[two], images[one]))
        self.assertEqual(len(list(core.walk(self.nodes()))), 3)
        a.toggle_steps({two})                                                        # and off: the next one begins
        a.update()
        self.assertEqual((self.nodes()[0]['image'], self.nodes()[0]['enabled'], len(self.nodes())), (images[one], True, 1))
        a.toggle_steps({two})
        a.update()
        self.assertEqual((self.nodes()[0]['image'], self.nodes()[0]['children'][0]['image']), (images[two], images[one]))
        a.select([two])
        a.wrap_repeat()                                                              # it begins with a repeat
        a.update()
        self.assertEqual(self.nodes()[0]['image'], images[two])
        self.assertIn(('loop', ['image']), self.kinds(self.nodes())[0][1])
        self.assertEqual(sum(s['kind'] == 'key' for s in core.walk(self.nodes())), 1)
        core.validate(a.project)

    def test_whatever_is_done_in_the_macro_the_node_has_the_same_steps(self):
        """Any changes one after another: every step that is on once, in the order of the macro, and the own one too."""
        import random
        import editor_model as em
        a = self.app
        for seed in range(6):
            pick = random.Random(seed)
            self.worked('a', 'b', 'c')
            begun = len(a.undo_items)
            for n in range(25):
                entries = em.index(a.tab_steps)
                uid = pick.choice(list(entries))
                do = pick.choice(['add', 'first', 'move', 'wrap', 'open', 'off', 'remove', 'undo'])
                if do in ('add', 'first'):
                    a.select([uid])
                    a.insert(dict(key(pick.choice('defgh')), id=f'{seed}-{n}'), (a.tab_steps, 0) if do == 'first' else None)
                elif do == 'move':
                    a.nudge(pick.choice([-1, 1])) if a.select([uid]) is not False else None
                elif do == 'wrap':
                    a.select([uid])
                    a.wrap_repeat()
                elif do == 'open' and entries[uid].step['kind'] == 'loop':
                    a.disconnect_steps(uid, 'back')
                elif do == 'off':
                    a.toggle_steps({uid})
                elif do == 'remove' and len(entries) > 3:
                    a.remove_steps({uid}, ask=False)
                elif do == 'undo' and len(a.undo_items) > begun:
                    a.undo()
                if not any(s['enabled'] for s in a.tab_steps):
                    continue

                def on(steps):
                    return [on(s['children']) if s['kind'] == 'loop' else s['key'] for s in steps if s['enabled'] and s['kind'] in ('key', 'loop')]
                with self.subTest(seed=seed, n=n, do=do):
                    self.assertEqual(len(self.nodes()), 1)
                    self.assertEqual(on(self.nodes()[0]['children']), on(a.tab_steps))
                    self.assertEqual(sum(s['kind'] == 'text' for s in core.walk(self.nodes())), 1)
                    if all(any(c['enabled'] for c in s['children']) for s in core.walk(a.tab_steps) if s['kind'] == 'loop'):
                        core.validate(a.project)

    def turned(self, how='capture', **node):
        """A keyboard macro A B, its node with these settings, and that node made to begin with a picture."""
        import picture_first
        a = self.app
        self.begin('keys')
        self.put(dict(key('a'), id='a'))
        self.put(dict(key('b'), id='b'))
        self.to('nodes')
        uid = a.tab_steps[0]['id']
        if node:
            a.change(a.step_of(uid)[1], **node)
        at = picture_first.Before((a.tab_steps, 0))
        at.node = uid
        im = Image.effect_noise((40, 20), 90).convert('RGB')
        if how == 'capture':
            a.edit_capture(im, None, at)
            a.page.draft['click'] = node.get('click', False)
            a.page.apply()
        elif how == 'file':
            a.add_images([dict(image=im, name='x')], at)
        else:
            ids = []
            a.edit(lambda: ids.append(a.asset(im, 'x')))
            a.add_library_step(ids[0], at)
        a.update()
        return a.tab_steps

    def test_what_is_told_of_a_box_does_not_cover_it_while_it_is_dragged(self):
        from types import SimpleNamespace as N
        a = self.app
        self.begin('keys')
        self.put(dict(key('a'), id='first'))
        self.to('nodes')
        v = a.flow_view
        a.select([a.tab_steps[0]['id']])
        a.update()
        self.assertTrue(v.canvas.find_withtag('brief'))
        n = next(n for n in v.nodes.values() if n.kind == 'box')
        c, z = v.canvas, v.z
        at = lambda dx, dy: N(x=int((n.x + 30) * z - c.canvasx(0)) + dx, y=int((n.y + 30) * z - c.canvasy(0)) + dy, state=0, x_root=0, y_root=0)
        down, over = at(0, 0), at(40, 160)
        v.down(down)
        v.motion(over)
        v.motion(over)
        self.assertEqual(v.drag, 'node')
        self.assertFalse(c.find_withtag('brief'))
        v.up(over)
        a.update()
        self.assertTrue(c.find_withtag('brief'))

    def test_the_words_at_a_dragged_number_stay_in_sight(self):
        # (above the first node they were behind the bar of buttons, 12-27)
        from types import SimpleNamespace as N
        a = self.app
        self.begin('keys')
        self.put(dict(key('a'), id='first'))
        self.to('nodes')
        v = a.flow_view
        a.update()
        c = v.canvas
        for y in (-400, 0, 5):
            v.press, v.drag = dict(x=0, y=300, wx=0, wy=300, what='row', row=None), None
            v.motion(N(x=10, y=y))
            boxes_ = [c.bbox(i) for i in c.find_withtag('pull')]
            self.assertEqual(len(boxes_), 2)
            for b in boxes_:
                self.assertGreaterEqual(b[1], c.canvasy(0) - 2)
        v.press = v.drag = None
        c.delete('pull')

    def test_a_node_of_every_kind_of_step_is_drawn(self):
        """12-27: a macro with a text in it: its node was an empty box and the tab did not change."""
        a = self.app
        for kind, values in (('text', dict(text='안녕')), ('text', dict(text='')), ('delay', {}), ('key', dict(key='ctrl+s')), ('hold', dict(key='a')),
                             ('point', dict(x=5, y=5)), ('scroll', {}), ('value_set', {}), ('loop', dict(children=[dict(key('b'), id='in')]))):
            with self.subTest(kind=kind, values=values):
                self.begin('keys')
                self.put(dict(key('a'), id='first'))
                self.put(dict(core.step(kind), id='it', **values))
                self.to('nodes')
                node = a.tab_steps[0]
                self.assertIn('row:' + node['id'], a.flow_view.nodes)
                self.assertTrue(a.flow_view.name_of(node)[0])
                said = [a.flow_view.canvas.itemcget(i, 'text') for i in a.flow_view.canvas.find_all() if a.flow_view.canvas.type(i) == 'text']
                self.assertIn('1', said)
                self.assertEqual(a.work_kind(), 'nodes')
        self.begin('keys')
        self.put(dict(core.step('text'), id='t', text='안녕'))
        self.to('nodes')
        self.assertIn('“안녕”', a.flow_view.name_of(a.tab_steps[0])[0])

    def test_a_node_of_keys_can_begin_with_a_picture(self):
        a = self.app
        for how in ('capture', 'file', 'saved'):
            with self.subTest(how=how):
                steps = self.turned(how)
                self.assertEqual(self.kinds(steps), [('image', ['key', 'key'])])
                self.assertEqual([s['key'] for s in steps[0]['children']], ['a', 'b'])
                self.assertIn('맨 앞에 있는 창', a.status.cget('text'))
                core.validate(a.project)
                a.undo()
                self.assertEqual([key_node.is_node(s) for s in a.tab_steps], [True])        # one undo: the node of keys again
                a.redo()
                self.assertEqual(self.kinds(a.tab_steps), [('image', ['key', 'key'])])

    def test_its_rounds_stay_in_the_node(self):
        steps = self.turned(count=3, keys_gap=.5)
        self.assertEqual(self.kinds(steps), [('image', [('loop', ['key', 'key', 'delay'])])])
        loop = steps[0]['children'][0]
        self.assertEqual((loop['count'], loop['children'][-1]['seconds']), (3, .5))
        steps = self.turned(end='forever')
        self.assertEqual(self.kinds(steps), [('image', ['key', 'key'])])

    def test_the_macro_still_comes_into_it_and_the_picture_stays(self):
        a = self.app
        for node, inside in ((dict(), lambda s: s['children']), (dict(count=3), lambda s: s['children'][0]['children'])):
            with self.subTest(node=node):
                self.turned(**node)
                shown = lambda: [s.get('key') for s in inside(self.nodes()[0]) if s['kind'] == 'key']
                self.to('keys')
                a.select(['b'])
                self.put(dict(key('c'), id='c'))
                self.assertEqual((len(self.nodes()), self.nodes()[0]['kind'], shown()), (1, 'image', ['a', 'b', 'c']))
                a.remove_steps({'a'}, ask=False)
                self.assertEqual(shown(), ['b', 'c'])
                a.change(a.step_of('c')[1], key='d')
                self.assertEqual(shown(), ['b', 'd'])
                a.toggle_steps({'b', 'c'})
                self.assertFalse(self.nodes()[0]['enabled'])
                a.toggle_steps({'b', 'c'})
                self.assertEqual((self.nodes()[0]['enabled'], shown()), (True, ['b', 'd']))
                self.captured()                             # the macro looks at something too: that comes in as a step
                self.assertEqual((len(self.nodes()), self.nodes()[0]['kind'], shown()), (1, 'image', ['b', 'd']))
                a.select_tab(0)                             # (a picture shows its node)
                a.remove_steps({s['id'] for s in a.tab_steps}, ask=False)
                self.assertEqual((len(self.nodes()), self.nodes()[0]['kind'], shown()), (1, 'image', []))
                core.validate(a.project)

    def test_the_wait_between_rounds_stays_the_last(self):
        a = self.app
        for how in ('wrapped', 'filled again'):
            with self.subTest(how=how):
                self.turned(count=3, keys_gap=.5)
                self.to('keys')
                if how == 'wrapped':
                    a.select(['a', 'b'])
                    a.wrap_repeat()
                else:
                    a.remove_steps({'a', 'b'}, ask=False)
                    self.put(dict(key('m'), id='m'))
                a.update()
                inside = self.nodes()[0]['children'][0]['children']
                self.assertEqual([s['kind'] for s in inside], ['loop' if how == 'wrapped' else 'key', 'delay'])

    def test_several_files_do_not_begin_a_node(self):
        import picture_first
        a = self.app
        self.begin('keys')
        self.put(dict(key('a'), id='a'))
        self.to('nodes')
        at = picture_first.Before((a.tab_steps, 0))
        at.node = a.tab_steps[0]['id']
        im = Image.new('RGB', (40, 20), 'navy')
        self.assertIsNone(a.add_images([dict(image=im, name='x'), dict(image=im, name='y')], at))
        self.assertEqual([key_node.is_node(s) for s in a.tab_steps], [True])

    def test_saved_and_opened_it_still_goes_together(self):
        a = self.app
        self.begin('image')
        uid = self.captured()
        path = Path(tempfile.mkdtemp(prefix='im-test-')) / 'w.imacro.json'
        a.path = path
        self.assertTrue(a.save())
        a.read(path)
        a.update()
        self.to('image')
        a.change(a.step_of(uid)[1], threshold=.97)
        self.captured('red')
        self.assertEqual((self.kinds(self.nodes()), self.nodes()[0]['threshold']), ([('image', ['image'])], .97))
        self.assertEqual(self.nodes()[0]['made_from']['looks'], work_node.looks(self.nodes()[0]))


if __name__ == '__main__':
    unittest.main()
