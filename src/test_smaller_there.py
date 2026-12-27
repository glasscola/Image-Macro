"""Three things a search refused or took wrongly for a pixel or a softer line (12-26 22:50): the played part of a player's
line, a window seen smaller than the picture, and a syllable of a button found one pixel narrower than it is."""
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from another_state import another_state
from known_place import refused_at_usual_size
from one_stroke import _but_a_stroke
from recognition import Model
from test_crowded import look, sized


def font(name, px):
    return ImageFont.truetype(name, px)


def on(thing, page=240):
    out = np.full((520, 900, 3), page, np.uint8)
    thing = np.asarray(thing)
    out[150:150 + thing.shape[0], 211:211 + thing.shape[1]] = thing
    return out


def player(played, time='0:12'):
    im = Image.new('RGB', (640, 48), 'black')
    d = ImageDraw.Draw(im)
    d.rectangle((10, 6, 629, 10), fill=(90, 90, 90))
    d.rectangle((10, 6, 9 + played, 10), fill=(230, 20, 20))
    d.polygon([(20, 20), (20, 40), (36, 30)], fill='white')
    d.text((60, 22), 'HD  1080p   CC', font=font('arial.ttf', 14), fill='white')
    d.text((560, 22), time, font=font('arial.ttf', 14), fill='white')
    return np.asarray(im)


def window():
    im = Image.new('RGB', (500, 300), (240, 240, 240))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 500, 30), fill='white')
    small = font('segoeui.ttf', 12)
    for y, line in ((8, 'Bad Application'), (60, 'The application has stopped working and will be closed.'),
                    (82, 'A problem caused the program to stop. Windows will notify'), (104, 'you if a solution is available for this problem.')):
        d.text((10 if y == 8 else 20, y), line, font=small, fill='black')
    d.rectangle((200, 200, 300, 230), fill=(225,) * 3, outline=(130,) * 3)
    d.text((250, 215), 'Close program', font=small, fill='black', anchor='mm')
    return np.asarray(im)


def button(word):
    im = Image.new('RGB', (120, 44), (225,) * 3)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 119, 43), outline=(120,) * 3)
    d.text((60, 22), word, font=font('malgun.ttf', 18), fill=(20,) * 3, anchor='mm')
    return np.asarray(im)


class APlayer(unittest.TestCase):
    def test_the_line_goes_on(self):
        for played in (60, 130, 400):
            with self.subTest(played=played):
                self.assertFalse(_but_a_stroke(player(played), player(100)))
        found = look(on(player(130)), Image.fromarray(player(100)))
        self.assertTrue(found['found'] and max(abs(found['box'][0] - 211), abs(found['box'][1] - 150)) <= 2, found)

    def test_a_stroke_beside_the_line_is_told(self):
        def word(text):
            im = Image.new('RGB', (200, 48), 'black')
            d = ImageDraw.Draw(im)
            d.rectangle((10, 40, 189, 43), fill=(230, 20, 20))
            d.text((100, 20), text, font=font('malgun.ttf', 20), fill='white', anchor='mm')
            return np.asarray(im)
        self.assertTrue(_but_a_stroke(word('취쇼'), word('취소')))


class SeenSmaller(unittest.TestCase):
    def test_soft_letters_are_no_other_colour(self):
        own = window()
        for by in (.5, .6, .75):
            with self.subTest(by=by):
                self.assertFalse(another_state(np.asarray(sized(own, by)), own))
            with self.subTest(searched=by):
                self.assertTrue(look(on(sized(own, by)), Image.fromarray(own))['found'])


class APixelNarrower(unittest.TestCase):
    def test_another_syllable(self):
        file = Model(sized(button('다음'), 1.5))
        for box in ((211, 150, 119, 44), (212, 150, 119, 43), (211, 150, 121, 44)):
            with self.subTest(box=box):
                self.assertEqual('text', refused_at_usual_size(file, on(button('다믐')), box))
                self.assertEqual('', refused_at_usual_size(file, on(button('다음')), box))


if __name__ == '__main__':
    unittest.main()
