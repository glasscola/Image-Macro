"""12-26: pictures that are the same but for one small thing: a digit in a table, a number on an axis, the colour of a
lamp beside a word, the animal in front of a scene. At the size of the file attached, too."""
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import recognition as R
from another_thing import middle_differs, other_page, recoloured
from other_sign import exchanged


def table(value=667, pointer=None, dot=None):
    im = Image.new('RGB', (480, 200), 'white')
    d, f = ImageDraw.Draw(im), ImageFont.truetype('arial.ttf', 15)
    for i in range(1, 6):
        d.line((i * 80, 0, i * 80, 200), fill=(200, 200, 200))
    for i in range(1, 5):
        d.line((0, i * 40, 480, i * 40), fill=(200, 200, 200))
    for r in range(5):
        for c in range(6):
            d.text((c * 80 + 20, r * 40 + 11), str(value if (r, c) == (2, 3) else 112 + 37 * (6 * r + c)), font=f, fill=(30, 30, 30))
    if pointer:
        x, y = pointer
        d.polygon([(x, y), (x, y + 17), (x + 4, y + 13), (x + 8, y + 19), (x + 10, y + 18), (x + 7, y + 12), (x + 12, y + 12)], fill='white', outline='black')
    if dot:
        d.ellipse((dot[0], dot[1], dot[0] + 7, dot[1] + 7), fill=(30, 30, 30))
    return im


def resized(im, by):
    return np.asarray(im.resize((round(im.width * by), round(im.height * by)), Image.Resampling.LANCZOS))


def jpeg(pixels, quality=80):
    return cv2.imdecode(cv2.imencode('.jpg', pixels, [cv2.IMWRITE_JPEG_QUALITY, quality])[1], cv2.IMREAD_COLOR)


def look(screen, picture):
    page = np.full((700, 1000, 3), 255, np.uint8)
    page[90:90 + screen.shape[0], 120:120 + screen.shape[1]] = screen
    return R.search_regions(Image.fromarray(page), R.Model(Image.fromarray(picture)), [dict(rect=(0, 0, 1000, 700), dpi=96, device='t')],
                            (0, 0), R.DEFAULT_SCALES, None, .9, (.5, .5), budget=4, quick=False, fast=True)


class OtherSign(unittest.TestCase):
    def test_one_digit_of_a_table(self):
        for by in (1., 1.5, 2 / 3, 2.):
            for value in (661, 867, 657, 662):
                if by < 1 and value in (867, 657):
                    continue            # (digits 7 px high: an 8 is as near to a 6 there as two drawings of the 6)
                with self.subTest(by=by, value=value):
                    self.assertTrue(exchanged(np.asarray(table(value)), jpeg(resized(table(), by))))

    def test_the_same_table_is_the_same(self):
        for by in (.5, 2 / 3, .8, 1., 1.25, 1.5, 2., 3.):
            for seen in (np.asarray(table()), jpeg(np.asarray(table()), 60)):
                with self.subTest(by=by):
                    self.assertFalse(exchanged(seen, jpeg(resized(table(), by))))

    def test_a_large_word_one_stroke_apart(self):
        from test_small_labels import label
        for mine, other in (('설정 확인', '설정 확언'), ('Page 63', 'Page 68')):
            for by in (2 / 3, 1., 1.5):
                with self.subTest(mine=mine, by=by):
                    picture = jpeg(resized(label(mine, 90), by))
                    if mine != '설정 확인':        # (one stroke of a syllable: the comparison of the letters says it)
                        self.assertTrue(exchanged(np.asarray(label(other, 90)), picture))
                    self.assertFalse(look(np.asarray(label(other, 90)), picture)['found'])
                    self.assertFalse(exchanged(np.asarray(label(mine, 90)), picture))

    def test_a_pointer_or_a_dot_over_it_says_nothing(self):
        for at in ((258, 92), (262, 88), (100, 50), (270, 84), (182, 128), (24, 170)):
            with self.subTest(at=at):
                self.assertFalse(exchanged(np.asarray(table(pointer=at)), np.asarray(table())))
                self.assertFalse(exchanged(np.asarray(table()), np.asarray(table(pointer=at))))
                self.assertFalse(exchanged(np.asarray(table(dot=at)), np.asarray(table())))

    def test_searched_on_a_screen(self):
        for by in (1., 1.5, 2 / 3):
            picture = jpeg(resized(table(), by))
            with self.subTest(by=by):
                self.assertTrue(look(np.asarray(table()), picture)['found'])
                self.assertFalse(look(np.asarray(table(661)), picture)['found'])


