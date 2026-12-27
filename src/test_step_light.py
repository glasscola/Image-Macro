"""A step lights up when its picture is found or its key is sent (12-25)."""
import os
import tempfile
import unittest
from unittest import mock

from PIL import Image

import core
import editor_shell


def nodes():
    """One node: a picture, a word, a second picture, a word."""
    p = core.project()
    steps = []
    for n, word in enumerate('54'):
        p['images'][word] = dict(name=word, data=core.encode_image(Image.new('RGB', (40, 30), (40 + 90 * n, 90, 160))), dpi=96)
        steps += [dict(core.step('image'), image=word, image_action='actions'), dict(core.step('text'), text=word)]
    steps[0]['children'] = steps[1:]
    p['steps'] = steps[:1]
    core.validate(p)
    return p, [s['id'] for s in steps]


class StepLight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, IMAGEMACRO_SETTINGS_DIR=cls.folder.name, IMAGEMACRO_RECOVERY_DIR=cls.folder.name)
        cls.env.start()
        from app import App
        cls.app = App()
        cls.app.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.app.dirty = False
        cls.app.destroy()
        cls.env.stop()
        cls.folder.cleanup()

    def setUp(self):
        self.app.project, self.ids = nodes()
        self.app.path = None
        self.app.reset()
        self.app.at_start = False
        self.app.render()
        self.now = 100.
        clock = mock.patch.object(editor_shell.time, 'monotonic', lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def state(self, n):
        return self.app.states.get(self.ids[n], ('',))[0]

    def test_found_lights_up_and_goes_green(self):
        a = self.app
        a.event('active', self.ids[0])
        self.assertEqual(self.state(0), 'running')
        a.event('seen', self.ids[0])
        self.assertEqual(self.state(0), 'lit')
        self.now += editor_shell.LIT_TIME / 2
        a.flush_paint()
        self.assertEqual(self.state(0), 'lit')
        self.now += editor_shell.LIT_TIME
        a.flush_paint()
        self.assertEqual(self.state(0), 'done')

    def test_a_word_that_is_sent_lights_up_though_it_takes_no_time(self):
        a = self.app
        a.event('active', self.ids[1])
        a.event('step_done', self.ids[1])
        self.assertEqual(self.state(1), 'lit')
        self.now += editor_shell.LIT_TIME + .01
        a.flush_paint()
        self.assertEqual(self.state(1), 'done')

    def test_the_next_picture_puts_out_the_light_of_the_one_before(self):
        a = self.app
        for n in (0, 1):
            a.event('seen' if n == 0 else 'step_done', self.ids[n])
        self.assertEqual([self.state(0), self.state(1)], ['lit', 'lit'])
        a.event('seen', self.ids[2])
        self.assertEqual([self.state(n) for n in range(3)], ['done', 'done', 'lit'])

    def test_nodes_side_by_side_keep_their_own_lights(self):
        a = self.app
        other = dict(core.step('image'), image='4', image_action='actions')
        a.project['steps'].append(other)
        a.project['board'] = True
        a.event('seen', self.ids[0])
        a.event('seen', other['id'])
        self.assertEqual([self.state(0), a.states[other['id']][0]], ['lit', 'lit'])

    def test_a_failure_or_a_new_search_is_not_covered_by_the_light(self):
        a = self.app
        a.event('seen', self.ids[0])
        a.event('step_error', (self.ids[0], 'x'))
        self.now += editor_shell.LIT_TIME + .01
        a.flush_paint()
        self.assertEqual(self.state(0), 'error')
        self.assertFalse(a.lit)

    def test_no_node_says_it_runs_after_the_run(self):
        a = self.app
        other = dict(core.step('image'), image='4', image_action='actions')
        a.project['steps'].append(other)
        a.project['board'] = True
        a.render()
        for how, left in (('정지됨', 'stopped'), ('오류', 'stopped'), ('완료', '')):
            a.event('active', self.ids[2])
            for uid in (self.ids[0], other['id']):
                a.event('waiting', (uid, 0, 'board', None))
            a.event('step_done', self.ids[1])
            a.event('state', how)
            a.event('done', None)
            self.assertEqual([self.state(0), self.state(2), a.states.get(other['id'], ('',))[0]], [left] * 3, how)
            self.assertIn(self.state(1), ('lit', 'done'))

    def test_the_engine_says_when_it_found_the_picture(self):
        p, ids = nodes()
        told = []
        runner = core.Runner(p, lambda kind, value: told.append((kind, value)))
        found = dict(found=True, status='found', score=1., scale=1., box=(0, 0, 9, 9), point=(4, 4))
        with mock.patch.object(runner, 'wait_image', return_value=found), mock.patch.object(runner, 'act_on_image'):
            runner._execute(p['steps'], [p['steps'], 0])
        kinds = [k for k, v in told if v == ids[0]]
        self.assertEqual(kinds, ['active', 'seen', 'step_done'])


if __name__ == '__main__':
    unittest.main()
