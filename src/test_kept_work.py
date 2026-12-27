"""What a user made is kept, and a run ends when the window is closed (review T132, 12-26 23:45)."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import app
import app_extras
import autosave
import core
import single_instance
from app import App


def fake(**more):
    out = mock.MagicMock()
    out.settings = dict(tray_on_close=False)
    out.making, out.record_wait, out.record_left_out = None, 0., 0
    out.busy = out.runner = out.recorder = None
    out.quitting = out.forced_close = False
    out.closing_since = None
    out.close_tries = 0
    out.repeat_panel = None
    for key, value in more.items():
        setattr(out, key, value)
    return out


class Recorded(unittest.TestCase):
    def test_every_step_is_a_change(self):
        me = fake(dirty=False, recorder=object(), record_added=1, record_ids=['a'], record_at=([core.step('record')], 1), autosave_wait=autosave.Debounce(5.))
        me.recorded = lambda: App.recorded(me)
        App.record_row(me, 'A 키', [dict(type='key', key='a', down=True, delay=.4)], None, '메모장')
        self.assertTrue(me.dirty and me.autosave_wait.dirty)
        me.dirty = False                        # it saved itself; the wheel goes on in the same step
        App.record_row(me, '휠', [dict(type='scroll', dx=0, dy=1, x=1, y=1, delay=.4)], None, '메모장')
        self.assertTrue(me.dirty)


class Closing(unittest.TestCase):
    def test_quit_from_the_tray_ends_the_program(self):
        me = fake(settings=dict(tray_on_close=True), quitting=True, runner=SimpleNamespace(cancel=threading.Event()))
        me.hide_to_tray.return_value = True
        App.close(me)
        me.stop.assert_called_once()
        me.runner = None                        # the run ended; close() is called again
        App.close(me)
        me.hide_to_tray.assert_not_called()
        me.destroy.assert_called_once()

    def test_a_later_run_is_stopped_too(self):
        earlier, now = (SimpleNamespace(cancel=threading.Event()) for _ in range(2))
        me = fake(runner=now, closing_since=(earlier, time.monotonic() - 60))
        App.close(me)
        me.stop.assert_called_once()
        me.abandon.assert_not_called()

    def test_a_run_that_does_not_end_gets_its_sign_before_anything_is_asked(self):
        run = SimpleNamespace(cancel=threading.Event())
        me = fake(runner=run, closing_since=(run, time.monotonic() - 60))
        me.abandon.side_effect = lambda: self.assertTrue(run.cancel.is_set()) or False
        App.close(me)
        me.abandon.assert_called_once()
        self.assertFalse(me.quitting)

    def test_what_was_thrown_away_is_not_offered_again(self):
        me = fake(dirty=True, making=None)
        me.save_before_leaving.return_value = False
        with mock.patch.object(app.messagebox, 'askyesnocancel', return_value=False):
            self.assertTrue(App.abandon(me))
        me.drop_recovery.assert_called_once()
        with mock.patch.object(app.messagebox, 'askyesnocancel', return_value=None):
            self.assertFalse(App.abandon(me))
        me.drop_recovery.assert_called_once()


class Asked(unittest.TestCase):
    def test_a_file_asked_for_during_a_run_is_opened_after_it(self):
        me = fake(asked_to_open=None)
        me.can_open_asked.return_value = False
        with mock.patch.object(single_instance, 'take_request', return_value=Path('b.imacro.json')):
            App.check_open_request(me)
        me.read.assert_not_called()
        me.refuse.assert_called_once()
        me.can_open_asked.return_value = True
        with mock.patch.object(single_instance, 'take_request', return_value=None):
            App.check_open_request(me)
            App.check_open_request(me)
        me.read.assert_called_once_with(Path('b.imacro.json'))

    def test_a_copy_started_as_administrator_is_seen(self):
        with mock.patch.object(single_instance, 'kernel32', mock.Mock(CreateMutexW=mock.Mock(return_value=None))):
            for error, alone in ((single_instance.ERROR_ACCESS_DENIED, False), (8, True)):
                with mock.patch.object(single_instance.ctypes, 'get_last_error', return_value=error):
                    self.assertEqual(alone, single_instance.acquire())


class Kept(unittest.TestCase):
    def test_a_file_that_is_held_loses_no_earlier_version(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'a.imacro.json'
            work = core.project()
            for n in range(4):
                work['steps'] = [core.step('delay') for _ in range(n)]
                core.save(work, file)
            before = {q.name: q.read_bytes() for q in Path(folder).iterdir()}
            with mock.patch('durable.os.replace', side_effect=PermissionError(13, 'held')):
                for _ in range(4):
                    with self.assertRaises(OSError):
                        core.save(work, file)
            self.assertEqual(before, {q.name: q.read_bytes() for q in Path(folder).iterdir()})

    def test_a_window_on_a_screen_that_is_gone(self):
        with mock.patch('desktop.monitors', return_value=[dict(rect=[0, 0, 1920, 1080])]):
            for place, there in (('1440x900+2200+100', False), ('1440x900+-1500+100', False), ('1440x900+100+1070', False),
                                 ('1440x900+100+100', True), ('1440x900+-300+0', True), ('1060x720', True)):
                with self.subTest(place=place):
                    self.assertEqual(there, app_extras.on_a_screen(place))


if __name__ == '__main__':
    unittest.main()
