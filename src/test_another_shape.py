"""12-25, a video of a lit clock: its digits differ by one stroke, and the black
between the strokes was kept when the background was removed."""
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw

import masks
import recognition as R
from another_thing import other_color

STROKES = dict(a=(30, 0, 130, 24), f=(4, 26, 28, 126), b=(132, 26, 156, 126), g=(30, 128, 130, 152),
               e=(4, 154, 28, 254), c=(132, 154, 156, 254), d=(30, 256, 130, 280))
DIGITS = {'5': 'afgcd', '4': 'fgbc', '3': 'abgcd', '2': 'abged', '1': 'bc', '6': 'afgecd'}


def clock(text, ground=(0, 0, 0), ghost=(5, 12, 2), lit=(63, 245, 1), at=(260, 120)):
    im = Image.new('RGB', (1000, 560), ground)
    d = ImageDraw.Draw(im)
    for n, sign in enumerate(text):
        for name, (l, t, r, b) in STROKES.items():
            x, y = at[0] + n * 190, at[1]
            d.rectangle((x + l, y + t, x + r, y + b), fill=lit if name in DIGITS[sign] else ghost)
    return im, (at[0] - 12, at[1] - 12, at[0] + 190 * len(text) - 20, at[1] + 292)


def cut_out(im, box, lit=(63, 245, 1)):
    part = im.crop(box)
    keep = np.abs(np.asarray(part).astype(int) - lit).max(axis=2) < 40
    return R.Model(part, mask=Image.fromarray(np.uint8(keep) * 255))


def found(screen, model, **how):
    return R.search_regions(screen, model, [dict(rect=(0, 0, *screen.size), dpi=96, device='t')], (0, 0), R.DEFAULT_SCALES, 96,
                            .9, (.5, .5), budget=4, quick=False, fast=False, **how)['found']


class AnotherShape(unittest.TestCase):
    def test_one_stroke_more_or_less_is_another_digit(self):
        scenes = {t: clock(t) for t in ('55', '54', '53', '52', '51', '56')}
        for mine, (im, box) in scenes.items():
            model = cut_out(im, box)
            for other, (screen, _) in scenes.items():
                self.assertEqual(found(screen, model), mine == other, (mine, other))

    def test_on_another_background_it_still_is(self):
        im, box = clock('53')
        model = cut_out(im, box)
        self.assertTrue(found(clock('53', ground=(40, 40, 90), ghost=(40, 40, 90))[0], model))
        noisy = np.random.default_rng(1).integers(0, 90, (560, 1000, 3), np.uint8)
        screen = np.asarray(clock('53', at=(300, 90))[0])
        drawn = screen.max(axis=2) > 100
        self.assertTrue(found(Image.fromarray(np.where(drawn[..., None], screen, noisy)), model))

    def test_the_black_between_the_strokes_goes(self):
        im, box = clock('53')
        whole = np.ones((box[3] - box[1], box[2] - box[0]), bool)
        whole[:6] = whole[-6:] = whole[:, :6] = whole[:, -6:] = False
        part = im.crop(box)
        got = masks._without_plain_ground(part, (im, box[:2]), whole)
        lit = np.asarray(part).max(axis=2) > 100
        self.assertTrue((got == lit).all())

    def test_a_pale_card_with_words_stays_whole(self):
        im = Image.new('RGB', (500, 300), 'white')
        d = ImageDraw.Draw(im)
        d.rectangle((100, 80, 380, 200), fill=(243, 243, 243))
        d.text((150, 120), 'WORDS ON A CARD', fill='black')
        shape = np.zeros((160, 320), bool)
        shape[20:141, 20:301] = True
        got = masks._without_plain_ground(im.crop((80, 60, 400, 220)), (im, (80, 60)), shape)
        self.assertTrue((got == shape).all())


def logo(color, size=1., soft=0., page=(0, 0, 0), thin=False):
    im = Image.new('RGB', (900, 500), page)
    d = ImageDraw.Draw(im)
    if thin:
        for n in range(6):
            d.line((330 + 30 * n, 210, 345 + 30 * n, 270), fill=color, width=2)
            d.arc((335 + 30 * n, 215, 355 + 30 * n, 265), 0, 200, fill=color, width=2)
    else:
        d.polygon([(330, 200), (420, 200), (400, 250), (320, 250)], fill=color)
        d.ellipse((430, 200, 520, 250), fill=color)
        d.ellipse((310, 262, 530, 290), fill=color)
        d.ellipse((400, 270, 440, 282), fill=page)
    if soft:
        im = Image.fromarray(cv2.GaussianBlur(np.asarray(im), (0, 0), soft))
    return im.resize((round(900 * size), round(500 * size)), Image.LANCZOS) if size != 1 else im


COLORS = dict(purple=(149, 113, 191), magenta=(255, 50, 151), sky=(129, 201, 236), green=(0, 223, 128),
              yellow=(255, 207, 0), orange=(255, 83, 0), cyan=(51, 208, 211), pink=(255, 124, 181))


class AnotherColor(unittest.TestCase):
    def test_a_logo_on_a_wide_page_in_another_color(self):
        for mine, color in COLORS.items():
            screen = logo(color)
            part = screen.crop((285, 180, 555, 320))
            keep = np.abs(np.asarray(part).astype(int)).max(axis=2) > 40
            for model in (R.Model(part), R.Model(part, mask=Image.fromarray(np.uint8(keep) * 255))):
                for other, seen in COLORS.items():
                    self.assertEqual(found(logo(seen), model), mine == other, (mine, other, model.mask is not None))

    def test_the_same_color_smaller_or_soft_still_is(self):
        for page in ((0, 0, 0), (255, 255, 255)):
            for thin in (False, True):
                for color in (COLORS['purple'], COLORS['orange'], (30, 90, 200)):
                    part = logo(color, page=page, thin=thin).crop((285, 180, 555, 320))
                    model = R.Model(part)
                    for how in (dict(size=.9), dict(size=1.1), dict(soft=.8)):
                        seen = np.asarray(logo(color, page=page, thin=thin, **how))
                        ref, h, w = model.pixels, model.height, model.width
                        s = how.get('size', 1.)
                        there = Image.fromarray(seen).crop([round(v * s) for v in (285, 180, 555, 320)]).resize((w, h), Image.LANCZOS)
                        self.assertFalse(other_color(np.asarray(there), ref), (page, thin, color, how))


if __name__ == '__main__':
    unittest.main()