def drawn(word, px, font):
    f = ImageFont.truetype(font, px)
    l, t, r, b = f.getbbox(word)
    im = Image.new('RGB', (r - l + px, b - t + px), (245, 245, 245))
    ImageDraw.Draw(im).text((px // 2 - l, px // 2 - t), word, font=f, fill=(30, 30, 30))
    return np.asarray(im)


def lamp_and_word(color, size=None):
    im = Image.new('RGB', (240, 120) if size is None else (100, 24), 'white')
    d = ImageDraw.Draw(im)
    if size is None:
        d.text((70, 35), 'MODE', font=ImageFont.truetype('arialbd.ttf', 40), fill=(30, 30, 30))
        d.rectangle((18, 47, 43, 72), fill=color)
    else:
        d.text((24, 4), 'Online', font=ImageFont.truetype('arial.ttf', 14), fill=(30, 30, 30))
        d.ellipse((8, 9, 7 + size, 8 + size), fill=color)
    return np.asarray(im)


class RefusedStaysRefused(unittest.TestCase):
    """12-26: refused at its own size for its colour, the place was taken by a later stage some hundredths smaller."""
    def test_a_lamp_of_another_colour(self):
        gray, green, red = (150, 150, 150), (40, 170, 60), (200, 40, 40)
        for size, mine, other in ((None, gray, green), (None, red, green), (7, red, green)):
            with self.subTest(size=size, mine=mine):
                self.assertTrue(look(lamp_and_word(mine, size), lamp_and_word(mine, size))['found'])
                self.assertFalse(look(lamp_and_word(other, size), lamp_and_word(mine, size))['found'])

    def test_a_button_on_another_page(self):
        def page(color):
            im = Image.new('RGB', (200, 100), color)
            ImageDraw.Draw(im).text((40, 30), 'Export', font=ImageFont.truetype('arialbd.ttf', 28), fill=(0, 0, 0))
            return np.asarray(im)
        self.assertTrue(look(page((255, 255, 225)), page((255, 255, 225)))['found'])
        self.assertFalse(look(page((255, 255, 225)), page((255, 255, 255)))['found'])

    def test_one_letter_of_a_button_from_a_larger_file(self):
        from test_small_labels import label
        self.assertFalse(look(np.asarray(label('다믐', 44)), jpeg(resized(label('다음', 44), 1.5)))['found'])


def bar(percent):
    im = Image.new('RGB', (440, 60), 'white')
    d = ImageDraw.Draw(im)
    d.rectangle((20, 18, 419, 41), fill=(225, 228, 232))
    d.rectangle((20, 18, 19 + 4 * percent, 41), fill=(30, 110, 220))
    return im


class LowBar(unittest.TestCase):
    """12-26: at the size of another file a bar was found some hundredths longer, or half as large inside itself."""
    def looked(self, seen, mine, by, cut=False):
        import masks
        picture = Image.fromarray(resized(bar(mine), by))
        model = R.Model(picture, mask=masks.cut(picture)) if cut else R.Model(picture)
        page = np.full((700, 1000, 3), 255, np.uint8)
        page[90:150, 120:560] = np.asarray(bar(seen))
        return R.search_regions(Image.fromarray(page), model, [dict(rect=(0, 0, 1000, 700), dpi=96, device='t')],
                                (0, 0), R.DEFAULT_SCALES, None, .9, (.5, .5), budget=4, quick=False, fast=True)

    def test_itself_and_a_longer_one(self):
        for mine, other in ((97, 100), (50, 54)):
            for by in (2 / 3, 1., 1.5):
                with self.subTest(mine=mine, by=by):
                    self.assertTrue(self.looked(mine, mine, by)['found'])
                    self.assertFalse(self.looked(other, mine, by)['found'])

    def test_cut_out(self):
        for mine, other, by in ((50, 54, 1.5), (50, 54, 1.), (30, 35, 1.)):
            with self.subTest(mine=mine, by=by):
                there = self.looked(mine, mine, by, True)
                self.assertTrue(there['found'])
                self.assertLess(abs(there['box'][2] - 440), 14)
                self.assertFalse(self.looked(other, mine, by, True)['found'])

    def test_a_large_word_in_one_colour_from_a_jpeg(self):
        import masks
        from test_small_labels import label
        word = label('설정 확인', 90)
        picture = Image.fromarray(jpeg(np.asarray(word), 85))
        page = np.full((700, 1000, 3), 255, np.uint8)
        page[90:90 + word.height, 120:120 + word.width] = np.asarray(word)
        found = R.search_regions(Image.fromarray(page), R.Model(picture, mask=masks.cut(picture)), [dict(rect=(0, 0, 1000, 700), dpi=96, device='t')],
                                 (0, 0), R.DEFAULT_SCALES, 96, .9, (.5, .5), budget=4, quick=False, fast=True)
        self.assertTrue(found['found'], found)


class DrawnAgain(unittest.TestCase):
    """The app draws its words again at another display scale: many letters are a little other, none is another one."""
    FONTS = 'arial.ttf', 'malgun.ttf', 'malgunbd.ttf', 'consola.ttf'

    def test_the_same_word(self):
        for word in ('Cancel', 'START 742', 'General Number Currency', '2026-12-26 08:15'):
            for font in self.FONTS:
                for px in (15, 28, 52, 90):
                    for by in (1.25, 1.5, 2., .8, .67):
                        with self.subTest(word=word, font=font, px=px, by=by):
                            self.assertFalse(exchanged(drawn(word, round(px * by), font), drawn(word, px, font)))

    def test_one_letter_apart(self):
        for word, other in (('Page 63', 'Page 68'), ('Export', 'Expart'), ('Total 1,667.20', 'Total 1,661.20')):
            for font in self.FONTS:
                for px, by in ((28, 1.5), (52, .67), (52, 1.25)):
                    with self.subTest(word=word, font=font, px=px, by=by):
                        seen, mine = drawn(other, round(px * by), font), drawn(word, px, font)
                        # (o for a: the letters are compared, or read, elsewhere)
                        self.assertTrue(exchanged(seen, mine) or word == 'Export' and not look(seen, mine)['found'])


def cell(page):
    im = Image.new('RGB', (103, 39), page)
    d = ImageDraw.Draw(im)
    d.rectangle((1, 1, 101, 37), outline=(30, 110, 80), width=2)
    d.text((45, 9), '$60.00', font=ImageFont.truetype('arial.ttf', 16), fill=(30, 30, 30))
    return np.asarray(im)


class Page(unittest.TestCase):
    def test_a_filled_cell_is_not_the_empty_one(self):
        filled, empty, over = cell((255, 242, 204)), cell((255, 255, 255)), cell((229, 243, 255))
        for by in (1., 2 / 3, 1.5):
            picture = jpeg(resized(Image.fromarray(filled), by), 85)
            there = lambda v: resized(Image.fromarray(v), by)
            self.assertTrue(other_page(there(empty), picture))
            self.assertFalse(other_page(there(filled), picture))
        self.assertFalse(other_page(over, empty))           # the pointer is over it


def lamp(color):
    im = np.full((120, 240, 3), 255, np.uint8)
    cv2.putText(im, 'MODE', (70, 70), cv2.FONT_HERSHEY_DUPLEX, 1.2, (30, 30, 30), 2, cv2.LINE_AA)
    cv2.rectangle(im, (18, 47), (43, 72), color, -1)
    return im


class Recoloured(unittest.TestCase):
    RED, GREEN = (200, 60, 60), (20, 145, 95)

    def test_a_lamp_of_another_colour(self):
        mask = np.uint8(lamp(self.RED).min(axis=2) < 200) * 255
        for kept in (None, mask):
            self.assertTrue(recoloured(lamp(self.GREEN), lamp(self.RED), kept))
            self.assertFalse(recoloured(jpeg(lamp(self.RED)), lamp(self.RED), kept))

    def test_one_that_went_out_or_is_covered_says_nothing(self):
        covered = lamp(self.RED)
        cv2.fillPoly(covered, [np.array([(25, 50), (25, 66), (37, 62)])], (255, 255, 255))
        for seen in (lamp((255, 255, 255)), covered):
            self.assertFalse(recoloured(seen, lamp(self.RED)))


class Middle(unittest.TestCase):
    def test_the_scene_without_its_animal(self):
        valid = np.ones((320, 480), bool)
        agree = valid.copy()
        agree[130:250, 120:340] = False
        self.assertTrue(middle_differs(valid, agree))
        window = valid.copy()
        window[100:, 200:] = False              # another window over a corner
        self.assertFalse(middle_differs(valid, window))
        self.assertFalse(middle_differs(valid, valid))


if __name__ == '__main__':
    unittest.main()
