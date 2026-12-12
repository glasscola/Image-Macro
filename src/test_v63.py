"""v63: safety fixes (parallel images, pause release, stop mid-text, error
messages, backups, image header limit, single copy, control lookup timeout,
memory cap) and the new value steps, schedules, settings and run records."""
import base64
import io
import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

import core
from parallel_run import ParallelRun


def png(color=(200, 30, 30), size=(24, 24)):
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode('ascii')


class FakeInput:
    def __init__(self):
        self.log = []
        self.buttons = SimpleNamespace(left='left', right='right', middle='middle', x1='x1', x2='x2')
        self.keys = SimpleNamespace(type=lambda c: self.log.append(('type', c)))
        self.mouse = SimpleNamespace(position=(5, 6), scroll=lambda *a: None)
        self.moved = []

    def key(self, name, down):
        self.log.append(('key', name, down))

    def mouse_button(self, button, down):
        self.log.append(('button', button, down))

    def move_to(self, x, y):
        self.moved.append((x, y))

    def release(self):
        self.log.append(('release_all',))


def runner_with_input(project=None, guard=False):
    runner = core.Runner(project or core.project(), Mock())
    runner.input = FakeInput()
    if not guard:
        # Independent of whatever window happens to be in front on the test machine.
        runner.guard_elevated = lambda kind, args: None
    return runner


class ParallelImages(unittest.TestCase):
    def test_tab_with_landmark_surroundings_and_other_looks_starts(self):
        project = core.project()
        ids = [uuid.uuid4().hex for _ in range(4)]
        for uid in ids:
            project['images'][uid] = dict(name=uid[:4], data=png(), dpi=96)
        target = core.step('find')
        target.update(image=ids[0], alternates=[ids[1]], anchor=dict(image=ids[2], dx=10, dy=0),
                      context=dict(image=ids[3], dx=0, dy=0))
        other = core.step('delay')
        other['seconds'] = 0
        project['steps'] = [other]
        project['tabs'] = [dict(name='두번째', steps=[target])]
        parallel = ParallelRun(project, [0, 1], lambda *a: None, editor_at=None,
                               capture=lambda _: Image.new('RGB', (100, 100)), output=lambda *a: None)
        try:
            view = parallel.runners[1].p
            for uid in ids:
                self.assertIn(uid, view['images'])
        finally:
            parallel.close()

    def test_one_failing_tab_does_not_stop_the_other(self):
        project = core.project()
        bad = core.step('key')
        good = core.step('key')
        good['key'] = 'b'
        project['steps'] = [bad]
        project['tabs'] = [dict(name='B', steps=[good])]
        sent = []

        def output(kind, *args):
            if args and args[0] == 'enter':
                raise OSError('broken device')
            sent.append(args[0] if args else kind)

        parallel = ParallelRun(project, [0, 1], lambda *a: None, editor_at=None,
                               capture=lambda _: Image.new('RGB', (100, 100)), output=output)
        parallel.run()
        self.assertEqual(parallel.states[1], '완료')
        self.assertEqual(parallel.states[0], '오류')
        self.assertIn('b', sent)

    def test_stop_ends_every_tab(self):
        project = core.project()
        waits = []
        for _ in range(2):
            delay = core.step('delay')
            delay['seconds'] = 30
            waits.append(delay)
        project['steps'] = [waits[0]]
        project['tabs'] = [dict(name='B', steps=[waits[1]])]
        parallel = ParallelRun(project, [0, 1], lambda *a: None, editor_at=None,
                               capture=lambda _: Image.new('RGB', (100, 100)), output=lambda *a: None)
        thread = threading.Thread(target=parallel.run)
        thread.start()
        time.sleep(.3)
        parallel.paused.set()
        time.sleep(.2)
        parallel.cancel.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(set(parallel.states.values()), {'정지됨'})


