"""12-26, found while the user guide was filmed: a button drawn a second time was not found for 62 s (OCR guessed at its
word), one that was there to the pixel was refused for its word, and a word with one small stroke changed was taken."""
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import recognition as R
import word_there
from as_captured import lies_there
from one_stroke import another_stroke


def button(word, w=140, h=46, px=20, ground=(245, 245, 245), ink=(30, 30, 30), off=0., extra=None):
    im = Image.new('RGB', (w, h), ground)
    d, f = ImageDraw.Draw(im), ImageFont.truetype('malgunbd.ttf', px)
    l, t, r, b = d.textbbox((0, 0), '취소', font=f)
    d.text(((w - r - l) / 2 + off, (h - b - t) / 2), word, font=f, fill=ink)
    if extra:
        extra(d)
    return np.asarray(im)


def on_page(there, x=211, y=150):
    page = np.full((420, 700, 3), 235, np.uint8)
    page[y:y + there.shape[0], x:x + there.shape[1]] = there
    return page


def model(pixels):
    return R.Model(Image.fromarray(pixels))


class OneStroke(unittest.TestCase):
    def test_a_stroke_more_or_less_is_another_word(self):
        for own, other in (('취소', '취쇼'), ('취소', '취수'), ('열기', '엽기'), ('주문', '주운'), ('검색', '겁색')):
            for ground, ink in (((245, 245, 245), (30, 30, 30)), ((32, 98, 180), (255, 255, 255))):
                m = model(button(own, ground=ground, ink=ink))
                with self.subTest(own=own, other=other, ground=ground):
                    self.assertTrue(another_stroke(on_page(button(other, ground=ground, ink=ink)), m, (211, 150, 140, 46)))
                    self.assertTrue(another_stroke(on_page(button(other, ground=ground, ink=ink)), m, (209, 148, 145, 52)))
                    self.assertFalse(another_stroke(on_page(button(own, ground=ground, ink=ink)), m, (211, 150, 140, 46)))

    def test_what_is_no_stroke(self):
        m = model(button('취소'))
        for name, there in dict(
                caret=button('취소', extra=lambda d: d.line((92, 10, 92, 36), fill=(30, 30, 30))),
                underline=button('취소', extra=lambda d: d.line((50, 35, 68, 35), fill=(30, 30, 30))),
                frame=button('취소', extra=lambda d: d.rectangle((3, 3, 136, 42), outline=(30, 30, 30))),
                badge=button('취소', extra=lambda d: d.ellipse((82, 8, 94, 20), fill=(230, 40, 40))),
                hover=button('취소', ground=(225, 235, 250)), drawn_again=button('취소', off=.4)).items():
            with self.subTest(name):
                self.assertFalse(another_stroke(on_page(there), m, (211, 150, 140, 46)))

    def test_not_taken_by_the_search(self):
        look = lambda own, there: R.search_regions(Image.fromarray(on_page(there)), model(own), [dict(rect=(0, 0, 700, 420), dpi=192, device='t')],
                                                   (0, 0), R.DEFAULT_SCALES, 192, .9, (.5, .5), budget=4)['found']
        self.assertFalse(look(button('취소'), button('취쇼')))
        self.assertTrue(look(button('취소'), button('취소')))


class ThereToThePixel(unittest.TestCase):
    def test_a_place_told_by_its_features_a_pixel_off(self):
        own = button('수정', 180, 60, 24)
        page, m = on_page(own), model(own)
        for box in ((211, 149, 181, 61), (210, 149, 182, 62), (211, 150, 180, 60)):
            self.assertEqual(lies_there(page, m, box), (211, 150, 180, 60))
        self.assertIsNone(lies_there(on_page(button('수성', 180, 60, 24)), m, (211, 149, 181, 61)))
        self.assertIsNone(lies_there(page, m, (205, 140, 200, 80)))


class Guessed(unittest.TestCase):
    """What OCR said to '고르기' in the picture, and to the same word on the screen."""
    def test_letters_of_another_writing_are_no_word(self):
        self.assertTrue(word_there._guessed('카彦7\\'))
        for said in ('고르기', 'Level 8', '12,300원', '', None, '저장(S)'):
            self.assertFalse(word_there._guessed(said))
        patch = np.zeros((40, 120, 3), np.uint8)
        with mock.patch.object(word_there.text_ocr, 'read_text', lambda *_: '카彦7\\'):
            self.assertEqual(word_there._one_word([patch]), '')
            self.assertFalse(word_there._counted([patch]))
        answers = iter(['카彦7\\'] * 3 + ['고르기'] * 6)
        with mock.patch.object(word_there.text_ocr, 'read_text', lambda *_: next(answers)):
            self.assertEqual(word_there._counted([patch]).most_common(1)[0][0], '고르기')


if __name__ == '__main__':
    unittest.main()
