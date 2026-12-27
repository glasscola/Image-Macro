"""The picture found at another size of its file, with something of it changed: a letter, a word, the length of a pale
bar, the ink (reviewers 1 and 2, 12-26). The changed one must not be taken, the right one must."""
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import text_ocr
from other_sign import _changed_word, exchanged
from test_crowded import look, sized
from word_there import _differs


def font(name, px):
    return ImageFont.truetype(name, px)


def button(word, by=1., name='segoeui.ttf'):
    im = Image.new('RGB', (round(90 * by), round(32 * by)), (225, 232, 240))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, im.width - 1, im.height - 1), outline=(120, 130, 140), width=max(1, round(by)))
    d.text((im.width / 2, im.height / 2), word, font=font(name, round(15 * by)), fill=(30, 30, 30), anchor='mm')
    return np.asarray(im)


def tile(word, seed):
    y, x = np.mgrid[:120, :160].astype(np.float32)
    r = np.random.default_rng(seed)
    a = np.zeros((120, 160, 3), np.float32)
    for c in range(3):
        a[..., c] = 128 + sum(r.uniform(15, 35) * np.sin(x * r.uniform(.02, .12) + y * r.uniform(-.12, .12) + r.uniform(0, 6))
                              for _ in range(5))
    im = Image.fromarray(np.uint8(np.clip(a, 0, 255)))
    ImageDraw.Draw(im).text((80, 95), word, font=font('segoeuib.ttf', 17), fill=(255, 255, 255), anchor='mm', stroke_width=1,
                            stroke_fill=(0, 0, 0))
    return np.asarray(im)


def on(thing, at=(200, 150), page=245):
    out = np.full((520, 900, 3), page, np.uint8)
    out[at[1]:at[1] + thing.shape[0], at[0]:at[0] + thing.shape[1]] = thing
    return out


class OtherWord(unittest.TestCase):
    @unittest.skipUnless(text_ocr.available(), 'no OCR')
    def test_one_letter_changed_on_a_button(self):
        for own, other in (('Fire', 'Five'), ('care', 'cave'), ('Bill', 'Bi11')):
            for by in (1.25, 1.5):
                with self.subTest(own=own, by=by):
                    self.assertFalse(look(on(button(other, by)), Image.fromarray(button(own)))['found'])
        for by in (1.25, 1.5):
            self.assertTrue(look(on(button('Fire', by)), Image.fromarray(button('Fire')))['found'])

    def test_another_word_on_the_same_tile(self):
        for own, other in (('Attack', 'Defend'), ('Level 3', 'Level 8')):
            for by in (2 / 3, 1.5):
                with self.subTest(own=own, by=by):
                    file = sized(tile(own, 0), by, 88)
                    self.assertFalse(look(on(tile(other, 0)), file)['found'])
                    self.assertTrue(look(on(tile(own, 0)), file)['found'])

    def test_a_tall_letter_is_nothing_lying_over_a_low_one(self):
        file = np.asarray(sized(tile('Sword', 1), 1.5, 88))
        self.assertTrue(exchanged(tile('Shield', 1), file))
        self.assertFalse(exchanged(tile('Sword', 1), file))

    def test_a_longer_pale_bar(self):
        def bar(wide):
            im = Image.new('RGB', (wide + 20, 40), (255, 255, 255))
            ImageDraw.Draw(im).rounded_rectangle((10, 8, wide + 9, 31), 4, fill=(235, 238, 242))
            return np.asarray(im)
        kept = np.uint8(np.abs(bar(200).astype(int) - 255).max(axis=2) > 6) * 255
        for wide in (160, 200, 250, 320):
            with self.subTest(wide=wide):
                self.assertEqual(look(on(bar(wide), page=255), Image.fromarray(bar(200)), kept)['found'], wide == 200)

    def test_a_lamp_with_its_glow(self):
        def lamp(color):
            im = Image.new('RGB', (500, 200), (248, 248, 248))
            ImageDraw.Draw(im).ellipse((24, 24, 56, 56), fill=color)
            im = im.filter(ImageFilter.GaussianBlur(5))
            d = ImageDraw.Draw(im)
            d.ellipse((28, 28, 52, 52), fill=color)
            for n in range(8):
                d.text((80, 10 + n * 22), 'Line %d of the report about the state' % n, font=font('segoeui.ttf', 16), fill=(20, 20, 20))
            return np.asarray(im)
        for by in (2 / 3, 1., 1.5):
            with self.subTest(by=by):
                self.assertFalse(look(on(lamp((40, 170, 70))), sized(lamp((210, 40, 40)), by))['found'])
                self.assertTrue(look(on(lamp((210, 40, 40))), sized(lamp((210, 40, 40)), by))['found'])


