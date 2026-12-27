"""P1-02 quiet notifications: stacking, merging, placement; a Tk check that
skips when Tk cannot start."""
import unittest

import notice
from notice import NoticeStack, stack_positions, label


class Stacking(unittest.TestCase):
    def test_limit_drops_oldest(self):
        s = NoticeStack()
        for i, t in enumerate('abcd'):
            how, item, dropped = s.add(t, 'info', i * 10.)
        self.assertEqual(how, 'added')
        self.assertEqual([i['text'] for i in s.items], ['b', 'c', 'd'])
        self.assertEqual([i['text'] for i in dropped], ['a'])
        self.assertEqual([i['text'] for i in s.newest_first()], ['d', 'c', 'b'])

    def test_same_text_within_two_seconds_merges(self):
        s = NoticeStack()
        s.add('저장했어요', 'done', 0.)
        how, item, dropped = s.add('저장했어요', 'done', 1.5)
        self.assertEqual((how, item['count'], dropped), ('merged', 2, []))
        self.assertEqual(label(item), '저장했어요 ×2')
        how, item, _ = s.add('저장했어요', 'done', 3.4)     # 1.9 s after the last one
        self.assertEqual((how, item['count']), ('merged', 3))
        self.assertEqual(len(s.items), 1)

    def test_same_text_later_is_new(self):
        s = NoticeStack()
        s.add('a', 'info', 0.)
        how, item, _ = s.add('a', 'info', 2.5)
        self.assertEqual((how, item['count']), ('added', 1))
        self.assertEqual(len(s.items), 2)
        self.assertEqual(label(item), 'a')

    def test_merged_error_stays_error_and_unknown_level(self):
        s = NoticeStack()
        _, item, _ = s.add('x', 'loud', 0.)
        self.assertEqual(item['level'], 'info')
        s.add('x', 'error', .5)
        self.assertEqual(item['level'], 'error')

    def test_remove_and_clear(self):
        s = NoticeStack()
        _, a, _ = s.add('a', 'info', 0.)
        s.add('b', 'info', 0.)
        self.assertTrue(s.remove(a['id']))
        self.assertFalse(s.remove(a['id']))
        self.assertEqual(len(s.clear()), 1)
        self.assertEqual(s.items, [])


class Placement(unittest.TestCase):
    WORK = (0, 0, 1920, 1040)      # a task bar of 40 px at the bottom

    def test_bottom_right_stacks_up(self):
        p = stack_positions(self.WORK, [(200, 40), (300, 50)], 'bottom-right', margin=16, gap=8)
        self.assertEqual(p, [(1920 - 16 - 200, 1040 - 16 - 40), (1920 - 16 - 300, 1040 - 16 - 40 - 8 - 50)])

    def test_top_left_stacks_down(self):
        p = stack_positions((100, 50, 900, 650), [(200, 40), (200, 40)], 'top-left', margin=10, gap=5)
        self.assertEqual(p, [(110, 60), (110, 105)])

    def test_center_and_second_monitor(self):
        p = stack_positions((1920, 0, 3840, 1080), [(400, 40)], 'bottom-center', margin=16)
        self.assertEqual(p, [(1920 + (1920 - 400) // 2, 1080 - 16 - 40)])

    def test_unknown_place_and_too_wide(self):
        p = stack_positions((0, 0, 300, 300), [(500, 40)], 'middle')
        self.assertEqual(p[0][0], 0)              # kept inside the work area's left edge
        self.assertEqual(p[0][1], 300 - 16 - 40)  # bottom-right by default

    def test_colours(self):
        for level in ('info', 'done', 'error', 'other'):
            self.assertEqual(len(notice.colours(level)), 3)


class Window(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            self.root = tk.Tk()
            self.root.withdraw()
        except Exception as error:
            self.skipTest(f'Tk를 시작할 수 없어요: {error}')

    def tearDown(self):
        root = getattr(self, 'root', None)
        if root is not None:
            root.destroy()

    def test_show_merge_disable(self):
        n = notice.Notices(self.root, seconds=1)
        self.assertTrue(n.show('하나'))
        self.assertTrue(n.show('하나'))
        self.assertEqual(len(n.stack.items), 1)
        self.assertEqual(n.stack.items[0]['count'], 2)
        for t in ('둘', '셋', '넷'):
            n.show(t, 'error')
        self.assertEqual(len(n.stack.items), 3)
        self.assertEqual(len(n.timers), 3)
        self.root.update()
        self.assertIsNone(self.root.focus_get())      # nothing took the focus
        n.set_enabled(False)
        self.assertEqual(n.stack.items, [])
        self.assertFalse(n.show('꺼짐'))
        n.set_enabled(True)
        self.assertFalse(n.show('   '))
        n.destroy()

    def test_expire(self):
        n = notice.Notices(self.root, seconds=.5)
        n.show('잠깐')
        self.root.after(800, self.root.quit)
        self.root.mainloop()
        self.assertEqual(n.stack.items, [])
        n.destroy()


if __name__ == '__main__':
    unittest.main()
