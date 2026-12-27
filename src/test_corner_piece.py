"""A piece of what is around the thing, cut off by a corner of its picture, may change; a title there may not (12-26)."""
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from another_thing import _cut_corners, page_differs


def gray(im):
    return np.asarray(im.convert('L'), np.float32)


def number(ring):
    im = Image.new('L', (980, 720), 100)
    d = ImageDraw.Draw(im)
    d.arc((-190 + ring, -480 + ring, 1170 - ring, 880 - ring), 0, 360, fill=230, width=16)
    d.text((490, 330), '03', font=ImageFont.truetype('segoeuib.ttf', 420), fill=255, anchor='mm')
    return gray(im)


def window(title):
    im = Image.new('L', (400, 240), 245)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 399, 239), outline=90)
    d.text((8, 6), title, font=ImageFont.truetype('segoeui.ttf', 16), fill=20)
    d.text((40, 110), 'Do you want to go on?', font=ImageFont.truetype('segoeui.ttf', 16), fill=20)
    return gray(im)


class CornerPiece(unittest.TestCase):
    def test_the_ring_around_the_number_moves(self):
        self.assertFalse(page_differs(number(0), number(0)))
        for ring in (-40, -14, 14):
            with self.subTest(ring=ring):
                self.assertFalse(page_differs(number(ring), number(0)))

    def test_the_title_and_the_frame_of_a_window_count(self):
        self.assertFalse(page_differs(window('Save'), window('Save')))
        self.assertTrue(page_differs(window(''), window('Save')))
        for title in ('Save', '저장'):
            self.assertFalse(_cut_corners(window(title), np.ones((240, 400), bool), np.abs(window(title) - window(''))).any())


if __name__ == '__main__':
    unittest.main()
