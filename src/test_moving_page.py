"""12-24, an ordinary user's game macro: a button captured with a little of the
moving page around it (a video behind). The changed page is no other letter;
another label on the same button still is."""
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import core
import gate
from recognition_text import other_glyph, same_button, same_strokes


def page(seed, size=(420, 220)):
    """Large and small patches, as a game scene has."""
    r = np.random.default_rng(seed)
    im = Image.fromarray(r.integers(0, 255, (11, 21, 3), np.uint8)).resize(size, Image.BICUBIC)
    d = ImageDraw.Draw(im)
    for _ in range(260):
        x, y, a = int(r.integers(0, size[0])), int(r.integers(0, size[1])), int(r.integers(2, 9))
        d.ellipse((x, y, x + a, y + a), fill=tuple(int(v) for v in r.integers(0, 255, 3)))
    return im


def button(im, text, box=(120, 70, 300, 130), face=(226, 110, 20)):
    font = ImageFont.truetype('malgunbd.ttf', 26)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(box, 12, fill=face, outline=(255, 220, 170), width=2)
    d.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), text, font=font, fill='white', anchor='mm')
    return im


class MovingPage(unittest.TestCase):
    def refused(self, margin, text, seeds=range(1, 13), check=other_glyph):
        rect = (120 - margin, 70 - margin, 301 + margin, 131 + margin)
        model = core.model_for(dict(name='b', data=core.encode_image(button(page(0), '작업 10').crop(rect))))
        box = (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1])
        return [check(np.asarray(button(page(n), text)), model, box) for n in seeds]

    def test_the_page_around_the_button_is_no_other_letter(self):
        for margin in (4, 7, 10):
            judged = self.refused(margin, '작업 10', range(1, 41), lambda px, m, box: gate.judge(px, m, dict(box=box, method='feature')))
            self.assertLessEqual(sum(map(bool, judged)), 1, margin)

    def test_a_bare_word_with_one_letter_changed_is_never_let_through(self):
        # 12-24: '작업 목록 2028' was taken for '2026' while the page around a
        # word was left out of the letters check itself (7 of 300 small labels).
        def word(text, back, size):
            im = Image.new('RGB', (260, 60), back)
            ImageDraw.Draw(im).text((20, 20), text, font=ImageFont.truetype('malgun.ttf', size), fill=(20, 20, 20))
            return im
        for size in (13, 16, 21, 26):
            for old, new in (('작업 목록 2026', '작업 목록 2028'), ('실행 기록', '실행 기룩'), ('1', '7'), ('Open', '0pen')):
                l, t, r, b = ImageDraw.Draw(Image.new('L', (9, 9))).textbbox((20, 20), old, font=ImageFont.truetype('malgun.ttf', size))
                for pad in (1, 2, 4):
                    rect = (l - pad, t - pad, r + pad, b + pad)
                    model = core.model_for(dict(name='b', data=core.encode_image(word(old, 'white', size).crop(rect))))
                    box = (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1])
                    for back in ('white', (250, 250, 250), (225, 235, 250)):
                        px = np.asarray(word(new, back, size))
                        self.assertFalse(same_button(px, model, box) or same_strokes(px, model, box), (size, new, pad, back))

    def test_another_label_is_refused_as_before(self):
        # counted before the change, 40 pages: none may be let through by it
        for margin, least in ((-6, 40), (0, 40), (4, 37)):
            for text in ('작업 18', '작업 19', '작엄 10', '직업 10'):
                self.assertGreaterEqual(sum(self.refused(margin, text, range(1, 41))), least, (margin, text))

    def test_the_button_is_proved_and_another_never_is(self):
        for margin in (4, 7, 10, 14, 24):       # (more room beside it could hold a name: not proved)
            if margin <= 10:
                self.assertGreaterEqual(sum(self.refused(margin, '작업 10', check=same_button)), 10, margin)
            for text in ('작업 18', '작엄 10', '작업 1O', '확인', ''):
                self.assertEqual(sum(self.refused(margin, text, check=same_button)), 0, (margin, text))

    def test_the_start_of_a_longer_button_is_not_the_button(self):
        def left(im, text, right):
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((120, 70, right, 130), 12, fill=(226, 110, 20), outline=(255, 220, 170), width=2)
            d.text((136, 100), text, font=ImageFont.truetype('malgunbd.ttf', 26), fill='white', anchor='lm')
            return im
        rect = (110, 60, 220, 141)
        model = core.model_for(dict(name='b', data=core.encode_image(left(page(0), '저장', 208).crop(rect))))
        for n in range(1, 25):
            box = (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1])
            self.assertFalse(same_button(np.asarray(left(page(n), '저장하기', 290)), model, box), n)


