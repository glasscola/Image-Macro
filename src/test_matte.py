"""Pictures with transparency (recognition_matte) and pictures without a trace."""
import os
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import core
import recognition
from image_files import load_alpha, load_image, load_mask
from recognition import Model, search_regions

SIZE = (640, 400)
REGION = [dict(rect=(0, 0, *SIZE), dpi=96, device='t')]


def logo(text='작업 18', color=(40, 90, 200, 255), size=(120, 44), ring=True):
    """Thin strokes with soft edges on nothing, as a PNG logo has them."""
    k = 4
    im = Image.new('RGBA', (size[0] * k, size[1] * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if ring:
        d.ellipse((4 * k, 8 * k, 32 * k, 36 * k), outline=color, width=3 * k)
    d.text((40 * k, 10 * k), text, fill=color, font=ImageFont.truetype('malgun.ttf', 18 * k))
    return im.resize(size, Image.LANCZOS)


def photo(seed=3):
    rng = np.random.default_rng(seed)
    small = Image.fromarray(rng.integers(30, 220, (12, 18, 3), np.uint8))
    return small.resize(SIZE, Image.BICUBIC)


def page(color=(235, 235, 238)):
    im = Image.new('RGB', SIZE, color)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, SIZE[0], 24), fill=(40, 44, 52))
    d.rounded_rectangle((430, 300, 560, 340), 6, fill=(250, 250, 250))
    return im


def registered(im):
    """Through a file, like the app."""
    path = os.path.join(tempfile.mkdtemp(), 'x.png')
    im.save(path)
    flat, mask, alpha = load_image(path), load_mask(path), load_alpha(path)
    asset = dict(name='x', data=core.encode_image(flat), alpha=core.encode_mask(alpha))
    if mask is not None:
        asset['mask'] = core.encode_mask(mask)
    return core.model_for(asset), asset


def look(screen, model, quick=False):
    return search_regions(screen, model, REGION, (0, 0), (.8, .9, 1., 1.1, 1.2), 96, .9, (.5, .5),
                          quick=quick, fast=True)