class TheSameWord(unittest.TestCase):
    """Taken for another one in the still scenes of 12-26: the word was the same each time."""

    def test_where_the_scene_ends_is_no_stroke(self):
        im = Image.new('RGB', (270, 132), (0, 0, 0))
        d = ImageDraw.Draw(im)
        d.text((135, 45), 'DVD', font=font('segoeuib.ttf', 74), fill=(255, 50, 150), anchor='mm')
        d.ellipse((30, 90, 240, 121), fill=(255, 50, 150))
        file = np.asarray(im.resize((404, 198), Image.LANCZOS))
        for rows in (7, 9, 10):
            for page in (240, 90):
                with self.subTest(rows=rows, page=page):
                    seen = np.array(im)
                    seen[-rows:] = page
                    self.assertFalse(exchanged(seen, file))
        other = im.copy()
        ImageDraw.Draw(other).rectangle((20, 5, 250, 85), fill=(0, 0, 0))
        ImageDraw.Draw(other).text((135, 45), 'CAT', font=font('segoeuib.ttf', 74), fill=(255, 50, 150), anchor='mm')
        self.assertTrue(exchanged(np.asarray(other), file))

    def test_a_small_icon_behind_the_title_comes_and_goes(self):
        """(as measured on 'PUZZLE 03', behind which pictures of apps go by: only they were gone)"""
        letters = [(.96, 2, 35, 0.), (.97, 0, 21, 0.), (.978, 0, 19, 0.), (.981, 0, 35, 0.), *((.99, 0, 35, 0.),) * 4]
        self.assertFalse(_changed_word([(.058, 0, 14, 1.137), *letters]))
        self.assertTrue(_changed_word([(.058, 0, 30, 1.137), *letters]))

    def test_a_place_found_by_reading_is_not_laid_to_the_pixel(self):
        def dialog(down):
            im = Image.new('RGB', (344, 95), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.text((18, 20 + down), 'Save this file', font=font('segoeui.ttf', 19), fill=(43, 87, 154))
            d.text((18, 54 + 2 * down), 'File name', font=font('segoeui.ttf', 13), fill=(60, 60, 60))
            return np.asarray(im)
        file = np.asarray(sized(dialog(0), 1 / 1.323, 90))
        self.assertTrue(exchanged(dialog(7), file))             # (too strict for it)
        self.assertFalse(exchanged(dialog(7), file, read=True))

    def test_one_letter_misread_in_a_sentence(self):
        own = 'badapplicationhasstoppedworking'
        for said in ('badappiicationhasstoppedworking', 'badapplicationhasst0ppedworking'):
            self.assertFalse(_differs(own, said), said)
        for own, said in ((own, 'badapplicationhasstoppedwaiting'), ('fire', 'five'), ('level3', 'level8'), ('unit5', 'units'), ('bill', 'bi11'),
                          ('mail', 'mall'), ('page150', 'page180'), ('boardingatgateb5', 'boardingatgate85'), ('samsunggalaxys26자급제', 'samsunggalaxys26ultra')):
            self.assertTrue(_differs(own, said), said)


class FromAJpeg(unittest.TestCase):
    def test_thin_coloured_letters(self):
        """A JPEG keeps one colour for four pixels: the ink beside a thin stroke is on the page."""
        for ink in ((255, 0, 0), (200, 30, 30), (43, 87, 154), (0, 140, 60)):
            for word in ('Share', '저장하기'):
                with self.subTest(ink=ink, word=word):
                    f = font('malgun.ttf', 15)
                    l, t, r, b = f.getbbox(word)
                    im = Image.new('RGB', (r - l + 14, b - t + 12), (255, 255, 255))
                    ImageDraw.Draw(im).text((7 - l, 6 - t), word, font=f, fill=ink)
                    self.assertTrue(look(on(np.asarray(im), page=255), sized(np.asarray(im), 1., 75))['found'])

    def test_partly_beyond_the_edge_of_the_screen(self):
        """(cv2.resize of nothing: the search ended there)"""
        thing = tile('Attack', 2)
        for off in (3, 8):
            for by in (1.5, .8):
                for side in range(4):
                    page = np.full((520, 900, 3), 235, np.uint8)
                    part = (thing[:, off:], thing[off:], thing[:, :-off], thing[:-off])[side]
                    h, w = part.shape[:2]
                    x, y = ((0, 100), (200, 0), (900 - w, 100), (200, 520 - h))[side]
                    page[y:y + h, x:x + w] = part
                    look(page, sized(thing, by))


if __name__ == '__main__':
    unittest.main()
