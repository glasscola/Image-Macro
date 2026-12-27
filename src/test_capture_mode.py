"""F5: the recognition mode chosen per target, and 'text only' targets that
must read their expected phrase where they are found."""
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import core
import text_ocr


def label(word, size=(90, 34), bg=(230, 236, 245)):
    im = Image.new('RGB', size, bg)
    ImageDraw.Draw(im).text((10, 4), word, font=ImageFont.truetype('malgun.ttf', 20), fill=(20, 30, 50))
    return im


def project_with(asset):
    p = core.project()
    p['images']['t'] = dict(dict(name='저장 글자', data=core.encode_image(label('저장'))), **asset)
    p['steps'] = [dict(core.step('image'), image='t')]
    return p


class Settings(unittest.TestCase):
    def test_modes_and_phrase_are_checked_when_loaded(self):
        core.validate(project_with(dict(mode='button')))
        core.validate(project_with(dict(mode='text', expected_text='저장')))
        for bad in (dict(mode='glass'), dict(mode='text'), dict(mode='text', expected_text='  '),
                    dict(mode='text', expected_text='가' * 101), dict(expected_text=3)):
            with self.assertRaises(ValueError, msg=bad):
                core.validate(project_with(bad))

    def test_old_projects_keep_working(self):
        p = project_with({})
        core.validate(p)
        self.assertEqual(core.model_for(p['images']['t']).expected_text, '')

    def test_click_may_lie_outside_the_found_label(self):
        # '저장' found, the button to its right clicked (150 % across).
        p = project_with(dict(mode='text', expected_text='저장'))
        p['steps'][0]['offset'] = [1.5, .5]
        core.validate(p)
        screen = Image.new('RGB', (400, 240), (250, 250, 250))
        screen.paste(label('저장'), (60, 50))
        r = core.Runner(p, lambda *a: None, capture=lambda roi: screen, output=lambda *a: None)
        r.native_capture = False
        s = p['steps'][0]
        found = r.probe(s)
        x, y, w, h = 60, 50, 90, 34
        self.assertEqual(r.confirm_target(s, found), (x + round(1.5 * w), y + h // 2))
        for bad in ([5.5, .5], [.5, -4.5]):
            p['steps'][0]['offset'] = bad
            with self.assertRaises(ValueError):
                core.validate(p)

    def test_phrase_only_in_text_mode_and_normalized(self):
        asset = project_with(dict(mode='text', expected_text=' 저 장. '))['images']['t']
        self.assertEqual(core.model_for(asset).expected_text, '저장')
        asset['mode'] = 'button'
        self.assertEqual(core.model_for(asset).expected_text, '')


@unittest.skipUnless(text_ocr.available(), 'Windows OCR not available')
class Phrase(unittest.TestCase):
    def test_phrase_check(self):
        from gate import phrase_check
        pixels = np.asarray(label('저장'))
        box = (0, 0, 90, 34)
        self.assertEqual(phrase_check(pixels, '저장', box), '')
        self.assertEqual(phrase_check(pixels, '취소', box), 'text')
        blank = np.full((34, 90, 3), 240, np.uint8)
        self.assertEqual(phrase_check(blank, '저장', box), 'text_unread')
        self.assertEqual(phrase_check(pixels, '저장', (80, 30, 40, 40)), 'text_unread')   # outside

    def test_shared_judgement_checks_the_phrase_for_every_method(self):
        # The native search and the click-time recheck both use gate.judge.
        import gate
        asset = project_with(dict(mode='text', expected_text='취소'))['images']['t']
        model = core.model_for(asset)
        pixels = np.asarray(label('저장'))
        for method in ('exact_rgb', 'pose', 'feature', 'silhouette'):
            r = dict(found=True, box=(0, 0, 90, 34), point=(45, 17), method=method, scale=1.)
            self.assertEqual(gate.judge(pixels, model, r, color=False, text=False, glyph=False), 'text', method)
        model.expected_text = '저장'
        r = dict(found=True, box=(0, 0, 90, 34), point=(45, 17), method='exact_rgb', scale=1.)
        self.assertEqual(gate.judge(pixels, model, r, color=False, text=False, glyph=False), '')

    def search(self, asset, screen):
        p = project_with(asset)
        core.validate(p)
        r = core.Runner(p, lambda *a: None, capture=lambda roi: screen, output=lambda *a: None)
        r.native_capture = False
        return r.probe(p['steps'][0])

    def test_text_only_target_is_found_only_where_its_phrase_reads(self):
        screen = Image.new('RGB', (400, 240), (250, 250, 250))
        screen.paste(label('저장'), (60, 50))
        r = self.search(dict(mode='text', expected_text='저장'), screen)
        self.assertTrue(r['found'], r)
        # The user corrected the phrase: the same pixels no longer qualify.
        r = self.search(dict(mode='text', expected_text='취소'), screen)
        self.assertFalse(r['found'], r)
        self.assertEqual(r['code'], 'text')

    def test_unreadable_place_holds_instead_of_absent(self):
        from gate import EMPTY_CODES
        # Unread text must never count as 'searched, nothing here'.
        self.assertNotIn('text_unread', EMPTY_CODES)
        import combo
        self.assertEqual(combo.observe(dict(found=False, status='incomplete', code='text_unread')), 'hold')



class Compare(unittest.TestCase):
    """Original and cut-out searched on one screen, no input."""

    def icon(self, bg):
        import random
        rng = random.Random(7)
        im = Image.new('RGB', (40, 40), bg)
        d = ImageDraw.Draw(im)
        d.rectangle((8, 8, 32, 32), fill=(200, 120, 40))   # the icon body: the kept part
        for _ in range(14):
            x, y = rng.randrange(8, 26), rng.randrange(8, 26)
            d.rectangle((x, y, x + 6, y + 6), fill=tuple(rng.randrange(256) for _ in range(3)))
        mask = Image.new('L', (40, 40), 0)
        ImageDraw.Draw(mask).rectangle((8, 8, 32, 32), fill=255)
        return im, mask

    def test_background_changed_only_the_cutout_finds_it(self):
        import capture_mode
        icon, cut = self.icon((255, 255, 255))
        moved, _ = self.icon((30, 90, 160))            # same icon on another background
        screen = Image.new('RGB', (320, 200), (30, 90, 160))
        screen.paste(moved, (150, 80))
        # 12-24: the icon with a little background is found as it is, too ...
        self.assertEqual(capture_mode.compare(screen, icon, cut)['original']['point'], (170, 100))
        # ... with much more background than icon it is not.
        image, mask = Image.new('RGB', (60, 60), (255, 255, 255)), Image.new('L', (60, 60), 0)
        image.paste(icon, (10, 10)); mask.paste(cut, (10, 10))
        r = capture_mode.compare(screen, image, mask)
        self.assertFalse(r['original']['found'], r)
        self.assertTrue(r['cutout']['found'], r)
        self.assertEqual(r['verdict'], 'cutout_only')
        self.assertIn('배경 제거본으로만', r['advice'])
        self.assertIn('배경 제거: 찾음', capture_mode.describe(r))

    def test_same_screen_both_find_it_and_copies_are_counted(self):
        import capture_mode
        image, mask = self.icon((255, 255, 255))
        screen = Image.new('RGB', (320, 200), (255, 255, 255))
        screen.paste(image, (30, 30))
        r = capture_mode.compare(screen, image, mask)
        self.assertEqual(r['verdict'], 'both')
        screen.paste(image, (200, 120))
        r = capture_mode.compare(screen, image, None)
        self.assertTrue(r['verdict'].endswith('+duplicates'), r)
        self.assertEqual(r['original']['count'], 2)
        self.assertIn('2곳', r['advice'])

    def test_count_limit_is_not_reported_as_exact(self):
        import capture_mode
        image, _ = self.icon((255, 255, 255))
        screen = Image.new('RGB', (40 * 6, 40 * 4), (255, 255, 255))
        for i in range(6):
            for j in range(4):
                screen.paste(image, (i * 40, j * 40))
        count, complete = capture_mode.look_alikes(screen, image)
        self.assertEqual((count, complete), (capture_mode.COUNT_LIMIT, False))


if __name__ == '__main__':
    unittest.main()
