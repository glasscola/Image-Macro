"""P0/P1 user scenarios (2026-12-21): list edit -> repeat -> preset ->
save/reopen -> run; five-area result window -> save scene -> repeat."""
import copy, os, tempfile, threading, time, unittest
import numpy as np
from PIL import Image
import core
import editor_model as em
from core import Runner, project, step


def point(x):
    return dict(step('point'), x=x, y=20)


def run(p, capture=None, timeout=8, on_event=None):
    logs, inputs = [], []

    def emit(*a):
        logs.append(a)
        if on_event:
            on_event(*a)
    r = Runner(p, emit, capture=capture or (lambda roi: Image.new('RGB', (240, 160))),
               output=lambda *a: inputs.append(a))
    t = threading.Thread(target=r.run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        r.cancel.set()
        t.join(2)
    return [a[1] for a in inputs], logs


class ListFlowPreset(unittest.TestCase):
    def test_repeat_preset_reopen_restore(self):
        p = project()
        steps = [point(i) for i in range(1, 6)]
        p['steps'] = copy.deepcopy(steps)
        # 2~4 into a repeat of 3 (what the flow view's 'group into repeat' makes)
        loop = step('loop')
        loop.update(count=3, children=p['steps'][1:4])
        p['steps'] = [p['steps'][0], loop, p['steps'][4]]
        self.assertEqual(run(p)[0], [1, 2, 3, 4, 2, 3, 4, 2, 3, 4, 5])
        # preset: 3 and 4 off (made from the list, original kept on)
        work = copy.deepcopy(p)
        for s in core.walk(work['steps']):
            if s['kind'] == 'point' and s['x'] in (3, 4):
                s['enabled'] = False
        preset = em.make_preset(work, '3·4 끄기')
        p['presets'] = [preset]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'flow.imacro.json')
            core.save(p, path)
            again = core.load(path)
        self.assertEqual(again['presets'][0]['off'], preset['off'])
        self.assertEqual(run(em.apply_preset(again, again['presets'][0]))[0], [1, 2, 2, 2, 5])
        # the project itself is unchanged: the original order comes back
        self.assertEqual(run(again)[0], [1, 2, 3, 4, 2, 3, 4, 2, 3, 4, 5])

    def test_nested_two_by_three_and_break(self):
        inner = step('loop')
        inner.update(count=3, children=[point(3)])
        outer = step('loop')
        outer.update(count=2, children=[point(2), inner])
        self.assertEqual(run(dict(project(), steps=[point(1), outer, point(9)]))[0], [1, 2, 3, 3, 3, 2, 3, 3, 3, 9])
        brk = step('loop')
        brk.update(count=5, children=[point(1), step('break'), point(2)])
        self.assertEqual(run(dict(project(), steps=[brk, point(9)]))[0], [1, 9])

    def test_hundred_rounds_exact(self):
        loop = step('loop')
        loop.update(count=100, children=[point(1)])
        xs, _ = run(dict(project(), steps=[loop, point(9)]), timeout=20)
        self.assertEqual(xs, [1] * 100 + [9])


class ResultWindow(unittest.TestCase):
    """Five result cells: go on only when 1, 3, 5 changed and 2, 4 stayed,
    then save the scene once per round (local mock frames only)."""
    CELLS = [(10 + 45 * i, 40, 40, 40) for i in range(5)]

    def frame(self, changed):
        im = Image.new('RGB', (240, 160), (20, 20, 30))
        for i in changed:
            x, y, w, h = self.CELLS[i]
            im.paste((240, 240, 240), (x, y, x + w, y + h))
        return im

    def scenario(self, changed, rounds=3, timeout=1.5):
        area = step('area')
        area.update(areas=[dict(id=f'칸{i + 1}', rect=list(c), want='unchanged' if i in (1, 3) else 'changed')
                           for i, c in enumerate(self.CELLS)], area_match='all', timeout=timeout, failure='skip')
        folder = tempfile.mkdtemp()
        snap = step('snap')
        snap.update(snap=dict(name='결과', folder=folder, stable=.15), timeout=3.)
        area['children'] = [snap]
        loop = step('loop')
        loop.update(count=rounds, children=[area, dict(step('delay'), seconds=.05)])
        entered = [time.monotonic()]

        def seen(kind, value=None):
            if kind == 'active' and value == area['id']:
                entered[0] = time.monotonic()
        base, after = self.frame(()), self.frame(changed)
        xs, logs = run(dict(project(), steps=[loop]), capture=lambda roi: after if time.monotonic() - entered[0] > .25 else base,
                       timeout=20, on_event=seen)
        return sorted(os.listdir(folder)), logs

    def test_right_combination_saves_once_per_round(self):
        files, logs = self.scenario((0, 2, 4))
        self.assertEqual(len(files), 3, files)
        self.assertIn(('state', '완료'), logs)

    def test_every_other_combination_saves_nothing(self):
        import itertools
        wrong = 0
        for n in range(6):
            for changed in itertools.combinations(range(5), n):
                if set(changed) == {0, 2, 4}:
                    continue
                if n in (1, 4) and changed not in ((0,), (1, 2, 3, 4)):
                    continue            # a representative half of the 31 (time); all 32 run in area_change's tests
                files, _ = self.scenario(changed, rounds=1, timeout=.6)
                wrong += len(files)
        self.assertEqual(wrong, 0)


if __name__ == '__main__':
    unittest.main()
