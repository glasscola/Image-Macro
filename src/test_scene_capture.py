"""Scene auto-capture engine: synthetic frames and a temporary folder only
(no screen capture, no input). Time is passed in explicitly (t argument)."""
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

import scene_capture as sc

O = (0, 0)
DT = .1
RECT_A = [20, 20, 60, 60]
AREAS = [dict(id='A', rect=RECT_A)]


def blank(v=0, h=300, w=400):
    return np.full((h, w, 3), v, np.uint8)


def painted():
    f = blank()
    x, y, w, h = RECT_A
    f[y:y + h, x:x + w] = 255
    return f


def noise(seed=1, h=120, w=160):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


def load(path):
    with Image.open(path) as im:
        return np.asarray(im.convert('RGB')).copy()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.caps = []

    def tearDown(self):
        for c in self.caps:
            c.close(5)
        self._tmp.cleanup()

    def cap(self, **kw):
        kw.setdefault('folder', self.dir)
        c = sc.SceneCapture(kw.pop('name', 'scene'), **kw)
        self.caps.append(c)
        return c

    def feed(self, cap, frame_at, steps, start=0, markers=lambda i: True, origin=O):
        """Run reads start..start+steps-1 at t = i * DT; returns [(i, result)]."""
        out = []
        for i in range(start, start + steps):
            out.append((i, cap.update(frame_at(i), origin, round(i * DT, 6), markers(i))))
        return out

    def files(self, folder=None):
        folder = folder or self.dir
        return sorted(n for n in os.listdir(folder) if not n.endswith('.tmp'))