def calm(seed):
    """A scene without lines as strong as a dim letter."""
    return page(seed).filter(ImageFilter.GaussianBlur(7))


def glass(im, text, box=(120, 70, 300, 130), dark=.6):
    """A dark glass over the scene, white letters, a thin light line."""
    a = np.asarray(im).astype(np.float32)
    shade = Image.new('L', im.size)
    ImageDraw.Draw(shade).rounded_rectangle(box, 12, fill=255)
    a *= 1 - dark * np.asarray(shade)[..., None] / 255.
    im = Image.fromarray(a.round().astype(np.uint8))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(box, 12, outline=(140, 140, 140), width=2)
    d.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), text,
           font=ImageFont.truetype('malgunbd.ttf', 18 if '\n' in text else 26), fill='white', anchor='mm', align='center', spacing=2)
    return im


class Glass(unittest.TestCase):
    def proved(self, margin, dark, text, old='작업 10', page=page):
        rect = (120 - margin, 70 - margin, 301 + margin, 131 + margin)
        model = core.model_for(dict(name='b', data=core.encode_image(glass(page(0), old, dark=dark).crop(rect))))
        box = (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1])
        return sum(same_strokes(np.asarray(glass(page(n), text, dark=dark)), model, box) for n in range(1, 13))

    def test_letters_on_glass_over_another_scene_are_the_same(self):
        for margin in (-9, 0, 7):
            for dark in (.5, .7):
                self.assertGreaterEqual(self.proved(margin, dark, '작업 10', page=calm), 9, (margin, dark))

    def test_other_letters_on_glass_never_are(self):
        for margin in (-9, 0, 7):
            for dark in (.5, .7):
                for text in ('작업 18', '작업 19', '작엄 10', '직업 10', '작업 1', '작업 100', '작업 1O', '작업', '확인', ''):
                    self.assertEqual(self.proved(margin, dark, text), 0, (margin, dark, text))
                    self.assertEqual(self.proved(margin, dark, text, page=calm), 0, (margin, dark, text))
        for old, new in (('저장', '저장하기'), ('저장하기', '저장'), ('확인', '확언'), ('시작', '시작 2'), ('다음', '다믐'),
                         ('작업\n10', '작업\n18'), ('작업\n10', '직업\n10')):
            self.assertEqual(self.proved(0, .6, new, old), 0, (old, new))


