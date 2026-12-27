"""The same drawing in another state is not the picture (video of 12-25: a ring
with a percentage, each shown for .03 to .1 s)."""
import unittest

import cv2
import numpy as np
from PIL import Image

import another_state as S
import masks
import recognition as R

GREEN, WHITE, DARK = (74, 168, 62), (255, 255, 255), (36, 40, 62)


def ring(percent, size=300, back=None):
    im = np.full((size, size, 3), GREEN, np.uint8) if back is None else back.copy()
    c, r, thick = (size // 2, size // 2), round(size * .43), round(size * .08)
    cv2.ellipse(im, c, (r, r), -90, 0, 360, DARK, thick, cv2.LINE_AA)
    if percent:
        cv2.ellipse(im, c, (r, r), -90, 0, 3.6 * percent, WHITE, thick, cv2.LINE_AA)
    text = f'{percent}%'
    (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_DUPLEX, size / 170, 4)
    cv2.putText(im, text, (size // 2 - w // 2, size // 2 + h // 2), cv2.FONT_HERSHEY_DUPLEX, size / 170, WHITE, 4, cv2.LINE_AA)
    return im


class Percent(unittest.TestCase):
    def test_every_other_percentage_is_another_state(self):
        for mine in (0, 25, 50, 100):
            picture = ring(mine)
            kept = np.uint8(np.abs(picture.astype(int) - GREEN).max(axis=2) > 60) * 255
            for shown in (0, 1, 24, 25, 26, 49, 50, 51, 75, 99, 100):
                with self.subTest(mine=mine, shown=shown):
                    self.assertEqual(S.another_state(ring(shown), picture), mine != shown)
                    self.assertEqual(S.another_state(ring(shown), picture, kept), mine != shown)

    def test_the_same_at_another_size_or_blurred(self):
        for size in (150, 225, 375, 450):
            with self.subTest(size=size):
                self.assertFalse(S.another_state(ring(25, size), cv2.resize(ring(25, 1200), (300, 300), interpolation=cv2.INTER_AREA)))
        self.assertFalse(S.another_state(cv2.GaussianBlur(ring(25), (0, 0), 1.2), ring(25)))

    def test_searched_on_a_screen(self):
        model = R.Model(Image.fromarray(ring(25)))
        for shown in (0, 24, 25, 26, 50):
            screen = np.full((700, 1000, 3), GREEN, np.uint8)
            screen[200:500, 300:600] = ring(shown)
            with self.subTest(shown=shown):
                found = R.search_regions(Image.fromarray(screen), model, [dict(rect=(0, 0, 1000, 700), dpi=96, device='x')],
                                         (0, 0), R.DEFAULT_SCALES, 96, .9, (.5, .5), budget=4)
                self.assertEqual(bool(found['found']), shown == 25)


class Else(unittest.TestCase):
    def test_a_badge_and_small_dots_say_nothing(self):
        picture = np.full((240, 400, 3), 250, np.uint8)
        cv2.rectangle(picture, (0, 0), (400, 40), (40, 90, 200), -1)
        badge, dots = picture.copy(), picture.copy()
        cv2.circle(badge, (300, 120), 20, (230, 30, 40), -1, cv2.LINE_AA)
        for k in range(5):
            cv2.circle(picture, (100 + 24 * k, 150), 5, (40, 90, 200), -1, cv2.LINE_AA)
            cv2.circle(dots, (112 + 24 * k, 150), 5, (40, 90, 200), -1, cv2.LINE_AA)
            cv2.circle(badge, (100 + 24 * k, 150), 5, (40, 90, 200), -1, cv2.LINE_AA)
        self.assertFalse(S.another_state(badge, picture))
        self.assertFalse(S.another_state(dots, picture))

    def test_a_moving_scene_behind_says_nothing(self):
        rng = np.random.default_rng(5)
        def scene():
            back = np.full((300, 300, 3), GREEN, np.uint8)
            for _ in range(40):
                cv2.circle(back, tuple(int(v) for v in rng.integers(0, 300, 2)), 14, tuple(int(v) for v in rng.integers(0, 256, 3)), -1)
            return ring(25, back=back)
        self.assertFalse(S.another_state(scene(), scene()))


class NumberInARing(unittest.TestCase):
    def test_what_is_drawn_inside_is_kept_on_plain_ground(self):
        screen = np.full((420, 420, 3), GREEN, np.uint8)
        screen[60:360, 60:360] = ring(25)
        hollow = np.abs(ring(25).astype(int) - GREEN).max(axis=2) > 60
        truth = hollow.copy()
        hollow[110:200, 85:215] = False                # the network kept the ring alone
        kept = masks._without_plain_ground(Image.fromarray(ring(25)), (Image.fromarray(screen), (60, 60)), hollow)
        self.assertLess(np.mean(kept != truth), .01)

    def test_words_that_go_under_a_frame_are_not(self):
        screen = np.full((420, 420, 3), 245, np.uint8)
        cv2.putText(screen, 'Search Settings', (150, 215), cv2.FONT_HERSHEY_DUPLEX, 1.2, (30, 150, 210), 3, cv2.LINE_AA)
        cv2.rectangle(screen, (80, 80), (340, 340), (150, 90, 40), 24)
        part = screen[60:360, 60:360]
        frame = np.abs(part.astype(int) - (150, 90, 40)).max(axis=2) < 40
        kept = masks._without_plain_ground(Image.fromarray(part), (Image.fromarray(screen), (60, 60)), frame)
        self.assertLess(np.mean(kept != frame), .01)


def low_bar(percent, high=60, wide=440):
    im = np.full((high, wide, 3), 255, np.uint8)
    cv2.rectangle(im, (20, round(high * .3)), (wide - 21, round(high * .69)), (225, 228, 232), -1)
    cv2.rectangle(im, (20, round(high * .3)), (19 + round((wide - 40) * percent / 100), round(high * .69)), (30, 110, 220), -1)
    return im


class EndOfABar(unittest.TestCase):
    """12-26: a low progress bar without a number: 100 % was taken for 97 %, 54 % for 50 %."""

    def test_another_percentage(self):
        for high in (30, 60, 120):
            for mine, other in ((50, 54), (54, 50), (97, 100), (100, 97), (30, 35), (70, 100)):
                for by in (1., 1.5, 2 / 3):
                    with self.subTest(high=high, mine=mine, other=other, by=by):
                        picture = cv2.resize(low_bar(mine, high), None, fx=by, fy=by, interpolation=cv2.INTER_AREA if by < 1 else cv2.INTER_CUBIC)
                        if picture.shape[0] >= S.LOWEST:
                            self.assertTrue(S.another_state(low_bar(other, high), picture))
                            self.assertFalse(S.another_state(low_bar(mine, high), picture))

    def test_a_column_of_a_cut_out_chart(self):
        def chart(first):
            im = np.full((230, 640, 3), 255, np.uint8)
            for n, (high, color) in enumerate(zip((first, 180, 140, 220, 160), ((66, 133, 244), (234, 67, 53), (251, 188, 5), (52, 168, 83), (155, 80, 180)))):
                cv2.rectangle(im, (10 + 120 * n, 225 - high), (50 + 120 * n, 224), color, -1)
            return im
        kept = np.uint8(chart(100).min(axis=2) < 200) * 255
        for by in (1., 1.5, 2 / 3):
            how = cv2.INTER_AREA if by < 1 else cv2.INTER_CUBIC
            mine, mask = (cv2.resize(v, None, fx=by, fy=by, interpolation=i) for v, i in ((chart(100), how), (kept, cv2.INTER_NEAREST)))
            for first in (80, 92, 108, 114, 130):
                with self.subTest(by=by, first=first):
                    self.assertTrue(S.another_state(chart(first), mine, mask))
            self.assertFalse(S.another_state(chart(100), mine, mask))

    def test_a_word_is_not_a_bar(self):
        for text in ('Export', 'HILL', 'Page 63'):
            im = np.full((44, 180, 3), 255, np.uint8)
            cv2.putText(im, text, (12, 32), cv2.FONT_HERSHEY_DUPLEX, .9, (20, 20, 20), 2, cv2.LINE_AA)
            for by in (.67, .8, 1.25, 1.5, 2.):
                with self.subTest(text=text, by=by):
                    self.assertFalse(S.another_state(im, cv2.resize(im, None, fx=by, fy=by, interpolation=cv2.INTER_AREA if by < 1 else cv2.INTER_CUBIC)))


if __name__ == '__main__':
    unittest.main()