class Conditions(Base):
    def test_saves_once_when_marker_change_and_stable(self):
        c = self.cap(areas=AREAS)
        out = self.feed(c, lambda i: painted() if i >= 10 else blank(), 40)
        saves = [i for i, r in out if r['state'] == 'saved']
        self.assertEqual(saves, [16])        # changed at 1.0, still from 1.1, +0.5 s
        self.assertEqual(out[12][1]['state'], 'settling')
        self.assertEqual(out[5][1]['state'], 'waiting')
        self.assertTrue(c.close(5))
        self.assertEqual(c.saved, 1)
        self.assertEqual(len(self.files()), 1)
        self.assertEqual(c.last_path, out[16][1]['path'])

    def test_marker_missing_blocks_save(self):
        c = self.cap(areas=AREAS)
        out = self.feed(c, lambda i: painted() if i >= 10 else blank(), 40, markers=lambda i: False)
        self.assertFalse(any(r['state'] == 'saved' for _, r in out))
        self.assertIn('함께 보여야 할 이미지', out[30][1]['reason'])

    def test_saved_file_is_exact_frame(self):
        f = noise(3)
        c = self.cap()
        out = self.feed(c, lambda i: f, 10)
        saves = [i for i, r in out if r['state'] == 'saved']
        self.assertEqual(saves, [6])         # first read has nothing to compare with
        self.assertTrue(c.close(5))
        np.testing.assert_array_equal(load(c.last_path), f)

    def test_pil_frame_is_saved_exactly(self):
        f = noise(4)
        img = Image.fromarray(f)
        c = self.cap(stable=0)
        r = c.update(img, O, 0.)
        self.assertEqual(r['state'], 'saved')
        self.assertTrue(c.close(5))
        np.testing.assert_array_equal(load(r['path']), f)

    def test_short_flicker_does_not_save(self):
        c = self.cap(areas=AREAS)
        # the change is on screen for 0.3 s out of every 0.6 s
        out = self.feed(c, lambda i: painted() if i >= 10 and (i - 10) % 6 < 3 else blank(), 60)
        self.assertFalse(any(r['state'] == 'saved' for _, r in out))
        self.assertTrue(c.close(5))
        self.assertEqual(self.files(), [])

    def test_moving_picture_never_stable(self):
        a, b = noise(5), noise(6)
        c = self.cap()
        out = self.feed(c, lambda i: a if i % 2 else b, 30)
        self.assertFalse(any(r['state'] == 'saved' for _, r in out))
        self.assertEqual(out[20][1]['state'], 'settling')

    def test_a_slowly_growing_bar_is_not_still(self):
        """12-26: with a bar of a chart growing by 5 px a read the picture was saved before the bar had its height."""
        def chart(height, tone=0, wide=90):
            f = blank(255, 400, 690)
            f[400 - height:, 300:300 + wide] = tone
            return f
        for step, tone, wide in ((5, 0, 90), (1, 0, 90), (5, 235, 90), (1, 0, 6)):
            with self.subTest(step=step, tone=tone, wide=wide):
                c = self.cap()
                out = self.feed(c, lambda i: chart(min(40 + i * step, 40 + 30 * step), tone, wide), 60)
                self.assertEqual([i for i, r in out if r['state'] == 'saved'], [36])      # full at 30, still from 31, + 0.5 s
                self.assertTrue(c.close(5))
                np.testing.assert_array_equal(load(c.last_path), chart(40 + 30 * step, tone, wide))

    def test_a_caret_or_a_turning_wheel_does_not_hold_the_save(self):
        def page(state):
            f = blank(255)
            if state:
                f[100:130, 40 + 10 * state:42 + 10 * state] = 0
            return f
        for states, every in ((2, 5), (2, 3), (8, 1)):       # a caret; a fast one; a wheel of eight pictures
            with self.subTest(states=states, every=every):
                c = self.cap()
                out = self.feed(c, lambda i: page(i // every % states), 40)
                saves = [i for i, r in out if r['state'] == 'saved']
                self.assertEqual(len(saves), 1)
                self.assertLess(saves[0], 15)

    def test_unknown_markers_never_save(self):
        f = noise(7)
        c = self.cap()
        out = self.feed(c, lambda i: f, 30, markers=lambda i: None)
        self.assertTrue(all(r['state'] == 'unknown' for _, r in out))

        def broken(frame):
            raise RuntimeError('search failed')
        r = c.update(f, O, 3.5, broken)
        self.assertEqual(r['state'], 'unknown')
        self.assertTrue(c.close(5))
        self.assertEqual(c.saved, 0)


class Rounds(Base):
    def test_not_saved_again_until_rearm(self):
        c = self.cap(areas=AREAS)
        # on 1.0-3.9, off 4.0-4.9 (longer than 0.3 s), on again from 5.0
        out = self.feed(c, lambda i: painted() if 10 <= i < 40 or i >= 50 else blank(), 80)
        self.assertEqual([i for i, r in out if r['state'] == 'saved'], [16, 56])
        self.assertIn('이미 저장함', out[30][1]['reason'])

    def test_short_break_does_not_rearm(self):
        c = self.cap(areas=AREAS)
        # off only 0.2 s (4.0, 4.1) - less than rearm 0.3 s
        out = self.feed(c, lambda i: painted() if 10 <= i < 40 or i >= 42 else blank(), 80)
        self.assertEqual([i for i, r in out if r['state'] == 'saved'], [16])

    def test_unknown_does_not_rearm(self):
        f = noise(8)
        c = self.cap()
        marks = lambda i: None if 10 <= i < 25 else True
        out = self.feed(c, lambda i: f, 40, markers=marks)
        self.assertEqual([i for i, r in out if r['state'] == 'saved'], [6])
        marks2 = lambda i: False if i < 45 else True        # 0.5 s definite False
        out = self.feed(c, lambda i: f, 20, start=40, markers=marks2)
        self.assertEqual([i for i, r in out if r['state'] == 'saved'], [50])

    def test_new_round_rearms(self):
        f = noise(9)
        c = self.cap()
        out = self.feed(c, lambda i: f, 20)
        self.assertEqual([i for i, r in out if r['state'] == 'saved'], [6])
        c.new_round()
        out = self.feed(c, lambda i: f, 20, start=20)
        self.assertEqual([i for i, r in out if r['state'] == 'saved'], [25])
        self.assertTrue(c.close(5))
        self.assertEqual(c.saved, 2)
        self.assertEqual(len(self.files()), 2)

    def test_max_saves(self):
        c = self.cap(stable=0, max_saves=2)
        states = []
        for k in range(5):
            c.new_round()
            states.append(c.update(blank(k), O, k * DT)['state'])
        self.assertEqual(states, ['saved', 'saved', 'done', 'done', 'done'])
        self.assertTrue(c.close(5))
        self.assertEqual(len(self.files()), 2)
        self.assertEqual(c.update(blank(), O, 9.)['state'], 'done')


class Writing(Base):
    def test_queue_full_drops_without_blocking(self):
        c = self.cap(stable=0, queue_limit=1)
        started, release = threading.Event(), threading.Event()
        original = c._write_file

        def slow(path, data):
            started.set()
            release.wait(10)
            original(path, data)
        c._write_file = slow
        self.assertEqual(c.update(blank(1), O, 0.)['state'], 'saved')
        self.assertTrue(started.wait(5))          # the worker holds item 1, queue empty
        c.new_round()
        self.assertEqual(c.update(blank(2), O, .1)['state'], 'saved')     # fills the queue
        c.new_round()
        t0 = time.perf_counter()
        r = c.update(blank(3), O, .2)
        self.assertLess(time.perf_counter() - t0, .5)
        self.assertEqual(r['state'], 'waiting')
        self.assertIsNone(r['path'])
        self.assertEqual(c.dropped, 1)
        release.set()
        self.assertTrue(c.close(5))
        self.assertEqual(c.saved, 2)
        self.assertEqual(len(self.files()), 2)

    def test_name_collision_gets_suffix(self):
        keep = os.path.join(self.dir, 'same.png')
        with open(keep, 'wb') as fh:
            fh.write(b'keep')
        c = self.cap(stable=0, pattern='same')
        paths = []
        for k in range(2):
            c.new_round()
            paths.append(c.update(blank(k + 1), O, k * DT)['path'])
        self.assertTrue(c.close(5))
        self.assertEqual([os.path.basename(p) for p in paths], ['same_2.png', 'same_3.png'])
        with open(keep, 'rb') as fh:
            self.assertEqual(fh.read(), b'keep')
        self.assertEqual(self.files(), ['same.png', 'same_2.png', 'same_3.png'])

    def test_name_tokens_and_sanitizing(self):
        c = self.cap(stable=0, name='a/b:c*?', pattern='{name}-{n}', wall=lambda: 0.)
        p = c.update(blank(), O, 0.)['path']
        self.assertEqual(os.path.dirname(p), self.dir)
        self.assertEqual(os.path.basename(p), 'a_b_c__-0001.png')
        self.assertEqual(sc.safe_stem('CON'), '_CON')
        self.assertEqual(sc.safe_stem(' .. '), 'capture')
        stem = sc.render_name(sc.DEFAULT_PATTERN, 'x', 7, time.mktime((2026, 12, 21, 9, 8, 7, 0, 0, -1)))
        self.assertEqual(stem, 'x_20261221_090807_0007')

    def test_formats_load_back(self):
        f = np.zeros((30, 40, 3), np.uint8)
        f[..., 0] = np.arange(40, dtype=np.uint8)[None, :] * 6
        f[..., 1] = np.arange(30, dtype=np.uint8)[:, None] * 8
        for fmt in ('png', 'jpg', 'webp'):
            with self.subTest(fmt=fmt):
                if fmt == 'webp' and not sc.webp_supported():
                    self.skipTest('webp not supported')
                folder = os.path.join(self.dir, fmt)
                c = self.cap(stable=0, fmt=fmt, folder=folder)
                p = c.update(f, O, 0.)['path']
                self.assertTrue(c.close(5))
                self.assertTrue(p.endswith('.' + fmt))
                with Image.open(p) as im:
                    self.assertEqual(im.size, (40, 30))
                got = load(p)
                if fmt == 'png':
                    np.testing.assert_array_equal(got, f)
                else:
                    self.assertLess(float(np.abs(got.astype(int) - f).mean()), 10)
        with self.assertRaises(ValueError):
            sc.SceneCapture('x', folder=self.dir, fmt='bmp')

    def test_region_crop(self):
        f = noise(10, 100, 200)
        c = self.cap(stable=0, region=[10, 20, 50, 30])
        p1 = c.update(f, O, 0.)['path']
        c2 = self.cap(stable=0, region=[110, 25, 50, 30], folder=os.path.join(self.dir, 'o'))
        p2 = c2.update(f, (100, 5), 0.)['path']
        self.assertTrue(c.close(5) and c2.close(5))
        for p in (p1, p2):
            got = load(p)
            self.assertEqual(got.shape, (30, 50, 3))
            np.testing.assert_array_equal(got, f[20:50, 10:60])
        c3 = self.cap(stable=0, region=[190, 0, 50, 30])
        self.assertEqual(c3.update(f, O, 0.)['state'], 'unknown')

    def test_low_disk_refused(self):
        c = self.cap(stable=0)
        low = SimpleNamespace(total=10 ** 12, used=10 ** 12, free=100 * 1024 * 1024)
        with mock.patch.object(sc.shutil, 'disk_usage', lambda p: low):
            r = c.update(blank(), O, 0.)
        self.assertNotEqual(r['state'], 'saved')
        self.assertIn('디스크', r['reason'])
        self.assertTrue(any('디스크' in e for e in c.errors))
        self.assertEqual(self.files(), [])
        r = c.update(blank(), O, .1)            # space is back: still armed, saves now
        self.assertEqual(r['state'], 'saved')
        self.assertTrue(c.close(5))
        self.assertEqual(c.saved, 1)

    def test_folder_from_environment(self):
        with mock.patch.dict(os.environ, {'IMAGEMACRO_CAPTURE_DIR': self.dir}):
            self.assertEqual(sc.default_folder(), self.dir)
            c = self.cap(folder=None)
            self.assertEqual(c.folder, self.dir)
        with mock.patch.dict(os.environ, {'IMAGEMACRO_CAPTURE_DIR': '', 'LOCALAPPDATA': r'C:\LA'}):
            self.assertEqual(sc.default_folder(), os.path.join(r'C:\LA', 'ImageMacro', 'captures'))

    def test_bad_arguments(self):
        for kw in (dict(stable=-1), dict(rearm='x'), dict(queue_limit=0), dict(max_saves=-1),
                   dict(region=[0, 0, 0, 5])):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                sc.SceneCapture('x', folder=self.dir, **kw)


if __name__ == '__main__':
    unittest.main()
