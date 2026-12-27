"""F1 image combination conditions: judgement and firing (no screen)."""
import itertools
import unittest

import combo
import core

COND = [dict(image='i1', state='on'), dict(image='i2', state='off'), dict(image='i3', state='on'),
        dict(image='i4', state='off'), dict(image='i5', state='on')]
FOUND = dict(found=True, status='found')
NONE = dict(found=False, status='not_found', code='none')


def results(visible, overrides=None):
    out = {f'i{k + 1}': (FOUND if v else NONE) for k, v in enumerate(visible)}
    out.update(overrides or {})
    return out


def run(frame, res):
    return combo.evaluate(COND, lambda image: res[image], frame)


class ObserveTest(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(combo.observe(FOUND), 'visible')
        self.assertEqual(combo.observe(NONE), 'absent')
        self.assertEqual(combo.observe(dict(found=False, status='not_found', code='none_extra')), 'absent')
        for held in (dict(found=False, status='incomplete', code='quick_done'),
                     dict(found=False, status='incomplete', code='heavy_pending'),
                     dict(found=False, status='not_found', code='budget'),
                     dict(found=False, status='not_found', code='color'),       # rejected look-alike
                     dict(found=False, status='not_found', code='text'),
                     dict(found=False, status='ambiguous', code='rival'),       # several places
                     dict(found=False, status='capture_error'),
                     dict(found=False, status='not_found', code='stale_frame'),
                     None):
            self.assertEqual(combo.observe(held), 'hold', held)

    def test_search_error_is_hold(self):
        def broken(image):
            raise RuntimeError('capture failed')
        ev = combo.evaluate(COND, broken, 1)
        self.assertEqual(ev['verdict'], 'hold')

    def test_any_is_not_searched(self):
        searched = []
        cond = [dict(image='a', state='on'), dict(image='b', state='any')]
        combo.evaluate(cond, lambda im: searched.append(im) or FOUND, 1)
        self.assertEqual(searched, ['a'])


class JudgeTest(unittest.TestCase):
    def test_exactly_one_of_32(self):
        fired = []
        for bits in itertools.product((False, True), repeat=5):
            ev = run(1, results(bits))
            if ev['verdict'] == 'true':
                fired.append(bits)
            else:
                self.assertEqual(ev['verdict'], 'false', bits)
        self.assertEqual(fired, [(True, False, True, False, True)])

    def test_hold_never_true(self):
        late = dict(found=False, status='incomplete', code='quick_done')   # image 4 search late
        ev = run(1, results((True, False, True, False, True), {'i4': late}))
        self.assertEqual(ev['verdict'], 'hold')
        # but a definite mismatch elsewhere is still 'false'
        ev = run(1, results((True, True, True, False, True), {'i4': late}))
        self.assertEqual(ev['verdict'], 'false')

    def test_validate(self):
        images = {f'i{k}': {} for k in range(1, 6)}
        combo.validate_conditions(COND, images)
        with self.assertRaises(ValueError):
            combo.validate_conditions([dict(image='i1', state='any')], images)
        with self.assertRaises(ValueError):
            combo.validate_conditions([dict(image='zz', state='on')], images)
        with self.assertRaises(ValueError):
            combo.validate_conditions([dict(image='i1', state='on'), dict(image='i1', state='off')], images)


class LatchTest(unittest.TestCase):
    GOOD = (True, False, True, False, True)

    def test_two_distinct_reads_then_once(self):
        latch = combo.ComboLatch()
        latch.feed(run(1, results(self.GOOD)))
        self.assertFalse(latch.ready())
        latch.feed(run(1, results(self.GOOD)))           # same read again: no count
        self.assertFalse(latch.ready())
        latch.feed(run(2, results(self.GOOD)))
        self.assertTrue(latch.ready())
        self.assertTrue(latch.confirm(run(3, results(self.GOOD))))
        # still true: never again
        for f in range(4, 20):
            latch.feed(run(f, results(self.GOOD)))
            self.assertFalse(latch.confirm(run(f, results(self.GOOD))))
        self.assertEqual(latch.fired, 1)

    def test_reentry_after_definite_false(self):
        latch = combo.ComboLatch()
        for f in (1, 2):
            latch.feed(run(f, results(self.GOOD)))
        self.assertTrue(latch.confirm(run(3, results(self.GOOD))))
        latch.feed(run(4, results((True, True, True, False, True))))   # image 2 appears: false
        for f in (5, 6):
            latch.feed(run(f, results(self.GOOD)))
        self.assertTrue(latch.confirm(run(7, results(self.GOOD))))
        self.assertEqual(latch.fired, 2)

    def test_hold_does_not_rearm(self):
        latch = combo.ComboLatch()
        for f in (1, 2):
            latch.feed(run(f, results(self.GOOD)))
        self.assertTrue(latch.confirm(run(3, results(self.GOOD))))
        late = dict(found=False, status='incomplete', code='quick_done')
        latch.feed(run(4, results(self.GOOD, {'i1': late})))          # undecided only
        for f in (5, 6):
            latch.feed(run(f, results(self.GOOD)))
        self.assertFalse(latch.ready())
        self.assertEqual(latch.fired, 1)

    def test_flash_of_forbidden_image(self):
        latch = combo.ComboLatch()
        latch.feed(run(1, results(self.GOOD)))
        latch.feed(run(2, results((True, True, True, False, True))))   # 2 flashes
        latch.feed(run(3, results(self.GOOD)))
        self.assertFalse(latch.ready())                                  # streak restarted
        latch.feed(run(4, results(self.GOOD)))
        self.assertTrue(latch.ready())

    def test_changed_at_confirmation_cancels(self):
        latch = combo.ComboLatch()
        for f in (1, 2):
            latch.feed(run(f, results(self.GOOD)))
        self.assertFalse(latch.confirm(run(3, results((True, False, True, True, True)))))
        self.assertEqual(latch.fired, 0)
        self.assertFalse(latch.ready())
        late = dict(found=False, status='incomplete', code='quick_done')
        for f in (4, 5):
            latch.feed(run(f, results(self.GOOD)))
        self.assertFalse(latch.confirm(run(6, results(self.GOOD, {'i4': late}))))   # hold at the end
        self.assertEqual(latch.fired, 0)

    def test_partial_matches_from_different_reads_never_fire(self):
        # Each read alone is false; together they would look true.
        latch = combo.ComboLatch()
        latch.feed(run(1, results((True, False, True, True, True))))
        latch.feed(run(2, results((False, False, True, False, True))))
        latch.feed(run(3, results((True, True, True, False, True))))
        self.assertFalse(latch.ready())



class OrderedRunTest(unittest.TestCase):
    """A combo step in an ordered tab: saved, checked and run by core."""

    def make(self):
        import random
        from PIL import Image
        import core
        rng = random.Random(4)

        def icon():
            im = Image.new('RGB', (36, 28))
            im.putdata([tuple(rng.randrange(256) for _ in range(3)) for _ in range(36 * 28)])
            return im
        a, b = icon(), icon()
        p = core.project()
        for uid, im in (('a', a), ('b', b)):
            p['images'][uid] = dict(name=uid.upper(), data=core.encode_image(im), roi=None)
        s = core.step('combo')
        s.update(conditions=[dict(image='a', state='on'), dict(image='b', state='off')], timeout=3.)
        key = core.step('key')
        key['key'] = 'f6'
        s['children'] = [key]
        p['steps'] = [s]
        return p, a, b

    def run_on(self, p, screen):
        import core
        inputs = []
        r = core.Runner(p, lambda *e: None, capture=lambda roi: screen.crop(roi) if roi else screen,
                        output=lambda *a: inputs.append(a))
        r.native_capture = False
        r.run()
        return r, inputs

    def test_validate(self):
        import core
        p, *_ = self.make()
        core.validate(p)
        for bad in ([], [dict(image='a', state='any')], [dict(image='zz', state='on')],
                    [dict(image='a', state='on'), dict(image='a', state='off')]):
            q, *_ = self.make()
            q['steps'][0]['conditions'] = bad
            with self.assertRaises(ValueError):
                core.validate(q)
        q, *_ = self.make()
        q['steps'][0]['kind'] = 'delay'           # conditions only on a combo step
        with self.assertRaises(ValueError):
            core.validate(q)
        self.assertEqual(core.step_images(p['steps'][0]), {'a', 'b'})

    def test_runs_its_actions_once_when_the_group_holds(self):
        from PIL import Image
        p, a, b = self.make()
        screen = Image.new('RGB', (400, 300), (240, 240, 240))
        screen.paste(a, (60, 50))
        _, inputs = self.run_on(p, screen)
        self.assertEqual(sum(1 for i in inputs if 'f6' in map(str, i)), 1, inputs)

    def test_does_not_run_while_a_must_be_absent_image_shows(self):
        from PIL import Image
        p, a, b = self.make()
        p['steps'][0]['failure'] = 'skip'
        p['steps'][0]['timeout'] = 1.
        screen = Image.new('RGB', (400, 300), (240, 240, 240))
        screen.paste(a, (60, 50))
        screen.paste(b, (250, 180))
        _, inputs = self.run_on(p, screen)
        self.assertFalse(any('f6' in map(str, i) for i in inputs), inputs)


if __name__ == '__main__':
    unittest.main()


class RegisterOnlyTest(unittest.TestCase):
    """2026-12-19 user check: images for a group are registered without an
    image step (a step would wait for its image before the group runs)."""

    def test_files_become_assets_without_steps(self):
        import tempfile
        from unittest.mock import patch
        from PIL import Image
        from quick_input_ui import QuickInputUI
        folder = tempfile.mkdtemp()
        paths = []
        for k in range(2):
            path = f'{folder}/tile{k}.png'
            Image.new('RGB', (40, 20), (30 * k, 90, 160)).save(path)
            paths.append(path)
        project = core.project()
        added = []

        class Fake:
            def snapshot(self):
                pass

            def asset(self, image, name, **kw):
                added.append(name)
                project['images'][name] = dict(name=name, data=core.encode_image(image))
                return name

            def render(self):
                pass
        fake = Fake()
        with patch('tkinter.filedialog.askopenfilenames', return_value=paths):
            self.assertTrue(QuickInputUI.register_images_only(fake))
        self.assertEqual(added, ['tile0', 'tile1'])
        self.assertEqual(project['steps'], [])
        with patch('tkinter.filedialog.askopenfilenames', return_value=()):
            self.assertFalse(QuickInputUI.register_images_only(fake))


class AbsenceBudgetTest(unittest.TestCase):
    """A full search stopped by the candidate budget is retried once with a
    larger budget before the image may count as absent (busy screens)."""

    class Runner:
        def __init__(self, answers):
            self.answers, self.calls = list(answers), []
            self.probe_cache = type('C', (), {})()

        def probe(self, s, **k):
            self.calls.append((k['quick'], k['budget']))
            return self.answers.pop(0)

    def watch(self, answers):
        import combo_watch
        import core
        g = core.step('combo')
        g.update(conditions=[dict(image='a', state='off')])
        runner = self.Runner(answers)
        return combo_watch.ComboWatch(runner, g), runner

    def test_budget_limited_search_is_finished_with_a_larger_budget(self):
        import combo_watch
        limited = dict(found=False, status='incomplete', reason='후보 검사 한도 도달', code='budget')
        none = dict(found=False, status='not_found', reason='일치하는 이미지 없음', code='none')
        w, runner = self.watch([dict(found=False, status='incomplete', reason='quick'), limited, none])
        r = w.search_on(None)('a')
        self.assertEqual(r['status'], 'not_found')
        self.assertEqual(runner.calls, [(True, 1), (False, 2), (False, combo_watch.ABSENCE_BUDGET)])

    def test_a_still_limited_search_stays_hold(self):
        import combo, combo_watch
        limited = dict(found=False, status='incomplete', reason='후보 검사 한도 도달', code='budget')
        # 12-22: limited at ABSENCE_BUDGET too, it is finished once more with
        # PROOF_BUDGET (a 20-card screen used 16 up; 256 decided in 0.4 s).
        w, runner = self.watch([dict(found=False, status='incomplete', reason='quick'), limited, limited, limited])
        self.assertEqual(combo.observe(w.search_on(None)('a')), 'hold')
        self.assertEqual(len(runner.calls), 4)
        self.assertEqual(runner.calls[-1], (False, combo_watch.PROOF_BUDGET))

    def test_proof_budget_is_the_cores(self):
        import combo_watch, core
        self.assertEqual(combo_watch.PROOF_BUDGET, core.PROOF_BUDGET)

    def test_other_incomplete_results_are_not_retried(self):
        other = dict(found=False, status='incomplete', reason='정밀 검색 일부 완료 · 마지막 확인 대기')
        w, runner = self.watch([dict(found=False, status='incomplete', reason='quick'), other])
        w.search_on(None)('a')
        self.assertEqual(len(runner.calls), 2)


class ComboAreaTest(unittest.TestCase):
    """A group's search area (2026-12-19 user check): the tab's area applies
    to groups, it is saved with the step, and the editor's check uses it."""

    def test_combo_is_a_search_kind(self):
        import search_scope
        self.assertIn('combo', search_scope.SEARCH_KINDS)

    def test_area_is_saved_and_valid(self):
        import core, search_scope
        p = OrderedRunTest().make()[0]
        s = p['steps'][0]
        search_scope.apply(s, 'rect', roi=[10, 20, 300, 200])
        core.validate(p)
        self.assertEqual(search_scope.mode(s), 'rect')

    def test_editor_check_searches_only_inside_the_area(self):
        from PIL import Image
        import quick_input_ui
        p, a, b = OrderedRunTest().make()
        screen = Image.new('RGB', (400, 300), (240, 240, 240))
        screen.paste(a, (60, 50))
        asked = []

        def capture(roi):
            asked.append(roi)
            return screen.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3])) if roi else screen
        cond = p['steps'][0]['conditions']
        ev = quick_input_ui.test_combo_now(p, cond, capture=capture, area=dict(roi=[0, 0, 200, 150]))
        self.assertEqual(ev['verdict'], 'true')
        # One full read, searched only inside the area: the image at
        # (60, 50) is outside the second area, so it is absent there.
        ev = quick_input_ui.test_combo_now(p, cond, capture=capture, area=dict(roi=[200, 150, 200, 150]))
        self.assertEqual(ev['observed'][cond[0]['image']], 'absent')


