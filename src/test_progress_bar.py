"""A loading bar with its percentage above it (video of 12-26): the same
percentage a moment later is the picture, another percentage is not, and the
number belongs to the cut-out."""
import unittest
import unittest.mock

import cv2
import numpy as np
from PIL import Image

import masks
from as_captured import as_captured
import recognition as R
from recognition_text import other_glyph
from screen_image import ScreenImage

GREEN, WHITE = (0, 205, 0), (255, 255, 255)
AT = (150, 120)
SIZE = (1480, 230)


def bar(text, fill, spot=0):
    """fill: how far the bar is filled, in pixels. spot: a pale pixel or two, as a video leaves them."""
    im = np.full((230, 1480, 3), GREEN, np.uint8)
    cv2.rectangle(im, (30, 95), (1450, 215), WHITE, 13)
    if fill:
        cv2.rectangle(im, (54, 119), (54 + fill, 191), WHITE, -1)
    cv2.putText(im, text, (90, 62), cv2.FONT_HERSHEY_DUPLEX, 1.7, WHITE, 5, cv2.LINE_AA)
    if spot:
        im = np.clip(im.astype(int) + np.random.default_rng(spot).integers(-2, 3, im.shape), 0, 255).astype(np.uint8)
    return im


def on_screen(im):
    page = np.full((560, 1800, 3), GREEN, np.uint8)
    page[AT[1]:AT[1] + im.shape[0], AT[0]:AT[0] + im.shape[1]] = im
    return page


def look(im, model):
    page = on_screen(im)
    region = dict(rect=(0, 0, page.shape[1], page.shape[0]), dpi=96, device='x')
    return R.search_regions(ScreenImage(page), model, [region], (0, 0), R.DEFAULT_SCALES, 96, .9, (.5, .5), budget=1)


def cut_out(im):
    return np.uint8(np.abs(im.astype(int) - GREEN).max(axis=2) > 60) * 255


class Bar(unittest.TestCase):
    def test_the_fill_goes_on_a_little_within_the_same_percentage(self):
        model = R.Model(Image.fromarray(bar('25%', 340)))
        for moved in (-9, -5, -2, 0, 2, 5, 9):
            with self.subTest(moved=moved):
                result = look(bar('25%', 340 + moved, spot=7), model)
                self.assertEqual(result['status'], 'found', result)

    def test_another_percentage_is_refused(self):
        for text, fill, shown, now in (('25%', 340, '24%', 336), ('25%', 340, '26%', 344), ('0%', 0, '6%', 60), ('0%', 0, '8%', 0),
                                       ('50%', 680, '60%', 684)):
            for cut in (False, True):
                with self.subTest(picture=text, shown=shown, cut=cut):
                    mine = bar(text, fill)
                    model = R.Model(Image.fromarray(mine), mask=cut_out(mine) if cut else None)
                    self.assertNotEqual(look(bar(shown, now, spot=3), model)['status'], 'found')

    def test_a_cut_out_bar_is_found_in_frames_drawn_a_little_differently(self):
        mine = bar('0%', 0)
        model = R.Model(Image.fromarray(mine), mask=cut_out(mine))
        for spot in range(1, 9):
            with self.subTest(spot=spot):
                self.assertEqual(look(bar('0%', 0, spot=spot), model)['status'], 'found')

    def test_the_bar_shown_smaller_or_larger(self):
        """12-26: at 67 % the cut-out was held for its letters, at 150 % too, and the empty bar was not found."""
        for text, fill in (('25%', 340), ('0%', 0)):
            mine = bar(text, fill)
            for cut in (False, True):
                model = R.Model(Image.fromarray(mine), mask=cut_out(mine) if cut else None)
                for by in (2 / 3, 1.25, 1.5):
                    size = round(1480 * by), round(230 * by)
                    for shown, same in ((mine, True), (bar('26%', 354), False)):
                        with self.subTest(text=text, cut=cut, by=by, same=same):
                            seen = cv2.resize(shown, size, interpolation=cv2.INTER_AREA if by < 1 else cv2.INTER_LINEAR)
                            page = np.full((620, 2300, 3), GREEN, np.uint8)
                            page[120:120 + size[1], 30:30 + size[0]] = seen
                            region = dict(rect=(0, 0, 2300, 620), dpi=96, device='x')
                            result = R.search_regions(ScreenImage(page), model, [region], (0, 0), R.DEFAULT_SCALES, 96, .9, (.5, .5), budget=4)
                            self.assertEqual(result['status'] == 'found', same, result)

    def test_a_stroke_that_came_is_still_another_letter(self):
        mine = bar('25%', 340)
        for x, y, w, h in ((400, 20, 5, 50), (99, 30, 5, 30), (700, 140, 6, 40)):
            with self.subTest(at=(x, y)):
                seen = mine.copy()
                place = seen[y:y + h, x:x + w]
                place[:] = np.where(place[..., :1] > 128, np.uint8(GREEN), np.uint8(WHITE))
                self.assertTrue(other_glyph(on_screen(seen), R.Model(Image.fromarray(mine)), (*AT, *SIZE)))


