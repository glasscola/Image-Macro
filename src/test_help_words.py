"""12-27: every control that can be seen has a line in the help, and every line belongs to one."""
import re
import unittest
from pathlib import Path

from PIL import Image

import coach
import core
import help_overlay
import help_words
import test_node_make


class OnTheWindow(unittest.TestCase):
    """The help and 'follow along' on the real window (12-27)."""
    setUpClass, tearDownClass = classmethod(test_node_make.NodeMake.setUpClass.__func__), classmethod(test_node_make.NodeMake.tearDownClass.__func__)

    def setUp(self):
        self.app.dirty = False
        self.app.new()
        self.app.update()

    def tearDown(self):
        self.app.close_help()
        if self.app.coach is not None:
            self.app.coach.end()

    def test_one_bubble_beside_each_place_wholly_in_the_window(self):
        a = self.app
        for kind in ('', 'keys', 'image', 'nodes'):
            if kind:
                self.setUp()
                a.start_empty(kind)
                a.edit(lambda: a.tab_steps.append(dict(core.step('loop'), children=[core.step('key')])))
                a.update()
            a.toggle_help()
            layer = a.help_layer
            self.assertGreater(len(layer.spots), 3, kind)
            seen = []
            for _ in layer.spots:
                layer.turn(1)
                seen.append(layer.now)
                (x0, y0, x1, y1), (p, q, r, s) = layer.now[0], layer.told
                self.assertTrue(p >= 0 and q >= 0 and r <= layer.size[0] and s <= layer.size[1], (kind, layer.now))
                if (x1 - x0) * (y1 - y0) < layer.size[0] * layer.size[1] * .3:
                    self.assertFalse(x0 < r and p < x1 and y0 < s and q < y1, (kind, layer.now))
            self.assertEqual(len(set(map(str, seen))), len(layer.spots), kind)          # every one had its turn
            small = min(layer.spots, key=lambda s: (s[0][2] - s[0][0]) * (s[0][3] - s[0][1]))[0]
            layer.point((small[0] + small[2]) / 2, (small[1] + small[3]) / 2)
            self.assertEqual(layer.now[0], small)                                        # the mouse: the smallest thing there
            a.toggle_help()
            self.assertIsNone(a.help_layer)

    def test_follow_along_reads_the_next_thing_from_the_window(self):
        a, done = self.app, set()

        def now():
            a.update()
            found = coach.advice(a, done)
            return found and found[0]
        self.assertEqual(now(), 'start')
        a.start_empty('nodes')
        self.assertEqual(now(), 'first')
        a.edit(lambda: a.tab_steps.append(dict(core.step('loop'), count=1, keys_to=None, keys_gap=.1, children=[core.step('key')])))
        self.assertEqual(now(), 'window')                     # its window is not chosen yet
        a.edit(lambda: a.tab_steps.clear())
        self.assertEqual(now(), 'first')                      # taken away again: back to it by itself
        a.edit(lambda: a.tab_steps.append(dict(core.step('image'), image=a.asset(Image.new('RGB', (40, 20), 'navy'), '그림'), image_action='actions')))
        self.assertEqual(now(), 'act')                        # found, but nothing is done about it yet
        a.edit(lambda: a.tab_steps[0]['children'].append(dict(core.step('click'), source=a.tab_steps[0]['id'])))
        self.assertEqual(now(), 'next')
        for kind in ('keys', 'image'):
            self.setUp()
            a.start_empty(kind)
            self.assertEqual(now(), 'add')
        a.edit(lambda: a.tab_steps.append(core.step('key')))
        order = []
        while now() is not None and len(order) < 9:
            order.append(now())
            done.add(order[-1])
        self.assertEqual(order, ['next', 'try', 'run', 'save'])

    def test_follow_along_goes_away_without_a_trace(self):
        a = self.app
        before = len(a.winfo_children())
        a.start_coach()
        a.update()
        self.assertTrue(a.coach.box.winfo_ismapped())
        a.coach.end()
        a.update()
        self.assertIsNone(a.coach)
        self.assertEqual(len(a.winfo_children()), before)


class SettingsSide(unittest.TestCase):
    def test_every_setting_has_its_line(self):
        source = Path(help_words.__file__).with_name('inspector.py').read_text(encoding='utf-8')
        names = set(re.findall(r"self\.(?:menu|toggle|number|button|string)\((?:'[^']*' if [^']*? else )?'([^']+)'", source))
        names |= set(re.findall(r"self\.button\('([^']+)' if", source)) | {'아닐 때', '못 찾으면'}
        self.assertGreater(len(names), 60)
        self.assertEqual(sorted(n for n in names if not help_words.panel(n)), [])

    def test_lines_are_short_and_end_alike(self):
        for table in (help_words.PANEL, help_words.MORE, help_words.LIST, help_overlay.ADDS):
            for name, words in table.items():
                self.assertLess(len(words), 48, name)
                self.assertRegex(words, r'(요|세요)$', name)


if __name__ == '__main__':
    unittest.main()