class SearchDepthTest(unittest.TestCase):
    """12-24: an absent picture on a busy screen cost four searches a read."""

    def test_the_next_read_starts_at_the_depth_that_decided(self):
        import combo_watch
        asked = []

        class Runner:
            paused_time = 0
            probe_cache = type('C', (), {})()

            def probe(self, s, *, quick, budget, **k):
                asked.append((quick, budget))
                done = not quick and budget >= combo_watch.ABSENCE_BUDGET
                return dict(found=False, status='not_found' if done else 'incomplete', code='none' if done else 'budget')
        runner = Runner()
        watch = combo_watch.ComboWatch(runner, dict(id='g', conditions=[dict(image='a', state='on')]))
        search = watch.search_on(object())
        self.assertEqual(search('a')['status'], 'not_found')
        first = len(asked)
        self.assertEqual(search('a')['status'], 'not_found')
        deep = combo_watch.ABSENCE_BUDGET
        self.assertEqual((asked[:first], asked[first:]), ([(True, 1), (False, 2), (False, deep)], [(True, 1), (False, deep)]))


class OwnWindowTest(unittest.TestCase):
    """12-27: a condition looks in the window its pictures were captured in,
    but only while that is beyond doubt; otherwise everywhere, as before."""
    WINDOW = dict(title='가상 창', cls='Test', exe='test.exe')

    def looks(self, places):
        """The area of each look; places[0] is where the window was before the first."""
        import types
        from unittest.mock import patch
        import combo_watch
        import search_scope
        g = core.step('combo')
        g.update(conditions=[dict(image='a', state='off'), dict(image='b', state='on')], window=dict(self.WINDOW))
        search_scope.apply(g, 'window')
        self.assertTrue(g['scope_auto'] and g['window_scope'])
        places, seen = iter(places), []

        class Runner:
            probe_cache = types.SimpleNamespace()

            def probe(self, s, **k):
                seen.append((s['roi'], s['window_scope']))
                return dict(FOUND)
        runner = Runner()
        out = []
        with patch('desktop.bounds', lambda: (0, 0, 1000, 800)), \
                patch('window_scope.sure', lambda spec: (lambda r: r and (1, r))(next(places))):
            watch = combo_watch.ComboWatch(runner, g)
            while True:
                try:
                    search = watch.search_on(object())
                except StopIteration:
                    return out
                seen.clear()
                search('a'), search('b')
                self.assertEqual(seen[0], seen[1], 'both pictures in one area')
                self.assertFalse(seen[0][1])
                out.append(seen[0][0])

    def test_only_a_window_that_stays_is_looked_in(self):
        here, there = (10, 20, 300, 200), (60, 20, 300, 200)
        self.assertEqual(self.looks([here, here, here]), [list(here)] * 2)
        self.assertEqual(self.looks([here, there, there]), [None, list(there)], 'moved while the screen was read')
        self.assertEqual(self.looks([here, here, None, None]), [list(here), None, None], 'closed: not waited for')
        self.assertEqual(self.looks([None, here, here]), [None, list(here)], 'opened just now')
        self.assertEqual(self.looks([(900, 0, 300, 200)] * 2), [[900, 0, 100, 200]], 'what is off the screen is left out')

    def test_a_window_that_could_be_another_is_not_taken(self):
        from unittest.mock import patch
        import window_scope
        title = {1: '가상 창', 2: '다른 제목', 3: '가상 창'}
        for windows, wanted in (([1], 1), ([2], 2), ([1, 2], 1), ([2, 1], 1), ([1, 3], None), ([], None)):
            with self.subTest(windows), patch.object(window_scope, '_windows', lambda: [(w, (0, 0, 9, 9)) for w in windows]), \
                    patch.object(window_scope, '_exe', lambda pid: 'test.exe'), patch.object(window_scope, '_pid', lambda w: w), \
                    patch.object(window_scope, '_text', lambda w, get, size=512: 'Test' if size == 256 else title[w]):
                found = window_scope.sure(self.WINDOW)
                self.assertEqual(found and found[0], wanted)
        with patch.object(window_scope, '_windows', lambda: [(2, (0, 0, 9, 9)), (4, (0, 0, 9, 9))]), \
                patch.object(window_scope, '_exe', lambda pid: 'test.exe'), patch.object(window_scope, '_pid', lambda w: w), \
                patch.object(window_scope, '_text', lambda w, get, size=512: 'Test' if size == 256 else '다른 제목'):
            self.assertIsNone(window_scope.sure(self.WINDOW), 'two, none of its title')

    def test_the_check_now_looks_where_the_run_looks(self):
        import combo_check
        self.assertIn('window', combo_check.SCOPE_KEYS)

    def test_an_image_step_still_waits_for_its_window(self):
        import search_scope
        s = dict(core.step('image'), window=dict(self.WINDOW))
        search_scope.apply(s, 'window')
        self.assertEqual((s['window_scope'], s['scope_auto']), (True, False))


