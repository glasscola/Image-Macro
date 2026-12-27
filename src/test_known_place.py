"""A place that shows the picture in another state is remembered and looked at
again quickly; the picture itself is never missed because of it."""
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import known_place as K
import recognition as R
from recognition_large import search as whole
from test_another_state import GREEN, ring

SIZE = 300
RECT = (0, 0, 1000, 700)


def screen(percent, at=(300, 200), size=(700, 1000), others=()):
    im = np.full((*size, 3), GREEN, np.uint8)
    for p, (x, y) in (((percent, at),) if percent is not None else ()) + tuple(others):
        im[y:y + SIZE, x:x + SIZE] = ring(p)
    return im


def cut(percent):
    pixels = ring(percent)
    return R.Model(Image.fromarray(pixels), mask=Image.fromarray(np.uint8(np.abs(pixels.astype(int) - GREEN).max(axis=2) > 60) * 255))


class Known(unittest.TestCase):
    def setUp(self):
        K._FOUND.clear()

    def look(self, model, pixels, regions=(RECT,)):
        """(found box or None, whether the whole screen was searched)"""
        with mock.patch('recognition_large.search', side_effect=whole) as searched:
            found = R.search_regions(Image.fromarray(pixels), model, [dict(rect=r, dpi=96, device=str(i)) for i, r in enumerate(regions)],
                                     (0, 0), R.DEFAULT_SCALES, 96, .9, (.5, .5), budget=1, quick=True, fast=True)
        return (found['box'] if found['found'] else None), searched.called

    def models(self, percent):
        return ('as it is', R.Model(Image.fromarray(ring(percent)))), ('cut out', cut(percent))

    def test_counting_up_is_quick_and_the_right_one_is_found(self):
        for name, model in self.models(50):
            with self.subTest(name):
                self.assertIsNone(self.look(model, screen(46))[0])
                for p in (47, 48, 49):
                    self.assertEqual(self.look(model, screen(p)), (None, False), p)
                box, _ = self.look(model, screen(50))
                self.assertIsNotNone(box)
                self.assertLessEqual(max(abs(box[0] - 300), abs(box[1] - 200)), 3)

    def test_it_is_found_when_it_comes_up_somewhere_else(self):
        for name, model in self.models(50):
            with self.subTest(name):
                self.look(model, screen(46, at=(20, 200)))
                box, searched = self.look(model, screen(47, at=(20, 200), others=[(50, (600, 300))]))
                self.assertTrue(searched)
                self.assertIsNotNone(box)
                self.assertLessEqual(max(abs(box[0] - 600), abs(box[1] - 300)), 3)

    def test_a_place_some_pixels_off_does_not_hide_the_picture(self):
        for name, model in self.models(50):
            with self.subTest(name):
                self.look(model, screen(46))
                (area, (before, places)), = model.__dict__['_known_places'].items()
                self.assertEqual(len(places), 1)
                model.__dict__['_known_places'][area] = before, [(380, 140)]
                self.assertIsNotNone(self.look(model, screen(50))[0])

    def test_where_the_last_picture_was_found_is_looked_at_first(self):
        first, model = R.Model(Image.fromarray(ring(0))), cut(75)
        self.assertIsNotNone(self.look(first, screen(0))[0])
        self.assertIsNone(self.look(model, screen(3))[0])
        self.assertEqual(self.look(model, screen(5)), (None, False))
        self.assertIsNotNone(self.look(model, screen(75))[0])

    def test_two_monitors_each_keep_their_own(self):
        both = [(0, 0, 500, 700), (500, 0, 500, 700)]
        for name, model in self.models(50):
            with self.subTest(name):
                self.look(model, screen(46, at=(100, 200)), both)
                box, _ = self.look(model, screen(47, at=(100, 200), others=[(50, (600, 200))]), both)
                self.assertEqual(tuple(box or ())[:2], (600, 200))

    def test_another_screen_size_or_nothing_there_means_the_whole_look(self):
        model = R.Model(Image.fromarray(ring(50)))
        self.look(model, screen(None))
        self.assertTrue(self.look(model, screen(None))[1])
        self.look(model, screen(46))
        self.assertTrue(self.look(model, screen(46, size=(720, 1000)), [(0, 0, 1000, 720)])[1])


if __name__ == '__main__':
    unittest.main()
