"""Counter-examples of the independent review (T08, 2026-12-19) of the
same-size look-alike check and of re-arming a label clicked at another size."""
import time
import unittest
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from recognition_features import Model
from recognition_text import other_glyph
from test_accuracy import button, screen, search
from test_v67 import Board, pattern

BLUE = (52, 120, 246)
LIGHT = (246, 248, 251)


def page(*items, color=LIGHT):
    frame = Image.new('RGB', (900, 500), color)
    for image, at in items:
        frame.paste(image, at)
    return frame


def badged(image):
    image = image.copy()
    d = ImageDraw.Draw(image)
    d.ellipse((image.width // 2 - 4, 3, image.width // 2 + 4, 11), fill=(255, 60, 60))
    return image


def glyph(ch):
    image = Image.new('RGB', (30, 32), LIGHT)
    ImageDraw.Draw(image).text((8, 2), ch, font=ImageFont.truetype('malgunbd.ttf', 20), fill=(30, 30, 30))
    return image


class SameSizeCheck(unittest.TestCase):
    def test_another_page_color_around_a_button_is_no_other_label(self):
        for word in ('저장', '작업 10', '설정'):
            target = button(word, BLUE)            # registered with dark corners, shown on a light page
            lit = np.asarray(target).copy()
            lit[(np.asarray(target) == (30, 30, 34)).all(2)] = LIGHT
            frame = page((Image.fromarray(lit), (300, 200)))
            with self.subTest(word=word):
                self.assertFalse(other_glyph(np.asarray(frame), Model(target), (300, 200, *target.size)))

    def test_one_character_decoys_are_refused(self):
        for a, b in (('1', '7'), ('3', '8'), ('O', 'Q')):
            with self.subTest(pair=a + b):
                self.assertFalse(search(page((glyph(b), (300, 200))), glyph(a))['found'])
                self.assertTrue(search(page((glyph(a), (300, 200))), glyph(a))['found'])

    def test_a_cut_out_button_with_another_number_is_refused(self):
        from recognition import DEFAULT_SCALES, search_regions
        target, decoy = button('작업 10', BLUE), button('작업 18', BLUE)
        corner = (np.asarray(target) != (30, 30, 34)).any(2)
        model = Model(target, mask=Image.fromarray((corner * 255).astype(np.uint8)))
        for shown, found in ((target, True), (decoy, False)):
            lit = np.asarray(shown).copy()
            lit[(lit == (30, 30, 34)).all(2)] = LIGHT
            frame = page((Image.fromarray(lit), (300, 200)))
            regions = [dict(rect=(0, 0, *frame.size), dpi=96, device='test')]
            got = [search_regions(frame, model, regions, (0, 0), DEFAULT_SCALES, 96, .9, (.5, .5), budget=8,
                                  quick=quick, fast=True)['found'] for quick in (True, False)]
            with self.subTest(found=found):
                self.assertEqual(any(got), found)


class AnotherWord(unittest.TestCase):
    """T114 (12-24): the check of a word one letter apart, from both sides."""
    @staticmethod
    def button(text, px, like, font='malgunbd.ttf', ground='#2f8f4e'):
        image = Image.new('RGB', (round(px * (len(like) + 1.6)), round(px * 2)), ground)
        ImageDraw.Draw(image).text((image.width // 2, image.height // 2), text, font=ImageFont.truetype(font, px), fill='white', anchor='mm')
        return image

    @staticmethod
    def screen(picture):
        screen = Image.new('RGB', (900, 500), (240, 240, 240))
        screen.paste(picture, (200, 120))
        return screen

    def search(self, model, picture):
        from recognition import search_regions
        return search_regions(self.screen(picture), model, [dict(rect=(0, 0, 900, 500), dpi=96, device='m')], (0, 0),
                              [.8, .9, 1., 1.1, 1.2], 96, .9, (.5, .5), heavy=True, budget=2)

    def test_a_button_the_app_drew_again_is_not_another_word(self):
        # What OCR mixes up (l i 1 \\, o 0), or one reading counted as three on a tall button.
        from recognition_text import reads_as_another
        for word, px, font, size in (('Cancel', 34, 'malgun.ttf', 1.25), ('Total 501', 24, 'malgun.ttf', 1.25), ('Apply', 12, 'segoeui.ttf', 2.),
                                     ('Apply', 34, 'arial.ttf', 1.25), ('Illinois', 34, 'segoeui.ttf', .9), ('Cancel', 40, 'arial.ttf', 1.1)):
            with self.subTest(f'{word} {px} {font} {size}'):
                again = self.button(word, round(px * size), word, font)
                self.assertFalse(reads_as_another(np.asarray(self.screen(again)), Model(self.button(word, px, word, font)), (200, 120, *again.size)))

    def test_a_word_read_otherwise_is_held_and_proves_nothing(self):
        import core
        import gate
        picture = self.button('Nest', 14, 'Next')
        r = self.search(Model(self.button('Next', 14, 'Next')), picture.resize((round(picture.width * .8), round(picture.height * .8)), Image.BICUBIC))
        self.assertEqual((r['found'], r['status'], gate.code_of(r)), (False, 'incomplete', 'other_word'))
        self.assertIn('other_word', core.UNPROVEN_CODES)         # no 'otherwise' on it
        self.assertTrue(gate.refused_places(r))
        self.assertTrue(gate.text_held(r))

    def test_a_word_changed_before_the_click_is_refused(self):
        # Found by its very pixels, which are no longer there: judged as any match.
        from recognition import recheck
        for word, other, px, size in (('Next', 'Nest', 14, .8), ('저장', '저정', 18, 1.25), ('다운로드', '다운로도', 34, .8)):
            shape = lambda p: p.resize((round(p.width * size), round(p.height * size)), Image.LANCZOS)
            model, own = Model(self.button(word, px, word)), shape(self.button(word, px, word))
            r = self.search(model, own)
            with self.subTest(other):
                self.assertEqual(r.get('method'), 'scaled_rgb')
                self.assertTrue(recheck(self.screen(own), model, r, .9, (.5, .5))['found'])
                self.assertFalse(recheck(self.screen(shape(self.button(other, px, word))), model, r, .9, (.5, .5))['found'])

    def test_no_answer_of_the_reader_is_not_kept(self):
        import text_ocr
        from unittest.mock import patch
        from recognition_text import reads_as_another
        model, other = Model(self.button('Next', 14, 'Next')), self.button('Nest', 21, 'Next')
        look = lambda: reads_as_another(np.asarray(self.screen(other)), model, (200, 120, *other.size))
        with patch.object(text_ocr, 'read_text', lambda *a, **k: None):
            self.assertFalse(look())
        self.assertTrue(look())

    def test_a_shaded_button_is_read_too(self):
        def shaded(text):
            image = self.button(text, 18, 'Next', ground='#000000')
            a = np.asarray(image).astype(np.float32)
            ground = np.linspace(150, 70, image.height)[:, None, None] * np.array([.4, 1., .6])
            return Image.fromarray((ground + a * (255 - ground) / 255).astype(np.uint8))
        from recognition_text import reads_as_another
        other = shaded('Nest').resize((round(100.8 * .92), round(36 * .92)), Image.BICUBIC)
        self.assertTrue(reads_as_another(np.asarray(self.screen(other)), Model(shaded('Next')), (200, 120, *other.size)))


class Rearming(Board):
    """Whole runs: how often is the card clicked?"""
    def clicks(self, frames, template, seconds=3.2):
        import core
        from unittest.mock import patch
        real = core.encode_image
        with patch.object(core, 'encode_image', lambda im: real(template if np.array_equal(
                np.asarray(im), np.asarray(pattern(11))) else im)):
            return self.run_board(frames, [self.card('a')], seconds=seconds)

    def test_a_badge_shown_for_a_while_is_no_second_appearance(self):
        target = button('저장', BLUE)
        plain, badge = page((target, (300, 200))), page((badged(target), (300, 200)))
        clicks = self.clicks([page(), plain, plain, badge, badge, badge, plain], target)
        self.assertEqual(len(clicks), 1, clicks)

    def test_a_word_one_letter_apart_at_another_size_is_refused(self):
        # 12-24, test windows anywhere: 'Nest' clicked for 'Next' (.97 at 92 %),
        # and 44 of 160 such buttons taken at a size not seen before.
        from recognition import search_regions

        def plain(text, px, like):
            size = round(px * (len(like) + 1.6)), round(px * 2)
            image = Image.new('RGB', size, '#2f8f4e')
            ImageDraw.Draw(image).text((size[0] // 2, size[1] // 2), text, font=ImageFont.truetype('malgunbd.ttf', px), fill='white', anchor='mm')
            return image

        def look(model, picture, size):
            picture = picture.resize((round(picture.width * size), round(picture.height * size)), Image.BICUBIC)
            screen = Image.new('RGB', (600, 300), (240, 240, 240))
            screen.paste(picture, (200, 120))
            return search_regions(screen, model, [dict(rect=(0, 0, 600, 300), dpi=96, device='m')], (0, 0), [.8, .9, 1., 1.1, 1.2], 96, .9,
                                  (.5, .5), heavy=True, budget=2)['status']
        for word, other, px, size in (('Next', 'Nest', 14, 1.), ('Next', 'Nest', 14, .8), ('Next', 'Nest', 18, .8), ('저장', '저정', 14, .8),
                                      ('다운로드', '다운로도', 34, .8), ('인쇄', '인세', 34, 1.5), ('Apply', 'Apple', 14, 1.5)):
            with self.subTest(f'{other} for {word} {px}px {size}'):
                model = Model(plain(word, px, word))
                self.assertNotEqual(look(model, plain(other, px, word), size), 'found')
                self.assertEqual(look(model, plain(word, px, word), size), 'found')      # itself still is

    def test_a_label_partly_covered_or_pressed_smaller_is_not_gone(self):
        from watch_board import BoardRunner, Target
        target, big = button('작업 10', BLUE), button('작업 10', BLUE, 1.25)
        covered = big.copy()
        ImageDraw.Draw(covered).rectangle((big.width * 2 // 3, 0, big.width, big.height), fill=(255, 255, 225))
        r = BoardRunner.__new__(BoardRunner)
        r.templates = {'a': Model(target)}
        t = Target(self.card('a'), 0)
        t.acted_seq, t.left_seq, t.acted_image = 3, 4, 'a'
        t.acted_box, t.acted_pixels = (300, 200, *big.size), np.asarray(page((big, (300, 200))))
        for name, shown, at in (('covered', covered, (300, 200)), ('badge', badged(big), (300, 200)),
                                ('pressed', button('작업 10', BLUE, 1.1), (305, 203))):
            with self.subTest(name):
                frame = SimpleNamespace(cache={}, image=page((shown, at)), seq=5, origin=(0, 0))
                self.assertIs(r.label_gone(frame, t), False)

    def test_a_button_drawn_smaller_while_pressed_is_not_gone(self):
        # T114: read as another word (22 of 197): its place shows the clicked shape at 95 %.
        from watch_board import BoardRunner, Target
        for word, px, font in (('Apply', 14, 'malgunbd.ttf'), ('취소', 24, 'malgunbd.ttf'), ('로그인', 40, 'malgunbd.ttf'), ('확인', 30, 'malgun.ttf'), ('Cancel', 30, 'malgun.ttf')):
            own, small = AnotherWord.button(word, px, word, font), AnotherWord.button(word, round(px * .95), word, font, '#1f6f38')
            r = BoardRunner.__new__(BoardRunner)
            r.templates = {'a': Model(AnotherWord.button(word, round(px / 1.25), word, font))}
            t = Target(self.card('a'), 0)
            t.acted_seq, t.left_seq, t.acted_image = 3, 4, 'a'
            t.acted_box, t.acted_pixels = (200, 120, *own.size), np.asarray(AnotherWord.screen(own))
            shown = page((small, (200 + (own.width - small.width) // 2 + 1, 120 + (own.height - small.height) // 2 + 1)), color=(240, 240, 240))
            with self.subTest(word):
                self.assertIsNot(r.label_gone(SimpleNamespace(cache={}, image=shown, seq=5, origin=(0, 0)), t), True)

    def test_a_look_at_the_screen_before_the_place_changed_never_rearms(self):
        from watch_board import Target
        t = Target(self.card('a'), 0)
        r = self.board_stub(t)
        t.armed, t.quick_found, t.future_heavy = False, True, False
        t.acted_seq, t.left_seq, t.acted_box, t.seen_seq = 5, 6, (0, 0, 10, 10), 5
        gone = dict(found=False, status='not_found', code='none')
        r.update(t, gone, time.monotonic(), 5, 0)
        self.assertFalse(t.armed)
        r.update(t, gone, time.monotonic(), 6, 0)
        self.assertTrue(t.armed)


# Only the new cases here, not the inherited ones again.
for name in [n for n in dir(Board) if n.startswith('test_')]:
    if name not in Rearming.__dict__:
        setattr(Rearming, name, None)
del Board

if __name__ == '__main__':
    unittest.main()
