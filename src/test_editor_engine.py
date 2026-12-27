"""New condition forms, 'look again', and the input-safety cases found while
planning the editor (2026-12-20): only simulated inputs, never real ones."""
import copy
import itertools
import json
import random
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import combo
import combo_watch
import core
import editor_model as em

SEEN = dict(found=True, status='found')
GONE = dict(found=False, status='not_found', code='none', reason='')
UNSURE = dict(found=False, status='incomplete', reason='')


def on(*names):
    return [dict(image=n, state='on') for n in names]


def off(*names):
    return [dict(image=n, state='off') for n in names]


def rows(text):
    return [{'1': 'true', '0': 'false', '?': 'hold'}[c] for c in text]


class JudgeTest(unittest.TestCase):
    def test_counts_for_every_mix_of_answers(self):
        """Against a brute-force definition: a 'hold' may still become either."""
        names = 'abcd'
        for states in itertools.product(('visible', 'absent', 'hold'), repeat=4):
            observed = dict(zip(names, states))
            for match, wanted in (('all', 4), ('any', 1), ('count', 2), ('count', 3)):
                reached = {sum(v == 'visible' for v in choice) >= wanted for choice in itertools.product(
                    *[('visible', 'absent') if s == 'hold' else (s,) for s in states])}
                expect = 'hold' if len(reached) == 2 else 'true' if True in reached else 'false'
                self.assertEqual(combo.judge(on(*names), observed, match, wanted), expect, (states, match, wanted))

    def test_ignored_rows_do_not_count(self):
        c = on('a') + [dict(image='b', state='any')]
        self.assertEqual(combo.judge(c, dict(a='visible')), 'true')
        with self.assertRaises(ValueError):
            combo.validate_conditions(c, 'ab', 'count', 2)
        combo.validate_conditions(c, 'ab', 'count', 1)

    def test_groups_are_one_row(self):
        c = on('a') + [dict(group=True, match='any', conditions=on('b', 'c'))]
        combo.validate_conditions(c, 'abc')
        self.assertEqual(combo.judge(c, dict(a='visible', b='absent', c='visible')), 'true')
        self.assertEqual(combo.judge(c, dict(a='visible', b='absent', c='hold')), 'hold')
        self.assertEqual(combo.judge(c, dict(a='visible', b='absent', c='absent')), 'false')
        for bad in ([dict(group=True, conditions=[])], [dict(group=True, conditions=[dict(image='a', state='any')])],
                    [dict(group=True, conditions=[dict(group=True, conditions=on('a'))])],
                    [dict(group=True, match='count', min_count=3, conditions=on('a', 'b'))]):
            with self.assertRaises(ValueError):
                combo.validate_conditions(bad, 'abc')
        s = dict(core.step('combo'), conditions=c)
        self.assertEqual(core.step_images(s), {'a', 'b', 'c'})

    def test_five_images_all_32_states(self):
        """S4: 1, 3, 5 visible and 2, 4 absent fires for exactly one of 32."""
        c = [dict(image=str(k), state='on' if k % 2 else 'off') for k in range(1, 6)]
        fired = []
        for bits in itertools.product((0, 1), repeat=5):
            latch = combo.ComboLatch()
            search = lambda image: SEEN if bits[int(image) - 1] else GONE
            for frame in range(4):
                latch.feed(combo.evaluate(c, search, frame))
            if latch.confirm(combo.evaluate(c, search, 'fresh')):
                fired.append(bits)
                for frame in range(10, 20):       # it stays true: not again
                    latch.feed(combo.evaluate(c, search, frame))
                self.assertFalse(latch.ready())
        self.assertEqual(fired, [(1, 0, 1, 0, 1)])