class PauseAndStop(unittest.TestCase):
    def test_pause_releases_held_keys_and_presses_them_again(self):
        runner = runner_with_input()
        runner.emit = Mock()
        original = runner.sleep

        def sleep(seconds, monitor=True):
            runner.paused.set()
            threading.Timer(.2, runner.paused.clear).start()
            original(seconds, monitor)
        runner.sleep = sleep
        runner.send_input('hold', 'shift', .05)
        log = runner.input.log
        self.assertEqual(log[0], ('key', 'shift', True))
        self.assertIn(('key', 'shift', False), log[1:])
        presses = [entry for entry in log if entry == ('key', 'shift', True)]
        self.assertEqual(len(presses), 2)            # pressed again after the pause
        self.assertEqual(log[-1], ('key', 'shift', False))
        self.assertEqual(runner.pressed, [])

    def test_pause_puts_mouse_back_before_pressing_again(self):
        runner = runner_with_input()
        runner.emit = Mock()
        runner.press('button', 'left', True)
        runner.paused.set()
        threading.Timer(.15, runner.paused.clear).start()
        runner.check(False)
        self.assertEqual(runner.input.moved, [(5, 6)])
        self.assertEqual(runner.input.log, [('button', 'left', True), ('button', 'left', False),
                                            ('button', 'left', True)])

    def test_stop_while_typing_ends_between_characters(self):
        runner = runner_with_input()
        typed = []

        def type_one(character):
            typed.append(character)
            if len(typed) == 3:
                runner.cancel.set()
        runner.input.keys.type = type_one
        with self.assertRaises(core.Halt):
            runner.send_input('text', 'abcdefghij')
        self.assertEqual(typed, ['a', 'b', 'c'])

    def test_stop_while_paused_releases_everything(self):
        runner = runner_with_input()
        runner.emit = Mock()
        runner.press('key', 'ctrl', True)
        runner.paused.set()
        threading.Timer(.15, runner.cancel.set).start()
        with self.assertRaises(core.Halt):
            runner.check(False)
        self.assertEqual(runner.input.log[-1], ('key', 'ctrl', False))


