"""Look-alike and text cases (engine-rework, 2026-12-19, directive §6): a
screen that shows only a decoy is never clicked, a screen with the real
target is clicked on it, and degraded copies of the target (JPEG, blur,
brightness) are still clicked. The latter guard the regression an OCR /
pixel text veto caused on accuracy set 1 (tried and not adopted, see
docs/engine-rework-checklist.md)."""
import io
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from recognition_features import Model
from recognition_label import same_label
from test_accuracy import button, screen, search

BLUE = (52, 120, 246)
GRAY = (120, 120, 126)


def jpeg(image, quality=60):
    buf = io.BytesIO()
    image.save(buf, 'JPEG', quality=quality)
    return Image.open(buf).convert('RGB')


class Readings(unittest.TestCase):
    def test_a_longer_or_other_number_label_is_not_the_same_label(self):
        self.assertFalse(same_label('저장됨', '저장'))
        self.assertFalse(same_label('작업 18', '작업 10'))
        self.assertTrue(same_label('작업 10', '작업10'))


class Decoys(unittest.TestCase):
    """§6 of the 2026-12-19 directive: only the decoy is shown -> no click;
    the target shown next to the decoy -> the click lands on the target."""
    PAIRS = (('저장', '저장됨'), ('저장', '저정'), ('확인', '취소'), ('시작', '정지'),
             ('작업 10', '작업 18'), ('설정', '실정'))

    def test_only_the_decoy_is_never_clicked(self):
        for word, decoy in self.PAIRS:
            with self.subTest(word=word, decoy=decoy):
                frame = screen((button(decoy, BLUE), (420, 180)))
                self.assertFalse(search(frame, button(word, BLUE))['found'])

    def test_the_target_next_to_its_decoy_is_clicked(self):
        for word, decoy in self.PAIRS:
            with self.subTest(word=word, decoy=decoy):
                target = button(word, BLUE)
                frame = screen((button(decoy, BLUE), (120, 120)), (target, (520, 300)))
                result = search(frame, target)
                self.assertTrue(result['found'], result)
                x, y = result['point']
                self.assertLessEqual(abs(x - (520 + target.width / 2)), 4)
                self.assertLessEqual(abs(y - (300 + target.height / 2)), 4)

    def test_a_disabled_button_is_not_the_enabled_one(self):
        frame = screen((button('저장', GRAY), (420, 180)))
        self.assertFalse(search(frame, button('저장', BLUE))['found'])

    def test_same_color_other_text_is_not_clicked(self):
        frame = screen((button('삭제', BLUE), (420, 180)))
        self.assertFalse(search(frame, button('저장', BLUE))['found'])

    def test_a_label_cut_in_half_is_not_clicked(self):
        target = button('작업 10', BLUE)
        cut = target.crop((0, 0, target.width // 2, target.height))
        frame = screen((cut, (420, 180)))
        self.assertFalse(search(frame, target)['found'])

    def test_degraded_copies_of_the_target_are_still_clicked(self):
        target = button('건너뛰기', BLUE)
        for name, shown in (('jpeg', jpeg(target, 50)), ('blur', target.filter(ImageFilter.GaussianBlur(.7))),
                            ('bright', Image.eval(target, lambda v: min(255, v + 15)))):
            with self.subTest(shown=name):
                result = search(screen((shown, (300, 200))), target)
                self.assertTrue(result['found'], result)


if __name__ == '__main__':
    unittest.main()