class TimingTest(unittest.TestCase):
    def test_hold_needs_an_unbroken_time(self):
        t = combo.HoldTimer(1.)
        for at in (0, .4, .8):
            t.feed('true', at)
        self.assertFalse(t.done())
        t.feed('hold', .9)
        t.feed('true', 1.2)
        t.feed('true', 2.1)
        self.assertFalse(t.done())
        t.feed('true', 2.3)
        self.assertTrue(t.done())
        t.interrupt()
        self.assertFalse(t.done())
        t.feed('true', 3)
        t.feed('true', 9)                  # 6 s without a read prove nothing
        self.assertFalse(t.done())

    def sequence(self, text, within=10., step=.5):
        t = combo.SequenceTracker(len(text.split()[0]), within)
        done = []
        for n, item in enumerate(text.split()):
            t.feed(rows(item), n * step)
            done.append(t.done())
        return t, done

    def test_order(self):
        self.assertTrue(self.sequence('00 10 10 11 11')[1][-1])
        self.assertTrue(self.sequence('10 10 01 01')[1][-1])       # the first may be gone by then
        self.assertFalse(self.sequence('00 01 01 11 11')[1][-1])   # wrong order
        self.assertFalse(self.sequence('00 11 11 11')[1][-1])      # together: no order known
        self.assertTrue(self.sequence('00 11 11 10 11 11')[1][-1])
        self.assertTrue(self.sequence('00 10 10 1? 11 11')[1][-1])   # its own last absence was after the first
        self.assertFalse(self.sequence('00 1? 1? 11 11')[1][-1])   # the second was never seen absent
        self.assertFalse(self.sequence('00 10 10 11')[1][-1])      # one read is not enough

    def test_time_limit_and_reuse(self):
        t, done = self.sequence('00 10 10 10 10 10 11 11', within=1.)
        self.assertFalse(any(done))
        for n in range(8, 12):
            t.feed(rows('10'), n * .5)
        for n in range(12, 14):
            t.feed(rows('11'), n * .5)
        self.assertFalse(t.done())                                  # the same first showing is not used again
        t, done = self.sequence('00 10 10 11 11')
        t.restart()
        for n in range(5, 12):
            t.feed(rows('11'), n * .5)
        self.assertFalse(t.done())

    def test_pause_forgets(self):
        t, _ = self.sequence('00 10 10')
        t.interrupt()
        t.feed(rows('01'), 2)
        t.feed(rows('01'), 2.1)
        self.assertFalse(t.done())


class Script:
    """A run whose searches answer from a table; inputs are only recorded."""

    def __init__(self, step, answers, project=None, others=()):
        p = core.project()
        for uid in sorted(core.step_images(step) | {'x'}):
            p['images'][uid] = dict(name=uid, data=core.encode_image(Image.new('RGB', (20, 20), '#335577')))
        p['steps'] = [step, *others]
        self.answers, self.reads = answers, 0
        self.sent, self.log = [], []
        self.runner = core.Runner(p, lambda *e: self.log.append(e), capture=lambda roi: Image.new('RGB', (40, 40)),
                                  output=lambda *a: a[0] != 'raw' and self.sent.append(a))
        self.state = ''

    def search_on(self, watch, frame, quick_first=True):
        read = self.reads
        self.reads += 1
        self.read_hook(read)
        now = self.answers(read) if callable(self.answers) else self.answers[min(read, len(self.answers) - 1)]
        return lambda image: {'1': SEEN, '0': GONE, '?': UNSURE}[now[image]]

    def read_hook(self, read):
        pass

    def run(self, limit=10):
        with patch.object(combo_watch.ComboWatch, 'search_on', lambda watch, frame, quick_first=True:
                          self.search_on(watch, frame)):
            worker = threading.Thread(target=self.runner.run, daemon=True)
            worker.start()
            worker.join(limit)
            if worker.is_alive():
                self.runner.cancel.set()
                worker.join(3)
        self.state = [v for k, v in self.log if k == 'state'][-1:]
        return self.sent


def group(timeout=1., **values):
    key = core.step('key')
    key['key'] = 'f6'
    s = core.step('combo')
    s.update(dict(conditions=on('a') + off('b'), children=[key], timeout=timeout), **values)
    return s


def other_key():
    key = core.step('key')
    key['key'] = 'f7'
    return key


