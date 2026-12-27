"""The node view at its first look, and what stands in it: found by a tester on 12-27."""
import gc
import os
import tempfile
import unittest
from unittest.mock import patch

import core
import key_node
from test_key_node import key


class FirstLook(unittest.TestCase):
    """One program for all (its pictures are kept for the process); the first look comes first by its name."""

    @classmethod
    def setUpClass(self):
        self.before = os.environ.get('IMAGEMACRO_SETTINGS_DIR')
        os.environ['IMAGEMACRO_SETTINGS_DIR'] = tempfile.mkdtemp(prefix='im-test-')
        from app import App
        self.app = App()
        self.app.geometry('1200x760')
        self.app.update()

    @classmethod
    def tearDownClass(self):
        self.app.making, self.app.dirty = None, False
        self.app.destroy()
        self.app = None
        gc.collect()
        os.environ.pop('IMAGEMACRO_SETTINGS_DIR')
        if self.before:
            os.environ['IMAGEMACRO_SETTINGS_DIR'] = self.before

    def work(self, *steps):
        a = self.app
        a.making, a.dirty = None, False
        a.new()
        a.start_empty('keys')
        a.update()
        for s in steps:
            a.insert(s)
        a.update()

    def nodes(self):
        a = self.app
        a.open_work('nodes')
        for _ in range(5):
            a.update()
        return a.flow_view

    def test_a_first_press_does_not_move_the_node(self):
        self.work(dict(key('a'), id='first'))
        v = self.nodes()
        at = lambda: (round(v.canvas.canvasx(0)), round(v.canvas.canvasy(0)), v.view()['zoom'])
        was = at()
        self.assertTrue(v.view().get('fitted'))
        self.app.select([self.app.tab_steps[0]['id']])
        v.refresh()
        self.app.update()
        self.assertEqual(at(), was)

    def test_the_button_for_the_window_stands_in_the_node(self):
        words = ('가나다라마바사아자차', '카타파하가나다라마바', '사아자차카타파하가나')
        self.work(*(dict(core.step('text'), id=f't{n}', text=w) for n, w in enumerate(words)))
        v = self.nodes()
        lane = next(n for n in v.nodes.values() if n.kind == 'lane')
        self.assertIn('need', lane.data)
        self.assertGreaterEqual(lane.data['need'][0], lane.x)
        self.assertLessEqual(lane.data['need'][1], lane.x + lane.w)

    def test_what_comes_next_does_not_lie_under_an_empty_repeat(self):
        self.work(dict(key('a'), id='first'))
        self.app.insert(dict(core.step('loop'), id='again'))
        v = self.nodes()
        for x, y in v.nexts.values():
            for b in v.nodes.values():
                if b.kind == 'band' and not key_node.is_node(b.step):
                    self.assertFalse(b.x < x + 60 and x < b.x + b.w and b.y < y < b.y + b.h)

    def test_a_node_that_is_off_has_no_words_on_its_name(self):
        self.work(dict(key('a'), id='first'))
        v, a = self.nodes(), self.app
        a.toggle_steps({a.tab_steps[0]['id']})
        a.update()
        self.assertFalse(a.tab_steps[0]['enabled'])
        self.assertFalse(v.skips)
        self.assertFalse([i for i in v.canvas.find_all() if v.canvas.type(i) == 'text' and '건너뜀' in v.canvas.itemcget(i, 'text')])

    def test_a_repeat_among_keys_is_not_called_a_mouse(self):
        self.work(dict(core.step('loop'), id='r', children=[dict(key('a'), id='in')]))
        v = self.nodes()
        self.assertNotIn('마우스', v.name_of(self.app.tab_steps[0])[0])

    def test_the_same_name_and_the_same_speed_are_no_change(self):
        self.work(dict(key('a'), id='first'))
        a = self.app
        before = len(a.undo_items)
        name = '작업 1' if not a.active_tab else a.project['tabs'][a.active_tab - 1]['name']
        with patch.object(a, 'ask_name', return_value=name):
            a.rename_tab()
        a.set_speed(1.)
        self.assertEqual(len(a.undo_items), before)
        a.set_speed(2.)
        self.assertEqual(len(a.undo_items), before + 1)

    def test_a_work_that_comes_back_is_what_is_seen(self):
        self.work(dict(key('a'), id='first'))
        a = self.app
        self.nodes()
        a.open_work('keys')
        a.add_tab('keys')
        a.insert(dict(key('b'), id='second'))
        a.update()
        gone = a.tab_key()
        with patch('tab_editor.messagebox.askyesno', return_value=True):
            a.remove_tab()
        self.assertNotEqual(a.tab_key(), gone)
        a.undo()
        self.assertEqual(a.tab_key(), gone)

    def test_a_step_made_and_taken_back_is_not_asked_about(self):
        self.work(dict(key('a'), id='first'))
        a = self.app
        while a.undo_items:
            a.undo()
        a.dirty = True
        with patch('app.messagebox.askyesnocancel', side_effect=AssertionError('asked')):
            self.assertTrue(a.abandon())

    def test_a_number_of_rounds_that_cannot_be_is_told(self):
        import repeat_panel
        self.work(dict(key('a'), id='first'))
        a = self.app
        panel = repeat_panel.open_repeat(a)
        panel.field.var.set('0')
        panel.dismiss()
        self.assertIn('사이 정수', a.status.cget('text'))
        a.say('준비')
        panel = repeat_panel.open_repeat(a)
        panel.field.var.set('abc')
        panel.cancel()
        self.assertEqual(a.status.cget('text'), '준비')


if __name__ == '__main__':
    unittest.main()
