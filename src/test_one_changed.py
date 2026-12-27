"""One letter, one word or one small triangle of the picture is another one (reviewer 2, 12-26 21:00). Seen at the size
of the file or at another one, everything else is the same to the pixel: then even a thin difference tells."""
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from other_sign import exchanged
from test_crowded import look, sized


def font(name, px):
    return ImageFont.truetype(name, px)


def button(word, name='segoeui.ttf', dark=True):
    im = Image.new('RGB', (100, 40), (40, 46, 60) if dark else (225, 232, 240))
    ImageDraw.Draw(im).text((50, 20), word, font=font(name, 19), fill=(240,) * 3 if dark else (30,) * 3, anchor='mm')
    return np.asarray(im)


def card(name):
    im = Image.new('RGB', (240, 300), 'white')
    photo = Image.fromarray(np.random.default_rng(3).integers(40, 220, (9, 9, 3), np.uint8))
    im.paste(photo.resize((200, 200), Image.Resampling.BICUBIC), (20, 20))
    d = ImageDraw.Draw(im)
    d.text((14, 235), name, font=font('malgun.ttf', 14), fill=(30,) * 3)
    d.text((14, 262), '1,598,000원', font=font('malgunbd.ttf', 15), fill=(20,) * 3)
    return np.asarray(im)


def boarding(gate):
    im = Image.new('RGB', (300, 150), 'white')
    d = ImageDraw.Draw(im)
    for n, text in enumerate(('Flight KE 902 to Paris', 'Boarding at Gate ' + gate, 'Please be there 30 minutes before')):
        d.text((16, 18 + 40 * n), text, font=font('segoeui.ttf', 14), fill=(30,) * 3)
    return np.asarray(im)


def fold(up, by=1.):
    im = Image.new('RGB', (round(130 * by), round(34 * by)), 'white')
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, im.width - 1, im.height - 1), outline=(150,) * 3)
    d.text((14 * by, 17 * by), '상세 정보', font=font('malgun.ttf', round(15 * by)), fill=(40,) * 3, anchor='lm')
    edge, tip = (21, 14) if up else (14, 21)
    d.polygon([(100 * by, edge * by), (106 * by, tip * by), (112 * by, edge * by)], fill=(40,) * 3)
    return np.asarray(im)


def on(thing):
    out = np.full((640, 900, 3), 245, np.uint8)
    out[150:150 + thing.shape[0], 200:200 + thing.shape[1]] = thing
    return out


class OneChanged(unittest.TestCase):
    def told(self, own, other, picture, sizes):
        for by in sizes:
            with self.subTest(by=by):
                self.assertFalse(look(on(np.asarray(sized(other, by))), picture)['found'])
                self.assertTrue(look(on(np.asarray(sized(own, by))), picture)['found'])

    def test_a_thin_letter_of_a_button(self):
        for name, dark in (('segoeui.ttf', True), ('malgun.ttf', True), ('arial.ttf', False)):
            with self.subTest(name=name):
                self.told(button('Mail', name, dark), button('Mall', name, dark), Image.fromarray(button('Mail', name, dark)), (1., 1.25, 1.5))

    def test_the_last_word_on_a_card(self):
        self.told(card('Samsung Galaxy S26 자급제'), card('Samsung Galaxy S26 Ultra'), Image.fromarray(card('Samsung Galaxy S26 자급제')), (1., 1.25))

    def test_the_last_word_on_a_card_drawn_again(self):
        def large(name, by):
            im = Image.fromarray(card(name)).resize((round(240 * by), round(300 * by)), Image.Resampling.LANCZOS)
            d = ImageDraw.Draw(im)
            d.rectangle((0, 225 * by, im.width, im.height), fill='white')
            d.text((14 * by, 235 * by), name, font=font('malgun.ttf', round(14 * by)), fill=(30,) * 3)
            d.text((14 * by, 262 * by), '1,598,000원', font=font('malgunbd.ttf', round(15 * by)), fill=(20,) * 3)
            return np.asarray(im)
        for by in (.8, 1.25, 1.5):
            with self.subTest(by=by):
                self.assertTrue(exchanged(large('Samsung Galaxy S26 Ultra', by), card('Samsung Galaxy S26 자급제')))
                self.assertFalse(exchanged(large('Samsung Galaxy S26 자급제', by), card('Samsung Galaxy S26 자급제')))

    def test_one_letter_in_three_lines(self):
        # (B and 8 from a JPEG a quarter larger: no more apart than two drawings of the B)
        for other, sizes in (('85', (.8, 1.)), ('B6', (.8, 1., 1.25))):
            self.told(boarding('B5'), boarding(other), sized(boarding('B5'), 1., 90), sizes)

    def test_the_triangle_beside_the_word(self):
        self.told(fold(False), fold(True), Image.fromarray(fold(False)), (.8, 1., 1.25))
        for by in (1.25, 1.5):                  # (drawn again by the app; 6 px high it says nothing)
            self.assertTrue(exchanged(fold(True, by), fold(False)))
            self.assertFalse(exchanged(fold(False, by), fold(False)))

    def test_a_place_a_pixel_off_is_no_other_picture(self):
        for thing in (card('Samsung Galaxy S26 자급제'), boarding('B5'), fold(False), button('Mail')):
            for by in (.8, 1., 1.25, 1.5):
                page = on(np.asarray(sized(thing, by)))
                h, w = (round(v * by) for v in thing.shape[:2])
                self.assertFalse(exchanged(page[149:151 + h, 199:201 + w], thing), by)


if __name__ == '__main__':
    unittest.main()
