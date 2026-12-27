"""P0-05 recovery copies: never touch the original, keep 10, crash listing,
disk errors, debounce timing and path safety."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import core
import autosave
from autosave import Recovery, Debounce, count_steps


def key_step(name, key='a'):
    return dict(core.step('key'), id=name, key=key)


def sample(n=3):
    p = core.project()
    p['steps'] = [key_step(f's{i}') for i in range(n)]
    return p


class Clock:
    """Fake wall clock: each call moves on 1.25 s."""
    def __init__(self, start=None):
        self.now = start if start is not None else time.mktime((2026, 12, 21, 10, 0, 0, 0, 0, -1))

    def __call__(self):
        self.now += 1.25
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        self.folder = self.root / 'recovery'
        self.work = self.root / 'work'
        self.work.mkdir()
        self.original = self.work / 'my.imacro.json'
        core.save(sample(2), self.original)

    def tearDown(self):
        self._dir.cleanup()

    def rec(self, session='aaaa', **kw):
        kw.setdefault('clock', Clock())
        return Recovery(folder=self.folder, session=session, **kw)


class WriteTest(Base):
    def test_copy_is_a_loadable_project(self):
        p = sample(4)
        path = self.rec().write(p, self.original)
        self.assertIsNotNone(path)
        self.assertTrue(Path(path).is_file())
        self.assertTrue(Path(path).resolve().is_relative_to(self.folder.resolve()))
        reference = self.work / 'ref.imacro.json'
        core.save(sample(4), reference)
        self.assertEqual(core.load(path), core.load(reference))

    def test_original_untouched_after_many_writes(self):
        before_bytes = self.original.read_bytes()
        before_mtime = self.original.stat().st_mtime_ns
        before_names = sorted(os.listdir(self.work))
        r = self.rec()
        for i in range(25):
            self.assertIsNotNone(r.write(sample(i % 5 + 1), self.original))
        self.assertEqual(self.original.read_bytes(), before_bytes)
        self.assertEqual(self.original.stat().st_mtime_ns, before_mtime)
        self.assertEqual(sorted(os.listdir(self.work)), before_names)   # no .bak, no .tmp

    def test_project_object_not_changed(self):
        p = sample(2)
        p['version'] = 7
        self.rec().write(p, self.original)
        self.assertEqual(p['version'], 7)

    def test_keep_newest_ten(self):
        r = self.rec(keep=10)
        paths = [r.write(sample(1), self.original) for _ in range(15)]
        key_dir = self.folder / Recovery.key(self.original)
        left = sorted(str(p) for p in key_dir.glob('*' + autosave.PROJECT_SUFFIX))
        self.assertEqual(left, sorted(paths[-10:]))
        metas = list(key_dir.glob('*' + autosave.META_SUFFIX))
        self.assertEqual(len(metas), 10)

    def test_a_new_work_never_pushes_out_what_a_crash_left(self):
        clock = Clock()
        old = Recovery(folder=self.folder, session='old1', keep=10, clock=clock)
        new = Recovery(folder=self.folder, session='new1', keep=10, clock=clock)
        old_paths = [old.write(sample(1), self.original) for _ in range(3)]
        for _ in range(5):
            new.write(sample(1), self.original)
        self.assertTrue(all(Path(p).exists() for p in old_paths))
        for _ in range(20):
            new.write(sample(1), self.original)
        self.assertTrue(all(Path(p).exists() for p in old_paths))
        self.assertEqual(len(list(Path(old_paths[0]).parent.glob('new1-*' + autosave.PROJECT_SUFFIX))), 10)

    def test_a_work_is_one_line_and_goes_with_all_its_copies(self):
        clock = Clock()
        for session, count in (('dead01', 6), ('dead02', 2)):
            old = Recovery(folder=self.folder, session=session, clock=clock)
            for n in range(count):
                old.write(sample(n + 1), None)
        live = Recovery(folder=self.folder, session='live01', clock=clock)
        works = live.pending_works()
        self.assertEqual([(w['session'], w['steps_recovery']) for w in works], [('dead02', 2), ('dead01', 6)])
        self.assertTrue(live.discard_work(works[1]['path']))
        self.assertEqual([w['session'] for w in live.pending()], ['dead02', 'dead02'])
        Path(works[0]['path']).write_text('{not json', encoding='utf-8')
        self.assertEqual([w['steps_recovery'] for w in live.pending_works()], [1])      # the newest that can be read
        self.assertFalse(live.discard_work(self.original))
        self.assertTrue(self.original.exists())

    def test_same_millisecond_does_not_overwrite(self):
        r = self.rec(clock=lambda: 1_800_000_000.0)
        a = r.write(sample(1), self.original)
        b = r.write(sample(2), self.original)
        self.assertNotEqual(a, b)
        self.assertTrue(Path(a).exists() and Path(b).exists())
        self.assertEqual(list(Path(a).parent.glob('*.bak*')), [])

    def test_untitled(self):
        path = self.rec().write(sample(1), None)
        self.assertIsNotNone(path)
        self.assertEqual(Path(path).parent.name, 'untitled')


class SessionTest(Base):
    def test_other_session_sees_crash_copies(self):
        crashed = self.rec('dead01')
        crashed.write(sample(5), self.original)
        crashed.write(sample(6), self.original)
        self.assertEqual(crashed.pending(), [])
        now = self.rec('live01')
        items = now.pending()
        self.assertEqual(len(items), 2)
        first = items[0]
        self.assertGreater(first['saved'], items[1]['saved'])        # newest first
        self.assertEqual(first['session'], 'dead01')
        self.assertEqual(Path(first['original']), self.original.resolve())
        self.assertTrue(first['original_exists'])
        self.assertEqual(first['steps_recovery'], 6)
        self.assertEqual(first['steps_original'], 2)
        self.assertFalse(first['broken'])

    def test_newer_flag(self):
        crashed = self.rec('dead01')
        crashed.write(sample(1), self.original)
        saved = self.rec('live01').pending()[0]['saved']
        os.utime(self.original, (saved - 100, saved - 100))
        self.assertTrue(self.rec('live01').pending()[0]['newer'])
        os.utime(self.original, (saved + 100, saved + 100))
        self.assertFalse(self.rec('live01').pending()[0]['newer'])

    def test_missing_original(self):
        self.rec('dead01').write(sample(1), self.work / 'gone.imacro.json')
        item = self.rec('live01').pending()[0]
        self.assertFalse(item['original_exists'])
        self.assertIsNone(item['original_mtime'])
        self.assertIsNone(item['steps_original'])
        self.assertTrue(item['newer'])

    def test_clear_removes_only_own(self):
        a, b = self.rec('aaaa'), self.rec('bbbb')
        a_paths = [a.write(sample(1), self.original) for _ in range(3)]
        b_paths = [b.write(sample(1), self.original) for _ in range(2)]
        a.clear(self.original)
        self.assertFalse(any(Path(p).exists() for p in a_paths))
        self.assertTrue(all(Path(p).exists() for p in b_paths))
        self.assertEqual(len(a.pending()), 2)
        b.clear(self.original)
        self.assertFalse((self.folder / Recovery.key(self.original)).exists())

    def test_discard(self):
        p = self.rec('dead01').write(sample(1), self.original)
        live = self.rec('live01')
        self.assertTrue(live.discard(live.pending()[0]['path']))
        self.assertFalse(Path(p).exists())
        self.assertFalse(Recovery._meta_of(Path(p)).exists())
        self.assertEqual(live.pending(), [])

    def test_corrupt_copy_listed_as_broken(self):
        bad = Path(self.rec('dead01').write(sample(1), self.original))
        good = self.rec('dead02').write(sample(1), self.original)
        bad.write_text('{not json', encoding='utf-8')
        items = {i['path']: i for i in self.rec('live01').pending()}
        self.assertTrue(items[str(bad)]['broken'])
        self.assertFalse(items[good]['broken'])

    def test_missing_sidecar_listed_as_broken(self):
        p = Path(self.rec('dead01').write(sample(1), self.original))
        Recovery._meta_of(p).unlink()
        self.assertTrue(self.rec('live01').pending()[0]['broken'])

    def test_key_is_stable(self):
        self.assertEqual(Recovery.key(self.original), Recovery.key(str(self.work / '.' / 'my.imacro.json')))
        self.assertNotEqual(Recovery.key(self.original), Recovery.key(self.work / 'other.imacro.json'))
        self.assertEqual(Recovery.key(None), 'untitled')


class ErrorTest(Base):
    def assert_clean(self, r):
        key_dir = self.folder / Recovery.key(self.original)
        names = os.listdir(key_dir) if key_dir.exists() else []
        self.assertEqual([n for n in names if n.endswith('.tmp')], [])
        self.assertEqual(names, [])
        self.assertTrue(r.last_error)

    def test_replace_fails(self):
        r = self.rec()
        with mock.patch('autosave.os.replace', side_effect=OSError(28, 'No space left on device')):
            self.assertIsNone(r.write(sample(1), self.original))
        self.assert_clean(r)

    def test_second_replace_fails(self):
        r = self.rec()
        real = os.replace
        calls = []

        def fail_second(a, b):
            calls.append(b)
            if len(calls) == 2:
                raise OSError(28, 'No space left on device')
            return real(a, b)
        with mock.patch('autosave.os.replace', side_effect=fail_second):
            self.assertIsNone(r.write(sample(1), self.original))
        self.assert_clean(r)

    def test_open_fails(self):
        r = self.rec()
        with mock.patch('durable.open', create=True, side_effect=PermissionError(13, 'denied')):  # the writer (T72)
            self.assertIsNone(r.write(sample(1), self.original))
        self.assert_clean(r)

    def test_error_cleared_after_success(self):
        r = self.rec()
        with mock.patch('autosave.os.replace', side_effect=OSError('x')):
            r.write(sample(1), self.original)
        self.assertTrue(r.last_error)
        self.assertIsNotNone(r.write(sample(1), self.original))
        self.assertEqual(r.last_error, '')

    def test_invalid_project_returns_none(self):
        r = self.rec()
        self.assertIsNone(r.write({'format': 'nope'}, self.original))
        self.assertTrue(r.last_error)

    def test_bad_session(self):
        with self.assertRaises(ValueError):
            Recovery(folder=self.folder, session='..\\x')


class CheckTargetTest(Base):
    def test_refusals(self):
        r = self.rec()
        self.folder.mkdir(parents=True)
        (self.folder / 'adir').mkdir()
        self.assertEqual(r.check_target(self.folder / 'k' / 'a.imacro.json'), '')
        self.assertEqual(r.check_target('k/a.imacro.json'), '')
        self.assertTrue(r.check_target('..\\escape.imacro.json'))
        self.assertTrue(r.check_target(self.folder / 'k' / '..' / '..' / 'x.json'))
        self.assertTrue(r.check_target(self.work / 'my.imacro.json'))
        self.assertTrue(r.check_target(self.folder))
        self.assertTrue(r.check_target(self.folder / 'adir'))
        self.assertTrue(r.check_target(self.folder / ('a' * 201 + '.json')))

    def test_discard_refuses_outside(self):
        r = self.rec()
        self.assertFalse(r.discard(self.original))
        self.assertTrue(self.original.exists())


class DebounceTest(unittest.TestCase):
    def test_timing(self):
        now = [100.0]
        d = Debounce(5.0, clock=lambda: now[0])
        self.assertFalse(d.due())
        d.touch()
        now[0] = 103.0
        self.assertFalse(d.due())
        d.touch()                      # edit during the wait postpones it
        now[0] = 107.0
        self.assertFalse(d.due())
        now[0] = 108.0
        self.assertTrue(d.due())
        self.assertFalse(d.due())      # only once
        now[0] = 200.0
        self.assertFalse(d.due())

    def test_saved_cancels(self):
        now = [0.0]
        d = Debounce(5.0, clock=lambda: now[0])
        d.touch()
        d.saved()
        now[0] = 10.0
        self.assertFalse(d.due())
        d.touch()
        now[0] = 15.0
        self.assertTrue(d.due())


class CountTest(unittest.TestCase):
    def test_counts_children_otherwise_and_tabs(self):
        p = {'format': 'ImageMacro', 'steps': [
            {'children': [{}, {'otherwise': [{}]}], 'otherwise': [{}]}, {}],
            'tabs': [{'steps': [{}, {'children': [{}]}]}]}
        self.assertEqual(count_steps(p), 6 + 3)
        self.assertIsNone(count_steps(None))
        self.assertIsNone(count_steps({'steps': 'x'}))


if __name__ == '__main__':
    unittest.main()
