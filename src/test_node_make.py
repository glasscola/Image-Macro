"""A node's circle (12-27): the small window, and the macro made for the node on its own screen."""
import copy
import gc
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import core
import editor_model as em
import message_box
import node_make
from test_key_node import PLACE, key
from test_to_node import click, picture

Q = dict(key('q'), id='q')


class NodeMake(unittest.TestCase):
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

    def setUp(self):
        a = self.app
        a.making, a.dirty = None, False
        a.new()
        a.start_empty('nodes')
        a.edit(self.nodes)
        a.dirty = False
        a.update()

    def nodes(self):
        a = self.app
        uid = a.asset(Image.new('RGB', (40, 20), 'navy'), '그림')
        first = picture(uid, id='first')
        first['children'] = [dict(click(first), id='hit'), copy.deepcopy(Q)]
        a.tab_steps[:] = [first, dict(core.step('loop'), id='keys', count=1, keys_to=dict(PLACE), keys_gap=.1, children=[dict(key('w'), id='w')])]

    def opened(self, fn):
        before = set(self.app.winfo_children())
        fn()
        self.app.update()
        w = next(w for w in self.app.winfo_children() if w not in before and isinstance(w, tk.Toplevel))
        self.addCleanup(lambda: w.winfo_exists() and w.destroy())
        return w

    def buttons(self, root):
        out = []
        for w in root.winfo_children():
            out += [w] if isinstance(w, tk.Button) else self.buttons(w)
        return out

    def words(self, root):
        return [b.cget('text') for b in self.buttons(root)]

    def begin(self, uid='first', port='yes', name='키보드 매크로', before=None):
        w = self.opened(lambda: self.app.add_from(uid, port, 60, 60, before=before))
        next(b for b in self.buttons(w) if b.cget('text') == name).invoke()
        self.app.update()

    def kinds(self, uid='first', branch='children'):
        return [s['kind'] for s in self.app.step_of(uid)[1][branch]]

    def test_what_the_small_window_offers(self):
        a = self.app
        said = lambda *q, **kw: self.words(self.opened(lambda: a.add_from(*q, 60, 60, **kw)))
        both = ['키보드 매크로', '이미지 매크로', '다른 단계']
        self.assertEqual(said('first', 'yes'), both)                    # its place is clicked already
        self.assertEqual(said('first', 'no'), both)
        self.assertEqual(said('q', 'next'), both)
        self.assertEqual(said('w', 'next'), ['키보드 매크로', '다른 단계'])        # a node of keys takes no pictures
        a.remove_steps({'hit'})
        self.assertEqual(said('first', 'yes'), ['찾은 위치 클릭', *both])
        a.edit(lambda: a.project.setdefault('tabs', []).append(dict(id='m', name='만든 것', steps=[key('z')])))
        w = self.opened(lambda: a.add_from('first', 'no', 60, 60))
        self.assertEqual(self.words(w), [*both[:2], '만들어 둔 매크로 넣기', '다른 단계'])
        menu = self.opened(self.buttons(w)[2].invoke)
        self.buttons(menu)[0].invoke()
        self.assertEqual(self.kinds(branch='otherwise'), ['key'])
        self.assertEqual(a.project['tabs'][0]['steps'][0]['key'], 'z')

    def test_a_click_on_the_circle_opens_it_and_a_pull_joins(self):
        a, v = self.app, self.app.flow_view
        a.select(['first'])
        a.update()
        uid, port, x, y = next(q for q in v.ports if q[:2] == ('first', 'no'))
        c, z = v.canvas, v.z
        at = dict(x=round(x * z - c.canvasx(0)), y=round(y * z - c.canvasy(0)))
        with patch.object(node_make, 'choose') as shown, patch.object(a, 'connect_steps') as joined:
            c.event_generate('<ButtonPress-1>', **at)
            c.event_generate('<ButtonRelease-1>', **at)
            self.assertEqual((shown.call_count, shown.call_args.args[3]), (1, '이미지가 없을 때'))
            goal = v.spot['q'][1]
            to = dict(x=round((goal[0] + 20) * z - c.canvasx(0)), y=round((goal[1] + 20) * z - c.canvasy(0)))
            c.event_generate('<ButtonPress-1>', **at, time=60000)        # long after: not a double click
            c.event_generate('<B1-Motion>', **to)
            c.event_generate('<ButtonRelease-1>', **to)
            self.assertEqual((shown.call_count, joined.call_args.args), (1, ('first', 'no', 'q')))

    def test_the_first_step_made_at_a_circle_is_in_the_node_at_once(self):
        a = self.app
        home, undo = a.project, len(a.undo_items)
        self.begin()
        a.fold_side(True)
        a.update()
        self.assertEqual((a.work_kind(), a.mode, a.tab_steps), ('keys', 'list', []))
        self.assertTrue(a.make_bar.winfo_ismapped() and not a.works_bar.winfo_manager() and not a.sidebar.works.winfo_manager())
        self.assertEqual((a.make_bar.where.cget('text'), a.make_bar.stop.winfo_manager()), ('01번 노드에 넣기', ''))
        self.assertEqual(a.tab_entries(key('z')), [])               # a step cannot leave for another work and be lost
        a.add_tab('keys')
        self.assertEqual(len(a.project.get('tabs', [])), 0)
        self.assertEqual([s['id'] for s in home['steps'][0]['children']], ['hit', 'q'])       # untouched meanwhile
        a.insert(dict(key('a'), id='a'))
        a.update()                                                  # nothing else is pressed
        self.assertEqual([s['id'] for s in a.step_of('first')[1]['children']], ['hit', 'q', 'a'])
        self.assertEqual((a.making, a.mode, a.work_kind(), a.dirty), (None, 'flow', 'nodes', True))
        self.assertEqual(a.selected, {'q', 'a'})                    # one box, chosen as one
        self.assertEqual((len(a.project.get('tabs', [])), len(a.undo_items)), (0, undo + 1))
        self.assertTrue(a.works_bar.winfo_manager() and not a.make_bar.winfo_manager())
        self.assertIn('넣었어요', a.status.cget('text'))
        a.undo()
        self.assertEqual(self.kinds(), ['click', 'key'])

    def test_a_recording_comes_back_when_it_is_over(self):
        a = self.app
        self.begin()
        a.recorder, a.record_at, a.record_ids, a.record_added = object(), (a.tab_steps, 0), [], 0
        a.record_overlay = Mock()
        press = lambda k: a.record_row('키', [dict(type='key', key=k, down=d, delay=0) for d in (True, False)], None, '')
        try:
            for k in 'xyz':
                press(k)
                a.update()
            self.assertIsNotNone(a.making)
            with patch.object(a, 'deiconify'):
                a.event('record_finished', None)
        finally:
            a.recorder = None
        a.update()
        self.assertIsNone(a.making)
        self.assertEqual(self.kinds(), ['click', 'key', 'record', 'record', 'record'])

    def test_a_recording_for_a_node_of_keys_leaves_the_mouse_out(self):
        """The way of the mouse to the window came along, and the node refused all of it (12-27)."""
        a = self.app
        self.begin('w', 'next')
        a.recorder, a.record_at, a.record_ids, a.record_added, a.record_left_out, a.record_wait = object(), (a.tab_steps, 0), [], 0, 0, 0.
        a.record_overlay = Mock()
        press = lambda k, wait: a.record_row('키', [dict(type='key', key=k, down=d, delay=wait * d) for d in (True, False)], None, '')
        mouse = lambda: a.record_row('마우스 경로', [dict(type='move', x=5, y=5, delay=.5), dict(type='move', x=9, y=9, delay=.25)], None, '')
        try:
            mouse(); press('x', .1); mouse(); press('y', .5)
            with patch.object(a, 'deiconify'):
                a.event('record_finished', None)
        finally:
            a.recorder = None
        a.update()
        self.assertIsNone(a.making)
        made = [s for s in core.walk(a.tab_steps) if s['kind'] == 'record']
        self.assertEqual([s['events'][0]['key'] for s in made], ['x', 'y'])
        self.assertEqual([s['before'] for s in made], [0, 1.25])           # the time of the mouse is waited all the same
        self.assertIn('마우스는 빼고', a.status.cget('text'))

    def test_the_recording_window_keeps_off_the_window_that_is_used(self):
        from record_view import corner
        screen, size = (0, 0, 2000, 1200), (320, 300)
        for avoid, side in ((None, (True, True)), ((0, 0, 900, 900), (False, True)), ((900, 0, 1100, 600), (True, True)), ((0, 0, 2000, 700), (False, False))):
            x, y = corner(size, screen, avoid)
            self.assertEqual((x < 1000, y < 600), side, avoid)

    def test_between_two_steps_and_with_a_new_picture(self):
        a = self.app
        self.begin('first', 'next', '이미지 매크로', before='q')
        self.assertEqual(a.work_kind(), 'image')
        a.add_image(Image.new('RGB', (30, 30), 'red'), '새 그림', window=dict(title='창', cls='c', exe='e'))
        a.update()
        inside = a.step_of('first')[1]['children']
        self.assertEqual([s['kind'] for s in inside], ['click', 'image', 'key'])
        self.assertIn(inside[1]['image'], a.project['images'])
        self.assertTrue(inside[1]['window_scope'])          # as one captured in the node itself
        self.assertEqual(em.problems(a.project), set())

    def test_left_without_anything_all_is_as_it_was(self):
        a = self.app
        before = copy.deepcopy(a.project)
        self.begin()
        next(iter(a.project['images'].values()))['name'] = '바뀐 이름'
        a.make_bar.back.invoke()
        self.assertEqual((a.project, a.dirty, a.mode, a.making), (before, False, 'flow', None))
        self.begin()
        a.escape()
        self.assertEqual((a.project, a.making), (before, None))
        self.begin()
        self.assertTrue(a.abandon())                        # closing the program asks nothing
        self.assertEqual((a.project, a.making), (before, None))

    def test_a_node_of_keys_takes_only_keys(self):
        a = self.app
        self.begin('w', 'next')
        a.fold_side(True)
        a.update()
        self.assertEqual([k for k, b in a.sidebar.adders.items() if b.winfo_manager()], ['key', 'text', 'delay'])
        w = self.opened(lambda: a.add_menu(x=60, y=60))
        self.assertEqual(self.words(w), ['녹화 시작', '키 입력', '글자 입력', '기다리기'])
        w.destroy()
        self.assertEqual(a.sidebar.record.said[0], '치는 키만 기록해요')         # the mouse is left out there
        a.insert(dict(core.step('point'), id='p'))
        a.update()
        self.assertEqual((a.making is not None, a.selected), (True, {'p'}))
        self.assertIn('키보드 노드에 넣을 수 없어요', a.status.cget('text'))
        self.assertTrue(a.make_bar.stop.winfo_manager())
        a.remove_steps({'p'})
        a.insert(dict(key('a'), id='a'))
        a.update()
        self.assertEqual([s['id'] for s in a.step_of('keys')[1]['children']], ['w', 'a'])

    def test_refused_by_the_node_nothing_is_lost(self):
        a = self.app
        self.begin()
        with patch.object(node_make, 'arrived'):
            a.insert(dict(key('a'), id='a'))
            a.update()
        a.tab_steps.append(dict(core.step('break'), id='b'))        # not in a repeat: not allowed there
        self.assertFalse(node_make.back(a))
        self.assertEqual((a.making is not None, [s['id'] for s in a.tab_steps]), (True, ['a', 'b']))
        self.assertIn('반복 안에서만', a.status.cget('text'))
        with patch.object(node_make.messagebox, 'askyesno', return_value=False):
            self.assertFalse(a.abandon())                           # the program is not closed over it
        self.assertIsNotNone(a.making)
        with patch.object(node_make.messagebox, 'askyesno', return_value=True):
            a.make_bar.stop.invoke()
        self.assertEqual((a.making, self.kinds()), (None, ['click', 'key']))

    def test_kept_if_the_program_ends_and_no_schedule_starts(self):
        a = self.app
        a.project['schedules'] = [dict(kind='open')]
        a.insert(dict(key('n'), id='n'), (a.step_of('first')[1]['children'], 2))
        a.open_step('n')
        a.insert(dict(key('a'), id='a'))
        with patch.object(a, 'write_recovery') as written:
            a.autosave_now()
        kept = written.call_args.args[0]
        self.assertEqual([s['id'] for s in kept['steps'][0]['children']], ['hit', 'q', 'n', 'a'])
        core.validate(copy.deepcopy(kept))
        self.assertEqual(a.planned(), [dict(kind='open')])
        with patch.object(a, 'run') as run, patch.object(a.notices, 'show'), patch('schedules.schedule_label', return_value='열 때'):
            a.run_schedule(dict(kind='open'))
        self.assertFalse(run.called)

    # -- a box of keys, opened --------------------------------------------------------------------
    def box(self, n=5):
        """Keys k0 … behind the click of the first node, as one box; opened by a double click."""
        a = self.app

        def fn():
            a.step_of('first')[1]['children'][1:] = [dict(key('a'), id=f'k{i}') for i in range(n)]
        a.edit(fn)
        a.undo_items.clear()
        a.dirty = False
        a.open_step('k2')
        a.update()

    def boxes(self, uid='first'):
        self.app.update()
        return [[s['id'] for s in n.data['steps']] for n in self.app.flow_view.nodes.values() if n.kind == 'box' and n.step['id'] not in self.app.top_numbers
                and any(s['id'] == n.step['id'] for s in core.walk(self.app.step_of(uid)[1]['children']))]

    def test_a_box_is_opened_and_left_as_it_was(self):
        a = self.app
        self.box()
        self.assertEqual((a.mode, a.work_kind(), len(a.tab_steps), a.making.opened), ('list', 'keys', 5, True))
        self.assertEqual(a.make_bar.where.cget('text'), '01번 노드 안')
        node_make.back(a)
        self.assertEqual((a.mode, a.dirty, a.undo_items), ('flow', False, []))
        self.assertEqual(self.boxes(), [['k0', 'k1', 'k2', 'k3', 'k4']])

    def test_divided_inside_and_joined_again_outside(self):
        a = self.app
        self.box()
        a.select(['k1'])
        between = next(n for n, r in enumerate(a.list_view.rows) if r.kind == 'between')
        a.list_view.zones[between][0][2]()                  # 여기서 나누기
        self.assertEqual([r.kind for r in a.list_view.rows if r.kind == 'seam'], ['seam'])
        a.select(['k3'])
        node_make.take_apart(a)
        node_make.back(a)
        self.assertEqual(self.boxes(), [['k0', 'k1'], ['k2'], ['k3'], ['k4']])
        self.assertEqual(len(a.undo_items), 1)
        a.select(['k3'])
        node_make.join_before(a, 'k3')
        self.assertEqual(self.boxes(), [['k0', 'k1'], ['k2', 'k3'], ['k4']])
        a.undo()
        a.undo()
        self.assertEqual(self.boxes(), [['k0', 'k1', 'k2', 'k3', 'k4']])

    def test_a_picture_between_two_lines_makes_two_boxes(self):
        a = self.app
        self.box()
        a.add_library_step(next(iter(a.project['images'])), (a.tab_steps, 2))
        self.assertEqual(a.work_kind(), 'keys')             # the screen stays what it is
        node_make.back(a)
        names = self.boxes()
        self.assertEqual((names[0], names[2]), (['k0', 'k1'], ['k2', 'k3', 'k4']))
        middle = names[1][0]
        self.assertEqual(a.step_of(middle)[1]['failure'], 'stop')       # not found: the keys behind it are not pressed
        a.remove_steps({middle})
        self.assertEqual(self.boxes(), [['k0', 'k1'], ['k2', 'k3', 'k4']])

    def test_a_line_moved_inside_belongs_to_where_it_is_put(self):
        a = self.app
        self.box()
        node_make.cut_after(a, 'k2')
        a.move_steps({'k0'}, dict(items=a.tab_steps, pos=4, gid=None))
        node_make.back(a)
        self.assertEqual(self.boxes(), [['k1', 'k2'], ['k3', 'k0', 'k4']])

    def test_saving_from_inside_keeps_it(self):
        a = self.app
        self.box()
        a.remove_steps({'k0'})
        a.path = Path(tempfile.mkdtemp()) / 'x.imacro.json'
        try:
            self.assertTrue(a.save())
            self.assertEqual([s['id'] for s in core.load(a.path)['steps'][0]['children']], ['hit', 'k1', 'k2', 'k3', 'k4'])
        finally:
            a.path = None

    def test_a_box_is_moved_copied_and_deleted_as_one(self):
        a = self.app
        self.box()
        node_make.cut_after(a, 'k1')
        node_make.back(a)
        a.select(['k3'])
        self.assertEqual(a.selected, {'k2', 'k3', 'k4'})
        a.nudge(-1)
        self.assertEqual(self.boxes(), [['k2', 'k3', 'k4'], ['k0', 'k1']])
        a.duplicate_steps()
        self.assertEqual([len(b) for b in self.boxes()], [3, 3, 2])
        with patch.object(message_box, 'askyesno', return_value=False) as asked, patch('editor_edit.messagebox', message_box):
            a.delete()
            self.assertIn('3개', asked.call_args.args[1])
            self.assertEqual([len(b) for b in self.boxes()], [3, 3, 2])
            a.remove_steps({'first'})
            self.assertIn('8개', asked.call_args.args[1])
            asked.return_value = True
            a.select(['k0'])
            a.delete()
        self.assertEqual([len(b) for b in self.boxes()], [3, 3])

    def test_a_box_dragged_onto_a_line_goes_in_between(self):
        a, v = self.app, self.app.flow_view
        self.box()
        node_make.cut_after(a, 'k1')
        node_make.back(a)
        a.update()
        v.set_zoom(.5)
        node = v.box_of('k3')
        line = next(e for e in v.edges if getattr(e, 'data', None) == ('first', 'k0'))
        x, y = (line.points[0][0] + line.points[1][0]) / 2, line.points[0][1]
        c, z = v.canvas, v.z
        at = lambda x, y: dict(x=round(x * z - c.canvasx(0)), y=round(y * z - c.canvasy(0)))
        start = at(node.x + 90, node.y + 60)
        c.event_generate('<ButtonPress-1>', **start)
        for to in (at(node.x + 60, node.y + 90), at(x, y + 10)):
            c.event_generate('<B1-Motion>', **to)
        self.assertTrue(c.find_withtag('pull'))
        c.event_generate('<ButtonRelease-1>', **at(x, y + 10))
        self.assertEqual(self.boxes(), [['k2', 'k3', 'k4'], ['k0', 'k1']])
        self.assertEqual(v.view()['pos'], {})

    def test_where_to_go_on_is_seen_without_choosing(self):
        a, v = self.app, self.app.flow_view
        a.select([])
        v.hover = None
        v.fit_all()
        a.update()
        self.assertEqual({q[:2] for q in v.ports}, {('q', 'next'), ('w', 'next')})
        a.edit(lambda: a.step_of('keys')[1]['children'].clear())
        a.select([])
        a.update()
        self.assertIn(('keys', 'yes'), {q[:2] for q in v.ports})        # into an empty node

    def test_found_by_a_key(self):
        a, v = self.app, self.app.flow_view
        a.find_step()
        v.find_field.var.set('w')
        a.update()
        self.assertEqual((len(v.found), v.find_told.cget('text')), (1, '1/1'))
        v.find_field.var.set('없는 말')
        self.assertEqual(v.find_told.cget('text'), '찾는 단계가 없어요')
        v.toggle_find(False)
        self.assertEqual((v.found, v.find_row.winfo_manager()), ([], ''))

    def test_a_run_of_keys_does_not_begin_image_macros(self):
        a = self.app
        uid = next(iter(a.project['images']))
        a.edit(lambda: a.project.setdefault('tabs', []).extend([dict(id='k', name='키', steps=[key('z')]), dict(id='k2', name='키2', steps=[key('y')]),
                                                                dict(id='i', name='그림', steps=[picture(uid)])]))
        self.assertEqual(a.alike_tabs(), [0])
        a.select_tab(1)
        self.assertEqual((a.alike_tabs(), bool(a.run_all.winfo_manager())), ([1, 2], True))
        a.select_tab(3)
        self.assertEqual((a.alike_tabs(), bool(a.run_all.winfo_manager())), ([3], False))

    def test_a_copy_becomes_a_node_from_the_window_of_new_nodes(self):
        a = self.app
        a.edit(lambda: a.project.setdefault('tabs', []).append(dict(id='m', name='만든 것', steps=[picture(next(iter(a.project['images'])))])))
        w = self.opened(a.flow_view.new_node)
        menu = self.opened(next(b for b in self.buttons(w) if b.cget('text') == '만들어 둔 매크로 넣기').invoke)
        self.buttons(menu)[0].invoke()
        self.assertEqual([s['kind'] for s in a.tab_steps], ['image', 'loop', 'image'])

    def test_the_nodes_are_opened_again_as_they_were_left(self):
        a = self.app
        a.flow_view.set_zoom(.5)
        a.path = Path(tempfile.mkdtemp(prefix='im-test-')) / 'left.imacro.json'
        self.assertTrue(a.save())
        a.read(a.path)
        a.update()
        self.assertEqual(a.tab_view()['zoom'], .5)

    def test_each_work_keeps_its_own_place_in_the_list(self):
        a = self.app
        a.new()
        a.start_empty('keys')
        rows = lambda n: [dict(key('a'), id=f'{n}{i}') for i in range(60)]
        a.edit(lambda: (a.tab_steps.extend(rows('x')), a.project.setdefault('tabs', []).append(dict(a.empty_tab(), steps=rows('y')))))
        a.update()
        a.list_view.yview('moveto', .5)
        a.update()
        was = a.list_view.canvas.canvasy(0)
        self.assertGreater(was, 100)
        a.select_tab(1)
        a.update()
        a.select_tab(0)
        a.update()
        self.assertAlmostEqual(a.list_view.canvas.canvasy(0), was, delta=2)

    def test_the_number_of_a_node_has_its_menu(self):
        a = self.app
        v, seen = a.flow_view, []
        n = v.nodes['row:keys']
        x, y = (n.x + n.w / 2) * v.z - v.canvas.canvasx(0), (n.y + n.h / 2) * v.z - v.canvas.canvasy(0)
        with patch.object(a, 'step_menu', lambda uid, *_: seen.append(uid)):
            v.menu(Mock(x=round(x), y=round(y), x_root=0, y_root=0))
        self.assertEqual((seen, a.selected), (['keys'], {'keys'}))

    def test_nothing_to_take_away_in_the_window_of_keys(self):
        win, collector = self.app.key_dialog()
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        states = lambda: [str(b.cget('state')) for b in self.buttons(win) if b.cget('text') in ('마지막 키 삭제', '모두 삭제')]
        self.app.update()
        self.assertEqual(states(), ['disabled'] * 2)
        win.focus_force()
        win.event_generate('<KeyPress-q>')
        win.event_generate('<KeyRelease-q>')
        self.app.update()
        self.assertEqual((states(), collector[0].keys), (['normal'] * 2, ['q']))
        next(b for b in self.buttons(win) if b.cget('text') == '모두 삭제').invoke()
        self.assertEqual(states(), ['disabled'] * 2)

    def test_another_size_after_the_work_was_closed_draws_no_old_node(self):
        a = self.app
        a.edit(lambda: a.tab_steps.append(picture(next(iter(a.project['images'])), id='last')))
        a.select(['last'])
        a.open_step('last')
        a.update()
        a.dirty = False
        a.new()                             # the start page is shown; the nodes are still those of before
        with self.assertRaises(KeyError):   # what drawing them would do
            [a.flow_view.ports_of(n) for n in a.flow_view.nodes.values()]
        with patch.object(a.flow_view, 'draw_visible') as draw:
            a.flow_view.resized()
        draw.assert_not_called()
        a.start_empty('nodes')
        a.edit(self.nodes)
        a.update()
        self.assertIn('b:first', a.flow_view.nodes)


if __name__ == '__main__':
    unittest.main()
