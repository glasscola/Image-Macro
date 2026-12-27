"""Own Win32 input and tray (paid build: no LGPL pynput/pystray, 2026-12-22)."""
import importlib.util
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import win_input as W


class KeyTableTests(unittest.TestCase):
    def test_names_saved_by_older_versions_still_resolve(self):
        for name in ('ctrl', 'ctrl_l', 'ctrl_r', 'shift', 'shift_r', 'alt', 'alt_l', 'alt_gr', 'cmd', 'enter',
                     'esc', 'space', 'tab', 'backspace', 'delete', 'up', 'down', 'left', 'right', 'page_up',
                     'page_down', 'home', 'end', 'insert', 'f1', 'f12', 'f24', 'print_screen', 'menu'):
            self.assertTrue(W.key_inputs(name, True), name)

    def test_recorded_name_for_a_shared_vk_is_pynputs(self):
        # identical value = alias (first name), different flag = later name
        self.assertEqual(W.SPECIAL[0xA0], 'shift')
        self.assertEqual(W.SPECIAL[0x5B], 'cmd')
        self.assertEqual(W.SPECIAL[0xA5], 'alt_gr')
        self.assertEqual(W.SPECIAL[0xA3], 'ctrl_r')

    def test_extended_flag_and_key_up(self):
        down = W.key_inputs('up', True)[0].u.ki
        up = W.key_inputs('up', False)[0].u.ki
        self.assertEqual(down.dwFlags, W.KEYEVENTF_EXTENDEDKEY)
        self.assertEqual(up.dwFlags, W.KEYEVENTF_EXTENDEDKEY | W.KEYEVENTF_KEYUP)

    def test_vk_names_and_unicode_characters(self):
        self.assertEqual(W.key_inputs('vk:21', True)[0].u.ki.wVk, 21)
        hangul = W.key_inputs('한', True)[0].u.ki
        self.assertEqual((hangul.wVk, hangul.wScan, hangul.dwFlags), (0, ord('한'), W.KEYEVENTF_UNICODE))
        emoji = W.key_inputs('\U0001F600', False)
        self.assertEqual(len(emoji), 2)  # surrogate pair

    def test_unknown_name_is_refused(self):
        with self.assertRaises(ValueError):
            W.key_inputs('no_such_key', True)

    def test_typing_turns_newline_and_tab_into_keys(self):
        sent = []
        with mock.patch.object(W, 'send', side_effect=lambda *items: sent.append(items)):
            W.Keyboard().type('a\nb\t')
        vks = [items[0].u.ki.wVk for items in sent]
        self.assertEqual(vks[2:4], [0x0D, 0x0D])
        self.assertEqual(vks[6:8], [0x09, 0x09])

    def test_small_letters_are_typed_as_they_are(self):
        # 12-24: with Caps Lock 'one' came as 'ONE', in Hangul mode as jamo.
        import keyboard_ime
        for caps, korean, plain in ((0, False, False), (1, False, True), (0, True, True), (1, True, True)):
            sent = []
            with mock.patch.object(W, 'send', side_effect=lambda *items: sent.append(items[0].u.ki)), \
                    mock.patch.object(W.user32, 'GetKeyState', return_value=caps), \
                    mock.patch.object(keyboard_ime, 'letters_become_korean', return_value=korean):
                W.Keyboard().type('q1')
            case = (caps, korean)
            self.assertEqual(sent[0].wVk, 0 if plain else ord('Q'), case)
            if plain:
                self.assertEqual((sent[0].wScan, sent[0].dwFlags), (ord('q'), W.KEYEVENTF_UNICODE), case)
                self.assertEqual(sent[1].dwFlags, W.KEYEVENTF_UNICODE | W.KEYEVENTF_KEYUP, case)
            self.assertEqual(sent[2].wVk, ord('1'), case)       # only letters change with the modes

    def test_a_korean_field_that_does_not_answer_counts_as_korean(self):
        import keyboard_ime
        for window, mode, korean in ((None, None, False), (5, None, True), (5, 0, False), (5, 1, True)):
            with mock.patch.object(keyboard_ime, '_ime_window', return_value=window), \
                    mock.patch.object(keyboard_ime, '_control', return_value=mode):
                self.assertEqual(keyboard_ime.letters_become_korean(), korean, (window, mode))

    @unittest.skipUnless(importlib.util.find_spec('pynput'), 'pynput not installed (reference only)')
    def test_same_names_and_sendinput_values_as_pynput(self):
        from pynput.keyboard._win32 import Key, KeyCode, Listener
        self.assertEqual({vk: k.name for vk, k in Listener._SPECIAL_KEYS.items()}, W.SPECIAL)
        for key in Key:
            for down in (True, False):
                p = key.value._parameters(down)
                i = W.key_inputs(key.name, down)[0].u.ki
                self.assertEqual((p['wVk'], p['wScan'], p['dwFlags']), (i.wVk, i.wScan, i.dwFlags), key.name)
        for ch in 'aZ1!@ 가~`.,;/':
            p = KeyCode.from_char(ch)._parameters(True)
            i = W.key_inputs(ch, True)[0].u.ki
            self.assertEqual((p['wVk'], p['wScan'], p['dwFlags']), (i.wVk, i.wScan, i.dwFlags), ch)


