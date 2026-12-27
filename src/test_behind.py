"""A press on the main window while a window stands over it is answered (12-27)."""
import tkinter as tk
import unittest
from unittest import mock

import behind


class Main(tk.Tk):
    closed = 0

    def close(self):
        self.closed += 1

    def refuse(self, text):
        self.said = text


class Pressed(unittest.TestCase):
    def setUp(self):
        self.app = Main()
        self.addCleanup(self.app.destroy)
        self.app.said = ''
        self.watch = behind.Behind(self.app)
        self.part = 'inside'
        self.held = False
        user = mock.Mock(wraps=behind.user)
        user.GetSystemMetrics.side_effect = lambda _: 0
        user.GetAsyncKeyState.side_effect = lambda _: -1 if self.held else 0
        for patch in (mock.patch.object(behind, 'user', user), mock.patch.object(behind, 'part_under', lambda *_: self.part),
                      mock.patch.object(behind, 'flash')):
            self.flash = patch.start()
            self.addCleanup(patch.stop)

    def window(self, title='프로그램 설정'):
        w = tk.Toplevel(self.app)
        w.title(title)
        w.update()
        w.grab_set()
        return w

    def press(self):
        for self.held in (False, True, True, False):
            self.watch.turn()

    def test_a_click_shorter_than_two_looks_counts(self):
        w = self.window()
        self.part, keys = 'close', iter([0, 1, 0, 0])
        with mock.patch.object(behind.user, 'GetAsyncKeyState', lambda _: next(keys)):
            for _ in range(4):
                self.watch.turn()
        self.later()
        self.assertEqual((w.winfo_exists(), self.app.closed), (0, 1))

    def test_the_click_that_opens_a_window_is_no_press_behind_it(self):
        self.watch.turn()
        self.window()
        with mock.patch.object(behind.user, 'GetAsyncKeyState', lambda _: 1):
            self.watch.turn()
        self.assertEqual(self.app.said, '')

    def later(self):
        done = []
        self.app.after(700, done.append, 1)
        while not done:
            self.app.update()

    def test_nothing_over_it_nothing_done(self):
        self.app.update()
        self.press()
        self.assertEqual((self.app.said, self.app.closed), ('', 0))

    def test_a_press_inside_names_the_window_to_close(self):
        w = self.window()
        self.press()
        self.assertEqual(self.app.said, '‘프로그램 설정’ 창을 먼저 닫아 주세요.')
        self.flash.assert_called_once_with(w)
        self.assertTrue(w.winfo_exists())

    def test_the_x_closes_what_stands_over_it_and_then_the_program(self):
        w = self.window()
        self.part = 'close'
        self.press()
        self.later()
        self.assertFalse(w.winfo_exists())
        self.assertEqual(self.app.closed, 1)

    def test_the_x_leaves_a_question_open(self):
        w = self.window('저장할까요')
        w.question = True
        self.part = 'close'
        self.press()
        self.later()
        self.assertTrue(w.winfo_exists())
        self.assertEqual(self.app.closed, 0)

    def test_a_window_that_will_not_close_does_not_go_on_for_ever(self):
        w = self.window()
        w.protocol('WM_DELETE_WINDOW', lambda: None)
        self.part = 'close'
        self.press()
        self.later()
        self.assertEqual((w.winfo_exists(), self.app.closed), (1, 0))
        self.assertIn('먼저 닫아', self.app.said)

    def test_another_window_in_between_is_none_of_ours(self):
        self.window()
        self.part = None
        self.press()
        self.assertEqual((self.app.said, self.app.closed), ('', 0))


if __name__ == '__main__':
    unittest.main()
