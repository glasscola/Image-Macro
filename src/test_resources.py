"""Resource lifetime checks (12-22, T84).

A screen's direction maps are built once however many search threads share
the screen; the frame hub lets go of its screens when a run ends; caches keyed
by a model never hand a new model the result of an old one.
"""
import threading
import unittest
from unittest import mock

import numpy as np

import recognition_search
from recognition_features import Screen


def busy_screen(seed=3, size=(600, 800)):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 255, (*size, 3), dtype=np.uint8)


class ScreenMapsOnce(unittest.TestCase):
    def test_six_threads_on_one_screen_build_its_maps_once(self):
        screen = Screen(busy_screen())
        needle = busy_screen(4, (40, 60))
        real = recognition_search.cv2.cartToPolar
        built = []
        start = threading.Barrier(6)

        def counted(*a, **kw):
            if a[0].shape[:2] == screen.gray.shape:     # the screen's maps, not the needle's
                built.append(1)
            return real(*a, **kw)

        def search():
            start.wait()
            recognition_search.orientation_candidates(screen, needle, lambda: None)
        with mock.patch.object(recognition_search.cv2, 'cartToPolar', side_effect=counted):
            threads = [threading.Thread(target=search) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertEqual(len(built), 1)
        self.assertEqual(len(screen.maps), 8)

    def test_a_search_stopped_while_building_leaves_the_maps_to_the_next_one(self):
        screen = Screen(busy_screen())
        needle = busy_screen(4, (40, 60))

        class Stop(Exception):
            pass

        def stop():
            raise Stop()
        with self.assertRaises(Stop):
            recognition_search.orientation_candidates(screen, needle, stop)
        self.assertIsNone(screen.maps)
        self.assertFalse(screen.maps_lock.locked())
        recognition_search.orientation_candidates(screen, needle, lambda: None)
        self.assertEqual(len(screen.maps), 8)


class ModelsGoWithTheirRun(unittest.TestCase):
    def test_a_model_is_freed_without_the_collector_after_its_variants_were_made(self):
        import gc
        import weakref
        from PIL import Image
        from recognition_features import Model
        import recognition_pose
        model = Model(Image.fromarray(busy_screen(5, (30, 40))))
        model.variant(20, 15)
        model.anchor_variant(22, 16, Image.Resampling.BILINEAR)
        recognition_pose.lanczos_pixels(model, 18, 14)
        ref = weakref.ref(model)
        gc.collect()
        gc.disable()
        try:
            del model
            self.assertIsNone(ref())
        finally:
            gc.enable()

    def test_a_label_read_for_one_model_is_never_given_to_another(self):
        from PIL import Image
        from recognition_features import Model
        import recognition_label
        read = []

        def fake_read(pixels, size=48):
            read.append(1)
            return f'label{len(read)}'
        with mock.patch.object(recognition_label, 'read', side_effect=fake_read):
            a = Model(Image.fromarray(busy_screen(6, (30, 40))))
            first = recognition_label.template_label(a, 40, 30)
            self.assertEqual(recognition_label.template_label(a, 40, 30), first)   # kept for a
            b = Model(Image.fromarray(busy_screen(7, (30, 40))))
            self.assertNotEqual(recognition_label.template_label(b, 40, 30), first)
        self.assertEqual(len(read), 2)


class RecoveryInOrder(unittest.TestCase):
    def test_a_copy_asked_for_before_a_clear_is_dropped(self):
        import tempfile
        from pathlib import Path
        import autosave
        import core
        folder = Path(tempfile.mkdtemp())
        original = folder / 'work.imacro.json'
        core.save(core.project(), original)
        r = autosave.Recovery(folder / 'recovery', session='s1')
        ticket = r.ticket(original)
        r.clear(original)                         # the user saved meanwhile
        self.assertIsNone(r.write(core.project(), original, ticket=ticket, owned=True))
        self.assertEqual(r.last_error, '')
        self.assertEqual(list((folder / 'recovery').rglob('*.imacro.json')), [])
        self.assertIsNotNone(r.write(core.project(), original, ticket=r.ticket(original)))


class ScreensLetGo(unittest.TestCase):
    """2026-12-23 (memory): one screen read is kept once, and not after it is done."""

    def test_an_abandoned_search_lets_its_screen_go_at_once(self):
        # GaveWay (a newer screen came) left the future, the exception and the
        # search's own screen in a reference cycle: 27 images and 19
        # preparations stayed until Python's full collection.
        import gc
        import weakref
        from concurrent.futures import ThreadPoolExecutor
        import core
        from watch_board import BoardRunner, GaveWay, Target
        for error in (GaveWay, core.Halt, core.CaptureError):
            with self.subTest(error=error.__name__):
                refs = []

                def search():
                    screen = Screen(busy_screen())
                    refs.append(weakref.ref(screen))
                    raise error()
                board = BoardRunner.__new__(BoardRunner)
                target = Target(dict(core.step('find'), name='a', image='i'), 0)
                board.targets = [target]
                board.stats = dict(stopped=0, gave_way=0)
                gc.collect()
                gc.disable()
                try:
                    with ThreadPoolExecutor(1) as pool:
                        target.future = pool.submit(search)
                    board.collect(0.)
                    self.assertTrue(target.needs)
                    self.assertIsNone(refs[0]())
                finally:
                    gc.enable()

    def search(self, regions, size=(400, 300), **options):
        from PIL import Image
        import recognition
        frame = Image.fromarray(busy_screen(5, (size[1], size[0])))
        needle = Image.fromarray(busy_screen(6, (30, 40)))
        cache = {}
        with recognition.shared_frames(cache):
            recognition.search_regions(frame, needle, regions, (0, 0), recognition.DEFAULT_SCALES, 96, .9,
                                       (.5, .5), **options)
        return frame, cache

    def test_a_whole_screen_search_prepares_the_screen_once(self):
        # The area is the whole read: no second image, array or preparation.
        regions = [dict(rect=(0, 0, 400, 300), dpi=96, device='m')]
        for options in (dict(quick=True, fast=True), dict(fast=True, budget=2)):
            with self.subTest(**options):
                frame, cache = self.search(regions, **options)
                screens = {id(v[1]) for v in cache.values() if isinstance(v, tuple) and isinstance(v[1], Screen)}
                self.assertLessEqual(len(screens), 1)
                images = {id(v[1]) for k, v in cache.items() if k[0] == 'crop'}
                self.assertLessEqual(images, {id(frame)})

    def test_nodes_under_one_run_scope_share_its_part_of_the_screen(self):
        # 12-24: a copy, an array and maps of the scope per search
        from PIL import Image
        from recognition import shared_frames, shared_part, shared_pixels
        frame, cache = Image.new('RGB', (300, 200), 'white'), {}
        frame.putpixel((60, 50), (9, 8, 7))
        with shared_frames(cache):
            self.assertIs(shared_part(frame, (0, 0, 300, 200)), frame)
            one, two = shared_part(frame, (50, 40, 150, 140)), shared_part(frame, (50, 40, 150, 140))
            self.assertIs(one, two)
            self.assertIs(shared_pixels(one), shared_pixels(two))
            self.assertIsNot(one, shared_part(frame, (50, 40, 150, 141)))
            self.assertTrue(np.array_equal(shared_pixels(one), np.asarray(frame)[40:140, 50:150]))
        self.assertEqual(shared_part(frame, (50, 40, 150, 140)).tobytes(), one.tobytes())

    def test_a_part_shares_the_pixels_of_its_screen(self):
        regions = [dict(rect=(50, 40, 300, 200), dpi=96, device='m')]
        frame, cache = self.search(regions, fast=True, budget=2)
        whole = cache[('rgb', id(frame))][1]
        parts = [v for k, v in cache.items() if k[0] == 'rgb' and v[0] is not frame]
        self.assertTrue(parts)
        for image, pixels in parts:
            self.assertTrue(np.shares_memory(pixels, whole))
            np.testing.assert_array_equal(pixels, np.asarray(image))
        screens = {id(v[1]) for v in cache.values() if isinstance(v, tuple) and isinstance(v[1], Screen)}
        self.assertEqual(len(screens), 1)

    def test_a_part_reaching_outside_the_screen_is_padded_as_before(self):
        regions = [dict(rect=(300, 200, 200, 200), dpi=96, device='m')]
        frame, cache = self.search(regions, fast=True, budget=2)
        for key, (image, pixels) in [(k, v) for k, v in cache.items() if k[0] == 'rgb']:
            np.testing.assert_array_equal(pixels, np.asarray(image))

    def test_a_change_record_keeps_its_two_newest_screens(self):
        # Eight nodes, 440 looks: only the newest two ever narrowed a search.
        from unittest.mock import Mock, patch
        from PIL import Image
        import core
        from recognition_features import Model
        runner = core.Runner(core.project(), Mock())
        model = Model(Image.new('RGB', (20, 20), (255, 0, 0)))
        regions = [dict(rect=(0, 0, 400, 300))]
        with patch('core.search_regions', return_value=dict(found=False, score=0.)), \
             patch('dirty_tiles.empty', return_value=True):
            for index in range(5):
                frame = Image.fromarray(np.full((300, 400, 3), index * 40, np.uint8))
                for look in 'ab':          # several looks at one screen count once
                    runner.search_changed(frame, model, regions, (0, 0), core.step('find'), 96,
                                          f'{look}{index}', None, {})
        self.assertEqual(sorted(runner.probe_cache.dirty), ['a3', 'a4', 'b3', 'b4'])

    def test_screen_features_come_in_tiles_and_only_from_what_changed(self):
        # 12-24, an ordinary user's game macro: 1.86 GB at once for one precise
        # search of a 3840 x 2160 screen (the detector's doubled picture).
        import cv2
        import recognition_photo as photo
        from frame_hub import HUB
        r = np.random.default_rng(3)
        screen = cv2.GaussianBlur(cv2.resize(r.integers(0, 255, (180, 300), np.uint8), (1500, 900), interpolation=cv2.INTER_CUBIC), (0, 0), 1)
        whole = {tuple(np.round(k.pt).astype(int)) for k in cv2.SIFT_create(nfeatures=photo.SCREEN_FEATURES).detect(screen, None)}
        made = []
        real = photo._tile_features
        with mock.patch.object(photo, '_tile_features', lambda part, *rest: made.append(part.size) or real(part, *rest)):
            points, found = photo.screen_features(screen)
            self.assertLess(max(made), 800 * 800)
            here = {tuple(p) for p in np.round(points).astype(int)}
            self.assertGreater(len(whole & here) / len(whole), .97)
            self.assertEqual((len(points), 128, np.float32), (*found.shape, found.dtype.type))
            del made[:]
            again = photo.screen_features(screen.copy())
            self.assertEqual(made, [])
            np.testing.assert_array_equal(again[0], points)
            other = screen.copy(); other[:100, :100] = 0
            photo.screen_features(other)
            self.assertEqual(len(made), 1)
            HUB.clear()
            self.assertEqual(photo._kept, [])
            # T119: two monitors of one size do not throw each other's tiles away
            second = cv2.GaussianBlur(r.integers(0, 255, (900, 1500), np.uint8), (0, 0), 2)
            photo.screen_features(screen); photo.screen_features(second)
            del made[:]
            for _ in range(2):
                photo.screen_features(screen.copy()); photo.screen_features(second.copy())
            self.assertEqual((made, len(photo._kept)), ([], 2))
            # ... and a search that ends after its run keeps nothing
            HUB.clear()
            with mock.patch.object(photo, '_tile_features', lambda *a: HUB.clear() or real(*a)):
                photo.screen_features(screen)
            self.assertEqual(photo._kept, [])

    def test_a_button_that_appeared_meanwhile_does_not_widen_the_search(self):
        # 12-24, an ordinary user's game macro: shown between the look at its own
        # monitor and the look at all of them, it made the step search every
        # monitor for the rest of the run.
        import core
        runner = core.Runner(core.project(), mock.Mock())
        runner.emit = mock.Mock()
        runner.area = lambda s: (0, 0, 2560, 1440)
        s = dict(core.step('image'), image='b', monitor='DISPLAY1', scope_auto=True)
        for at, wide in (((1692, 1133), False), ((3000, 500), True)):
            runner.wide_at.clear()
            r = dict(found=True, point=at, box=(at[0] - 5, at[1] - 5, 10, 10))
            with mock.patch.object(runner, 'probe_one', return_value=r):
                self.assertIs(runner.probe_other_monitors(s, {}), r)
            self.assertEqual(s['id'] in runner.scope_override, wide, at)

    def test_a_screen_image_is_an_ordinary_image(self):
        from PIL import Image
        from screen_image import ScreenImage
        a = np.random.default_rng(1).integers(0, 255, (60, 90, 3), np.uint8)
        plain, shot = Image.fromarray(a), ScreenImage(a.copy())
        view = np.asarray(shot)
        for f in (lambda i: i, lambda i: i.crop((5, 6, 40, 50)), lambda i: i.crop((-5, -5, 20, 20)), lambda i: i.copy(),
                  lambda i: i.convert('L'), lambda i: i.resize((30, 20)), lambda i: i.crop((0, 0, 80, 60)).crop((3, 3, 9, 9))):
            np.testing.assert_array_equal(np.asarray(f(plain)), np.asarray(f(shot)))
        for im in (plain, shot):
            im.putpixel((3, 3), (1, 2, 3)); im.paste((9, 9, 9), (10, 10, 20, 20))
        np.testing.assert_array_equal(np.asarray(plain), np.asarray(shot))
        np.testing.assert_array_equal(np.asarray(plain.crop((0, 0, 30, 30))), np.asarray(shot.crop((0, 0, 30, 30))))
        np.testing.assert_array_equal(view, a)          # what was read before the drawing stays

    def test_screen_features_are_made_for_one_screen_at_a_time(self):
        # About 400 MB of working memory each on a 1680 x 1080 area.
        import time
        from PIL import Image
        import recognition
        busy, most, done = [0], [0], []

        def features(gray, check=None):
            busy[0] += 1
            most[0] = max(most[0], busy[0])
            time.sleep(.05)
            busy[0] -= 1
            return np.zeros((0, 2), np.float32), None

        def search(seed):
            frame = Image.fromarray(busy_screen(seed, (200, 300)))
            with recognition.shared_frames({}):
                token = recognition._FRAMES.set({})
                try:
                    done.append(recognition.feature_region(frame, (0, 0, 300, 200), np.asarray(frame), model,
                                                           (.5, .5), True)['status'])
                finally:
                    recognition._FRAMES.reset(token)
        from recognition_features import Model
        model = Model(Image.fromarray(busy_screen(6, (30, 40))))
        with mock.patch.object(recognition.photo, 'screen_features', features):
            threads = [threading.Thread(target=search, args=(n,)) for n in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertEqual((most[0], done), (1, ['not_found'] * 4))

    def test_the_check_before_a_click_never_waits_for_that_turn(self):
        # Review T106: a wait there would click on an older look at the screen.
        import time
        from PIL import Image
        import recognition
        import recognition_photo
        from recognition_features import Model
        lock = getattr(recognition, '_FEATURE_TURN', None) or recognition_photo._SCREEN_TURN
        frame = Image.fromarray(busy_screen(5, (300, 400)))
        model = Model(frame.crop((100, 80, 180, 150)))
        before = dict(method='feature', box=(100, 80, 80, 70), scale=1)
        out = []
        with lock:
            check = threading.Thread(target=lambda: out.append(
                recognition.recheck(frame, model, before, .9, (.5, .5))), daemon=True)
            check.start()
            check.join(5)
            self.assertEqual(len(out), 1)

    def test_small_areas_of_one_record_do_not_push_each_other_out(self):
        # Review T106: three steps with their own areas on one thread.
        from unittest.mock import Mock, patch
        from PIL import Image
        import core
        from recognition_features import Model
        runner = core.Runner(core.project(), Mock())
        model = Model(Image.new('RGB', (20, 20), (255, 0, 0)))
        with patch('core.search_regions', return_value=dict(found=False, score=0.)), \
             patch('dirty_tiles.empty', return_value=True):
            for turn in range(3):
                for area in range(5):
                    frame = Image.fromarray(np.full((100, 120, 3), turn * 40, np.uint8))
                    where = (area * 200, 0)
                    regions = [dict(rect=(*where, 120, 100))]
                    runner.search_changed(frame, model, regions, where, core.step('find'), 96,
                                          ('i', where, repr(regions), turn), None, {})
        record = runner.probe_cache.dirty
        self.assertEqual({k[1][0] for k in record}, {0, 200, 400, 600, 800})
        self.assertEqual({k[3] for k in record}, {1, 2})

    def test_the_change_record_shares_the_array_of_the_search(self):
        from unittest.mock import Mock, patch
        from PIL import Image
        import core
        import recognition
        from recognition_features import Model
        runner = core.Runner(core.project(), Mock())
        frame = Image.fromarray(busy_screen(5, (300, 400)))
        cache = {}
        with patch('core.search_regions', return_value=dict(found=False, score=0.)), \
             patch('dirty_tiles.empty', return_value=True), recognition.shared_frames(cache):
            runner.search_changed(frame, Model(Image.new('RGB', (20, 20), (255, 0, 0))),
                                  [dict(rect=(0, 0, 400, 300))], (0, 0), core.step('find'), 96, 'k', None, {})
        self.assertIs(runner.probe_cache.dirty['k'][0], cache[('rgb', id(frame))][1])


class NoScreenKeptAfterTheWork(unittest.TestCase):
    """12-24 (T112): a thread lets go of its own screens when its work ends,
    however it ends, and of nothing else."""
    KEPT = ('frame', 'banks', 'dirty', 'dirty_pixels')

    def fill(self, runner):
        for name in self.KEPT:
            setattr(runner.probe_cache, name, object())
        runner.probe_cache.other = 1

    def assert_let_go(self, runner):
        self.assertEqual(vars(runner.probe_cache), {'other': 1})

    def test_a_search_that_ends_or_raises(self):
        import watch_board
        from automation_errors import Halt
        for error in (None, Halt(), ValueError('x')):
            with self.subTest(error=error):
                board = watch_board.BoardRunner.__new__(watch_board.BoardRunner)
                board.probe_cache = threading.local()

                def search(*args):
                    self.fill(board)
                    if error is not None:
                        raise error
                    return args
                board.search_newest = search
                if error is None:
                    self.assertEqual(board.search_job(1, 2), (1, 2))
                else:
                    self.assertRaises(type(error), board.search_job)
                self.assert_let_go(board)

    def test_a_node_that_ends_or_raises_leaves_other_threads_alone(self):
        import watch_board
        for error in (None, ValueError('x')):
            with self.subTest(error=error):
                ctx = watch_board.CardRun.__new__(watch_board.CardRun)
                ctx.probe_cache = threading.local()
                ctx.results, ctx.fail_tries = {}, {}
                for name in ('release_places', 'gate', 'close_card'):
                    setattr(ctx, name, lambda: None)
                filled, done, seen = threading.Event(), threading.Event(), []

                def other():
                    self.fill(ctx)
                    filled.set()
                    done.wait(5)
                    seen.append(set(vars(ctx.probe_cache)))
                thread = threading.Thread(target=other)
                thread.start()
                self.assertTrue(filled.wait(5))

                def act():
                    self.fill(ctx)
                    ctx.last_frame = object()
                    if error is not None:
                        raise error
                try:
                    if error is None:
                        ctx.run_card(act)
                    else:
                        self.assertRaises(ValueError, ctx.run_card, act)
                finally:
                    done.set()
                    thread.join()
                self.assertIsNone(ctx.last_frame)
                self.assert_let_go(ctx)
                self.assertEqual(seen, [{*self.KEPT, 'other'}])


class OnePartForAllThreads(unittest.TestCase):
    class Screen:
        size, mode = (300, 200), 'RGB'

        def __init__(self, fails=0):
            self.cuts, self.fails = 0, fails

        def crop(self, box):
            import time
            self.cuts += 1
            time.sleep(.02)
            if self.cuts <= self.fails:
                raise MemoryError
            return object()

    def ask(self, frame, count):
        from recognition import shared_frames, shared_part
        cache, start, got = {}, threading.Barrier(count), []

        def one():
            with shared_frames(cache):
                start.wait(5)
                try:
                    got.append(shared_part(frame, (50, 40, 150, 140)))
                except MemoryError:
                    got.append(None)
        threads = [threading.Thread(target=one) for _ in range(count)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        self.assertEqual(len(got), count)          # nobody waits for ever
        return got

    def test_it_is_cut_once(self):
        frame = self.Screen()
        self.assertEqual(len(set(map(id, self.ask(frame, 6)))), 1)
        self.assertEqual(frame.cuts, 1)

    def test_a_failed_cut_is_made_again_by_the_next(self):
        frame = self.Screen(fails=1)
        got = self.ask(frame, 6)
        self.assertEqual(got.count(None), 1)
        self.assertEqual(len({id(g) for g in got if g is not None}), 1)
        self.assertEqual(frame.cuts, 2)


if __name__ == '__main__':
    unittest.main()
