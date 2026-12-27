"""A small bare label at another size than it was registered at: another word
one letter apart must never be clicked (S8; benchmarks/small)."""
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import gate
import text_ocr
from recognition import Model, search_regions

SIZE = (640, 400)


def label(word, height):
    font = ImageFont.truetype('malgun.ttf', round(height * 1.15))
    l, t, r, b = font.getbbox(word)
    im = Image.new('RGB', (r - l + 4, b - t + 4), (250, 250, 252))
    ImageDraw.Draw(im).text((2 - l, 2 - t), word, font=font, fill=(25, 25, 30))
    return im


def sized(im, scale):
    return im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS if scale < 1 else Image.BICUBIC)


def look(im, model):
    screen = Image.new('RGB', SIZE, (236, 239, 244))
    screen.paste(im, (200, 150))
    for quick in (True, False):
        r = search_regions(screen, model, [dict(rect=(0, 0, *SIZE), dpi=96, device='t')], (0, 0),
                           (.8, .9, 1., 1.1, 1.2), 96, .9, (.5, .5), quick=quick, fast=True)
        if r['found']:
            break
    return r


@unittest.skipUnless(text_ocr.available(), 'no OCR here')
class SmallLabels(unittest.TestCase):
    PAIRS = (('확인', '확민'), ('다음', '다믐'), ('열기', '열가'))
    SCALES = (.75, 1.25, 1.5, 2.)

    def test_another_word_is_not_clicked(self):
        for word, other in self.PAIRS:
            for height in (12, 16, 20, 24):
                model = Model(label(word, height))
                for scale in self.SCALES:
                    with self.subTest(word=word, other=other, height=height, scale=scale):
                        self.assertFalse(look(sized(label(other, height), scale), model)['found'])

    def test_without_the_hold_some_are(self):
        # What the hold is for: the search alone takes them for the same word.
        taken = 0
        gate.SMALL_LABEL_HOLD = False
        try:
            for word, other in self.PAIRS:
                for height in (12, 20):
                    model = Model(label(word, height))
                    taken += sum(look(sized(label(other, height), s), model)['found'] for s in self.SCALES)
        finally:
            gate.SMALL_LABEL_HOLD = True
        self.assertGreater(taken, 5)

    def test_the_word_itself_is_still_found(self):
        found = 0
        for word, _ in self.PAIRS:
            for height in (12, 16, 20, 24):
                model = Model(label(word, height))
                self.assertTrue(look(label(word, height), model)['found'], (word, height))
                found += sum(look(sized(label(word, height), s), model)['found'] for s in self.SCALES)
        self.assertGreater(found, 24)       # of 48: the hold does not switch the search off

    def test_attached_from_a_file_of_another_size(self):
        # 12-26: such a label lay half a pixel off its place and was always held.
        for word, other in self.PAIRS:
            for height in (20, 24):
                here = label(word, height)
                for scale in (2 / 3, 1.5, 2.):
                    model = Model(sized(here, scale))
                    with self.subTest(word=word, height=height, scale=scale):
                        self.assertTrue(look(here, model)['found'])
                        self.assertFalse(look(label(other, height), model)['found'])

    def test_held_is_not_absent(self):
        model = Model(label('확인', 20))
        pixels = np.asarray(sized(label('확민', 20), 1.5))
        match = dict(box=(0, 0, pixels.shape[1], pixels.shape[0]), method='silhouette', found=True, scale=1.5)
        self.assertEqual(gate.judge(pixels, model, match), 'text_unread')

    def test_a_button_around_the_word_is_not_held(self):
        from recognition_text import unsure_small_label

        def button(scale):
            im = Image.new('RGB', (round(70 * scale), round(32 * scale)), (52, 120, 246))
            ImageDraw.Draw(im).rectangle((0, 0, im.width - 1, im.height - 1), outline=(20, 60, 140))
            ImageDraw.Draw(im).text((im.width / 2, im.height / 2), '설정', fill='white', anchor='mm',
                                    font=ImageFont.truetype('malgun.ttf', round(15 * scale)))
            return im
        big = np.asarray(button(1.25))
        self.assertFalse(unsure_small_label(big, Model(button(1.)), (0, 0, big.shape[1], big.shape[0])))

    def test_a_transparent_word_on_an_even_page(self):
        import test_matte as tm
        for word, other in (('확인', '확언'), ('저장', '저정'), ('다음', '다믐'), ('Page 3', 'Page 8')):
            for ring in (True, False):
                color = (20, 20, 20, 255)
                model, _ = tm.registered(tm.logo(word, color, ring=ring))
                for text, expected in ((other, False), (word, True)):
                    for scale in (1, 1.25):
                        with self.subTest(text=text, ring=ring, scale=scale):
                            mark = tm.logo(text, color, ring=ring)
                            mark = mark.resize((round(mark.width * scale), round(mark.height * scale)), Image.LANCZOS)
                            screen = tm.page((60, 66, 80))
                            screen.paste(mark, (230, 170), mark)
                            self.assertEqual(bool(tm.look(screen, model)['found']), expected)


if __name__ == '__main__':
    unittest.main()


class OneSignAndCutOut(unittest.TestCase):
    """Stabilisation P0-02 (2026-12-21): a single sign ('1' / '7') and a word
    cut out of its background ('검색' / '겸색') are held, not clicked; the
    sign itself is still found at 100 % and 200 %."""
    BACK = (250, 250, 252)

    def test_one_sign_other_not_clicked(self):
        clicked = 0
        for word, other in (('1', '7'), ('확', '획'), ('가', '기')):
            for height in (12, 16, 20, 24):
                model = Model(label(word, height))
                for scale in (1.25, 1.5, 2.):
                    clicked += bool(look(sized(label(other, height), scale), model)['found'])
        self.assertEqual(clicked, 0)

    def test_one_sign_itself_found(self):
        # At 100 % always; at 200 % a sign may be held instead (more.py:
        # 58 of 60 at 2x), never another place clicked.
        found = 0
        for word in ('1', '확', '가'):
            for height in (16, 24):
                model = Model(label(word, height))
                self.assertTrue(look(label(word, height), model)['found'], word)
                found += bool(look(sized(label(word, height), 2.), model)['found'])
        self.assertGreaterEqual(found, 5)

    def cut(self, im):
        a = np.asarray(im).astype(int)
        return ((np.abs(a - self.BACK).sum(2) >= 12) * 255).astype(np.uint8)

    def test_cut_out_other_word_not_clicked(self):
        clicked = 0
        for word, other in (('검색', '겸색'), ('다음', '다믐'), ('열기', '열가')):
            for height in (12, 16, 20):
                reg = label(word, height)
                model = Model(reg, mask=self.cut(reg))
                for scale in (1., 1.25):
                    clicked += bool(look(sized(label(other, height), scale), model)['found'])
        self.assertEqual(clicked, 0)

    def test_cut_out_word_itself_found(self):
        for word in ('검색', '다음'):
            reg = label(word, 20)
            model = Model(reg, mask=self.cut(reg))
            for scale in (1., 2.):
                with self.subTest(word=word, scale=scale):
                    self.assertTrue(look(sized(label(word, 20), scale), model)['found'])
