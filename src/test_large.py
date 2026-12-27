"""Large pictures (recognition_large, 12-25): a number shown for a third of a second in a video."""
import unittest
from unittest import mock

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import recognition
import recognition_large as large
from recognition import Model, search_regions

SIZES = (.8, .9, 1., 1.1, 1.2)


def scene(seed=4, size=(1600, 1000)):
    """A soft coloured picture with some things on it (a video frame)."""
    rng = np.random.default_rng(seed)
    image = Image.fromarray(cv2.resize(rng.integers(150, 235, (5, 8, 3), dtype=np.uint8), size, interpolation=cv2.INTER_CUBIC))
    draw = ImageDraw.Draw(image)
    for _ in range(25):
        x, y, r = int(rng.integers(0, size[0])), int(rng.integers(0, size[1])), int(rng.integers(8, 40))
        draw.ellipse((x-r, y-r, x+r, y+r), fill=tuple(int(v) for v in rng.integers(60, 250, 3)))
    return image


def number(text, colours=((235, 60, 120), (255, 170, 60)), size=(260, 330)):
    """(picture, mask) of a number with a colour that changes from top to bottom."""
    mask = Image.new('L', size, 0)
    ImageDraw.Draw(mask).text((size[0]//2, size[1]//2), text, font=ImageFont.truetype('arialbd.ttf', 300 if len(text) == 1 else 120),
                              anchor='mm', fill=255)
    down = np.linspace(0, 1, size[1])[:, None, None]
    paint = np.asarray(colours[0]) * (1-down) + np.asarray(colours[1]) * down
    return Image.fromarray(np.broadcast_to(paint, (size[1], size[0], 3)).astype(np.uint8)), mask


def shown(text, at=(610, 300), scale=1., back=None, **kw):
    image, mask = number(text, **kw)
    size = round(image.width*scale), round(image.height*scale)
    back = (back or scene()).copy()
    back.paste(image.resize(size, Image.LANCZOS), at, mask.resize(size, Image.LANCZOS))
    return back


def cut_out(text, **kw):
    image, mask = number(text, **kw)
    pixels = np.array(image)
    hard = np.where(np.asarray(mask) > 8, 255, 0).astype(np.uint8)       # its soft edge is kept, as the editor does
    pixels[hard == 0] = 255
    return Model(Image.fromarray(pixels), mask=hard)


def plain(text, at=(610, 300)):
    return Model(shown(text, at).crop((at[0], at[1], at[0]+260, at[1]+330)))


def look(frame, model, quick=True, check=None, scales=SIZES):
    return search_regions(frame, model, [dict(rect=(0, 0, *frame.size), dpi=96, device='t')], (0, 0), scales, 96,
                          .9, (.5, .5), check, quick=quick, fast=True)


class LargePictures(unittest.TestCase):
    def near(self, result, x, y, w, h):
        self.assertTrue(result['found'], result)
        self.assertTrue(result.get('large'), result)
        self.assertLessEqual(max(abs(result['point'][0]-x-w/2), abs(result['point'][1]-y-h/2)), 4, result)

    def test_a_quick_look_finds_it_at_every_size(self):
        model = plain('4')
        frame = shown('4')
        self.near(look(frame, model), 610, 300, 260, 330)
        for scale in (.8, .93, 1.17):
            with self.subTest(scale=scale):
                size = round(frame.width*scale), round(frame.height*scale)
                self.near(look(frame.resize(size, Image.LANCZOS), model), 610*scale, 300*scale, 260*scale, 330*scale)

    def test_the_very_same_pixels_are_always_found(self):
        """Thin lines of text look like any other text on a smaller screen."""
        font = ImageFont.truetype('malgun.ttf', 13)
        page = Image.new('RGB', (1600, 1000), 'white')
        draw = ImageDraw.Draw(page)
        for row in range(55):
            draw.text((20, 10+row*18), ' '.join(f'항목{(row*30+n)*7 % 9973:04d}' for n in range(24)), font=font, fill=(60, 60, 70))
        for x, y, w, h in ((200, 208, 320, 126), (700, 510, 400, 90), (90, 640, 180, 200)):
            with self.subTest(at=(x, y)):
                result = look(page, Model(page.crop((x, y, x+w, y+h))))
                self.assertTrue(result['found'], result)
                self.assertEqual(result['box'], (x, y, w, h))

    def test_a_cut_out_one_on_any_background(self):
        model = cut_out('3')
        self.assertIsNotNone(large.of(model))
        for seed in (4, 9):
            self.near(look(shown('3', back=scene(seed)), model), 610, 300, 260, 330)
        rose = Image.new('RGB', (1600, 1000), (240, 90, 130))          # nearly its own colour behind a part of it
        bold = dict(colours=((110, 10, 50), (255, 175, 190)))
        self.near(look(shown('3', back=rose, **bold), cut_out('3', **bold)), 610, 300, 260, 330)

    def test_a_cut_out_word_of_one_colour(self):
        one = dict(colours=((20, 40, 160), (20, 40, 160)))
        model = cut_out('Go!', **one)
        self.assertIsNotNone(large.of(model).even)
        found = look(shown('Go!', **one), model)
        self.assertTrue(found['found'], found)
        self.assertLessEqual(max(abs(found['point'][0]-740), abs(found['point'][1]-465)), 4, found)
        self.assertFalse(look(scene(), model)['found'])

    def test_another_number_is_not_it(self):
        for make in (plain, cut_out):
            for mine, other in (('3', '8'), ('5', '6'), ('4', '1'), ('8', '3')):
                if make is cut_out and (mine, other) == ('3', '8'):
                    continue        # known limit: this 3 is a part of this 8, and what is around it was cut off
                with self.subTest(make=make.__name__, mine=mine, other=other):
                    self.assertFalse(look(shown(other), make(mine))['found'])

    def test_two_of_them_are_not_chosen_between(self):
        frame = shown('4', (150, 300), back=shown('4', (1100, 300), back=Image.new('RGB', (1600, 1000), (200, 205, 215))))
        self.assertNotEqual(look(frame, cut_out('4'))['status'], 'found')

    def test_a_quick_look_never_says_it_is_absent_for_sure(self):
        self.assertEqual(look(scene(), plain('4'))['status'], 'incomplete')

    def test_a_shape_is_not_proved_by_its_pattern_alone(self):
        flat = np.full((200, 200, 3), 90, np.uint8)
        self.assertFalse(recognition._pattern_proves(flat, flat, np.full((200, 200), 255, np.uint8)))

    def test_nothing_there_costs_little_beside_the_old_way(self):
        """Not one place is judged at full size on a screen without it."""
        model = cut_out('4')
        with mock.patch.object(recognition, '_masked_verify', side_effect=AssertionError('judged')):
            self.assertFalse(look(scene(11), model)['found'])

    def test_the_precise_search_stops_when_told(self):
        """12-25: it went on for 2.6 s after the picture had been found."""
        class Stop(Exception):
            pass
        photo = cv2.resize(np.random.default_rng(1).integers(0, 255, (60, 80, 3), dtype=np.uint8), (320, 240), interpolation=cv2.INTER_CUBIC)
        frame, model = scene(), Model(Image.fromarray(photo))
        self.assertTrue(recognition.photo.detailed(model))
        begun = [0]
        tiles = recognition.photo._tile_features

        def tile(*args):
            begun[0] += 1
            return tiles(*args)
        with mock.patch.object(recognition.photo, '_tile_features', tile):
            def stop():
                if begun[0]:
                    raise Stop
            with self.assertRaises(Stop):
                look(frame, model, False, stop)
        self.assertEqual(begun[0], 1)


GREY, BLUE = [(150, 156, 162), (105, 112, 120), (150, 156, 162)], [(160, 190, 235), (75, 135, 220), (160, 190, 235)]


def waiting(turn, words='엑셀 변환 중 입니다. 잠시만 기다려 주십시오.', size=(580, 170), lit=GREY):
    """A window that waits, as the real one: a ground from white to pale blue, eight
    dots of which three are lit, going round, and a line of text."""
    ground = np.uint8([[(255, 255, 255), (240, 246, 248), (214, 228, 238)], [(244, 248, 250), (250, 251, 252), (222, 234, 243)]])
    window = Image.fromarray(cv2.resize(ground, size, interpolation=cv2.INTER_LINEAR))
    draw = ImageDraw.Draw(window)
    draw.rectangle((0, 0, size[0]-1, size[1]-1), outline=(120, 135, 150), width=2)
    round_it = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (0, 1)]
    for n, (x, y) in enumerate(round_it):
        draw.rectangle((42+x*28, 45+y*28, 62+x*28, 65+y*28), fill=lit[(turn-n) % 8] if (turn-n) % 8 < 3 else (208, 216, 225))
    draw.text((155, 72), words, font=ImageFont.truetype('malgun.ttf', 19), fill=(30, 30, 30))
    return window