class OrderedComboTest(unittest.TestCase):
    def test_undecided_at_the_end_runs_neither_branch(self):
        run = Script(group(timeout=.3, otherwise=[other_key()]), [dict(a='1', b='?')])
        self.assertEqual(run.run(), [])
        self.assertEqual(run.state, ['오류'])
        run = Script(group(timeout=.3, otherwise=[other_key()]), [dict(a='0', b='0')])
        self.assertEqual(run.run(), [('key', 'f7')])

    def test_hold_longer_than_the_time_limit(self):
        """It was never possible: the limit came while the condition was met."""
        asked = dict(timeout=.2, timing='hold', hold_seconds=.8, otherwise=[other_key()])
        self.assertEqual(Script(group(**asked), [dict(a='1', b='0')]).run(), [('key', 'f6')])
        broken = Script(group(**asked), lambda n: dict(a='1' if n < 6 else '0', b='0'))
        self.assertEqual(broken.run(), [('key', 'f7')])

    def test_paused_time_is_not_waiting_time(self):
        run = Script(group(timeout=1.5, otherwise=[other_key()]), lambda n: dict(a='1' if n > 5 else '0', b='0'))

        def pause(read):
            if read == 2:
                run.runner.paused.set()
                threading.Timer(1.7, run.runner.paused.clear).start()
        run.read_hook = pause
        self.assertEqual(run.run(), [('key', 'f6')])

    def test_pause_after_the_decision_checks_again(self):
        """Confirmed, paused before the key, condition gone: no key until it
        holds again (T01 case 4)."""
        s = group(timeout=2.)
        run = Script(s, lambda n: dict(a='1' if n < 3 or n > 8 else '0', b='0'))
        real = run.runner.execute
        paused = []

        def execute(items):
            if items and items[0].get('key') == 'f6' and not paused:
                paused.append(1)
                run.runner.paused.set()
                threading.Timer(.3, run.runner.paused.clear).start()
            return real(items)
        run.runner.execute = execute
        self.assertEqual(run.run(), [('key', 'f6')])
        self.assertGreater(run.reads, 8)
        self.assertTrue(any('다시 확인' in str(v) for k, v in run.log if k == 'log'))

    def test_hold_and_sequence_in_a_run(self):
        run = Script(group(timeout=3., timing='hold', hold_seconds=.3), [dict(a='1', b='0')])
        t0 = time.monotonic()
        self.assertEqual(run.run(), [('key', 'f6')])
        self.assertGreater(time.monotonic() - t0, .3)
        table = [dict(a='0', b='0'), dict(a='1', b='0'), dict(a='1', b='0'), dict(a='0', b='1')]
        s = group(timeout=2., timing='sequence', within=2., conditions=on('a', 'b'))
        self.assertEqual(Script(s, table).run(), [('key', 'f6')])
        table = [dict(a='0', b='0'), dict(a='0', b='1'), dict(a='1', b='1')]
        s = group(timeout=.5, timing='sequence', within=2., conditions=on('a', 'b'), failure='skip')
        self.assertEqual(Script(s, table).run(), [])

    def test_other_tabs_input_asks_for_the_check_again(self):
        """T01 case 5: the decision is old once another tab has sent input."""
        from parallel_run import InputGate
        s = group(timeout=2.)
        run = Script(s, lambda n: dict(a='1' if n < 3 or n > 8 else '0', b='0'))
        gate = run.runner.input_gate = InputGate()
        real, once = run.runner.execute, []

        def execute(items):
            if items and items[0].get('key') == 'f6' and not once:
                once.append(1)
                gate.sent = getattr(gate, 'sent', 0) + 1
            return real(items)
        run.runner.execute = execute
        self.assertEqual(run.run(), [('key', 'f6')])
        self.assertGreater(run.reads, 8)


