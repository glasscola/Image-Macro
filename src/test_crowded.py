"""Causes found in the still scenes of 23 videos (12-26), each drawn again: a file of another size than on the screen, and
beside the picture something that is nearly it."""
import io
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import recognition as R
from other_sign import exchanged


def look(page, picture, mask=None, quick=False):
    h, w = page.shape[:2]
    return R.search_regions(Image.fromarray(page), R.Model(picture, mask=mask), [dict(rect=(0, 0, w, h), dpi=96, device='t')],
                            (0, 0), R.DEFAULT_SCALES, None, .9, (.5, .5), budget=4, quick=quick, fast=True)


def sized(pixels, by, quality=None):
    im = Image.fromarray(pixels)
    im = im.resize((round(im.width * by), round(im.height * by)), Image.Resampling.LANCZOS)
    if quality:
        kept = io.BytesIO()
        im.save(kept, 'jpeg', quality=quality)
        im = Image.open(kept).convert('RGB')
    return im


def fruit(body, size=84):
    """A shaded round fruit with a leaf on white."""
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) / size - .5
    light = np.clip(1.15 - 1.3 * np.hypot(x + .15, y + .1), .45, 1.1)[..., None]
    out = np.full((size, size, 3), 255, np.float32)
    ball = np.hypot(x, y - .05) < .42
    out[ball] = np.clip(np.float32(body) * light, 0, 255)[ball]
    out[(np.abs(x - .03) < .02) & (y < .3) & (y > -.35)] *= .8
    out[np.hypot((x + .12) / 2.2, y + .4) < .07] = 60, 130, 40
    return cv2.GaussianBlur(np.uint8(out), (0, 0), .7)


def beside(found, x, y, w, h):
    a, b, c, d = found['box']
    return max(abs(a + c / 2 - x - w / 2), abs(b + d / 2 - y - h / 2))