class RepeatWaitTest(unittest.TestCase):
    """In a repeated workflow a group waits until it holds, like an image
    step; a single run keeps the step's time limit."""

    def test_rule(self):
        import combo_watch, core
        s = core.step('combo')
        cont = type('R', (), {'continuous': True})()
        once = type('R', (), {'continuous': False})()
        self.assertTrue(combo_watch.repeat_waits(s, cont))
        self.assertFalse(combo_watch.repeat_waits(s, once))
        self.assertFalse(combo_watch.repeat_waits(dict(s, failure='skip'), cont))
        self.assertFalse(combo_watch.repeat_waits(dict(s, otherwise=[core.step('delay')]), cont))

    def test_repeated_run_does_not_time_out_while_waiting(self):
        import threading, time
        from PIL import Image
        import core
        p, a, b = OrderedRunTest().make()
        p['workflow_repeats'] = 0
        p['steps'][0]['timeout'] = .5
        screen = Image.new('RGB', (400, 300), (240, 240, 240))
        screen.paste(b, (60, 50))                  # 'b' must be absent: false
        r = core.Runner(p, lambda *e: None, capture=lambda roi: screen.crop(roi) if roi else screen,
                        output=lambda *a: None)
        r.native_capture = False
        errors = []
        t = threading.Thread(target=lambda: (r.run(), errors.append('ended')), daemon=True)
        t.start()
        time.sleep(2.5)                            # five times the step's limit
        alive = t.is_alive()
        r.cancel.set()
        t.join(10)
        self.assertTrue(alive, 'the repeated run ended while the group was false')

    def rounds(self, change, screen_of=lambda screen, a: screen.paste(a, (60, 50)), seconds=4.):
        """The keys a run sends while its picture stays on the screen."""
        import threading, time
        from PIL import Image
        import core
        p, a, b = OrderedRunTest().make()
        p['steps'][0]['timeout'] = .6
        change(p)
        screen = Image.new('RGB', (400, 300), (240, 240, 240))
        screen_of(screen, a)
        keys, logs = [], []
        r = core.Runner(p, lambda *e: logs.append(e), capture=lambda roi: screen.crop(roi) if roi else screen,
                        output=lambda *args: keys.extend(k for k in ('f6', 'f7') if any(k in str(x) for x in args)))
        r.native_capture = False
        t = threading.Thread(target=r.run, daemon=True)
        t.start()
        until = time.monotonic() + seconds
        while t.is_alive() and time.monotonic() < until and keys.count('f6') < 3:
            time.sleep(.02)
        r.cancel.set()
        t.join(10)
        return keys, [str(e) for e in logs if 'step_error' in str(e)]

    @staticmethod
    def key(name):
        import core
        return dict(core.step('key'), key=name)

    def test_a_group_reached_again_after_other_inputs_is_judged_again(self):
        # 12-24 (long flows): the second round failed with 'could not check'
        # although the group held; other steps had acted in between.
        def middle(p):
            p['workflow_repeats'] = 0
            p['steps'].insert(0, self.key('f7'))

        def with_otherwise(p):
            middle(p)
            p['steps'][1]['otherwise'] = [self.key('f7')]

        def in_a_loop(p):
            import core
            p['steps'] = [dict(core.step('loop'), count=3, children=[p['steps'][0], self.key('f7')])]
        for change in (middle, with_otherwise, in_a_loop):
            keys, errors = self.rounds(change)
            self.assertEqual((keys.count('f6'), errors), (3, []), change.__name__)
            self.assertNotIn('f7f7', ''.join(keys), change.__name__)

    def test_a_first_group_that_may_be_passed_by_is_passed_by(self):
        def skipped(p):                            # T118 P1-1 b
            p['workflow_repeats'] = 0
            p['steps'][0]['failure'] = 'skip'
            p['steps'].append(self.key('f7'))
        keys, _ = self.rounds(skipped, seconds=2.5)
        self.assertEqual(keys.count('f6'), 1)
        self.assertGreater(keys.count('f7'), 1)

    def test_a_first_group_with_otherwise_is_a_fork_judged_every_round(self):
        def fork(p):
            p['workflow_repeats'] = 0
            p['steps'][0]['otherwise'] = [self.key('f7')]
            p['steps'].append(self.key('f7'))
        keys, errors = self.rounds(fork)
        self.assertEqual((keys.count('f6'), errors), (3, []))

    def test_a_sequence_reached_again_is_new_too(self):
        # T118 P2-2: its first picture stayed 'used up'.
        import combo_watch
        runner = type('R', (), dict(paused_time=0, continuous=False, sent_inputs=1, round_sent=0))()
        s = dict(id='g', conditions=[dict(image='a', state='on'), dict(image='b', state='on')], timing='sequence')
        watch = combo_watch.watch_of(runner, s)
        watch.sequence.restart()
        watch.sent = 1
        combo_watch.watch_of(runner, s)
        self.assertTrue(watch.sequence.used)
        runner.sent_inputs = 2
        combo_watch.watch_of(runner, s)
        self.assertFalse(watch.sequence.used)

    def test_a_group_that_starts_the_round_waits_until_it_was_false(self):
        # The trigger of a repeated workflow: once per time its picture shows,
        # whatever the steps after it send.
        def alone(p):
            p['workflow_repeats'] = 0

        def with_more(p):
            p['workflow_repeats'] = 0
            p['steps'].append(self.key('f7'))

        def hundred_times(p):                      # T118 P1-1 a
            with_more(p)
            p['workflow_repeats'] = 100
            p['steps'][0]['wait_forever'] = True

        def first_in_a_loop(p):                    # T118 P1-1 c
            import core
            p['steps'][0]['wait_forever'] = True
            p['steps'] = [self.key('f7'), dict(core.step('loop'), end='forever', children=[p['steps'][0], self.key('f7')])]
        for change in (alone, with_more, hundred_times, first_in_a_loop):
            keys, errors = self.rounds(change, seconds=2.)
            self.assertEqual((keys.count('f6'), errors), (1, []), change.__name__)