class ImageStepTest(unittest.TestCase):
    def runner(self, step, others=()):
        run = Script(step, [], others=others)
        self.calls = 0
        return run

    def image(self, **values):
        key = other_key()
        s = core.step('image')
        s.update(dict(image='x', image_action='actions', wait_forever=False, timeout=.2, children=[key],
                      retry_wait=.05), **values)
        return s

    def play(self, run, answers):
        """poll_image answers in turn: True (found), False (not found)."""
        found = dict(found=True, status='found', point=(5, 5), box=(0, 0, 10, 10), score=1., scale=1., reason='')
        calls = []

        def wait(s):
            run.runner.check()
            calls.append(1)
            answer = answers[min(len(calls), len(answers)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return dict(found) if answer else dict(found, found=False, status='not_found')
        run.runner.wait_image = wait
        run.run()
        return len(calls)

    def test_look_again(self):
        fail = core.step('key')
        fail['key'] = 'f8'
        for answers, sent, looks in (([False, False, True], [('key', 'f7')], 3),
                                     ([False], [('key', 'f8')], 4),
                                     ([True], [('key', 'f7')], 1)):
            run = self.runner(self.image(retry_count=3, otherwise=[copy.deepcopy(fail)]))
            self.assertEqual(self.play(run, answers), looks)
            self.assertEqual(run.sent, sent)
        # Undecided is not 'not there': no retry, no 'not found' branch.
        run = self.runner(self.image(retry_count=3, otherwise=[fail]))
        self.assertEqual(self.play(run, [TimeoutError('?')]), 1)
        self.assertEqual((run.sent, run.state), ([], ['오류']))
        # Not found in the end: the steps after it never run.
        run = self.runner(self.image(retry_count=2), others=[other_key()])
        self.assertEqual(self.play(run, [False]), 3)
        self.assertEqual((run.sent, run.state), ([], ['오류']))

    def test_left_while_paused_before_the_first_key(self):
        run = self.runner(self.image(wait_forever=True))
        checks = []

        def confirm(s, r):
            checks.append(1)
            return None if len(checks) == 1 else (5, 5)
        run.runner.confirm_target = confirm
        real, once = run.runner.execute, []

        def execute(items):
            if items and items[0].get('key') == 'f7' and len(once) < 2:
                once.append(1)
                run.runner.paused.set()
                threading.Timer(.15, run.runner.paused.clear).start()
            return real(items)
        run.runner.execute = execute
        self.assertEqual(self.play(run, [True]), 2)        # looked for again
        self.assertEqual(run.sent, [('key', 'f7')])

    def test_after_its_own_delay_the_image_may_be_gone(self):
        wait = core.step('delay')
        wait['seconds'] = .05
        run = self.runner(self.image(wait_forever=True, children=[wait, other_key()]))
        run.runner.confirm_target = lambda *a: None
        self.assertEqual(self.play(run, [True]), 1)
        self.assertEqual(run.sent, [('key', 'f7')])


class OutputBoundaryTest(unittest.TestCase):
    def test_an_empty_recorder_object_is_still_a_dry_run(self):
        """T01 case 8: 'if output' took a callable with len 0 for real input."""
        class Log(list):
            def __call__(self, *a):
                self.append(a)
        log = Log()
        p = core.project()
        point = core.step('point')
        p['steps'] = [point, other_key()]
        r = core.Runner(p, lambda *a: None, output=log)
        self.assertFalse(hasattr(r, 'input'))
        with patch('desktop.Input', side_effect=AssertionError('real input')):
            r.run()
        self.assertEqual([a[0] for a in log if a[0] != 'raw'], ['configured_click', 'key'])


class VersionTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / '작업.imacro.json'

    def tearDown(self):
        self.dir.cleanup()

    def project(self, **values):
        p = core.project()
        p['images']['a'] = p['images']['b'] = dict(name='a', data=core.encode_image(Image.new('RGB', (20, 20))))
        p['steps'] = [group(**values)]
        return p

    def test_only_new_forms_need_version_2(self):
        core.save(self.project(), self.path)
        self.assertEqual(core.file_version(self.path), 1)
        for values in (dict(match='any'), dict(match='count', min_count=2), dict(timing='hold', hold_seconds=2.),
                       dict(timing='sequence', conditions=on('a', 'b')),
                       dict(conditions=on('a') + [dict(group=True, conditions=on('b'))])):
            p = self.project(**values)
            core.save(p, self.path)
            self.assertEqual(core.file_version(self.path), 2, values)
            self.assertEqual(core.load(self.path)['steps'][0]['conditions'], p['steps'][0]['conditions'])
        raw = json.loads(self.path.read_text(encoding='utf-8'))
        raw['version'] = 1
        self.path.write_text(json.dumps(raw), encoding='utf-8')
        with self.assertRaises(ValueError):
            core.load(self.path)
        raw['version'] = 3
        self.path.write_text(json.dumps(raw), encoding='utf-8')
        with self.assertRaises(ValueError):
            core.load(self.path)

    def test_new_name_never_hits_an_existing_file(self):
        first = core.new_version_path(self.path)
        first.write_text('x')
        self.assertNotEqual(core.new_version_path(self.path), first)
        self.assertTrue(core.new_version_path(self.path).name.endswith('.imacro.json'))

    def test_bad_values(self):
        for values in (dict(timing='hold', hold_seconds=0), dict(timing='hold', hold_seconds=float('nan')),
                       dict(timing='sequence', conditions=on('a')), dict(match='count', min_count=3),
                       dict(match='count', min_count=0), dict(match='most'), dict(timing='later')):
            with self.assertRaises(ValueError, msg=values):
                core.validate(self.project(**values))


class PathTimeTest(unittest.TestCase):
    """T01 case 12: joining and cutting paths keeps every pause (S7)."""

    def path(self, n, before=0., speed=1.):
        s = core.step('record')
        s.update(events=[dict(type='move', x=i, y=i * i % 7, delay=.1 if i else 0) for i in range(n)], before=before)
        if speed != 1:
            s['speed'] = speed
        return s

    def total(self, *steps):
        import path_group
        return sum(s.get('before', 0) + sum(e['delay'] for e in s['events']) / path_group.speed_of(s) for s in steps)

    def test_merge_and_split(self):
        import path_group
        for speeds in ((1, 1), (2, 1), (1, .5), (2, 4)):
            a, b = self.path(5, .3, speeds[0]), self.path(8, .7, speeds[1])
            merged = path_group.merge([a, b])
            self.assertAlmostEqual(self.total(merged), self.total(a, b), msg=speeds)
            self.assertEqual([(e['x'], e['y']) for e in merged['events']],
                             [(e['x'], e['y']) for e in a['events'] + b['events']])
            for at in (1, 4, 9):
                self.assertAlmostEqual(self.total(*path_group.split(merged, at)), self.total(merged))


class ChosenTogetherTest(unittest.TestCase):
    """12-24: every step has a tick box, so a step and what is in it are easily
    chosen together; each is still copied, moved and removed once."""

    def setUp(self):
        self.p = core.project()
        inner = [dict(core.step('delay'), id='a'), dict(core.step('delay'), id='b')]
        self.p['steps'] = [dict(core.step('loop'), id='loop', children=inner), dict(core.step('delay'), id='c')]

    def ids(self):
        return [s['id'] for s in core.walk(self.p['steps'])]

    def test_a_copy_holds_it_once(self):
        made = em.duplicate(self.p, 0, {'loop', 'a', 'c'})
        self.assertEqual([s['kind'] for s in made], ['loop', 'delay'])
        self.assertEqual(len(made[0]['children']), 2)
        self.assertEqual((len(self.ids()), len(set(self.ids()))), (8, 8))

    def test_it_is_removed_once(self):
        em.remove(self.p, 0, {'loop', 'a', 'b'})
        self.assertEqual(self.ids(), ['c'])

    def test_it_is_moved_as_a_whole(self):
        em.move(self.p, 0, {'loop', 'b'}, self.p['steps'], 2)
        self.assertEqual(self.ids(), ['c', 'loop', 'a', 'b'])


if __name__ == '__main__':
    unittest.main()