class HotKeyTests(unittest.TestCase):
    def make(self):
        calls = []
        with mock.patch.object(W, 'KeyboardListener'):
            hk = W.HotKeys({'f9': lambda: calls.append('run'), 'f10': lambda: calls.append('stop')})
        return hk, calls

    def test_fires_once_per_press_and_not_while_held(self):
        hk, calls = self.make()
        down, repeat = SimpleNamespace(vk=0x78), SimpleNamespace(vk=0x78, repeat=True)
        hk._press(down); hk._press(repeat); hk._press(repeat)  # auto-repeat
        hk._release(down); hk._press(down)
        self.assertEqual(calls, ['run', 'run'])

    def test_injected_keys_are_ignored(self):
        hk, calls = self.make()
        hk._press(SimpleNamespace(vk=0x78, injected=True))
        self.assertEqual(calls, [])

    def test_fires_with_another_key_held_as_pynput(self):
        # Review T53: Shift+F10 must still stop a run, and a key-up the hook
        # missed (administrator window) must not block the shortcuts.
        hk, calls = self.make()
        hk._press(SimpleNamespace(vk=0xA0))  # shift, never released
        hk._press(SimpleNamespace(vk=0x79))
        hk._press(SimpleNamespace(vk=0x41))  # other keys do nothing
        self.assertEqual(calls, ['stop'])

    def test_events_are_handled_after_the_hook_returns(self):
        got = []
        listener = W.KeyboardListener(on_press=got.append)
        listener.layouts[W.foreground_layout()] = W.Layout()
        listener.dispatch((0x0100, 0x41, 0x1E, 0x10, (False, False, False), False))
        listener.dispatch((0x0100, 0x79, 0x44, 0, (False, False, False), True))
        self.assertIn(got[0].char, ('a', 'ㅁ'))
        self.assertTrue(got[0].injected)          # flags 0x10: LLKHF_INJECTED
        self.assertEqual((got[1].name, got[1].repeat), ('f10', True))


