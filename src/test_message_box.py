"""The program's own questions: what each way of closing them answers."""
import tkinter as tk
import unittest
from unittest.mock import patch

import message_box
import ui_theme as t


class Answers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        t.pick_font(cls.root)
        cls.root.geometry('500x300')
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def press(self, act):
        def later():
            win = next(w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel))
            buttons = {}

            def walk(w):
                for c in w.winfo_children():
                    if isinstance(c, t.Btn):
                        buttons[c.cget('text')] = c
                    walk(c)
            walk(win)
            self.seen = list(buttons)
            try:
                act(win, buttons)
                self.root.update()
            finally:                    # never left waiting for an answer
                if win.winfo_exists():
                    self.stuck = True
                    win.destroy()
        self.stuck = False
        self.root.after(150, later)

    def escape(self, win, _):
        win.focus_force()               # a key goes to the program in front only
        win.update()
        win.event_generate('<Escape>')

    def test_buttons_and_closing(self):
        ask = lambda: message_box.askyesnocancel('제목', '내용', self.root, yes='저장', no='저장하지 않기')
        for name, answer in (('저장', True), ('저장하지 않기', False), ('취소', None)):
            self.press(lambda w, b, n=name: b[n].invoke())
            self.assertIs(ask(), answer)
        self.press(self.escape)
        self.assertIsNone(ask())
        self.press(lambda w, b: b['삭제'].invoke())
        self.assertIs(message_box.askyesno('제목', '내용', self.root, yes='삭제', danger=True), True)
        self.press(self.escape)
        self.assertIs(message_box.askyesno('제목', '내용', self.root), False)
        self.assertEqual((set(self.seen), self.stuck), ({'확인', '취소'}, False))

    def test_the_grab_goes_back(self):
        self.root.grab_set()
        self.press(lambda w, b: b['확인'].invoke())
        self.assertEqual(message_box.showinfo('제목', '내용', self.root), 'ok')
        self.assertIs(self.root.grab_current(), self.root)
        self.root.grab_release()

    def test_a_hidden_window_uses_windows_own(self):
        self.root.withdraw()
        try:
            with patch.object(message_box.native, 'askyesno', return_value=True) as native:
                self.assertTrue(message_box.askyesno('제목', '내용', self.root, yes='삭제'))
            self.assertIn('예: 삭제', native.call_args.args[1])
        finally:
            self.root.deiconify()
            self.root.update()


if __name__ == '__main__':
    unittest.main()
