"""The one comparison before verify leaves out only what verify refuses."""
import unittest
from unittest import mock

import cv2
import numpy as np
from PIL import Image

import recognition
import recognition_verify as V


def scene(seed, *, there=None, shift=0):
    """A desk of like buttons (a busy screen) and one of its own kind."""
    rng = np.random.default_rng(seed)

    def button():
        b = np.full((54, 120, 3), rng.integers(30, 200, 3), np.uint8)
        for _ in range(9):
            x, y, w, h = rng.integers(4, 100), rng.integers(3, 40), rng.integers(8, 50), rng.integers(6, 22)
            b[y:y+h, x:x+w] = rng.integers(0, 255, 3)
        return b
    target, screen = button(), np.full((840, 1120, 3), 238, np.uint8)
    for y in range(8, 780, 66):
        for x in range(8, 990, 132):
            screen[y:y+54, x:x+120] = button()
    if there is not None:
        size = (round(120*there), round(54*there))
        screen[331:331+size[1], 401:401+size[0]] = np.clip(cv2.resize(target, size, interpolation=cv2.INTER_AREA).astype(int)+shift, 0, 255)
    return Image.fromarray(screen), target


class HopefulTests(unittest.TestCase):
    def both(self, frame, target, **options):
        """(result, verify calls) with the filter and without it."""
        out = []
        for few in (V.FEW, 10**9):
            with mock.patch.object(V, 'FEW', few), mock.patch.object(recognition, 'verify', side_effect=V.verify) as calls:
                r = recognition.match(frame, Image.fromarray(target), .9, (1., .8, 1.25, 1.5), budget=256, **options)
                out.append((r, calls.call_count))
        return out

    def test_same_answer_with_far_fewer_places(self):
        saved = 0
        for seed, there, shift in ((1, None, 0), (2, None, 0), (3, 1., 0), (4, 1., 12), (5, 1.25, 0), (6, .8, 0), (7, 1.1, 5)):
            (new, few), (old, many) = self.both(*scene(seed, there=there, shift=shift))
            self.assertEqual(new, old, (seed, there))
            self.assertLessEqual(few, many)
            saved += many-few
        self.assertGreater(saved, 1000)

    def test_never_drops_a_place_verify_would_look_at_further(self):
        for seed in range(4):
            frame, target = scene(seed, there=1.03)
            screen, gray = recognition._screen(frame), cv2.cvtColor(target, cv2.COLOR_RGB2GRAY)
            for stride in (2, 4):
                every = [(x, y) for y in range(0, 840//stride, 7) for x in range(0, 1120//stride, 5)]
                kept = set(V.hopeful(screen, gray, every, stride, .9))
                r = stride+2
                for x, y in set(every)-kept:
                    a, b = max(0, x*stride-r), max(0, y*stride-r)
                    part = screen.gray[b:y*stride+54+r, a:x*stride+120+r]
                    if part.shape[0] >= 54 and part.shape[1] >= 120:
                        self.assertLess(float(V.response(part, gray).max()), V.lowest(.9), (seed, stride, x, y))

    def test_few_places_or_a_plain_picture_are_left_alone(self):
        frame, target = scene(1)
        screen, gray = recognition._screen(frame), cv2.cvtColor(target, cv2.COLOR_RGB2GRAY)
        places = [(5, 5)]*10
        self.assertIs(V.hopeful(screen, gray, places, 2, .9), places)
        places = [(5, 5)]*100
        self.assertIs(V.hopeful(screen, np.full((54, 120), 90, np.uint8), places, 2, .9), places)
        self.assertIs(V.hopeful(screen, gray, places, 1, .9), places)


if __name__ == '__main__':
    unittest.main()
