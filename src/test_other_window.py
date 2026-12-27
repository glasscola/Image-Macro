"""12-25, a video of Windows' error messages: another window of the same kind,
with the same body and button but another title and heading, was taken for it."""
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import recognition as R


def window(title, heading, bar, size=(760, 400)):
    im = Image.new('RGB', (1100, 620), (24, 52, 110))
    d = ImageDraw.Draw(im)
    x, y = 150, 100
    w, h = size
    font = lambda n: ImageFont.truetype('segoeui.ttf', n)
    d.rectangle((x, y, x + w, y + h), fill='white', outline=(60, 60, 60))
    d.rectangle((x, y, x + w, y + 44), fill=bar)
    d.text((x + 20, y + 8), title, font=font(20), fill='black' if sum(bar) > 380 else 'white')
    d.text((x + 28, y + 70), heading, font=font(30), fill=(0, 51, 153))
    for n, line in enumerate(('A problem caused the program to stop working correctly.',
                              'Windows will close the program and notify you if a solution is', 'available.')):
        d.text((x + 28, y + 140 + 32 * n), line, font=font(21), fill='black')
    d.rectangle((x, y + h - 80, x + w, y + h), fill=(240, 240, 240))
    d.rectangle((x + w - 230, y + h - 62, x + w - 24, y + h - 20), fill=(225, 235, 245), outline=(0, 120, 215))
    d.text((x + w - 200, y + h - 58), 'Close program', font=font(21), fill='black')
    return im, (x, y, x + w + 1, y + h + 1)


OLD = 'Microsoft Windows', 'badapp.exe has stopped working', (40, 50, 60)
NEW = 'Bad Application', 'Bad Application has stopped working', (236, 190, 90)


def look(screen, model, quick):
    return R.search_regions(screen, model, [dict(rect=(0, 0, *screen.size), dpi=96, device='t')], (0, 0), R.DEFAULT_SCALES, 96,
                            .9, (.5, .5), budget=8, quick=quick, fast=True)['found']


class OtherWindow(unittest.TestCase):
    def test_another_window_of_the_same_kind_is_not_it(self):
        for mine, other in ((OLD, NEW), (NEW, OLD)):
            (a, box), (b, _) = window(*mine), window(*other)
            model = R.Model(a.crop(box))
            for quick in (True, False):
                self.assertTrue(look(a, model, quick))
                self.assertFalse(look(b, model, quick), (mine[0], quick))

    def test_only_the_heading_is_another(self):
        (a, box), (b, _) = window(*OLD), window(OLD[0], NEW[1], OLD[2])
        self.assertFalse(look(b, R.Model(a.crop(box)), False))

    def test_the_same_window_smaller_or_blurred_still_is(self):
        a, box = window(*OLD)
        model = R.Model(a.crop(box))
        small = a.resize((round(a.width * .72), round(a.height * .72)), Image.LANCZOS)
        soft = Image.fromarray(cv2.GaussianBlur(np.asarray(a), (0, 0), 1.6))
        self.assertTrue(look(small, model, False))
        self.assertTrue(look(soft, model, False))

    def test_a_corner_under_something_else_is_no_other_window(self):
        a, box = window(*OLD)
        model = R.Model(a.crop(box))
        under = a.copy()
        under.paste((200, 60, 60), (box[0] - 30, box[3] - 90, box[0] + 170, box[3] + 30))
        self.assertTrue(look(under, model, False))
        other, _ = window(*NEW)
        other.paste((200, 60, 60), (box[0] - 30, box[3] - 90, box[0] + 170, box[3] + 30))
        self.assertFalse(look(other, model, False))


if __name__ == '__main__':
    unittest.main()