class Messages(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patcher = patch.dict(os.environ, {'LOCALAPPDATA': self.folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        import error_report
        error_report._logger = None
        self.addCleanup(self.close_log)

    def close_log(self):
        import error_report
        if error_report._logger is not None:
            for handler in list(error_report._logger.handlers):
                handler.close()
                error_report._logger.removeHandler(handler)
        error_report._logger = None

    def test_internal_errors_show_no_code_or_python_text(self):
        from error_report import GENERIC, public_message, report
        self.assertEqual(public_message(KeyError('abc123')), GENERIC)
        self.assertEqual(public_message(OSError(5, 'Access is denied')), GENERIC)
        said = public_message(TimeoutError('이미지를 찾지 못했습니다 (오류 1400)'))
        self.assertNotRegex(said, r'\d{3}')
        self.assertEqual(report('시험', ValueError('x')), GENERIC)
        log = Path(self.folder.name) / 'ImageMacro' / 'logs' / 'error.log'
        self.assertTrue(log.exists())
        self.assertIn('ValueError', log.read_text(encoding='utf-8'))

    def test_damaged_project_file_has_its_own_sentence(self):
        import json
        from error_report import GENERIC, public_message
        try:
            json.loads('{ not json')
        except ValueError as error:
            said = public_message(error)
        self.assertNotEqual(said, GENERIC)
        self.assertIn('손상', said)

    def test_blocked_input_has_its_own_sentence(self):
        from automation_errors import InputBlocked
        from error_report import GENERIC, public_message
        said = public_message(InputBlocked('커서 이동 실패 · Windows 오류 5'))
        self.assertNotEqual(said, GENERIC)
        self.assertNotIn('5', said)


class Files(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'a.imacro.json'

    def test_saving_keeps_three_earlier_copies(self):
        project = core.project()
        for count in range(5):
            project['workflow_repeats'] = count + 1
            core.save(project, self.path)
        backups = core.backups(self.path)
        self.assertEqual(len(backups), 3)
        self.assertEqual(json.loads(backups[0].read_text(encoding='utf-8'))['workflow_repeats'], 4)

    def test_broken_project_leaves_backup_readable(self):
        project = core.project()
        core.save(project, self.path)
        core.save(project, self.path)
        self.path.write_text('{broken', encoding='utf-8')
        with self.assertRaises(Exception):
            core.load(self.path)
        self.assertEqual(core.load(core.backups(self.path)[0])['format'], 'ImageMacro')

    def test_huge_image_is_refused_from_header(self):
        buffer = io.BytesIO()
        Image.new('L', (9000, 10), 0).save(buffer, format='PNG')
        project = core.project()
        project['images']['x'] = dict(name='x', data=base64.b64encode(buffer.getvalue()).decode(), dpi=96)
        with patch('core.decode_image', side_effect=AssertionError('decoded')):
            with self.assertRaises(ValueError):
                core.validate(project)

    def test_oversized_project_file_is_refused(self):
        self.path.write_text('{}', encoding='utf-8')
        with patch('core.MAX_PROJECT_BYTES', 1):
            with self.assertRaises(ValueError):
                core.load(self.path)


class SingleCopy(unittest.TestCase):
    def test_second_copy_is_refused(self):
        import single_instance
        name = f'Local\\ImageMacro.Test.{uuid.uuid4().hex}'
        self.assertTrue(single_instance.acquire(name))
        self.assertFalse(single_instance.acquire(name))

    def test_open_request_is_handed_over_once(self):
        import single_instance
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'LOCALAPPDATA': folder}):
            target = Path(folder) / 'p.imacro.json'
            target.write_text('{}', encoding='utf-8')
            single_instance.request_open(str(target))
            self.assertEqual(Path(single_instance.take_request()), target.resolve())
            self.assertIsNone(single_instance.take_request())


class Controls(unittest.TestCase):
    def test_frozen_lookup_returns_quickly_and_later_calls_skip(self):
        import ui_target
        gate = threading.Event()
        started = time.monotonic()
        self.assertIsNone(ui_target.run(lambda: gate.wait(3), .2))
        self.assertLess(time.monotonic() - started, .6)
        self.assertIsNone(ui_target.run(lambda: 1, .2))   # worker still busy: skipped
        gate.set()
        deadline = time.monotonic() + 2
        while ui_target._busy.is_set() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(ui_target.run(lambda: 7, 1.0), 7)


class Memory(unittest.TestCase):
    def test_remembered_screens_stay_under_the_cap(self):
        runner = core.Runner(core.project(), Mock())
        template = Image.new('RGB', (20, 20), (255, 0, 0))
        from recognition_features import Model
        model = Model(template)
        s = core.step('find')
        regions = [dict(rect=(0, 0, 400, 300))]
        with patch('core.DIRTY_BYTES', 400 * 300 * 3 * 2), \
             patch('core.search_regions', return_value=dict(found=False, score=0.)), \
             patch('dirty_tiles.empty', return_value=True):
            for index in range(6):
                frame = Image.fromarray(np.full((300, 400, 3), index * 10, np.uint8))
                runner.search_changed(frame, model, regions, (0, 0), s, 96, f'k{index}', None, {})
            store = runner.probe_cache.dirty
            total = sum({id(v[0]): v[0].nbytes for v in store.values()}.values())
            self.assertLessEqual(total, 400 * 300 * 3 * 2)
            self.assertIn('k5', store)


class Values(unittest.TestCase):
    def run_steps(self, steps):
        project = core.project()
        project['steps'] = steps
        sent = []
        runner = core.Runner(project, lambda *a: None, capture=lambda _: Image.new('RGB', (50, 50)),
                             output=lambda kind, *args: sent.append(args[0]))
        runner.run()
        return sent, runner

    def test_count_up_and_branch(self):
        loop = core.step('loop')
        loop['count'] = 5
        add = core.step('value_set')
        check = core.step('value_if')
        check.update(test='>=', amount=3)
        key = core.step('key')
        key['key'] = 'x'
        other = core.step('key')
        other['key'] = 'o'
        check['children'] = [key]
        check['otherwise'] = [other]
        loop['children'] = [add, check]
        sent, runner = self.run_steps([loop])
        self.assertEqual(sent, ['o', 'o', 'x', 'x', 'x'])
        self.assertEqual(runner.values, {'횟수': 5})

    def test_set_and_bad_values_are_refused(self):
        setter = core.step('value_set')
        setter.update(op='set', amount=-4, var='남은 수')
        _, runner = self.run_steps([setter])
        self.assertEqual(runner.values, {'남은 수': -4})
        for field, value in [('op', 'mul'), ('test', '=~'), ('amount', 1.5), ('var', '')]:
            bad = core.step('value_if')
            bad[field] = value
            project = core.project()
            project['steps'] = [bad]
            with self.assertRaises(ValueError):
                core.validate(project, ready=False)


class Schedules(unittest.TestCase):
    def test_daily_fires_once_per_day(self):
        from app_extras import due_schedules
        items = [dict(kind='daily', time='09:30', enabled=True)]
        marks = {}
        at = datetime(2026, 12, 12, 9, 30, 5)
        self.assertEqual(due_schedules(items, at, marks, False), [0])
        self.assertEqual(due_schedules(items, at + timedelta(seconds=20), marks, False), [])
        self.assertEqual(due_schedules(items, at + timedelta(days=1), marks, False), [0])

    def test_interval_and_open(self):
        from app_extras import due_schedules
        items = [dict(kind='every', minutes=2), dict(kind='open'), dict(kind='every', minutes=1, enabled=False)]
        marks = {}
        start = datetime(2026, 12, 12, 10, 0, 0)
        self.assertEqual(due_schedules(items, start, marks, True), [1])
        self.assertEqual(due_schedules(items, start + timedelta(minutes=1), marks, False), [])
        self.assertEqual(due_schedules(items, start + timedelta(minutes=2), marks, False), [0])

    def test_bad_schedules_are_refused(self):
        for item in [dict(kind='daily', time='25:00'), dict(kind='every', minutes=0), dict(kind='weekly')]:
            with self.assertRaises(ValueError):
                core.validate_schedules(dict(schedules=[item]))
        core.validate_schedules(dict(schedules=[dict(kind='daily', time='00:00')]))


class Settings(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patcher = patch.dict(os.environ, {'IMAGEMACRO_SETTINGS_DIR': self.folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_broken_file_means_defaults_and_duplicates_are_refused(self):
        import settings
        settings.path().write_text('{not json', encoding='utf-8')
        self.assertEqual(settings.load()['hotkeys']['run'], 'f9')
        settings.save(dict(settings.DEFAULTS, hotkeys=dict(run='f10', stop='f10', record_end='f7')))
        self.assertEqual(settings.load()['hotkeys'], settings.DEFAULTS['hotkeys'])
        settings.save(dict(settings.DEFAULTS, hotkeys=dict(run='f8', stop='f10', record_end='f7')))
        self.assertEqual(settings.load()['hotkeys']['run'], 'f8')

    def test_tiny_window_size_is_not_kept(self):
        import settings
        settings.save(dict(settings.DEFAULTS, geometry='1x1+0+0'))
        self.assertEqual(settings.load()['geometry'], settings.DEFAULTS['geometry'])
        settings.save(dict(settings.DEFAULTS, geometry='900x650+40+30'))
        self.assertEqual(settings.load()['geometry'], '900x650+40+30')

    def test_recent_list_keeps_newest_first_without_duplicates(self):
        import settings
        values = settings.load()
        for name in ['a', 'b', 'a']:
            settings.remember(values, Path(self.folder.name) / f'{name}.imacro.json')
        self.assertEqual([Path(p).stem for p in values['recent']], ['a.imacro', 'b.imacro'])


class UnpackCleanup(unittest.TestCase):
    def make(self, base, name, ours=True, age=600):
        folder = Path(base) / name
        folder.mkdir()
        if ours:
            (folder / 'image-macro.ico').write_bytes(b'x')
            (folder / 'tkinterdnd2').mkdir()
        (folder / 'python314.dll').write_bytes(b'x')
        when = time.time() - age
        os.utime(folder, (when, when))
        return folder

    def test_only_old_unused_folders_of_this_program_are_removed(self):
        import unpack_cleanup
        with tempfile.TemporaryDirectory() as base:
            left = self.make(base, '_MEI1001')
            other = self.make(base, '_MEI1002', ours=False)
            own = self.make(base, '_MEI1003')
            fresh = self.make(base, '_MEI1004', age=5)
            busy = self.make(base, '_MEI1005')
            with open(busy / 'python314.dll', 'rb'):
                removed = unpack_cleanup.clean(base, own)
            self.assertEqual(removed, ['_MEI1001'])
            self.assertFalse(left.exists())
            for kept in (other, own, fresh, busy):
                self.assertTrue((kept / 'python314.dll').exists(), kept.name)

    def test_a_removal_cut_short_is_finished_next_time(self):
        import unpack_cleanup
        with tempfile.TemporaryDirectory() as base:
            half = self.make(base, '_MEI2001-old', ours=False)
            self.assertEqual(unpack_cleanup.clean(base, Path(base) / 'none'), ['_MEI2001-old'])
            self.assertFalse(half.exists())


class RunRecords(unittest.TestCase):
    def test_only_newest_twenty_are_kept(self):
        import app_extras
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'LOCALAPPDATA': folder}):
            start = datetime(2026, 12, 12, 8, 0, 0)
            for index in range(25):
                app_extras.save_run_record([f'줄 {index}'], '완료', start + timedelta(seconds=index))
            records = sorted(app_extras.run_folder().glob('run-*.txt'))
            self.assertEqual(len(records), app_extras.RUN_RECORDS)
            self.assertIn('줄 24', records[-1].read_text(encoding='utf-8'))

    def test_two_runs_in_one_second_keep_two_records(self):
        import app_extras
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'LOCALAPPDATA': folder}):
            when = datetime(2026, 12, 12, 8, 0, 0, 500000)
            first = app_extras.save_run_record(['첫 실행'], '완료', when)
            second = app_extras.save_run_record(['둘째 실행'], '완료', when)
            self.assertNotEqual(first, second)
            texts = [r.read_text(encoding='utf-8') for r in app_extras.run_folder().glob('run-*.txt')]
            self.assertEqual(len(texts), 2)
            self.assertTrue(any('첫 실행' in t for t in texts) and any('둘째 실행' in t for t in texts))

    def test_update_check_says_when_the_server_gives_no_release(self):
        import queue, urllib.error
        import app_extras

        class Holder:
            APP_VERSION = 'v63'
            settings = dict(update_check=True, last_update_check=0)
        holder = Holder()
        holder.queue = queue.Queue()
        refused = urllib.error.HTTPError(app_extras.RELEASES, 404, 'Not Found', {}, None)
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'LOCALAPPDATA': folder}), \
                patch('app_extras.urllib.request.urlopen', side_effect=refused):
            app_extras.AppExtras.check_update_later(holder, force=True)
            kind, (tag, _, _) = holder.queue.get(timeout=5)
            import error_report
            for handler in list(error_report._logger.handlers if error_report._logger else []):
                handler.close()
                error_report._logger.removeHandler(handler)
            error_report._logger = None
        self.assertEqual(kind, 'update_result')
        self.assertIs(tag, False)

    def test_version_compare(self):
        from app_extras import version_number
        self.assertGreater(version_number('v64'), version_number('v63'))
        self.assertGreater(version_number('v63.1'), version_number('v63'))
        self.assertEqual(version_number('latest'), (0, 0))


