"""The words beside the pointer while a place is chosen, and a path's name."""
import unittest

import path_group
import pointer_hint as ph


class Place(unittest.TestCase):
    SCREENS = [(0, 0, 1000, 600), (1000, 0, 2000, 800)]

    def test_never_over_an_edge_and_never_under_the_pointer(self):
        size = 260, 60
        for x in range(0, 2000, 37):
            for y in range(0, 600, 29):
                left, top = ph.place((x, y), size, self.SCREENS, 22)
                x0, y0, x1, y1 = self.SCREENS[x >= 1000]
                self.assertTrue(x0 <= left and left + size[0] <= x1 and y0 <= top and top + size[1] <= y1, (x, y))
                self.assertFalse(left <= x < left + size[0] and top <= y < top + size[1], (x, y))

    def test_beside_the_pointer_where_there_is_room(self):
        self.assertEqual(ph.place((100, 100), (200, 50), self.SCREENS, 20), (120, 120))
        self.assertEqual(ph.place((990, 590), (200, 50), self.SCREENS, 20), (770, 520))

    def test_what_is_drawn_says_the_button(self):
        for mode in ('drag', 'path'):
            self.assertIn('왼쪽 버튼을 누른 채', ph.WORDS[mode][0])
        self.assertTrue(all('Esc' in last for _, last in ph.WORDS.values()))


class PathName(unittest.TestCase):
    def test_only_the_time_the_program_added_goes(self):
        self.assertEqual(path_group.shown_name('마우스 경로 · 0.00초'), '마우스 경로')
        self.assertEqual(path_group.shown_name('마우스 경로 · 12.34초'), '마우스 경로')
        for own in ('마우스 경로', '마우스 경로 · 창고', '내 마우스 경로 · 1.00초', '로그인'):
            self.assertEqual(path_group.shown_name(own), own)


if __name__ == '__main__':
    unittest.main()
