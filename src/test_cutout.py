"""배경 지우기 and the words of a picture (12-24): the learned cut-out, the
name it proposes, and what happens when the networks are not there."""
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import core
import masks
import small_nets
import word_reader

HERE = os.path.dirname(os.path.abspath(__file__))


def ground(kind, size, seed=4):
    """A background to put a thing on."""
    if kind == 'plain':
        return Image.new('RGB', size, (236, 238, 242))
    rng = np.random.default_rng(seed)
    if kind == 'photo':
        return Image.fromarray(rng.integers(40, 210, (7, 9, 3), np.uint8)).resize(size, Image.BICUBIC)
    yy, xx = np.mgrid[0:size[1], 0:size[0]]
    return Image.fromarray(np.where(((xx // 12 + yy // 12) % 2)[..., None] == 0, np.uint8((70, 110, 60)), np.uint8((96, 140, 78))))


def on_screen(thing, kind, margin=14):
    """(picture, its surroundings, true pixels) of an RGBA thing on a background."""
    w, h = thing.width + 2 * margin, thing.height + 2 * margin
    screen = ground(kind, (w + 40, h + 40))
    screen.paste(thing, (20 + margin, 20 + margin), thing)
    truth = np.zeros((h, w), bool)
    truth[margin:-margin, margin:-margin] = np.asarray(thing.getchannel('A')) > 127
    return screen.crop((20, 20, 20 + w, 20 + h)), (screen, (20, 20)), truth


def drawn(size, draw):
    im = Image.new('RGBA', (size[0] * 4, size[1] * 4), (0, 0, 0, 0))
    draw(ImageDraw.Draw(im))
    return im.resize(size, Image.LANCZOS)


def button(text='저장하기'):
    def draw(d):
        d.rounded_rectangle((0, 0, 479, 159), 40, fill=(38, 110, 230, 255))
        d.text((240, 80), text, fill=(255, 255, 255, 255), font=ImageFont.truetype('malgunbd.ttf', 72), anchor='mm')
    return drawn((120, 40), draw)


def figure():
    def draw(d):
        d.ellipse((80, 0, 240, 160), fill=(250, 205, 150, 255), outline=(40, 25, 20, 255), width=12)
        d.rectangle((60, 160, 260, 320), fill=(200, 40, 50, 255), outline=(40, 25, 20, 255), width=12)
        d.ellipse((120, 60, 140, 80), fill=(20, 20, 20, 255))
        d.ellipse((180, 60, 200, 80), fill=(20, 20, 20, 255))
    return drawn((80, 80), draw)


def label(text, size=18, ink=(30, 30, 30), paper=(245, 245, 245)):
    font = ImageFont.truetype('malgun.ttf', size)
    a, b, c, d = font.getbbox(text)
    im = Image.new('RGB', (c - a + 20, d - b + 16), paper)
    ImageDraw.Draw(im).text((10 - a, 8 - b), text, fill=ink, font=font)
    return im


class CutOut(unittest.TestCase):
    def test_a_button_and_a_figure_come_off_any_background(self):
        for thing in (button(), figure()):
            for kind in ('plain', 'photo', 'tiles'):
                image, around, truth = on_screen(thing, kind)
                for where in (around, None):
                    mask = np.asarray(masks.cut(image, where)) > 127
                    same = (mask & truth).sum() / (mask | truth).sum()
                    self.assertGreater(same, .9, (thing.size, kind, where is None))

    def test_the_cut_out_is_found_on_another_background(self):
        import capture_mode
        for thing in (button(), figure()):
            image, around, _ = on_screen(thing, 'photo')
            mask = masks.cut(image, around)
            screen = ground('tiles', (500, 300))
            screen.paste(thing, (301, 121), thing)
            r = capture_mode.search_once(screen, image, mask)
            self.assertTrue(r.get('found'), r)
            self.assertLess(abs(r['point'][0] - (301 + thing.width / 2)) + abs(r['point'][1] - (121 + thing.height / 2)), 6)

    def test_a_box_dragged_far_too_wide_still_gives_only_the_thing(self):
        for kind in ('plain', 'photo', 'checks'):
            for margin in (60, 90):
                with self.subTest(kind=kind, margin=margin):
                    image, around, truth = on_screen(figure(), kind, margin=margin)
                    got = np.asarray(masks.cut(image, around)) > 127
                    self.assertLess((got != truth).sum() / truth.sum(), .08)

    def test_only_one_size_of_the_large_network_stays_in_memory(self):
        for size in ((60, 60), (90, 40), (40, 90)):
            masks.cut(ground('photo', size).copy())
        self.assertLessEqual(sum(name == small_nets.ONCE for name, _ in small_nets._nets), 1)

    def test_what_hangs_together_on_a_plain_page_is_kept_in_full(self):
        # 12-26: the percentage before the foot of a bar, in a file two thirds as large; its shadow is not the thing's.
        page, bar = np.array((3, 176, 0)), (20, 110, 200)
        im = Image.new('RGB', (150, 300), tuple(page))
        d = ImageDraw.Draw(im)
        d.rectangle((50, 20, 100, 250), fill=bar)
        d.rectangle((101, 40, 112, 250), fill=(2, 100, 0))                  # a shadow
        d.rectangle((35, 235, 70, 270), fill=(250, 250, 250))               # what stands before it
        pixels = np.asarray(im).astype(np.int16)
        away = np.abs(pixels - page).max(axis=2)
        keep = np.zeros(away.shape, bool)
        keep[20:251, 50:101] = True
        got = keep | masks._drawn_whole(pixels, keep, away, ~keep, away, (0, 0), page)
        self.assertTrue(got[235:271, 35:71].all())
        self.assertFalse(got[60:200, 102:112].any())

    def test_a_thing_on_a_dimmed_screen_stays_whole(self):
        dim = lambda im: im.point(lambda v: round(v * .2 + 4))
        for thing in (button(), figure()):
            image, (screen, at), truth = on_screen(thing, 'tiles')
            mask = np.asarray(masks.cut(dim(image), (dim(screen), at))) > 127
            self.assertGreater((mask & truth).sum() / (mask | truth).sum(), .9, thing.size)

    def test_a_thin_cut_out_at_an_odd_place_of_a_large_screen_is_looked_at(self):
        import recognition
        mask = np.zeros((50, 150), np.uint8)
        for n in range(4, 146, 9):
            mask[6:44, n:n + 2] = 255                       # strokes of two pixels
        ink, dark, light = np.uint8((205, 60, 40)), np.uint8((50, 50, 54)), np.uint8((206, 210, 214))
        image = np.where(mask[..., None] > 0, ink, dark)
        for x, y in ((600, 400), (601, 401), (601, 400)):
            screen = np.full((800, 1280, 3), light)
            screen[y:y + 50, x:x + 150] = np.where(mask[..., None] > 0, ink, light)
            places = recognition._masked_peaks(screen, image, mask)
            self.assertTrue(any(abs(a - x) + abs(b - y) <= 4 for a, b in places), (x, y, places))

    def test_without_the_networks_the_colours_still_work(self):
        image, around, truth = on_screen(figure(), 'plain')
        with mock.patch.object(small_nets, 'path', lambda name: os.path.join(HERE, 'models', 'not there')):
            small_nets.forget()
            mask = np.asarray(masks.cut(image, around)) > 127
            self.assertGreater((mask & truth).sum() / (mask | truth).sum(), .9)
            self.assertEqual(word_reader.name(np.asarray(label('저장'))), '')

    def test_a_small_picture_before_a_large_one_does_not_end_the_program(self):
        code = ("import numpy as np, word_reader as w, cutout_net as c\n"
                "r = np.random.default_rng(1)\n"
                "for h, k in ((12, 14), (30, 400), (14, 20), (200, 330), (40, 1500), (9, 9), (700, 500)):\n"
                "    a = r.integers(0, 255, (h, k, 3), np.uint8); w._read(a); w.lines(a); c.share(a, (0, 0, k, h))\n"
                "print('alive')")
        done = subprocess.run([sys.executable, '-c', code], cwd=HERE, capture_output=True, text=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, 'alive'), done.stderr[-400:])


class Words(unittest.TestCase):
    def test_korean_english_and_numbers_are_read(self):
        for text in ('저장하기', '환경 설정', 'Settings', '모두 받기', '1,250'):
            for ink, paper in (((30, 30, 30), (245, 245, 245)), ((255, 255, 255), (40, 90, 180))):
                self.assertEqual(word_reader.name(np.asarray(label(text, ink=ink, paper=paper))), text)

    def test_the_name_of_the_button_where_nothing_is_written(self):
        picture = np.asarray(on_screen(figure(), 'plain')[0])
        self.assertEqual(word_reader.name(picture), '')
        self.assertEqual(word_reader.name(picture, dict(name='새로 고침')), '새로 고침')

    def test_a_long_text_becomes_a_short_name(self):
        with mock.patch.object(word_reader, 'lines', lambda _: [('아주 길게 적힌 안내 문장이 그림에 들어 있을 때', .99, (0, 0, 300, 20))]):
            name = word_reader.name(None)
        self.assertLessEqual(len(name), 24)
        self.assertTrue('아주 길게 적힌 안내 문장이 그림에 들어 있을 때'.startswith(name) and name)

    def test_a_name_another_picture_has_gets_a_number(self):
        self.assertEqual([word_reader.not_taken(n, {'저장', '저장 2'}) for n in ('저장', '열기', '')], ['저장 3', '열기', ''])

    def test_only_the_same_word_is_the_phrase(self):
        self.assertIs(word_reader.says(np.asarray(label('저장하기')), '저장하기'), True)
        self.assertIs(word_reader.says(np.asarray(label('삭제하기')), '저장하기'), False)
        self.assertIsNone(word_reader.says(np.full((30, 80, 3), 200, np.uint8), '저장하기'))


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import App
        cls.app = App()
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.after_cancel(cls.app.poll_job) if getattr(cls.app, 'poll_job', None) else None
        cls.app.destroy()

    def page(self, image, selection=None, roi=(100, 100, 0, 0)):
        from capture_page import CapturePage
        a = self.app
        roi = (*roi[:2], *image.size)
        page = CapturePage(a.page_box, a, image, at=(a.tab_steps, 0), roi=roi, selection=selection)
        a.open_page(page)
        return page

    def wait(self, ready, seconds=25):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not ready():
            self.app.update()
            time.sleep(.01)
        self.assertTrue(ready())

    def test_the_words_become_the_name_and_leaving_loses_nothing(self):
        page = self.page(label('모두 받기'))
        self.wait(lambda: page.draft['name'] == '모두 받기')
        self.assertEqual(page.name_field.var.get(), '모두 받기')
        self.assertTrue(page.leave(away=True))         # the window closes: no question about a name nobody typed
        page.cancel()

    def test_the_window_closes_from_the_picture_page(self):
        # 12-27: with 배경 지우기 chosen, the X only said 적용하거나 취소한 뒤 …
        import capture_page
        page = self.page(label('다시 보기'))
        self.wait(lambda: page.draft['name'] == '다시 보기')
        page.choose('cut')
        self.wait(lambda: page.mask is not None and not page.doing)
        ask = mock.patch.object(capture_page.messagebox, 'askyesnocancel', return_value=None)
        with ask as asked:
            self.assertTrue(page.leave(away=True))       # nothing made by hand: no question
            asked.assert_not_called()
            self.assertFalse(self.app.leave_page())      # another tab: asked, 취소 stays
            asked.assert_called_once()
            page.painted = True
            self.assertFalse(page.leave(away=True))      # rubbed by hand: asked
        steps = len(self.app.tab_steps)
        with mock.patch.object(capture_page.messagebox, 'askyesnocancel', return_value=True):
            self.assertTrue(self.app.leave_page())       # 적용
        self.assertIsNone(self.app.page)
        self.assertEqual(len(self.app.tab_steps), steps + 1)
        page = self.page(label('다시 보기'))
        page.name_field.var.set('내 이름')
        with mock.patch.object(capture_page.messagebox, 'askyesnocancel', return_value=False):
            self.assertTrue(self.app.leave_page())       # 버리기
        self.assertEqual((self.app.page, len(self.app.tab_steps)), (None, steps + 1))

    def test_a_name_typed_meanwhile_stays_until_the_button_is_pressed(self):
        page = self.page(label('모두 받기'))
        page.name_field.var.set('내 이름')
        self.wait(lambda: page.name_button.cget('text') == '글자 읽기' and 'name' not in page.doing)
        self.assertEqual(page.draft['name'], '내 이름')
        page.name_button.invoke()
        self.wait(lambda: page.draft['name'] == '모두 받기')
        page.cancel()

    def test_a_picture_saved_as_text_only_says_so_and_keeps_it_until_a_way_is_chosen(self):
        from capture_page import CHOICES, CapturePage
        a = self.app
        self.assertEqual([key for key, *_ in CHOICES], ['whole', 'cut'])
        page = self.page(label('저장'))
        page.cancel()
        kept = dict(name='저장', mode='text', expected_text='저장')
        for pick, left in ((None, ('text', '저장')), ('whole', (None, None))):
            page = CapturePage(a.page_box, a, label('저장'), at=(a.tab_steps, 0), roi=(0, 0, 9, 9), asset=kept)
            a.open_page(page)
            self.assertIn('예전 ‘글자만’', page.hint.cget('text'))
            if pick:
                page.modes.pick(pick)
                self.assertNotIn('글자만', page.hint.cget('text'))
            entry = dict(kept, data=core.encode_image(page.image))
            page.asset_fields(entry)
            self.assertEqual((entry.get('mode'), entry.get('expected_text')), left)
            page.dropped = True
            page.cancel()

    def test_the_first_page_of_a_new_work_keeps_room_for_the_pictures(self):
        import ui_theme as t
        a = self.app                    # the start page is shown: the area behind it has no height yet (12-25)
        for window, short in ((560, True), (900, False)):
            with mock.patch.object(a.center, 'winfo_height', return_value=1), mock.patch.object(a, 'winfo_height', return_value=t.px(window)):
                page = self.page(label('저장'))
            self.assertEqual(page.short, short)
            page.cancel()

    def test_a_far_too_wide_box_comes_closer_to_the_thing(self):
        image, _, truth = on_screen(figure(), 'plain', margin=90)
        page = self.page(image)
        page.choose('cut')
        self.wait(lambda: page.mask is not None)
        self.assertEqual(masks.problem(page.mask), '')
        self.assertLess(max(page.image.size), 100)
        self.assertEqual(page.mask.size, page.image.size)
        x, y, w, h = page.roi
        self.assertEqual((w, h), page.image.size)
        self.assertLess(abs(x - 187) + abs(y - 187), 20)       # a few pixels of room are kept
        page.cancel()


if __name__ == '__main__':
    unittest.main()