class Transparent(unittest.TestCase):
    def test_found_on_any_background_and_confirmed_before_the_click(self):
        mark = logo()
        model, _ = registered(mark)
        for name, screen in dict(light=page(), dark=page((22, 24, 28)), green=page((70, 150, 90)), photo=photo()).items():
            with self.subTest(name):
                screen.paste(mark, (211, 147), mark)
                found = look(screen, model, quick=name != 'photo')
                self.assertEqual(found['status'], 'found', found['reason'])
                self.assertLessEqual(abs(found['box'][0] - 211) + abs(found['box'][1] - 147), 1)
                again = recognition.recheck(screen, model, found, .9, (.5, .5))
                self.assertTrue(again['found'])
                gone = photo() if name == 'photo' else page(screen.getpixel((5, 390)))
                self.assertFalse(recognition.recheck(gone, model, found, .9, (.5, .5))['found'])

    def test_nothing_there_is_nothing_found(self):
        for mark in (logo(), logo(color=(255, 255, 255, 255)), logo(color=(255, 255, 255, 90))):
            model, _ = registered(mark)
            for screen in (page(), page((255, 255, 255)), page((22, 24, 28)), photo(), photo(8)):
                self.assertFalse(look(screen, model)['found'])

    def test_white_logo_is_found_where_it_shows(self):
        mark = logo(color=(255, 255, 255, 255))
        model, _ = registered(mark)
        screen = page((30, 60, 120))
        screen.paste(mark, (100, 200), mark)
        found = look(screen, model)
        self.assertTrue(found['found'])
        self.assertLessEqual(abs(found['box'][0] - 100), 1)

    def test_another_label_is_not_the_picture(self):
        for real, other in (('작업 18', '작업 10'), ('저장', '삭제'), ('설정', '실정'), ('Page 3', 'Page 8')):
            for back in ((255, 255, 255), (70, 150, 90), (22, 24, 28)):
                with self.subTest(real=real, other=other, back=back):
                    color = (240, 190, 40, 255) if sum(back) < 300 else (40, 60, 160, 255)
                    model, _ = registered(logo(real, color))
                    screen = page(back)
                    wrong = logo(other, color)
                    screen.paste(wrong, (200, 150), wrong)
                    self.assertFalse(look(screen, model)['found'])

    def test_another_label_in_a_button_with_round_corners(self):
        def button(text):
            k = 4
            im = Image.new('RGBA', (110 * k, 36 * k), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((0, 0, 110 * k - 1, 36 * k - 1), 10 * k, fill=(40, 110, 220, 255))
            d.text((55 * k, 18 * k), text, fill=(255, 255, 255, 255), anchor='mm',
                   font=ImageFont.truetype('malgun.ttf', 15 * k))
            return im.resize((110, 36), Image.LANCZOS)
        for real, other in (('작업 18', '작업 10'), ('저장', '저정'), ('확인', '확언')):
            model, _ = registered(button(real))
            for back in ((255, 255, 255), (70, 150, 90)):
                with self.subTest(real=real, back=back):
                    screen = page(back)
                    b = button(other)
                    screen.paste(b, (200, 150), b)
                    self.assertFalse(look(screen, model)['found'])
                    b = button(real)
                    screen.paste(b, (200, 250), b)
                    found = look(screen, model)
                    self.assertTrue(found['found'], found['reason'])
                    self.assertEqual(found['box'][:2], (200, 250))

    def test_another_object_touching_the_picture_does_not_hold_it(self):
        # 12-22 (flow_check): a box in a third color under the tip of a star
        # read as a changed stroke, and the star was held for ever. In gray the
        # box (157) was as bright as the ink (162).
        k = 4
        star = Image.new('RGBA', (38 * k, 36 * k), (0, 0, 0, 0))
        points = [(19 + 18 * np.cos(a) * (1 if i % 2 == 0 else .42), 19 - 18 * np.sin(a) * (1 if i % 2 == 0 else .42))
                  for i, a in enumerate(np.pi / 2 + np.arange(10) * np.pi / 5)]
        ImageDraw.Draw(star).polygon([(x * k, y * k) for x, y in points], fill=(222, 160, 20, 255))
        star = star.resize((38, 36), Image.LANCZOS)
        model, _ = registered(star)
        screen = page((90, 145, 120))
        ImageDraw.Draw(screen).rectangle((150, 100, 330, 202), fill=(167, 140, 240))   # behind the tip
        screen.paste(star, (220, 200), star)
        found = look(screen, model)
        self.assertTrue(found['found'], found['reason'])
        self.assertEqual(found['box'][:2], (220, 200))
        # A word one letter apart with the same box touching it is still not it.
        model, _ = registered(logo('확인', ring=False))
        screen = page((90, 145, 120))
        ImageDraw.Draw(screen).rectangle((150, 100, 330, 186), fill=(167, 140, 240))
        other = logo('확언', ring=False)
        screen.paste(other, (200, 180), other)
        self.assertFalse(look(screen, model)['found'])
        # Review 12-22 (D2): two pages of one brightness (gray 159 / 155), the
        # second a third color over a third of it: judged in gray as before.
        model, _ = registered(logo('확인', color=(20, 20, 24, 255), ring=False))
        for word, found in (('확언', False), ('확인', True)):
            with self.subTest(word=word):
                screen = page((167, 140, 240))
                ImageDraw.Draw(screen).rectangle((0, 196, SIZE[0], SIZE[1]), fill=(130, 165, 170))
                mark = logo(word, color=(20, 20, 24, 255), ring=False)
                screen.paste(mark, (200, 180), mark)
                r = look(screen, model)
                self.assertEqual(r['found'], found, r['reason'])

    def test_a_drawing_where_several_boxes_meet_is_found(self):
        # 12-22 (flow_check seed 57): a gold star (gray 162) where pink (158),
        # teal (170) and green boxes meet, and one on a rose box with a magenta
        # box at its tip: held for ever in gray.
        k = 4
        star = Image.new('RGBA', (38 * k, 36 * k), (0, 0, 0, 0))
        points = [(19 + 18 * np.cos(a) * (1 if i % 2 == 0 else .42), 19 - 18 * np.sin(a) * (1 if i % 2 == 0 else .42))
                  for i, a in enumerate(np.pi / 2 + np.arange(10) * np.pi / 5)]
        ImageDraw.Draw(star).polygon([(x * k, y * k) for x, y in points], fill=(222, 160, 20, 255))
        star = star.resize((38, 36), Image.LANCZOS)
        model, _ = registered(star)
        # The boxes as measured around the star in the two scenes (star at 221, 200).
        for boxes in ([((0, 0, 640, 400), (107, 205, 180)), ((0, 0, 221+35, 200+35), (254, 111, 206)),
                       ((0, 200+36, 221+1, 400), (166, 207, 106)), ((246, 200+21, 640, 400), (139, 196, 130))],
                      [((0, 0, 640, 400), (177, 111, 112)), ((0, 0, 640, 200+4), (209, 104, 215))],
                      # seed 71: across a cyan band on a purple box (edges of gold over cyan)
                      [((0, 0, 640, 400), (140, 101, 180)), ((0, 200+13, 640, 200+37), (86, 231, 236))]):
            with self.subTest(boxes=boxes[0][1]):
                screen = Image.new('RGB', SIZE, 'white')
                for rect, fill in boxes:
                    ImageDraw.Draw(screen).rectangle(rect, fill=fill)
                screen.paste(star, (221, 200), star)
                found = look(screen, model)
                self.assertTrue(found['found'], found['reason'])
                self.assertLessEqual(max(abs(found['point'][0] - 240), abs(found['point'][1] - 218)), 3)

    def test_two_of_them_are_held(self):
        mark = logo()
        model, _ = registered(mark)
        screen = page((70, 150, 90))
        for x in (60, 360):
            screen.paste(mark, (x, 150), mark)
        self.assertEqual(look(screen, model)['status'], 'ambiguous')

    def test_stored_project_stays_valid_both_ways(self):
        _, asset = registered(logo())
        p = core.project()
        p['images']['t'] = asset
        p['steps'].append(dict(core.step('image'), image='t'))
        core.validate(p)
        old = dict(asset)
        old.pop('alpha')                       # a project of an earlier version
        p['images']['t'] = old
        core.validate(p)
        self.assertIsNone(core.model_for(old).alpha)
        p['images']['t'] = dict(asset, alpha=core.encode_mask(Image.new('L', (5, 5), 9)))
        with self.assertRaises(ValueError):
            core.validate(p)


class EmptyInside(unittest.TestCase):
    def test_a_plain_button_is_not_a_photo_with_a_margin(self):
        rng = np.random.default_rng(2)
        inner = Image.fromarray(rng.integers(40, 200, (6, 12, 3), np.uint8)).resize((92, 43), Image.BICUBIC)
        target = Image.new('RGB', (106, 57), 'white')
        target.paste(inner, (7, 7))
        model = Model(target)
        ref = model.variant(127, 68)[0]
        screen = Image.new('RGB', SIZE, (211, 231, 208))
        ImageDraw.Draw(screen).rounded_rectangle((208, 158, 318, 208), 6, fill=(158, 194, 206))
        import gate
        result = dict(box=(200, 150, 127, 68), method=None, scale=1.2, score=.904)
        self.assertEqual(gate.judge(np.asarray(screen), model, result, color=False), 'interior')
        screen.paste(Image.fromarray(ref), (200, 150))
        self.assertEqual(gate.judge(np.asarray(screen), model, result), '')


if __name__ == '__main__':
    unittest.main()