class LiveTests(unittest.TestCase):
    """Real Win32 calls without sending input: hooks start and stop, the tray
    icon is added and removed, the layout table is built."""

    def test_hooks_start_and_stop(self):
        for listener in (W.KeyboardListener(), W.MouseListener()):
            listener.start()
            self.assertIsNone(listener.error)
            listener.stop()
            self.assertFalse(listener._thread.is_alive())

    def test_layout_gives_letters(self):
        layout = W.Layout()
        self.assertIn(layout.table[(False, False, False)][0x41], ('a', 'ㅁ'))
        # Number pad by vk, as pynput (review T53: was None, saved as 'vk:97').
        self.assertEqual(layout.table[(False, False, False)][0x61], '1')
        self.assertEqual(layout.table[(False, False, False)][0x6E], '.')

    def test_tray_adds_and_removes_its_icon(self):
        import win_tray
        from pathlib import Path
        tray = win_tray.Tray(Path(win_tray.__file__).with_name('image-macro.ico'), 'Image Macro 시험', [
            ('열기', lambda: None, True), None, ('끝내기', lambda: None)])
        tray.run_detached()
        self.assertIsNotNone(tray.hwnd)
        tray.stop()
        self.assertFalse(tray._thread.is_alive())
        self.assertIsNone(tray.hwnd)


class Wheel(unittest.TestCase):
    """12-24: 30 notches in one message moved a web page like 7."""

    def test_a_turn_is_told_notch_by_notch(self):
        self.assertEqual(W.notches(3), [1, 1, 1])
        self.assertEqual(W.notches(-2), [-1, -1])
        self.assertEqual(W.notches(0), [])
        self.assertEqual(W.notches(-1.5), [-1, -.5])
        import core
        from unittest.mock import Mock
        runner, inp = core.Runner(core.project(), Mock()), Mock()
        inp.mouse.position = (5, 5)
        runner.guard_point = Mock()
        runner.turn_wheel(inp, 0, -30)
        self.assertEqual([c.args for c in inp.mouse.scroll.call_args_list], [(0, -1)] * 30)

    def test_the_rest_after_a_pause_goes_where_it_began(self):
        # T120: the user moved the pointer to another window while it was paused
        import core
        from unittest.mock import Mock
        runner, inp = core.Runner(core.project(), Mock()), Mock()
        inp.mouse.position = (5, 5)
        runner.guard_point, runner.guard_elevated, runner.wait_for_pointer_target = Mock(), Mock(), Mock()
        at = []
        inp.mouse.scroll.side_effect = lambda *_: at.append(inp.mouse.position)
        def check(*_):
            if len(at) == 4:
                runner.paused_time += 1
                inp.mouse.position = (700, 300)
        runner.check = check
        runner.turn_wheel(inp, 0, 9)
        self.assertEqual(at, [(5, 5)] * 9)
        runner.wait_for_pointer_target.assert_called_once_with(5, 5)
        runner.guard_elevated.assert_called_once()

    def test_another_window_at_the_place_gets_none_of_the_rest(self):
        import node_mouse
        from types import SimpleNamespace as N
        from unittest.mock import Mock
        runner, mouse, windows = Mock(paused_time=0), Mock(), iter((N(hwnd=1), N(hwnd=2)))
        runner.check.side_effect = lambda *_: setattr(runner, 'paused_time', runner.paused_time + (mouse.wheel.call_count == 3))
        with mock.patch.object(node_mouse, 'aim', lambda *_: next(windows)), mock.patch.object(node_mouse, 'count'):
            with self.assertRaises(node_mouse.DirectInputUnavailable):
                node_mouse.turn_wheel(runner, mouse, (5, 5), 0, 9)
        self.assertEqual(mouse.wheel.call_count, 3)

    def test_stop_ends_it_between_two_notches(self):
        import core
        from automation_errors import Halt
        from unittest.mock import Mock
        runner, inp = core.Runner(core.project(), Mock()), Mock()
        inp.mouse.position = (5, 5)
        runner.guard_point = Mock()
        inp.mouse.scroll.side_effect = lambda *_: inp.mouse.scroll.call_count == 4 and runner.cancel.set()
        with self.assertRaises(Halt):
            runner.turn_wheel(inp, 0, 30)
        self.assertEqual(inp.mouse.scroll.call_count, 4)


if __name__ == '__main__':
    unittest.main()
