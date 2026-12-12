"""Regression cases from the 2026-12-12 accuracy benchmark (benchmarks/accuracy)."""
import unittest
from PIL import Image, ImageDraw, ImageFont
from recognition import DEFAULT_SCALES, search_regions
from recognition_features import Model

FONT = 'malgunbd.ttf'


def button(text, color, scale=1.):
    """A label re-rendered at a scale, as an app does at another DPI."""
    font = ImageFont.truetype(FONT, max(6, round(16*scale)))
    left, top, right, bottom = font.getbbox(text)
    pad_x, pad_y = round(18*scale), round(9*scale)
    image = Image.new('RGB', (right-left+2*pad_x, bottom-top+2*pad_y), (30, 30, 34))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, image.width-1, image.height-1), radius=max(2, round(6*scale)), fill=color)
    draw.text((pad_x-left, pad_y-top), text, font=font, fill='white')
    return image


def icon(color):
    image = Image.new('RGB', (22, 22), (245, 245, 245))
    ImageDraw.Draw(image).polygon([(11, 3), (18, 18), (3, 18)], fill=color)
    return image


def screen(*items):
    frame = Image.new('RGB', (900, 500), (32, 33, 36))
    for image, at in items:
        frame.paste(image, at)
    return frame


def search(frame, template, color=True):
    regions = [dict(rect=(0, 0, frame.width, frame.height), dpi=96, device='test')]
    model = Model(template)
    result = None
    for quick in (True, False):
        result = search_regions(frame, model, regions, (0, 0), DEFAULT_SCALES, 96, .9, (.5, .5),
                                budget=8, quick=quick, fast=True, color=color)
        if result['status'] in ('found', 'ambiguous'):
            break
    return result


class AccuracyRegressionTests(unittest.TestCase):
    def test_same_label_on_a_different_color_is_not_clicked(self):
        green, teal = (40, 167, 69), (23, 162, 184)
        for scale in (1., .8, 1.25):
            with self.subTest(scale=scale):
                frame = screen((button('설정', teal, scale), (400, 200)))
                self.assertFalse(search(frame, button('설정', green))['found'])

    def test_same_shape_in_another_color_is_not_clicked(self):
        frame = screen((icon((108, 117, 125)), (300, 300)))
        self.assertFalse(search(frame, icon((111, 66, 193)))['found'])

    def test_wanted_color_is_chosen_next_to_a_differently_colored_twin(self):
        green, teal = (40, 167, 69), (23, 162, 184)
        frame = screen((button('설정', teal), (100, 100)), (button('설정', green), (600, 350)))
        result = search(frame, button('설정', green))
        self.assertTrue(result['found'], result)
        x, y = result['point']
        self.assertTrue(600 <= x <= 600+button('설정', green).width and 350 <= y <= 400, result)

    def test_shape_only_option_accepts_another_color(self):
        green, teal = (40, 167, 69), (23, 162, 184)
        frame = screen((button('설정', teal), (400, 200)))
        result = search(frame, button('설정', green), color=False)
        self.assertTrue(result['found'], result)

    def test_recheck_rejects_a_button_that_changed_color_in_place(self):
        from recognition import recheck
        green, gray = (40, 167, 69), (108, 117, 125)
        template = button('설정', green)
        first = search(screen((template, (400, 200))), template)
        self.assertTrue(first['found'], first)
        changed = screen((button('설정', gray), (400, 200)))
        self.assertFalse(recheck(changed, Model(template), first, .9, (.5, .5))['found'])
        # With "shape only" the full search (which runs after a failed recheck) accepts it.
        self.assertTrue(search(changed, template, color=False)['found'])

    def test_label_rerendered_at_another_size_is_found(self):
        blue = (52, 120, 246)
        template = button('설정', blue)
        for scale, at in ((1.25, (420, 180)), (1.5, (120, 300))):
            with self.subTest(scale=scale):
                target = button('설정', blue, scale)
                result = search(screen((target, at)), template)
                self.assertTrue(result['found'], result)
                x, y = result['point']
                self.assertLessEqual(abs(x-(at[0]+target.width/2)), 4)
                self.assertLessEqual(abs(y-(at[1]+target.height/2)), 4)

    def test_rerendered_different_label_is_not_clicked(self):
        blue = (52, 120, 246)
        for other in ('취소', '저장', '확인'):
            with self.subTest(other=other):
                frame = screen((button(other, blue, 1.25), (420, 180)))
                self.assertFalse(search(frame, button('설정', blue))['found'])


if __name__ == '__main__':
    unittest.main()
