"""12-24: a work saves itself into its file without losing earlier versions or
what somebody else wrote, schedules tell what is next and what was missed, and
the wheel step asks for its way before the place."""
import tempfile
import threading
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import core
import saving
import schedules


class Keeper(saving.Saving):
    """Only what Saving needs of the editor."""
    making = None

    def __init__(self, path):
        self.project, self.path, self.settings = core.project(), path, dict(autosave=True)
        self.dirty, self.said, self.copies = False, [], 0
        self.autosave_wait = types.SimpleNamespace(dirty=False, touch=lambda: None)
        self.start_saving()

    def kept_view(self):
        return {}

    def write_recovery(self):
        self.copies += 1

    def drop_recovery(self, path=None):
        pass

    def fit_top(self):
        pass

    def refuse(self, text):
        self.said.append(text)

    def name(self, text):
        self.project['first_tab_name'] = text
        self.dirty = True


def name_in(path):
    return core.load(path)['first_tab_name']


class SavesItself(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'a.imacro.json'
        self.app = Keeper(self.path)
        self.app.name('처음')
        core.save(self.app.project, self.path)
        self.app.file_settled()

    def test_many_saves_keep_the_version_that_was_opened(self):
        for n in range(6):
            self.app.name(f'고침 {n}')
            self.assertTrue(self.app.save_before_leaving())
        self.assertEqual(name_in(self.path), '고침 5')
        self.assertEqual([name_in(b) for b in core.backups(self.path)], ['처음'])
        self.assertFalse(self.app.dirty)

    def test_a_file_changed_elsewhere_is_left_alone(self):
        other = core.project()
        other['first_tab_name'] = '다른 사람이 저장'
        core.save(other, self.path)
        self.app.name('내 것')
        self.assertFalse(self.app.save_before_leaving())
        self.assertEqual(name_in(self.path), '다른 사람이 저장')
        self.assertTrue(self.app.dirty and self.app.copies and self.app.said)
        self.assertFalse(self.app.saves_itself())

    def test_a_removed_file_is_not_made_again(self):
        self.path.unlink()
        self.app.name('내 것')
        self.assertFalse(self.app.save_before_leaving())
        self.assertFalse(self.path.exists())

    def test_an_older_write_never_lands_on_a_newer_one(self):
        started = []
        with patch.object(threading.Thread, 'start', lambda thread: started.append(thread)):
            self.app.queue = types.SimpleNamespace(put=lambda _: None)
            self.app.name('먼저')
            self.app.autosave_now()
        self.app.name('나중')
        self.assertTrue(self.app.save_before_leaving())
        started[0].run()
        self.assertEqual(name_in(self.path), '나중')

    def test_a_change_during_the_write_stays_unsaved(self):
        self.app.name('고침')
        self.app.autosave_wait.dirty = True
        self.app.saved_itself(self.app.save_ticket, '', 1)
        self.assertTrue(self.app.dirty)

    def test_the_window_tells_how_a_work_is_kept(self):
        self.assertIn('5초 뒤에 저절로', self.app.save_tip())
        self.app.settings['autosave'] = False
        self.assertIn('Ctrl+S', self.app.save_tip())
        self.app.settings['autosave'], self.app.path = True, None
        self.assertIn('한 번 저장하면', self.app.save_tip())

    def test_versions_of_one_minute_are_told_apart(self):
        import os
        for n in range(1, 3):
            self.app.name(f'고침 {n}')
            core.save(self.app.project, self.path)
        whole = [(b, 1_800_000_000 + 7 * n) for n, b in enumerate(core.backups(self.path))]
        for b, when in whole:
            os.utime(b, (when, when))
        self.app.editable, self.app.file_button, seen = lambda: True, None, []
        with patch.object(saving, 'open_editor_menu', lambda _app, _at, rows: seen.extend(r[0] for r in rows)):
            self.app.earlier_menu()
            self.assertEqual(len(set(seen)), 2, seen)
            os.utime(whole[1][0], (1_800_000_600, 1_800_000_600))
            seen.clear()
            self.app.earlier_menu()
        self.assertFalse([word for word in seen if '초' in word])

    def test_switched_off_or_without_a_file(self):
        self.app.settings['autosave'] = False
        self.assertFalse(self.app.saves_itself())
        self.app.settings['autosave'], self.app.path = True, None
        self.assertFalse(self.app.saves_itself())


class Times(unittest.TestCase):
    ITEMS = [dict(kind='daily', time='09:00')]

    def test_a_time_slept_through_is_told_once(self):
        marks = {}
        before, now = datetime(2026, 12, 24, 8, 0), datetime(2026, 12, 24, 10, 0)
        self.assertEqual(schedules.missed_schedules(self.ITEMS, before, now, marks), [0])
        self.assertEqual(schedules.missed_schedules(self.ITEMS, before, now, marks), [])

    def test_a_time_before_the_work_was_opened_is_not_missed(self):
        now = datetime(2026, 12, 24, 10, 0)
        self.assertEqual(schedules.missed_schedules(self.ITEMS, None, now, {}), [])
        self.assertEqual(schedules.missed_schedules(self.ITEMS, datetime(2026, 12, 24, 9, 30), now, {}), [])

    def test_the_minute_itself_is_due_not_missed(self):
        now, marks = datetime(2026, 12, 24, 9, 0, 20), {}
        self.assertEqual(schedules.missed_schedules(self.ITEMS, datetime(2026, 12, 24, 8, 59, 59), now, marks), [])
        self.assertEqual(schedules.due_schedules(self.ITEMS, now, marks, False), [0])

    def test_what_is_next(self):
        now = datetime(2026, 12, 24, 10, 0)
        at = schedules.next_schedule(self.ITEMS, now, {})
        self.assertEqual(schedules.clock_words(at, now), '내일 오전 9:00')
        self.assertIsNone(schedules.next_schedule([dict(kind='open')], now, {}))

    def test_the_work_of_a_schedule_is_checked(self):
        core.validate_schedules(dict(schedules=[dict(kind='open', work='abc')]))
        for wrong in ('', 3, 'x' * 65):
            with self.assertRaises(ValueError):
                core.validate_schedules(dict(schedules=[dict(kind='open', work=wrong)]))


class Wheel(unittest.TestCase):
    def test_the_way_is_asked_first_then_one_click(self):
        from app import App
        asked, picked, added = [], [], []
        app = types.SimpleNamespace(editable=lambda: True, wheel_dialog=lambda *a: asked.append(a), insert=lambda s, at: added.append(s))
        App.pick_motion(app, 'scroll', at='here')
        self.assertEqual(asked, [('here', None)])
        with patch('app.select_screen', lambda app, mode, fn: picked.append((mode, fn))), \
                patch('screen_ui.pointer_window', return_value=None), patch('screen_ui.attach', return_value=None):
            App.pick_motion(app, 'scroll', delta=-3)
            mode, fn = picked[0]
            from PIL import Image
            fn(Image.new('RGB', (200, 100)), (0, 0), [(50, 40), (50, 40)])
        self.assertEqual(mode, 'spot')
        self.assertEqual([(e['type'], e['dy'], e['x'], e['y']) for e in added[0]['events']], [('scroll', -3, 50, 40)])


if __name__ == '__main__':
    unittest.main()
