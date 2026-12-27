"""A mouse that was let go while a page changed is not taken for a pressed one for ever (12-27)."""
import ctypes
import tkinter as tk
import unittest
from ctypes import wintypes as win
from unittest import mock

import at_once


def hears(pressed):
    """What this thread last heard of the left button."""
    keys = (ctypes.c_ubyte * 256)()
    at_once.user.GetKeyboardState(keys)
    keys[1] = 0x80 if pressed else 0
    at_once.user.SetKeyboardState(keys)


class LetGo(unittest.TestCase):
    def setUp(self):
        self.addCleanup(hears, False)
        self.really = [0, 0, 0]
        patch = mock.patch.object(at_once, 'user', wraps=at_once.user)
        self.user = patch.start()
        self.addCleanup(patch.stop)
        self.user.GetAsyncKeyState.side_effect = lambda k: self.really[k]
        self.user.WindowFromPoint.side_effect = lambda _: None      # no message to a window of the one at the screen

    def turns(self, n, watch):
        return [watch.turn() for _ in range(n)]

    def test_what_was_not_heard_is_made_good(self):
        hears(True)
        watch = at_once.LetGo()
        self.assertEqual(self.turns(at_once.LetGo.LOOKS, watch), [False] * (at_once.LetGo.LOOKS - 1) + [True])
        self.assertGreaterEqual(at_once.user.GetKeyState(1), 0)
        self.assertNotIn(True, self.turns(20, watch))               # and only once

    def test_a_button_that_is_held_stays_held(self):
        hears(True)
        for held in (1, 2):                                         # 2: the buttons exchanged for the left hand
            self.really = [0, 0, 0]
            self.really[held] = -32768
            self.assertNotIn(True, self.turns(30, at_once.LetGo()))
            self.assertLess(at_once.user.GetKeyState(1), 0)

    def test_a_message_on_its_way_is_waited_for(self):
        watch = at_once.LetGo()
        for _ in range(6):
            hears(True)
            self.assertNotIn(True, self.turns(at_once.LetGo.LOOKS - 1, watch))
            hears(False)
            watch.turn()

    def test_tk_takes_notice_of_the_next_press(self):
        """The window itself: a press, no word of its end, and after the look a press again."""
        root = tk.Tk()
        self.addCleanup(root.destroy)
        seen = []
        c = tk.Canvas(root, width=200, height=200)
        c.pack()
        c.bind('<Button-1>', lambda _: seen.append('press'))
        c.bind('<ButtonRelease-1>', lambda _: seen.append('let go'))
        root.update()
        real = ctypes.WinDLL('user32')
        real.SendMessageW.argtypes = win.HWND, win.UINT, win.WPARAM, win.LPARAM
        to = lambda message: (real.SendMessageW(c.winfo_id(), message, 0, 50 << 16 | 50), root.update())
        hears(True), to(0x0201)
        self.assertEqual(seen, ['press'])
        to(0x0200), to(0x0201)
        self.assertEqual(seen, ['press'])                           # this is how the menu stayed away
        self.turns(at_once.LetGo.LOOKS, at_once.LetGo())
        to(0x0200)
        self.assertEqual(seen, ['press', 'let go'])
        hears(True), to(0x0201)
        self.assertEqual(seen, ['press', 'let go', 'press'])


if __name__ == '__main__':
    unittest.main()
