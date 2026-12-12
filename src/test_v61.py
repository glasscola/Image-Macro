"""v61: OCR label recovery, alternate looks and anchor-relative search."""
import unittest
import numpy
from unittest.mock import Mock
from PIL import Image, ImageDraw, ImageFont
import core
import text_ocr
from recognition_features import Model
from recognition_text import template_text, text_candidates
from recognition import color_mismatch
from test_accuracy import button, screen


def label(text):
    font = ImageFont.truetype('malgun.ttf', 15)
    left, top, right, bottom = font.getbbox(text)
    image = Image.new('RGB', (right-left+8, bottom-top+8), (32, 33, 36))
    ImageDraw.Draw(image).text((4-left, 4-top), text, font=font, fill=(220, 220, 220))
    return image


def project(frame_images, step_image, **extra):
    p = core.project()
    for uid, image in frame_images.items():
        p['images'][uid] = dict(name=uid, data=core.encode_image(image), dpi=96)
    s = core.step('image')
    s.update(image=step_image, **extra)
    p['steps'] = [s]
    return core.validate(p), s


@unittest.skipUnless(text_ocr.available(), 'Windows OCR not available')
class OcrTest(unittest.TestCase):
    def test_template_text_is_read(self):
        self.assertEqual(template_text(Model(button('저장', (40, 110, 200)))), '저장')

    def test_icon_has_no_text(self):
        icon = Image.new('RGB', (30, 30), (245, 245, 245))
        ImageDraw.Draw(icon).ellipse((5, 5, 25, 25), fill=(200, 40, 40))
        self.assertEqual(template_text(Model(icon)), '')

    def test_rerendered_label_is_read_and_other_text_is_not(self):
        template = button('취소', (40, 110, 200))
        frame = screen((button('확인', (40, 110, 200), 1.5), (60, 60)),
                       (button('취소', (40, 110, 200), 1.5), (400, 300)))
        pixels = numpy.asarray(frame)
        hits = text_candidates(pixels, Model(template), (1.5,), color_mismatch, lambda: None)
        self.assertEqual(len(hits), 1)
        _, x, y, w, h = hits[0]
        self.assertTrue(400 <= x+w/2 <= 400+w+4 and 300 <= y+h/2 <= 300+h+4, hits)


class AlternateTest(unittest.TestCase):
    def test_other_look_is_used_when_the_main_image_is_absent(self):
        normal = button('다음', (40, 110, 200))
        hover = button('다음', (230, 150, 30))
        frame = screen((hover, (300, 200)))
        p, s = project(dict(normal=normal, hover=hover), 'normal', alternates=['hover'])
        runner = core.Runner(p, Mock(), lambda _: frame, Mock())
        r = runner.probe(dict(core.step('image'), **s))
        self.assertTrue(r['found'])
        self.assertEqual(r['image'], 'hover')

    def test_main_image_wins_and_absent_look_is_not_found(self):
        normal = button('다음', (40, 110, 200))
        hover = button('다음', (230, 150, 30))
        frame = screen((normal, (100, 100)))
        p, s = project(dict(normal=normal, hover=hover), 'normal', alternates=['hover'])
        runner = core.Runner(p, Mock(), lambda _: frame, Mock())
        r = runner.probe(dict(core.step('image'), **s))
        self.assertTrue(r['found'])
        self.assertNotIn('image', r)


class AnchorTest(unittest.TestCase):
    def setUp(self):
        self.delete = button('삭제', (200, 50, 50))
        self.frame = screen((label('홍길동'), (40, 100)), (self.delete, (300, 96)),
                            (label('김철수'), (40, 200)), (self.delete, (300, 196)),
                            (label('이영희'), (40, 300)), (self.delete, (300, 296)))

    def test_repeated_button_is_ambiguous_without_anchor(self):
        p, s = project(dict(delete=self.delete), 'delete')
        runner = core.Runner(p, Mock(), lambda _: self.frame, Mock())
        r = runner.probe(dict(core.step('image'), **s))
        self.assertFalse(r['found'])

    def test_anchor_picks_the_button_in_its_row(self):
        name = label('김철수')
        dx = (300+self.delete.width/2)-(40+name.width/2)
        dy = (196+self.delete.height/2)-(200+name.height/2)
        p, s = project(dict(delete=self.delete, name=name), 'delete', anchor=dict(image='name', dx=dx, dy=dy))
        runner = core.Runner(p, Mock(), lambda _: self.frame, Mock())
        r = runner.probe(dict(core.step('image'), **s))
        self.assertTrue(r['found'], r)
        px, py = r['point']
        self.assertLessEqual(abs(px-(300+self.delete.width/2)), 3)
        self.assertLessEqual(abs(py-(196+self.delete.height/2)), 3)

    def test_registration_finds_the_button_next_to_the_landmark(self):
        from anchor_setup import locate_near
        name = label('이영희')
        selection = dict(frame=self.frame, origin=(0, 0), rect=(40, 300, name.width, name.height),
                         displays=[dict(rect=(0, 0, 900, 500), dpi=96, device='t')])
        point = locate_near(selection, self.delete, 96, core.step('image'))
        self.assertIsNotNone(point)
        self.assertLessEqual(abs(point[1]-(296+self.delete.height/2)), 3)

    def test_missing_anchor_means_not_found(self):
        name = label('박민수')
        p, s = project(dict(delete=self.delete, name=name), 'delete', anchor=dict(image='name', dx=260, dy=0))
        runner = core.Runner(p, Mock(), lambda _: self.frame, Mock())
        r = runner.probe(dict(core.step('image'), **s))
        self.assertFalse(r['found'])


if __name__ == '__main__':
    unittest.main()
