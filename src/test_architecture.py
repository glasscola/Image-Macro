"""Standing checks for every change (12-22, T82; docs/DEVELOPMENT.md).

These run with the unit suite, so a new chat or a new account applies them
without being told:

- every outside package the program imports has an A row in
  docs/licenses/LICENSES.md (commercial use and shipping confirmed), and the
  packages removed for licence reasons stay out;
- no new import cycle among the program's modules, and the cycles that are
  left do not grow;
- long functions do not multiply (a ratchet: the limits only go down);
- every thread pool the program makes is shut down in the same module;
- project, settings and recovery files are written only through durable.py.
"""
import ast
import os
import re
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
LICENSES = SRC.parent / 'docs' / 'licenses' / 'LICENSES.md'

# import name -> the row's name in LICENSES.md
PACKAGES = {'numpy': 'numpy', 'cv2': 'opencv-python', 'PIL': 'Pillow', 'tkinterdnd2': 'tkinterdnd2',
            'winrt': 'winrt-runtime', 'comtypes': 'comtypes'}
REMOVED = {'pynput', 'pystray', 'pyautogui', 'mouseinfo', 'pymsgbox', 'pyscreeze'}

# Ratchets, set from the code of 12-22 after T80-T83. Lower them when the code gets
# better; raising one needs a reason written next to it.
MAX_LONG_FUNCTIONS = 19        # functions longer than 80 lines
MAX_FUNCTION_LINES = 250       # batch_test_ui.batch_test_dialog
MAX_CYCLE_GROUPS = 0        # T83: 2 groups (12 + 2 modules) -> none
MAX_LARGEST_CYCLE = 0
# A pool made in a Runner part is shut down where the Runner's run ends.
POOL_OWNER = {'core_wait': 'core'}


def product_modules():
    for path in sorted(SRC.glob('*.py')):
        if not path.name.startswith('test_'):
            yield path.stem, path, ast.parse(path.read_text(encoding='utf-8'))


def imported(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name.split('.')[0]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node, node.module.split('.')[0]


def cycles(graph):
    index, low, stack, on, out, counter = {}, {}, [], set(), [], [0]

    def visit(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in graph[v]:
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                out.append(sorted(comp))
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 5000))
    try:
        for v in graph:
            if v not in index:
                visit(v)
    finally:
        sys.setrecursionlimit(old)
    return out


def own_names(node):
    """(bases, methods, attributes set on self) of a class."""
    methods = {m.name for m in node.body if isinstance(m, ast.FunctionDef) and not m.decorator_list}
    kept = {(t.attr, t.lineno) for t in ast.walk(node) if isinstance(t, ast.Attribute) and isinstance(t.ctx, ast.Store)
            and isinstance(t.value, ast.Name) and t.value.id == 'self'}
    return [b.id for b in node.bases if isinstance(b, ast.Name)], methods, kept


class StandingChecks(unittest.TestCase):
    def test_no_value_takes_the_name_of_a_method(self):
        """12-26: self.run_shown = '' in App hid App.run_shown: 실행 did nothing, and 85 test files passed."""
        classes = {n.name: own_names(n) for _, _, tree in self.modules for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}

        def family(name, seen):
            if name in classes and name not in seen:
                seen.append(name)
                for base in classes[name][0]:
                    family(base, seen)
            return seen
        for name in classes:
            parts = family(name, [])
            methods = set().union(*(classes[p][1] for p in parts))
            self.assertEqual([(p, a, line) for p in parts for a, line in classes[p][2] if a in methods], [], name)

    @classmethod
    def setUpClass(cls):
        cls.modules = list(product_modules())
        cls.names = {name for name, _, _ in cls.modules}

    def test_outside_packages_are_licensed_for_sale(self):
        rows = {}
        for line in LICENSES.read_text(encoding='utf-8').splitlines():
            cells = [c.strip() for c in line.split('|')]
            if len(cells) > 3 and cells[1]:
                rows[cells[1]] = cells[-2]
        stdlib = set(sys.stdlib_module_names)
        for name, path, tree in self.modules:
            for node, top in imported(tree):
                if top in self.names or top in stdlib:
                    continue
                with self.subTest(module=name, package=top):
                    self.assertNotIn(top.lower(), REMOVED, 'removed for licence reasons')
                    self.assertIn(top, PACKAGES, 'a new outside package: add its row to LICENSES.md '
                                                 'and to PACKAGES here once it is grade A')
                    row = next((grade for title, grade in rows.items() if title.startswith(PACKAGES[top])), '')
                    self.assertRegex(row, r'^\**A\b', f'{PACKAGES[top]} is not grade A in LICENSES.md')

    def test_no_new_import_cycle(self):
        graph = {name: {top for _, top in imported(tree) if top in self.names and top != name}
                 for name, _, tree in self.modules}
        found = cycles(graph)
        self.assertLessEqual(len(found), MAX_CYCLE_GROUPS, found)
        self.assertLessEqual(max((len(c) for c in found), default=0), MAX_LARGEST_CYCLE, found)

    def test_long_functions_do_not_multiply(self):
        long = []
        for name, _, tree in self.modules:
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    size = node.end_lineno - node.lineno + 1
                    if size > 80:
                        long.append((size, f'{name}.{node.name}'))
        self.assertLessEqual(len(long), MAX_LONG_FUNCTIONS, sorted(long, reverse=True))
        self.assertLessEqual(max(long, default=(0, ''))[0], MAX_FUNCTION_LINES, max(long, default=None))

    def test_every_thread_pool_is_shut_down_in_its_module(self):
        for name, path, _ in self.modules:
            text = path.read_text(encoding='utf-8')
            if re.search(r'\bThreadPoolExecutor\(', text):
                owner = (SRC / f'{POOL_OWNER.get(name, name)}.py').read_text(encoding='utf-8')
                with self.subTest(module=name):
                    self.assertTrue(re.search(r'\.shutdown\(|with ThreadPoolExecutor\(', owner),
                                    'a pool made here is never shut down here')

    def test_project_settings_and_recovery_files_go_through_durable(self):
        for name in ('core', 'settings', 'autosave'):
            text = (SRC / f'{name}.py').read_text(encoding='utf-8')
            with self.subTest(module=name):
                self.assertIn('durable.write_text', text)
                direct = [n for n, line in enumerate(text.splitlines(), 1)
                          if re.search(r'(?<!durable)\.write_text\(|\bos\.replace\(', line)]
                self.assertEqual(direct, [], 'write through durable.write_text')


if __name__ == '__main__':
    unittest.main()