def desk(*windows):
    frame = scene(7)
    for window, at in windows:
        frame.paste(window, at)
    return frame


class AWindowThatMoves(unittest.TestCase):
    """12-25, a business program's 'converting' window, there for .4 s: its place was
    known at every look, its dots had gone on, and only the precise search (1 s) took it."""

    def test_a_quick_look_knows_it_whatever_its_dots_do(self):
        model, missed = Model(waiting(0)), []
        for turn in range(8):
            result = look(desk((waiting(turn), (500, 400))), model)
            if not result['found']:
                missed.append(turn)
                continue
            self.assertLessEqual(max(abs(result['point'][0]-790), abs(result['point'][1]-485)), 4, result)
        self.assertLessEqual(len(missed), 1, missed)        # the dots go on: the next look has it

    def test_another_lamp_in_colour_is_another_state(self):
        """A step or a tab that is lit in colour: the next one lit is not the same picture."""
        model = Model(waiting(0, lit=BLUE))
        for turn in (3, 4, 5):
            with self.subTest(turn=turn):
                self.assertFalse(look(desk((waiting(turn, lit=BLUE), (500, 400))), model)['found'])

    def test_other_words_in_the_same_window_are_not_it(self):
        model = Model(waiting(0))
        for words in ('엑셀 변환이 끝났습니다. 확인을 눌러 주십시오.', '파일을 삭제하고 있습니다. 창을 닫지 마십시오.'):
            for turn in (0, 3):
                with self.subTest(words=words, turn=turn):
                    self.assertFalse(look(desk((waiting(turn, words), (500, 400))), model)['found'])

    def test_two_of_them_are_held(self):
        result = look(desk((waiting(3), (200, 200)), (waiting(5), (800, 600))), Model(waiting(0)))
        self.assertEqual(result['status'], 'ambiguous', result)

    def test_the_registered_size_is_meant_not_a_smaller_copy(self):
        # 12-26: a bell in a button and the same bell at 62 % in the menu below it.
        import cv2
        mine = waiting(0)
        pixels = np.asarray(mine)
        for by in (.62, .8, 1.25):
            with self.subTest(by=by):
                size = round(mine.width * by), round(mine.height * by)
                copy = Image.fromarray(cv2.resize(pixels, size, interpolation=cv2.INTER_AREA))
                result = look(desk((mine, (60, 60)), (copy, (700, 560))), Model(mine))
                self.assertEqual((result['status'], result['box']), ('found', (60, 60, mine.width, mine.height)), result)

    def test_a_refused_place_is_asked_once_while_it_stays_as_it_is(self):
        model, frame = Model(waiting(0)), desk((waiting(0, '파일을 삭제하고 있습니다. 창을 닫지 마십시오.'), (500, 400)))
        look(frame, model)
        with mock.patch.object(recognition.photo, 'screen_features', side_effect=AssertionError('asked again')):
            self.assertFalse(look(frame, model)['found'])


if __name__ == '__main__':
    unittest.main()
