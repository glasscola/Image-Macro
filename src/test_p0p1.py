"""P0/P1 2026-12-21: run scope, repeat ends, run speed."""
import copy
import threading
import time
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image
import core
import run_scope
from core import project, step, Runner, encode_image
from automation_errors import OutOfScope


def point(x, y=20):
    return dict(step('point'), x=x, y=y)


class Base(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(19)
        self.template = Image.fromarray(rng.integers(30, 245, (24, 36, 3), dtype=np.uint8))
        self.empty = Image.new('RGB', (240, 160), (32, 48, 64))
        self.shown = self.empty.copy()
        self.shown.paste(self.template, (70, 55))
        self.frame = self.empty
        self.p = project()
        self.p['images']['target'] = dict(name='끝 표시', data=encode_image(self.template))

    def run_steps(self, steps, timeout=5, sent=lambda _: None, **extra):
        p = copy.deepcopy(self.p)
        p['steps'] = steps
        p.update(extra)
        self.logs, self.inputs = [], []
        r = Runner(p, lambda *a: self.logs.append(a), capture=lambda roi: self.frame,
                   output=lambda *a: (self.inputs.append(a), sent(len(self.inputs))))
        t = threading.Thread(target=r.run, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            r.cancel.set()
            t.join(2)
        return r

    def xs(self):
        return [a[1] for a in self.inputs]


class RepeatTests(Base):
    def test_one_then_three_rounds_then_five(self):
        loop = step('loop')
        loop['count'] = 3
        loop['children'] = [point(2), point(3), point(4)]
        self.run_steps([point(1), loop, point(5)])
        self.assertEqual(self.xs(), [1, 2, 3, 4, 2, 3, 4, 2, 3, 4, 5])

    def test_disabled_steps_are_skipped(self):
        a, b, c, d, e = (point(i) for i in range(1, 6))
        c['enabled'] = d['enabled'] = False
        self.run_steps([a, b, c, d, e])
        self.assertEqual(self.xs(), [1, 2, 5])

    def test_empty_or_all_disabled_loop_refused(self):
        loop = step('loop')
        with self.assertRaises(ValueError):
            core.validate(dict(copy.deepcopy(self.p), steps=[loop]))
        child = point(1)
        child['enabled'] = False
        loop['children'] = [child]
        with self.assertRaises(ValueError):
            core.validate(dict(copy.deepcopy(self.p), steps=[loop]))
        # Opening a draft with an empty loop still works.
        core.validate(dict(copy.deepcopy(self.p), steps=[loop]), ready=False)

    def test_time_end(self):
        loop = step('loop')
        loop.update(end='time', end_seconds=.3, children=[point(1), dict(step('delay'), seconds=.05)])
        started = time.perf_counter()
        self.run_steps([loop, point(9)])
        took = time.perf_counter() - started
        self.assertLess(took, 2)
        self.assertEqual(self.xs()[-1], 9)
        self.assertGreater(len(self.inputs), 2)

    def test_forever_with_round_cap(self):
        loop = step('loop')
        loop.update(end='forever', max_rounds=4, children=[point(1)])
        self.run_steps([loop, point(9)])
        self.assertEqual(self.xs(), [1, 1, 1, 1, 9])

    def test_forever_stops_on_cancel(self):
        loop = step('loop')
        loop.update(end='forever', children=[point(1), dict(step('delay'), seconds=.02)])
        r = self.run_steps([loop], timeout=.3)
        self.assertTrue(r.cancel.is_set())
        self.assertIn(('state', '정지됨'), self.logs)

    def test_appear_end_before_round(self):
        self.frame = self.shown
        loop = step('loop')
        loop.update(end='appear', watch='target', watch_timing='before', stable=1, children=[point(1)])
        self.run_steps([loop, point(9)])
        self.assertEqual(self.xs(), [9])

    def test_no_round_after_the_end_its_own_click_brought(self):
        """The end shows .1 s after the click: seen before the next round presses again (12-27)."""
        self.frame = self.empty
        loop = step('loop')
        loop.update(end='appear', watch='target', stable=1, children=[point(1)])

        def sent(n):
            if n == 4:
                threading.Timer(.1, lambda: setattr(self, 'frame', self.shown)).start()
        self.run_steps([loop, point(9)], timeout=20, sent=sent)
        self.assertEqual(self.xs(), [1, 1, 1, 1, 9])

    def test_appear_end_after_round(self):
        self.frame = self.shown
        loop = step('loop')
        loop.update(end='appear', watch='target', watch_timing='after', stable=1, children=[point(1), point(2)])
        self.run_steps([loop, point(9)])
        self.assertEqual(self.xs(), [1, 2, 9])

    def test_disappear_end(self):
        self.frame = self.empty
        loop = step('loop')
        loop.update(end='disappear', watch='target', watch_timing='before', stable=1, children=[point(1)])
        self.run_steps([loop, point(9)])
        self.assertEqual(self.xs(), [9])

    def test_a_step_that_needed_the_thorough_look_starts_with_it(self):
        # 12-24: a condition on a busy screen searched twice each time (about
        # 160 + 300 ms); found or not, the thorough look alone says the same.
        import core
        budgets = []

        def probe(self, s, *a, budget=1, **k):
            budgets.append(budget)
            common = dict(found=False, point=None, reason='', score=0.)
            return dict(common, status='incomplete', code='budget') if budget < core.PROOF_BUDGET else dict(common, status='not_found', code='none')
        p = core.project()
        p['images'] = {'a': dict(name='A', data=core.encode_image(Image.new('RGB', (20, 20), (200, 30, 30))), roi=None)}
        s = dict(core.step('condition'), image='a')
        p['steps'] = [dict(core.step('loop'), count=3, children=[s])]
        r = core.Runner(p, lambda *e: None, capture=lambda roi: Image.new('RGB', (50, 50)), output=lambda *a: None)
        r.native_capture = False
        with patch.object(core.Runner, 'probe', probe):
            r.execute(p['steps'])
        self.assertEqual(budgets, [1] + [core.PROOF_BUDGET] * 3)

    def test_disappear_end_is_proven_on_a_busy_screen(self):
        # 12-24 (long flows): one look at a screen full of like shapes stops at
        # its candidate limit, 'undecided' every time: the group never ended
        # (35 clicks too many). A thorough look decides, as a condition's does.
        looks = []

        def probe(runner, s, image=None, *, budget=1, **kw):
            looks.append(budget)
            limit = dict(found=False, status='incomplete', code='budget', reason='', point=None, box=None, score=0.)
            return limit if budget < 16 else dict(limit, status='not_found', code='none')
        loop = step('loop')
        loop.update(end='disappear', watch='target', stable=1, children=[point(1)], max_rounds=3)
        for timing, rounds in (('before', []), ('after', [1]), ('during', [1])):
            loop['watch_timing'] = timing
            with self.subTest(timing), patch.object(Runner, 'probe', probe):
                self.run_steps([copy.deepcopy(loop), point(9)])
                self.assertEqual(self.xs()[-1], 9)
                self.assertLessEqual(len(self.xs()), len(rounds) + 1)

    def test_appear_needs_image(self):
        loop = step('loop')
        loop.update(end='appear', children=[point(1)])
        with self.assertRaises(ValueError):
            core.validate(dict(copy.deepcopy(self.p), steps=[loop]))

    def test_bad_end_refused(self):
        loop = step('loop')
        loop.update(end='sometimes', children=[point(1)])
        with self.assertRaises(ValueError):
            core.validate(dict(copy.deepcopy(self.p), steps=[loop]), ready=False)


class SpeedTests(Base):
    def wait_took(self, speed):
        d = dict(step('delay'), seconds=.3)
        started = time.perf_counter()
        self.run_steps([d], run_speed=speed)
        return time.perf_counter() - started

    def test_speed_scales_user_waits(self):
        slow, fast = self.wait_took(.5), self.wait_took(1.5)
        self.assertGreater(slow, .55)
        self.assertLess(fast, .45)

    def test_paced(self):
        r = Runner.__new__(Runner)
        for speed, want in ((.5, 6), (1., 3), (1.5, 2)):
            r.speed = speed
            self.assertAlmostEqual(r.paced(3), want)

    def test_speed_range(self):
        for bad in (.4, 1.6):
            with self.assertRaises(ValueError):
                core.validate(dict(copy.deepcopy(self.p), steps=[point(1)], run_speed=bad), ready=False)


class ScopeTests(Base):
    DISPLAYS = [dict(device='\\\\.\\DISPLAY1', rect=[0, 0, 1920, 1080]),
                dict(device='\\\\.\\DISPLAY2', rect=[1920, 0, 1280, 1024])]

    def test_validate(self):
        run_scope.validate(None)
        run_scope.validate({'kind': 'rect', 'roi': [0, 0, 100, 100]})
        for bad in ({'kind': 'x'}, {'kind': 'rect', 'roi': [0, 0, 2, 2]}, {'kind': 'monitor', 'monitor': ''}):
            with self.assertRaises(ValueError):
                run_scope.validate(bad)

    def test_allowed_and_missing(self):
        scope = {'kind': 'monitor', 'monitor': '\\\\.\\DISPLAY2'}
        self.assertEqual(run_scope.allowed(scope, self.DISPLAYS, None), (1920, 0, 1280, 1024))
        with self.assertRaises(OutOfScope):
            run_scope.allowed({'kind': 'monitor', 'monitor': '\\\\.\\DISPLAY9'}, self.DISPLAYS, None)
        with self.assertRaises(OutOfScope):
            run_scope.allowed({'kind': 'window', 'window': {'title': 't'}}, self.DISPLAYS, lambda w: None)

    def test_narrow_never_widens(self):
        limit = (0, 0, 100, 100)
        self.assertEqual(run_scope.narrow(None, limit), limit)
        self.assertEqual(run_scope.narrow((50, 50, 100, 100), limit), (50, 50, 50, 50))
        with self.assertRaises(OutOfScope):
            run_scope.narrow((200, 200, 10, 10), limit)

    def test_drag_middle_points_checked(self):
        pts = run_scope.points_of('drag', (10, 10, 90, 10, .1), None)
        self.assertGreater(len(pts), 10)
        run_scope.check_points((0, 0, 100, 100), pts)
        # Both ends inside, the path leaves the area.
        bent = run_scope.points_of('drag', (10, 10, 90, 10, .1), None) + [(150, 50)]
        with self.assertRaises(OutOfScope):
            run_scope.check_points((0, 0, 100, 100), bent)

    def test_click_outside_stops_run_without_input(self):
        r = self.run_steps([point(10), point(500), point(20)], run_scope={'kind': 'rect', 'roi': [0, 0, 100, 100]})
        self.assertEqual(self.xs(), [10])
        self.assertFalse(any(a == ('state', '완료') for a in self.logs))

    def test_click_inside_runs(self):
        self.run_steps([point(10), point(20)], run_scope={'kind': 'rect', 'roi': [0, 0, 100, 100]})
        self.assertEqual(self.xs(), [10, 20])
        self.assertIn(('state', '완료'), self.logs)


class FailureTests(Base):
    def missing(self, how, **extra):
        s = step('image')
        s.update(image='target', timeout=.1, failure=how, children=[point(7)], **extra)
        return s

    def test_skip(self):
        self.run_steps([point(1), self.missing('skip'), point(2)])
        self.assertEqual(self.xs(), [1, 2])

    def test_stop(self):
        self.run_steps([point(1), self.missing('stop'), point(2)])
        self.assertEqual(self.xs(), [1])
        self.assertIn(('state', '오류'), self.logs)

    def test_retry_then_stop(self):
        self.run_steps([self.missing('retry', fail_retries=2), point(2)])
        self.assertEqual(self.xs(), [])
        tries = [a for a in self.logs if a[0] == 'log' and '실패해서 다시' in a[1]]
        self.assertEqual(len(tries), 2)

    def test_retry_never_repeats_sent_input(self):
        s = step('loop')
        s.update(count=1, failure='retry', fail_retries=3, children=[point(1), self.missing('stop')])
        self.run_steps([s])
        self.assertEqual(self.xs(), [1])

    def test_goto_and_cycle_cap(self):
        a = point(1)
        b = self.missing('goto', fail_target=a['id'])
        gap, core.JUMP_GAP = core.JUMP_GAP, 0.
        try:
            self.run_steps([a, b], timeout=20)
        finally:
            core.JUMP_GAP = gap
        self.assertEqual(len(self.inputs), core.JUMP_CAP + 1)
        self.assertIn(('state', '오류'), self.logs)

    def test_bad_failure_refused(self):
        s = point(1)
        s['failure'] = 'explode'
        with self.assertRaises(ValueError):
            core.validate(dict(copy.deepcopy(self.p), steps=[s]), ready=False)


class PreflightTests(Base):
    def check(self, steps, **extra):
        import editor_model as em
        p = copy.deepcopy(self.p)
        p['steps'] = steps
        p.update(extra)
        return em.preflight(p, [0], displays=ScopeTests.DISPLAYS)

    def test_clean(self):
        errors, notices = self.check([point(1)])
        self.assertEqual((errors, notices), ([], []))

    def test_empty_loop_is_error_with_step(self):
        loop = step('loop')
        off = point(1)
        off['enabled'] = False
        loop['children'] = [off]
        errors, notices = self.check([loop])
        self.assertIn((0, loop['id'], '반복 안에 켜진 단계가 없어요.'), errors)
        self.assertTrue(any('꺼진 단계 1개' in n[2] for n in notices))

    def test_off_loop_not_checked(self):
        loop = step('loop')
        loop['enabled'] = False
        self.assertEqual(self.check([loop, point(1)])[0], [])

    def test_missing_monitor_is_error(self):
        errors, _ = self.check([point(1)], run_scope={'kind': 'monitor', 'monitor': '\\\\.\\DISPLAY9'})
        self.assertTrue(errors and errors[0][1] is None)

    def test_unreachable_after_stop_is_notice(self):
        after = point(2)
        errors, notices = self.check([point(1), step('stop'), after])
        self.assertEqual(errors, [])
        self.assertTrue(any(n[1] == after['id'] for n in notices))

    def test_goto_target_must_exist(self):
        s = point(1)
        s.update(failure='goto', fail_target='nowhere')
        self.assertTrue(self.check([s])[0])
        a = point(2)
        s['fail_target'] = a['id']
        self.assertEqual(self.check([a, s])[0], [])

    def test_speed_and_forever_notices(self):
        loop = step('loop')
        loop.update(end='forever', children=[point(1)])
        _, notices = self.check([loop], run_speed=1.5)
        texts = ' '.join(n[2] for n in notices)
        self.assertIn('1.5배', texts)
        self.assertIn('끝나지 않는 반복', texts)


class PresetTests(Base):
    def test_apply_on_copy(self):
        import editor_model as em
        a, b = point(1), point(2)
        self.p['steps'] = [a, b]
        b['enabled'] = False
        preset = em.make_preset(self.p, '빠르게')
        b['enabled'] = True
        preset['run_speed'] = 1.5
        out = em.apply_preset(self.p, preset)
        self.assertEqual(out['run_speed'], 1.5)
        self.assertFalse(out['steps'][1]['enabled'])
        self.assertTrue(self.p['steps'][1]['enabled'])      # the project itself is unchanged
        self.p['presets'] = [preset]
        core.validate(copy.deepcopy(self.p))

    def test_cannot_widen_scope(self):
        import editor_model as em
        self.p['steps'] = [point(1)]
        self.p['run_scope'] = {'kind': 'rect', 'roi': [0, 0, 100, 100]}
        preset = em.make_preset(self.p, 'x')
        preset['run_scope'] = None
        with self.assertRaises(ValueError):
            em.apply_preset(self.p, preset, displays=ScopeTests.DISPLAYS)
        preset['run_scope'] = {'kind': 'rect', 'roi': [0, 0, 500, 500]}
        with self.assertRaises(ValueError):
            em.apply_preset(self.p, preset, displays=ScopeTests.DISPLAYS)
        preset['run_scope'] = {'kind': 'rect', 'roi': [10, 10, 50, 50]}
        self.assertEqual(em.apply_preset(self.p, preset, displays=ScopeTests.DISPLAYS)['run_scope']['roi'], [10, 10, 50, 50])


class SectionTests(Base):
    def test_span_and_trial_caps(self):
        import preview_page as pp
        loop = step('loop')
        loop.update(end='forever', children=[point(3)])
        steps = [point(1), point(2), loop, point(4)]
        self.p['steps'] = steps
        self.assertEqual(pp.span(steps, loop['children'][0]['id'], 'from'), [loop['id'], steps[3]['id']])
        self.assertEqual(pp.span(steps, steps[1]['id'], 'to'), [steps[0]['id'], steps[1]['id']])
        view = pp.trial(self.p, 0, pp.span(steps, loop['id'], 'from'))
        self.assertEqual([s['id'] for s in view['steps']], [loop['id'], steps[3]['id']])
        self.assertEqual(view['steps'][0]['max_rounds'], pp.TRIAL_ROUNDS)
        with self.assertRaises(pp.Refused):
            pp.span(steps, None, 'from')


class AreaSnapTests(Base):
    def changing(self, after=.25):
        started = time.monotonic()
        lit = self.empty.copy()
        lit.paste((255, 255, 255), (20, 20, 80, 80))
        return lambda roi: lit if time.monotonic() - started > after else self.empty

    def run_with(self, steps, capture, timeout=5):
        p = copy.deepcopy(self.p)
        p['steps'] = steps
        self.logs, self.inputs = [], []
        r = Runner(p, lambda *a: self.logs.append(a), capture=capture, output=lambda *a: self.inputs.append(a))
        t = threading.Thread(target=r.run, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            r.cancel.set()
            t.join(2)
        return r

    def area_step(self, **extra):
        s = step('area')
        s.update(areas=[dict(id='a', rect=[20, 20, 60, 60]), dict(id='b', rect=[150, 100, 40, 40])],
                 area_match='any', timeout=3., children=[point(7)])
        s.update(extra)
        return s

    def test_area_change_runs_children(self):
        self.run_with([self.area_step(), point(9)], self.changing())
        self.assertEqual(self.xs(), [7, 9])

    def test_area_all_needs_both(self):
        self.run_with([self.area_step(area_match='all', timeout=.8, failure='skip'), point(9)], self.changing(.1))
        self.assertEqual(self.xs(), [9])

    def test_area_validation(self):
        s = self.area_step()
        s['areas'] = []
        with self.assertRaises(ValueError):
            core.validate(dict(copy.deepcopy(self.p), steps=[s]), ready=False)

    def test_snap_saves_exact_frame(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            s = step('snap')
            s.update(snap=dict(name='장면', folder=folder, stable=.2, fmt='png'), timeout=4.)
            self.run_with([s, point(9)], lambda roi: self.shown)
            self.assertEqual(self.xs(), [9])
            files = os.listdir(folder)
            self.assertEqual(len(files), 1)
            saved = np.asarray(Image.open(os.path.join(folder, files[0])).convert('RGB'))
            self.assertTrue((saved == np.asarray(self.shown)).all())

    def test_snap_waits_for_marker(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            s = step('snap')
            s.update(snap=dict(name='x', folder=folder, stable=.1, markers=['target']), timeout=.8, failure='skip')
            self.run_with([s, point(9)], lambda roi: self.empty)
            self.assertEqual(os.listdir(folder), [])
            self.assertEqual(self.xs(), [9])


class ReviewT09Tests(Base):
    """Independent review T09 (2026-12-21): each finding reproduced."""
    def fast_fail(self, target):
        s = point(500)               # outside the scope below: fails at once, nothing sent
        s.update(failure='goto', fail_target=target)
        return s

    def patched(self, **values):
        old = {k: getattr(core, k) for k in values}
        for k, v in values.items():
            setattr(core, k, v)
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in old.items()])

    def test_s4_jumps_are_spaced(self):
        """A step that fails at once no longer fires its jump target
        back-to-back: JUMP_GAP between two jumps."""
        self.patched(JUMP_CAP=5)
        a = point(1)
        b = step('image')
        b.update(image="target", timeout=.1, failure="goto", fail_target=a["id"], children=[point(7)])
        began = time.monotonic()
        self.run_steps([a, b], timeout=10)
        self.assertEqual(len(self.inputs), 6)
        self.assertGreaterEqual(time.monotonic() - began, 5 * core.JUMP_GAP * .9)

    def test_f5_count_is_per_chain(self):
        """Jumps far apart never add up to the cycle cap."""
        self.patched(JUMP_CAP=2, JUMP_GAP=0., JUMP_WINDOW=0.)
        a = point(1)
        b = step('image')
        b.update(image='target', timeout=.1, failure='goto', fail_target=a['id'], children=[point(7)])
        self.run_steps([a, b], timeout=1.5)
        self.assertGreater(len(self.inputs), 4)
        self.assertNotIn(('state', '오류'), self.logs)

    def test_f9_goto_self_refused(self):
        s = point(1)
        s.update(failure='goto', fail_target=s['id'])
        with self.assertRaises(ValueError):
            core.validate(dict(copy.deepcopy(self.p), steps=[s]), ready=False)
        import editor_model as em
        p = dict(copy.deepcopy(self.p), steps=[s])
        self.assertTrue(em.preflight(p, [0], displays=ScopeTests.DISPLAYS)[0])

    def test_f4_board_top_goto_is_error(self):
        import editor_model as em
        a, b = point(1), point(2)
        b.update(failure='goto', fail_target=a['id'])
        p = dict(copy.deepcopy(self.p), steps=[a, b], board=True)
        self.assertTrue(any('노드 매크로' in e[2] for e in em.preflight(p, [0], displays=ScopeTests.DISPLAYS)[0]))
        p['board'] = False
        self.assertEqual(em.preflight(p, [0], displays=ScopeTests.DISPLAYS)[0], [])

    def test_s5_preset_never_turns_a_step_on(self):
        import editor_model as em
        a, b, c = point(1), point(2), point(3)
        self.p['steps'] = [a, b]
        preset = em.make_preset(self.p, 'x')
        b['enabled'] = False                  # switched off after the preset
        c['enabled'] = False                  # added (off) after the preset
        self.p['steps'].append(c)
        out = em.apply_preset(self.p, preset)
        self.assertEqual([s['enabled'] for s in out['steps']], [True, False, False])

    def test_s5_preset_of_another_tab_refused(self):
        import editor_model as em
        self.p['steps'] = [point(1)]
        preset = em.make_preset(self.p, 'x')
        self.p['steps'] = [point(2)]          # a different list (tab removed or moved)
        with self.assertRaises(ValueError):
            em.apply_preset(self.p, preset)

    def scoped_runner(self, centre):
        p = dict(copy.deepcopy(self.p), steps=[point(1)], run_scope={'kind': 'rect', 'roi': [0, 0, 100, 100]})
        r = Runner(p, lambda *a: None, capture=lambda roi: self.frame, output=lambda *a: None)
        r.layout = lambda: (None, ScopeTests.DISPLAYS, lambda w: None)
        r.output = None                       # as a real run: the focus check applies
        pressed = []
        r.press = lambda kind, name, down: pressed.append((kind, name, down))
        old = run_scope.foreground_center
        run_scope.foreground_center = lambda: centre
        self.addCleanup(setattr, run_scope, 'foreground_center', old)
        return r, pressed

    def test_s2_resume_rechecks_focus(self):
        r, pressed = self.scoped_runner((500, 500))
        with self.assertRaises(OutOfScope):
            r.resume_inputs(([('key', 'a')], None))
        self.assertEqual(pressed, [])
        r2, pressed2 = self.scoped_runner((50, 50))
        r2.input = type('I', (), {'move_to': lambda *a: None})()
        r2.resume_inputs(([('key', 'a')], None))
        self.assertEqual(pressed2, [('key', 'a', True)])

    def test_s2_resume_rechecks_held_button_position(self):
        r, pressed = self.scoped_runner((50, 50))
        with self.assertRaises(OutOfScope):
            r.resume_inputs(([('button', 'left')], (400, 400)))
        self.assertEqual(pressed, [])

    def test_s1_focus_check_after_focus_change(self):
        r, _ = self.scoped_runner((900, 900))
        with self.assertRaises(OutOfScope):
            r.guard_focus('event')

    def test_f2_area_outside_scope_stops(self):
        s = step('area')
        s.update(areas=[dict(id='a', rect=[150, 100, 40, 40])], timeout=1., children=[point(7)])
        self.run_steps([s, point(9)], run_scope={'kind': 'rect', 'roi': [0, 0, 100, 100]})
        self.assertEqual(self.xs(), [])
        self.assertIn(('state', '오류'), self.logs)

    def test_f1_time_end_ends_an_endless_area_wait(self):
        area = step('area')
        area.update(areas=[dict(id='a', rect=[20, 20, 60, 60])], wait_forever=True, children=[point(7)])
        loop = step('loop')
        loop.update(end='time', end_seconds=.5, children=[area])
        began = time.monotonic()
        self.run_steps([loop, point(9)], timeout=4)
        self.assertLess(time.monotonic() - began, 3)
        self.assertEqual(self.xs(), [9])

    def test_f3_preview_snap_writes_no_file(self):
        import os
        import tempfile
        import preview_page as pp
        with tempfile.TemporaryDirectory() as folder:
            s = step('snap')
            s.update(snap=dict(name='x', folder=folder, stable=.1), timeout=2.)
            self.p['steps'] = [s, point(9)]
            view = pp.trial(self.p, 0)
            self.assertTrue(view['steps'][0]['snap']['preview'])
            self.run_steps(view['steps'])
            self.assertEqual(os.listdir(folder), [])
            self.assertEqual(self.xs(), [9])


class BoardFixTests(unittest.TestCase):
    def test_expired_found_card_is_searched_again(self):
        import watch_board
        runner = watch_board.BoardRunner.__new__(watch_board.BoardRunner)
        runner.seq = 10
        t = watch_board.Target(step('image'), 0)
        t.result, t.result_seq = dict(found=True, read_at=time.monotonic() - 2), 5
        self.assertTrue(runner.expired(t))
        t.result['read_at'] = time.monotonic()
        self.assertFalse(runner.expired(t))          # fresh: may act as it is
        t.result['read_at'] = time.monotonic() - 2
        t.result_seq = 10
        self.assertFalse(runner.expired(t))          # nothing changed since: still current
        t.result_seq, t.armed = 5, False
        self.assertFalse(runner.expired(t))          # waiting to re-arm

    def test_scoped_frame_is_cropped_from_its_own_place(self):
        tpl = Image.fromarray(np.random.default_rng(3).integers(30, 245, (24, 36, 3), dtype=np.uint8))
        frame = Image.new('RGB', (300, 200), (32, 48, 64))
        frame.paste(tpl, (100, 60))
        frame.info['scope_rect'] = (1000, 500, 300, 200)
        p = project()
        p['images']['t'] = dict(name='t', data=encode_image(tpl))
        s = dict(step('image'), image='t')
        p['steps'] = [s]
        p['run_scope'] = {'kind': 'rect', 'roi': [1000, 500, 300, 200]}
        r = Runner(p, lambda *a: None, output=lambda *a: None)
        r.native_capture = True
        r.layout = lambda: ((0, 0, 4000, 2000), [dict(device='d', rect=[0, 0, 4000, 2000], dpi=96)], None)
        found = r.probe(s, shared_frame=frame)
        self.assertTrue(found['found'])
        self.assertEqual(found['point'], (1000 + 100 + 18, 500 + 60 + 12))


if __name__ == '__main__':
    unittest.main()