class Saver(unittest.TestCase):
    def test_still_screen_slows_down_and_change_speeds_up(self):
        runner = core.Runner(core.project(), Mock())
        self.assertEqual(runner.poll_interval('s', .01), .01)
        with patch('core.time.monotonic', side_effect=[100.0, 104.0, 104.0]):
            runner.note_change('s', False)              # still since 100
            self.assertTrue(runner.saving('s'))         # 4 s later
            self.assertEqual(runner.poll_interval('s', .01), core.SAVER_INTERVAL)
        runner.note_change('s', True)
        self.assertEqual(runner.poll_interval('s', .01), .01)

    def test_unknown_changes_nothing(self):
        runner = core.Runner(core.project(), Mock())
        runner.note_change('s', None)
        self.assertFalse(runner.saving('s'))


class StillScreen(unittest.TestCase):
    def test_blinking_spot_is_learned_and_new_picture_is_noticed(self):
        from stillness import Stillness
        watch = Stillness()
        base = np.full((320, 480, 3), 200, np.uint8)
        results = []
        for index in range(12):
            frame = base.copy()
            if index % 2:
                frame[10:30, 10:60] = 0          # a blinking cursor
            results.append(watch.update(Image.fromarray(frame)))
        self.assertIsNone(results[0])
        self.assertTrue(results[1])              # first blinks count as change
        self.assertFalse(results[-1])            # then learned as noise
        frame = base.copy()
        frame[200:240, 300:380] = (20, 140, 90)  # a button appears elsewhere
        self.assertTrue(watch.update(Image.fromarray(frame)))