class Review119(unittest.TestCase):
    """What stands beside the proved part is compared too, or nothing is proved."""
    def said(self, draw, old, new, rect, seeds=range(1, 25), page=page):
        model = core.model_for(dict(name='b', data=core.encode_image(draw(page(0), old).crop(rect))))
        box = (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1])
        shots = [np.asarray(draw(page(n), new)) for n in seeds]
        return sum(same_button(px, model, box) or same_strokes(px, model, box) for px in shots)

    def test_a_name_over_the_button_counts(self):
        def draw(im, name):
            ImageDraw.Draw(im).text((210, 60), name, font=ImageFont.truetype('malgunbd.ttf', 17), fill='white', anchor='mm')
            return button(im, '구매')
        for old, new in (('철검', '금검'), ('가격 100', '가격 900')):
            self.assertEqual(self.said(draw, old, new, (115, 47, 306, 136)), 0, new)

    def test_a_number_in_the_corner_counts(self):
        def card(im, mark):
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((120, 20, 220, 200), 8, fill=(60, 80, 130), outline=(240, 220, 160), width=2)
            d.ellipse((140, 60, 200, 120), fill=(230, 190, 150), outline=(20, 20, 20), width=3)
            d.text((126, 180), mark, font=ImageFont.truetype('malgunbd.ttf', 13), fill='white', anchor='lm')
            return im
        self.assertGreaterEqual(self.said(card, 'Lv.10', 'Lv.10', (112, 12, 229, 209)), 12)
        for new in ('Lv.20', 'Lv.18', ''):
            self.assertEqual(self.said(card, 'Lv.10', new, (112, 12, 229, 209)), 0, new)

    def test_a_check_mark_in_the_corner_of_a_tile_counts(self):
        def tile(im, on):
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((120, 60, 220, 160), 8, fill=(60, 80, 130), outline=(240, 220, 160), width=2)
            d.ellipse((145, 85, 195, 135), fill=(230, 190, 150), outline=(20, 20, 20), width=3)
            if on == 'in':
                d.ellipse((200, 64, 216, 80), fill=(40, 200, 80))
            if on == 'over':
                d.ellipse((206, 50, 230, 74), fill=(220, 40, 40))
            return im
        self.assertGreaterEqual(self.said(tile, '', '', (112, 52, 229, 169)), 12)
        for on in ('in', 'over'):
            self.assertEqual(self.said(tile, '', on, (112, 52, 229, 169)), 0, on)

    def test_a_dim_line_and_a_small_number_at_the_edge_count(self):
        def dim(im, day):
            im = glass(im, '', box=(120, 60, 300, 140)); d = ImageDraw.Draw(im); font = lambda n: ImageFont.truetype('malgunbd.ttf', n)
            d.text((210, 86), '출석 보상', font=font(24), fill='white', anchor='mm')
            d.text((210, 118), day, font=font(18), fill=(150, 150, 150), anchor='mm')
            return im
        def left(im, n):
            im = glass(im, '입장', box=(120, 70, 300, 134))
            ImageDraw.Draw(im).text((290, 126), n, font=ImageFont.truetype('malgunbd.ttf', 12), fill='white', anchor='mm')
            return im
        for draw, old, new, rect in ((dim, '1일차', '2일차', (120, 60, 301, 141)), (left, '2', '3', (120, 70, 301, 135)),
                                     (dim, '1일차', '2일차', (112, 52, 309, 149)), (left, '2', '3', (112, 62, 309, 143))):
            for back in (page, calm):
                self.assertEqual(self.said(draw, old, new, rect, page=back), 0, (old, new, rect))

    def test_a_second_line_a_far_number_and_another_color_count(self):
        def far(im, n):
            im = glass(im, '입장권', box=(20, 70, 300, 130))
            ImageDraw.Draw(im).text((270, 100), n, font=ImageFont.truetype('malgunbd.ttf', 26), fill='white', anchor='mm')
            return im
        def yellow(im, n):
            im = glass(im, '입장권', box=(120, 70, 300, 130))
            ImageDraw.Draw(im).text((270, 100), n, font=ImageFont.truetype('malgunbd.ttf', 22), fill=(255, 220, 40), anchor='mm')
            return im
        def green(im, on):
            im = glass(im, '입장권', box=(120, 70, 300, 130))
            if on:
                ImageDraw.Draw(im).line((262, 100, 270, 110, 284, 88), fill=(60, 230, 90), width=4)
            return im
        two = lambda im, text: glass(im, text, box=(120, 60, 300, 140))
        for draw, old, new, rect in ((two, '출석 보상\n받기', '출석 보상\n완료', (120, 60, 301, 141)),
                                     (far, '3', '8', (20, 70, 301, 131)), (yellow, '3', '8', (120, 70, 301, 131)),
                                     (green, '', '1', (120, 70, 301, 131)), (green, '1', '', (120, 70, 301, 131))):
            for back in (page, calm):
                self.assertEqual(self.said(draw, old, new, rect, page=back), 0, (old, new))
        self.assertGreaterEqual(self.said(far, '3', '3', (20, 70, 301, 131), page=calm), 12)



class LargeButton(unittest.TestCase):
    def test_both_stages_that_use_its_middle_work_on_one_picture(self):
        # 12-25: each kept something else under one name; the second stage to
        # come failed, and the run ended with an error.
        from recognition_multiscale import button_candidates
        box, rect = (60, 50, 460, 290), (56, 46, 465, 295)
        shot = lambda seed, text: np.asarray(button(page(seed, (560, 360)), text, box))
        at = rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1]
        for first in (same_button, lambda px, m, b: button_candidates(px, m, lambda: None)):
            model = core.model_for(dict(name='b', data=core.encode_image(Image.fromarray(shot(0, '작업 10')).crop(rect))))
            first(shot(1, '작업 10'), model, at)
            self.assertTrue(same_button(shot(1, '작업 10'), model, at))
            self.assertFalse(same_button(shot(1, '작업 18'), model, at))
            self.assertEqual([c[1:] for c in button_candidates(shot(2, '작업 10'), model, lambda: None)], [at])

if __name__ == '__main__':
    unittest.main()
