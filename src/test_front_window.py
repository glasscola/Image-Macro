"""Keys go out only once the clicked window is in front (12-24)."""
import time
import unittest
from unittest import mock

import core
import front_window as F


class FrontWindowTests(unittest.TestCase):
    def fronts(self, *seen):
        """Windows are their own programs; the front one changes at each look."""
        left = list(seen)
        return (mock.patch.object(F.user32, 'GetForegroundWindow', side_effect=lambda: left.pop(0) if len(left) > 1 else left[0]),
                mock.patch.object(F, 'program', side_effect=lambda h: h), mock.patch.object(F.user32, 'IsWindowVisible', return_value=1))

    def waited(self, hwnd, *seen, limit=.05):
        checks = []
        a, b, c = self.fronts(*seen)
        with a, b, c:
            return F.wait(hwnd, lambda: checks.append(1), limit), len(checks)

    def test_waits_for_the_clicked_window(self):
        self.assertEqual(self.waited(7, 5, None, None, 7), (True, 3))
        self.assertEqual(self.waited(7, 7), (True, 0))

    def test_without_a_click_it_waits_only_while_nothing_is_in_front(self):
        self.assertEqual(self.waited(None, None, 5), (True, 1))
        self.assertEqual(self.waited(None, 5), (True, 0))

    def test_another_window_that_stays_in_front_ends_the_wait(self):
        began = time.monotonic()
        self.assertFalse(self.waited(7, 5)[0])
        self.assertLess(time.monotonic() - began, .5)

    def test_keys_go_to_the_window_from_before_the_program(self):
        """12-27: '실행' is pressed in the program's window, and that window got the keys."""
        front = [7]
        fakes = dict(watched=True, last=None, now=lambda: front[0], own=lambda h: h == 1, WAIT=.02)
        with mock.patch.multiple(F, **fakes), mock.patch.object(F.user32, 'GetClassNameW'), \
                mock.patch.object(F.user32, 'IsWindowVisible', return_value=1), mock.patch.object(F.user32, 'IsIconic', return_value=0) as small, \
                mock.patch.object(F.user32, 'SetForegroundWindow', side_effect=lambda h: front.__setitem__(0, h)) as put:
            F.look()
            front[0] = 1
            F.look()
            self.assertEqual((F.last, F.hand_back(), front[0]), (7, True, 7))
            put.reset_mock()
            self.assertTrue(F.hand_back())                  # it is there already: nothing is moved
            put.assert_not_called()
            front[0], small.return_value = 1, 1             # made small meanwhile: no key at all
            self.assertFalse(F.hand_back())

    def test_without_a_window_no_key_and_the_reason(self):
        from automation_errors import SafetyStop
        with mock.patch.object(F, 'hand_back', return_value=False), self.assertRaisesRegex(SafetyStop, '키를 받을 창이 없어'):
            self.run_steps()

    def run_steps(self, waiting=None, gap=0.):
        """[click, key] with a stand-in for the input: what happened, in order."""
        done = []

        class Input:
            class buttons:
                left = 'left'

            def click_at(self, x, y, button): done.append('click')
            def chord(self, keys, down): done.append('key down' if down else 'key up')
            def key(self, key, down): done.append('key down' if down else 'key up')
            def release(self): pass
        p = core.project()
        p['steps'] = [dict(core.step('point'), x=5, y=5), dict(core.step('key'), key='a'), dict(core.step('key'), key='b')]
        r = core.Runner(p, lambda *e: None)
        r.native_capture = False
        r.input = Input()
        with mock.patch.object(r, 'wait_for_pointer_target', return_value=False), mock.patch.object(r, 'guard_elevated'), \
                mock.patch.object(F, 'clicked', side_effect=lambda x, y: done.append('which') or 7), \
                mock.patch.object(F, 'wait', side_effect=lambda hwnd, check: (done.append(('wait', hwnd)), waiting and waiting(r, hwnd))):
            for step in p['steps']:
                r.execute([step])
                time.sleep(gap)
        return done

    def test_a_key_after_a_click_waits_for_that_window_once(self):
        self.assertEqual(self.run_steps(), ['which', 'click', ('wait', 7), 'key down', 'key up',
                                            ('wait', None), 'key down', 'key up'])

    def test_what_changed_during_the_wait_is_checked_after_it(self):
        # T118 P1-2: a pause during the wait, the image gone meanwhile: no key.
        from automation_errors import ImageLeft

        def paused(r, hwnd):
            if hwnd == 7:
                r.first_input = None
                r.guard_first('image', lambda: False)
                r.paused_time += 1.
        with self.assertRaises(ImageLeft):
            self.run_steps(paused)

    def test_a_click_of_long_ago_is_not_waited_for(self):
        # T118 P2-1: a button of the task bar never comes to the front.
        with mock.patch.object(F, 'WAIT', .02):
            self.assertIn(('wait', None), self.run_steps(gap=.05)[:3])


if __name__ == '__main__':
    unittest.main()