class AsCaptured(unittest.TestCase):
    """The same place pixel by pixel is proven in a few ms; anything else is left to the full comparison."""

    def proven(self, seen, mine, cut=False):
        return as_captured(on_screen(seen), R.Model(Image.fromarray(mine), mask=cut_out(mine) if cut else None), (*AT, *SIZE))

    def test_what_a_video_changes_is_allowed(self):
        mine = bar('25%', 340)
        for cut in (False, True):
            for seen in (mine, bar('25%', 340, spot=4), bar('25%', 345, spot=5)):
                self.assertTrue(self.proven(seen, mine, cut))

    def test_anything_else_is_not(self):
        mine = bar('25%', 340)
        extra = mine.copy()
        extra[30:60, 700:704] = WHITE           # a stroke on the page beside the letters
        pale = np.uint8(mine * .8)
        for cut in (False, True):
            for name, seen in (('26', bar('26%', 344)), ('24', bar('24%', 336)), ('fill', bar('25%', 380)), ('extra', extra), ('pale', pale)):
                with self.subTest(seen=name, cut=cut):
                    self.assertFalse(self.proven(seen, mine, cut))

    def test_a_lamp_of_another_colour_with_the_same_gray_is_not(self):
        def panel(lamp):
            im = np.full((120, 240, 3), 255, np.uint8)
            cv2.putText(im, 'MODE', (70, 70), cv2.FONT_HERSHEY_DUPLEX, 1.2, (30, 30, 30), 2, cv2.LINE_AA)
            cv2.rectangle(im, (18, 47), (43, 72), lamp, -1)
            return im
        model = R.Model(Image.fromarray(panel((200, 60, 60))))
        self.assertTrue(as_captured(panel((200, 60, 60)), model, (0, 0, 240, 120)))
        self.assertFalse(as_captured(panel((20, 145, 95)), model, (0, 0, 240, 120)))

    def test_a_column_a_little_higher_is_not(self):
        def chart(first):
            im = np.full((400, 1400, 3), 255, np.uint8)
            cv2.rectangle(im, (60, 351), (1340, 353), (60, 60, 60), -1)
            for n, high in enumerate((first, 180, 140, 220, 160)):
                cv2.rectangle(im, (100 + 240 * n, 350 - high), (160 + 240 * n, 349), (66, 133, 244), -1)
            return im
        model = R.Model(Image.fromarray(chart(100)))
        for first in (108, 112, 114):
            self.assertFalse(as_captured(chart(first), model, (0, 0, 1400, 400)), first)

    def test_the_next_look_at_a_known_place_finds_it_there(self):
        import known_place
        mine = bar('25%', 340)
        for cut in (False, True):
            known_place._FOUND.clear()
            model = R.Model(Image.fromarray(mine), mask=cut_out(mine) if cut else None)
            region = dict(rect=(0, 0, 1800, 560), dpi=96, device='x')

            def quick(im):
                return R.search_regions(ScreenImage(on_screen(im)), model, [region], (0, 0), R.DEFAULT_SCALES, 96, .9, (.5, .5), budget=1, quick=True)
            for text, fill in (('23%', 320), ('24%', 332)):
                self.assertFalse(quick(bar(text, fill))['found'])
            self.assertTrue(known_place.known(model, [((0, 0, 1800, 560), (0, 0))]))
            with unittest.mock.patch.object(R, 'large_search', side_effect=AssertionError('the whole look')):
                found = quick(bar('25%', 341, spot=2))
            self.assertEqual((found['found'], tuple(found['box'])), (True, (*AT, *SIZE)))
            self.assertFalse(quick(bar('26%', 350))['found'])


class CutOut(unittest.TestCase):
    def kept(self, im, shape):
        return masks._without_plain_ground(Image.fromarray(im), (Image.fromarray(on_screen(im)), AT), shape)

    def test_the_number_above_belongs_to_the_bar(self):
        im = bar('50%', 680)
        shape = cut_out(im) > 0
        shape[:80] = False                      # the number was left out
        self.assertGreater(self.kept(im, shape)[:80].sum(), .9 * (cut_out(im)[:80] > 0).sum())

    def test_another_colour_and_a_shadow_do_not(self):
        im = bar('50%', 680)
        cv2.circle(im, (1200, 45), 25, (30, 30, 200), -1)
        im[222:226, 40:1440] = (0, 150, 0)
        shape = cut_out(im) > 0
        shape[:80] = shape[222:] = False
        got = self.kept(im, shape)
        self.assertFalse(got[20:70, 1175:1225].any())
        self.assertFalse(got[223:225].any())


if __name__ == '__main__':
    unittest.main()