class Crowded(unittest.TestCase):
    def test_one_yellow_among_many_red_ones(self):
        red, yellow = fruit((240, 120, 70)), fruit((250, 220, 60))
        page = np.full((900, 1800, 3), 255, np.uint8)
        for row in range(8):
            for col in range(19):
                page[20 + 102 * row:104 + 102 * row, 30 + 91 * col:114 + 91 * col] = yellow if (row, col) == (3, 13) else red
        for by in (2 / 3, 1., 1.5):
            with self.subTest(by=by):
                found = look(page, sized(yellow, by))
                self.assertTrue(found['found'], found)
                self.assertLess(beside(found, 30 + 91 * 13, 20 + 102 * 3, 84, 84), 4)

    def test_the_one_with_a_small_difference(self):
        """Nine alike and one without its antenna, from a file half as large again: no 'several alike'."""
        logo = fruit((250, 90, 30), 150)
        other = logo.copy()
        cv2.line(other, (75, 40), (100, 12), (245, 245, 245), 5)
        cv2.circle(other, (102, 12), 7, (245, 245, 245), -1)
        page = np.full((420, 1000, 3), 255, np.uint8)
        for n in range(10):
            page[20 + 200 * (n // 5):170 + 200 * (n // 5), 20 + 190 * (n % 5):170 + 190 * (n % 5)] = logo if n == 7 else other
        for by in (2 / 3, 1., 1.5):
            with self.subTest(by=by):
                found = look(page, sized(logo, by))
                self.assertTrue(found['found'], found)
                self.assertLess(beside(found, 400, 220, 150, 150), 4)
                self.assertFalse(look(page, sized(other, by))['found'])         # nine of these: none is meant


class SameWordOtherInk(unittest.TestCase):
    def test_the_large_black_heading_and_the_small_blue_one(self):
        def word(px, ink):
            font = ImageFont.truetype('segoeui.ttf', px)
            im = Image.new('RGB', (px * 5, round(px * 1.6)), (255, 255, 255))
            ImageDraw.Draw(im).text((px // 3, px // 8), 'Share', font=font, fill=ink)
            return np.asarray(im)
        large, small = word(32, (38, 38, 38)), word(17, (43, 87, 154))
        page = np.full((400, 700, 3), 255, np.uint8)
        page[30:30 + large.shape[0], 40:40 + large.shape[1]] = large
        page[110:110 + small.shape[0], 40:40 + small.shape[1]] = small
        for by in (2 / 3, 1., 1.5):
            for quality in (None, 85):
                with self.subTest(by=by, quality=quality):
                    found = look(page, sized(large, by, quality))
                    if found['found']:
                        self.assertLess(found['box'][1], 90, found)
        alone = page.copy()
        alone[30:30 + large.shape[0]] = 255
        for by in (2 / 3, 1., 1.5):
            with self.subTest(alone=by):
                self.assertFalse(look(alone, sized(large, by))['found'])


class ThickInk(unittest.TestCase):
    def test_a_red_cross_from_a_small_jpeg(self):
        im = Image.new('RGB', (228, 226), (255, 255, 255))
        draw = ImageDraw.Draw(im)
        for line in ((40, 40, 188, 186), (188, 40, 40, 186)):
            draw.line(line, fill=(240, 15, 15), width=34)
        page = np.full((500, 700, 3), 255, np.uint8)
        page[120:346, 200:428] = np.asarray(im)
        for by in (2 / 3, 1.5):
            for quality in (70, 85):
                with self.subTest(by=by, quality=quality):
                    self.assertTrue(look(page, sized(np.asarray(im), by, quality))['found'])


class PaleFill(unittest.TestCase):
    def test_a_filled_cell_and_the_same_one_white(self):
        def cell(fill):
            im = Image.new('RGB', (104, 40), (255, 255, 255))
            draw = ImageDraw.Draw(im)
            draw.rectangle((3, 8, 98, 33), fill=fill, outline=(33, 115, 70), width=2)
            draw.rectangle((96, 31, 100, 35), fill=(33, 115, 70))
            draw.text((50, 13), '$60.00', font=ImageFont.truetype('segoeui.ttf', 13), fill=(20, 20, 20))
            return np.asarray(im)
        page = np.full((300, 500, 3), 255, np.uint8)
        page[120:160, 200:304] = cell((255, 255, 255))
        for by in (2 / 3, 1., 1.5):
            with self.subTest(by=by):
                picture = sized(cell((255, 238, 204)), by, 90)
                self.assertFalse(look(page, picture)['found'])
        page[120:160, 200:304] = cell((255, 238, 204))
        self.assertTrue(look(page, sized(cell((255, 238, 204)), 1.5, 90))['found'])


class Around(unittest.TestCase):
    def test_a_title_over_a_moving_page(self):
        def scene(shift):
            im = Image.new('RGB', (515, 285), (196, 220, 228))
            draw = ImageDraw.Draw(im)
            for n, ink in enumerate(((235, 205, 208), (232, 232, 180), (188, 226, 206), (188, 214, 240), (236, 212, 196), (198, 222, 240))):
                x, y = (n * 97 + shift) % 560 - 40, (n * 113 + shift // 2) % 300 - 40
                draw.ellipse((x, y, x + 90, y + 90), fill=ink)
                draw.ellipse((x + 28, y + 28, x + 62, y + 62), fill=(226, 236, 240))
            for text, px, at in (('PUZZLE', 112, (18, -8)), ('03', 112, (190, 145))):
                draw.text((at[0] + 3, at[1] + 5), text, font=ImageFont.truetype('arialbd.ttf', px), fill=(45, 45, 50))
                draw.text(at, text, font=ImageFont.truetype('arialbd.ttf', px), fill=(250, 50, 88))
            return np.asarray(im)
        # What moved behind the letters is no lamp of another colour (it was, where two letters cut a piece out of it),
        # at whatever size it is compared.
        from another_thing import recoloured
        for by in (.5, 2 / 3, 1., 1.5):
            for shift in (20, 45, 80, 130):
                with self.subTest(by=by, shift=shift):
                    self.assertFalse(recoloured(*(np.asarray(sized(scene(n), by)) for n in (shift, 0))))

    def test_a_button_frame_under_the_pointer_is_no_sign(self):
        def window(frame):
            im = Image.new('RGB', (480, 236), (255, 255, 255))
            draw = ImageDraw.Draw(im)
            font = ImageFont.truetype('malgun.ttf', 15)
            draw.text((60, 60), '변환이 완료되었어요.', font=font, fill=(30, 30, 30))
            draw.text((60, 100), '결과 파일을 여시겠습니까?', font=font, fill=(30, 30, 30))
            for x, word, ink in ((240, '예(Y)', (173, 173, 173)), (350, '아니요(N)', frame)):
                draw.rectangle((x, 180, x + 95, 211), fill=(225, 225, 225), outline=ink)
                draw.text((x + 16, 184), word, font=font, fill=(30, 30, 30))
            return np.asarray(im)
        for by in (2 / 3, 1., 1.5):
            with self.subTest(by=by):
                self.assertFalse(exchanged(window((70, 70, 70)), np.asarray(sized(window((173, 173, 173)), by, 88))))

    def test_a_long_line_of_text_is_no_part_of_a_bar(self):
        """goes_on: the page between its letters is the page beside it."""
        import masks
        im = Image.new('RGB', (352, 28), (255, 255, 255))
        ImageDraw.Draw(im).text((4, 0), 'Save this file to a folder', font=ImageFont.truetype('segoeui.ttf', 20), fill=(40, 40, 40))
        page = np.full((500, 900, 3), 255, np.uint8)
        page[200:228, 300:652] = np.asarray(im)
        for by in (1., 1.5):
            with self.subTest(by=by):
                picture = sized(np.asarray(im), by)
                self.assertTrue(look(page, picture, masks.cut(picture))['found'])

    def test_a_logo_at_the_edge_of_its_scene(self):
        import masks
        im = Image.new('RGB', (268, 132), (0, 0, 0))
        draw = ImageDraw.Draw(im)
        draw.text((30, 2), 'DVD', font=ImageFont.truetype('arialbd.ttf', 88), fill=(255, 50, 153))
        draw.ellipse((25, 92, 228, 120), fill=(255, 50, 153))
        draw.ellipse((100, 101, 146, 111), fill=(0, 0, 0))
        logo = np.asarray(im)
        page = np.full((700, 1100, 3), 249, np.uint8)
        page[60:600, 40:800] = 0
        page[400:532, 535:803] = np.where(logo.max(axis=2, keepdims=True) > 20, logo, page[400:532, 535:803])
        for by in (2 / 3, 1.):
            with self.subTest(by=by):
                picture = sized(logo, by)
                self.assertTrue(look(page, picture, masks.cut(picture))['found'])
        page[527:600] = 249             # not cut out: five rows of what is below the video are in its box
        for by in (2 / 3, 1., 1.5):
            with self.subTest(whole=by):
                self.assertTrue(look(page, sized(logo, by))['found'])


class LostPart(unittest.TestCase):
    @staticmethod
    def ring(percent, text):
        im = Image.new('RGB', (320, 320), (72, 168, 61))
        draw = ImageDraw.Draw(im)
        draw.ellipse((10, 10, 309, 309), fill=(35, 40, 60))
        draw.pieslice((10, 10, 309, 309), -90, -90 + 3.6 * percent, fill=(255, 255, 255))
        draw.ellipse((37, 37, 282, 282), fill=(72, 168, 61))
        draw.text((160, 160), text, font=ImageFont.truetype('arialbd.ttf', 80), fill=(255, 255, 255), anchor='mm')
        return np.asarray(im)

    def test_the_number_in_a_ring_that_was_cut_away(self):
        from another_state import another_state
        own = self.ring(25, '25%')
        y, x = np.mgrid[:320, :320]
        far = np.hypot(x - 159.5, y - 159.5)
        crumb = (own.min(axis=2) > 200) & (x > 150) & (x < 175) & (far < 100)
        kept = np.uint8((far < 150) & (far > 123) | crumb) * 255
        self.assertGreater(crumb.sum(), 100)
        self.assertFalse(another_state(own, own, kept))
        for other in (self.ring(50, '50%'), self.ring(25, '78%'), self.ring(25, '')):
            self.assertTrue(another_state(other, own, kept))

    def test_the_number_in_a_ring_is_kept(self):
        import masks
        own = self.ring(25, '25%')
        for by, quality in ((1.5, 85), (2 / 3, 85), (1.5, None), (2 / 3, None)):
            with self.subTest(by=by, quality=quality):
                picture = sized(own, by, quality)
                kept = np.asarray(masks.cut(picture)) > 0
                ink = np.asarray(picture).min(axis=2) > 200
                h, w = ink.shape
                middle = np.s_[h // 3:2 * h // 3, w // 4:3 * w // 4]
                self.assertGreater(kept[middle][ink[middle]].mean(), .9)

    def test_a_word_that_is_none(self):
        import gate
        import text_ocr
        from unittest import mock
        page = np.full((200, 300, 3), 230, np.uint8)
        model = R.Model(Image.fromarray(page[:72, :81]))
        model._stable_text = 'hj)'
        for reads, differs in ((['', '', '', '', ''], False), (['20', '20', '', '20', ''], False),        # (the place twice, the file)
                               (['Stop', 'Stop', 'Print', 'Print', 'Print'], True)):
            with mock.patch.object(text_ocr, 'read_text', side_effect=reads):
                self.assertEqual(gate.feature_text_differs(page, model, (50, 40, 122, 108)), differs)


if __name__ == '__main__':
    unittest.main()
