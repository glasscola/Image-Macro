"""A cut-out picture with one stroke less than its neighbours (video of 12-25:
the icon without an antenna among those that have one), and a drawing that
stands out from its page in color, not in gray, with pale things behind it."""
import unittest

import cv2
import numpy as np
from PIL import Image

import another_thing
import recognition as R


def icon(size=160, antenna=True):
    """An icon like the video's, drawn at four times its size; and its mask."""
    s = size * 4
    at = lambda *v: tuple(round(x * s) for x in v)
    im = np.full((s, s, 3), 255, np.uint8)
    cv2.circle(im, at(.5, .5), round(.42*s), (0, 0, 0), -1, cv2.LINE_AA)
    for r in range(round(.39*s), 0, -4):
        cv2.circle(im, at(.5, .5), r, (250, 90 + 60*r//s, 20 + 60*r//s), -1, cv2.LINE_AA)
    white = (240, 240, 240)
    cv2.ellipse(im, at(.5, .56), at(.21, .15), 0, 0, 360, white, -1, cv2.LINE_AA)
    for x in (.41, .59):
        cv2.circle(im, at(x, .53), round(.035*s), (240, 80, 30), -1, cv2.LINE_AA)
    cv2.ellipse(im, at(.5, .62), at(.1, .035), 0, 0, 180, (240, 80, 30), round(.02*s), cv2.LINE_AA)
    if antenna:
        cv2.line(im, at(.5, .43), at(.53, .27), white, round(.02*s), cv2.LINE_AA)
        cv2.line(im, at(.53, .27), at(.64, .31), white, round(.02*s), cv2.LINE_AA)
        cv2.circle(im, at(.64, .31), round(.045*s), white, -1, cv2.LINE_AA)
    mask = np.zeros((s, s), np.uint8)
    cv2.circle(mask, at(.5, .5), round(.42*s), 255, -1)
    small = lambda v: cv2.resize(v, (size, size), interpolation=cv2.INTER_AREA)
    return small(im), np.uint8(small(mask) > 127) * 255


def check(back):
    """A green check in a ring, thin, over `back`."""
    im = back.copy()
    green = (0, 175, 50)
    cv2.circle(im, (110, 110), 86, green, 11, cv2.LINE_AA)
    cv2.polylines(im, [np.int32([[62, 112], [96, 144], [150, 88]])], False, green, 20, cv2.LINE_AA)
    return im


def bubbles(moved):
    page = np.full((220, 220, 3), (134, 170, 224), np.uint8)
    for x, y, r, c in ((60, 60, 22, (150, 185, 230)), (150, 170, 26, (150, 200, 225)), (185, 90, 18, (160, 175, 240))):
        cv2.circle(page, (x + moved, y - moved), r, c, -1, cv2.LINE_AA)
    return page


def look(frame, model):
    frame = Image.fromarray(frame)
    area = [dict(rect=(0, 0, *frame.size), dpi=96, device='x')]
    return R.search_regions(frame, model, area, (0, 0), R.DEFAULT_SCALES, 96, .9, (.5, .5), budget=4)


def board(places, size=160):
    frame = np.full((560, 900, 3), 255, np.uint8)
    for x, y, antenna in places:
        frame[y:y+size, x:x+size] = icon(size, antenna)[0]
    return frame


class OneStrokeLess(unittest.TestCase):
    def setUp(self):
        pixels, mask = icon(antenna=False)
        self.model = R.Model(Image.fromarray(pixels), mask=mask)

    def test_the_one_without_is_found_among_those_with_it(self):
        frame = board([(40, 40, True), (300, 40, True), (560, 40, True), (40, 320, True), (300, 320, False), (560, 320, True)])
        found = look(frame, self.model)
        self.assertEqual(found['status'], 'found', found['reason'])
        x, y, w, h = found['box']
        self.assertLess(abs(x + w/2 - 380) + abs(y + h/2 - 400), 6)

    def test_one_with_it_is_not_taken_for_it(self):
        self.assertFalse(look(board([(300, 200, True)]), self.model)['found'])

    def test_judged_alike_at_every_size(self):
        for size in (100, 130, 160, 200, 240):
            for antenna in (False, True):
                with self.subTest(size=size, antenna=antenna):
                    more = another_thing.stroke_more(icon(size, antenna)[0], self.model.pixels, self.model.mask)
                    self.assertEqual(more >= another_thing.MORE, antenna, more)

    def test_a_badge_in_another_color_is_no_stroke_of_it(self):
        frame = board([(300, 200, False)])
        cv2.circle(frame, (420, 240), 11, (30, 60, 220), -1, cv2.LINE_AA)
        self.assertTrue(look(frame, self.model)['found'])

    def test_a_stroke_that_went_away(self):
        gray = lambda v: cv2.cvtColor(v, cv2.COLOR_RGB2GRAY)
        with_it, mask = icon()
        for size in (100, 160, 240):
            with self.subTest(size=size):
                self.assertFalse(another_thing.drawn_inside(gray(icon(size, False)[0]), gray(with_it), mask))
                self.assertTrue(another_thing.drawn_inside(gray(icon(size, True)[0]), gray(with_it), mask))


class PaleThingsBehind(unittest.TestCase):
    def setUp(self):
        drawn = check(bubbles(0))
        mask = np.uint8(np.abs(drawn.astype(int) - (0, 175, 50)).max(axis=2) < 40) * 255
        self.model = R.Model(Image.fromarray(drawn), mask=mask)

    def on_screen(self, drawn):
        frame = np.full((500, 700, 3), (134, 170, 224), np.uint8)
        frame[120:340, 200:420] = drawn
        return look(frame, self.model)

    def test_found_whatever_drifts_behind(self):
        for moved in (0, 6, 14):
            with self.subTest(moved=moved):
                self.assertTrue(self.on_screen(check(bubbles(moved)))['found'])

    def test_a_stroke_more_or_less_is_not_it(self):
        less, more = check(bubbles(6)), check(bubbles(6))
        less[60:100, 120:170] = (134, 170, 224)
        cv2.line(more, (130, 140), (165, 150), (0, 175, 50), 12)
        for name, drawn in (('less', less), ('more', more)):
            with self.subTest(name):
                self.assertFalse(self.on_screen(drawn)['found'])


if __name__ == '__main__':
    unittest.main()
