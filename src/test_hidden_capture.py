"""The program's own window is off the screen before the screen is read for a
capture (12-25): Windows lets a window fade, and the capture showed it."""
import ctypes
import tkinter as tk
import unittest

import desktop
import screen_ui

RED = (238, 18, 140)            # nothing else on a screen has just this


def ghost(image):
    """How many pixels have something of our colour: on the way from it to the gray behind it. (The red 녹화 of another
    test's window beside this one was taken for ours, 12-26: it has less than half of this blue.)"""
    import numpy as np
    p = np.asarray(image.convert('RGB')).astype(int)
    return int(((p[..., 0] - p[..., 1] > 25) & (p[..., 2] - p[..., 1] > 12) & (abs(p[..., 2] - 134) < 14)).sum())


class HiddenBeforeTheCapture(unittest.TestCase):
    def setUp(self):
        # As the program does when it starts: places are real pixels.
        user = ctypes.windll.user32
        user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        before = user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        self.addCleanup(user.SetThreadDpiAwarenessContext, ctypes.c_void_p(before))
        self.back = tk.Tk()
        self.back.overrideredirect(True)
        self.back.configure(bg='#808080')
        self.back.geometry('520x420+80+80')
        self.app = tk.Toplevel(self.back)
        self.app.title('capture test')
        self.app.attributes('-topmost', True)
        self.app.configure(bg='#%02x%02x%02x' % RED)
        self.app.geometry('300x200+160+150')
        self.show()

    def tearDown(self):
        self.back.destroy()

    def show(self):
        """Both above the other windows, the test window in front."""
        self.app.deiconify()
        for window in (self.back, self.app):
            window.update()
            window.attributes('-topmost', False)
            window.attributes('-topmost', True)
            window.lift()
        self.wait(1100)

    def wait(self, ms):
        self.back.after(ms, self.back.quit)
        self.back.mainloop()

    def test_nothing_of_the_window_is_left_when_the_capture_starts(self):
        for _ in range(4):
            area = screen_ui.shown_area(self.app)
            self.assertIsNotNone(area)
            if ghost(desktop.capture(area)) < .8 * area[2] * area[3]:
                self.skipTest('the test window is covered or the screen cannot be read here')
            seen = []
            screen_ui.hide(self.app)
            screen_ui.when_gone(self.back, area, lambda: (seen.append(desktop.capture(area)), self.back.quit()))
            self.back.mainloop()
            self.assertEqual(ghost(seen[0]), 0)
            self.show()


if __name__ == '__main__':
    unittest.main()