class LookAlikeControls(unittest.TestCase):
    def test_pick_by_group_then_place(self):
        import ui_target
        a, b, c = object(), object(), object()
        parents = {a: '1행', b: '2행', c: '3행'}
        with patch('ui_target._parent_name', side_effect=lambda e: parents.get(e, '')):
            spec = dict(index=1, count=3, parent='2행')
            self.assertIs(ui_target.pick([a, b, c], spec), b)
            parents[c] = '2행'                          # group no longer unique: use the place
            self.assertIs(ui_target.pick([a, b, c], spec), b)
            self.assertIsNone(ui_target.pick([a, b, c, object()], spec))   # count changed
        self.assertIs(ui_target.pick([a], {}), a)
        self.assertIsNone(ui_target.pick([a, b], {}))

    def test_stored_place_is_validated(self):
        project = core.project()
        s = core.step('delay')
        s['uia'] = dict(type=50000, name='삭제', aid='', frac=[0, 0, 1, 1], index=5, count=3)
        project['steps'] = [s]
        with self.assertRaises(ValueError):
            core.validate(project, ready=False)
        s['uia'].update(index=2, count=3, parent='목록', web=True)
        core.validate(project, ready=False)


class ElevatedWindows(unittest.TestCase):
    def test_input_to_higher_window_stops_with_reason(self):
        from automation_errors import ElevatedWindow
        from error_report import public_message
        runner = runner_with_input(guard=True)
        with patch('elevation.higher_at', return_value=True):
            with self.assertRaises(ElevatedWindow) as caught:
                runner.send_input('click', 10, 10)
        self.assertIn('관리자 권한', public_message(caught.exception))
        self.assertEqual(runner.input.log, [])
        with patch('elevation.higher_focus', return_value=True):
            with self.assertRaises(ElevatedWindow):
                runner.send_input('text', 'abc')

    def test_ordinary_windows_pass(self):
        import elevation
        self.assertFalse(elevation.higher(0))
        runner = runner_with_input(guard=True)
        with patch('elevation.higher_focus', return_value=False):
            runner.send_input('text', 'ab')
        self.assertEqual(runner.input.log, [('type', 'a'), ('type', 'b')])

    def test_keep_learned_flag_is_validated(self):
        project = core.project()
        project['keep_learned'] = 'yes'
        with self.assertRaises(ValueError):
            core.validate(project, ready=False)


if __name__ == '__main__':
    unittest.main()
