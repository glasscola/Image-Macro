"""The two looks of the window (12-24): 기본 모드 and 다크 모드."""
import ast
import colorsys
import re
import unittest
from pathlib import Path

import ui_theme as t

SRC = Path(__file__).resolve().parent
OLD = {'mask_editor.py', 'workflow_editor.py'}         # not used by the program
MICE = {'mouse_overlay.py'}                            # the nodes' own mouse colours


def light(color):
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda v: v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4
    return .2126 * f(r) + .7152 * f(g) + .0722 * f(b)


def contrast(a, b):
    a, b = sorted((light(a), light(b)), reverse=True)
    return (a + .05) / (b + .05)


class ThemeTest(unittest.TestCase):
    def tearDown(self):
        t.set_look('basic')

    def test_every_colour_is_there_in_both_looks(self):
        for look in ('basic', 'dark'):
            t.set_look(look)
            for name in (*t.LOOKS, *t.SAME_NAMES):
                self.assertRegex(getattr(t, name), r'^#[0-9A-Fa-f]{6}$', f'{look} {name}')

    def test_an_unknown_look_is_the_basic_one(self):
        t.set_look('neon')
        self.assertEqual(t.LOOK[0], 'basic')

    def test_words_can_be_read(self):
        for look in ('basic', 'dark'):
            t.set_look(look)
            for ink, ground in (('INK', 'WHITE'), ('MUTED', 'WHITE'), ('INK', 'SOFT'), ('MUTED', 'SOFT'), ('ACCENT', 'WHITE'),
                                ('RED', 'WHITE'), ('GREEN', 'WHITE'), ('AMBER', 'WHITE')):
                self.assertGreaterEqual(contrast(getattr(t, ink), getattr(t, ground)), 4.5, f'{look} {ink} on {ground}')

    def test_no_colour_is_taken_when_a_module_loads(self):
        """It would stay the basic one in the dark look."""
        names = set(t.LOOKS) | set(t.SAME_NAMES) | {'KINDS'}
        for path in SRC.glob('*.py'):
            if path.name.startswith('test_') or path.name in OLD | {'ui_theme.py'}:
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'))

            def visit(node, where):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.Lambda)):
                        for value in (*child.args.defaults, *(d for d in child.args.kw_defaults if d)):
                            check(value)
                        continue
                    check(child, False)
                    visit(child, where)

            def check(node, deep=True):
                for q in ast.walk(node) if deep else (node,):
                    if isinstance(q, ast.Attribute) and isinstance(q.value, ast.Name) and q.value.id == 't' and q.attr in names:
                        self.fail(f'{path.name}:{q.lineno} takes t.{q.attr} while loading')
            visit(tree, path.name)

    def test_no_teal_is_left(self):
        for path in SRC.glob('*.py'):
            if path.name.startswith('test_') or path.name in OLD | MICE:
                continue
            for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                for found in re.findall(r'#[0-9a-fA-F]{6}\b', line):
                    r, g, b = (int(found[i:i + 2], 16) / 255 for i in (1, 3, 5))
                    h, s, _ = colorsys.rgb_to_hsv(r, g, b)
                    self.assertFalse(155 <= h * 360 <= 198 and s > .12, f'{path.name}:{n} {found}')


if __name__ == '__main__':
    unittest.main()
