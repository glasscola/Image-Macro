"""v67: diagnostics, learned looks, unified gates, masks, strict match, OCR
cache, shared screen preparation and the watch board."""
import json, os, tempfile, threading, time, unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

import core
import diagnostics
import masks
import recognition
import text_ocr
from recognition import Model, search_regions, recheck, rival_elsewhere


def pattern(seed, size=(40, 28)):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8), 'RGB')


def icon(background, fill=(200, 40, 40), size=32):
    """A colored ring with a bar on a given background color."""
    im = Image.new('RGB', (size, size), background)
    d = ImageDraw.Draw(im)
    d.ellipse((4, 4, size - 5, size - 5), outline=fill, width=4)
    d.rectangle((size // 2 - 2, 8, size // 2 + 2, size - 9), fill=fill)
    return im


def screen(size=(400, 300), color=(240, 240, 240)):
    return Image.new('RGB', size, color)


REGION = [dict(rect=(0, 0, 400, 300), dpi=96, device='m')]


class LearnedLooks(unittest.TestCase):
    def runner(self, frame):
        p = core.project()
        p['images']['t'] = dict(name='t', data=core.encode_image(pattern(1)))
        s = dict(core.step('image'), image='t')
        p['steps'] = [s]
        r = core.Runner(p, lambda *_: None, capture=lambda roi: frame.crop(
            (roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3])), output=lambda *_: None)
        r.native_capture = True
        return r, s

    def test_ring_keeps_the_three_newest_distinct_looks(self):
        frame = screen()
        frame.paste(pattern(1), (100, 100))
        r, s = self.runner(frame)
        found = dict(found=True, box=(100, 100, 40, 28), point=(120, 114), scale=1.2, method=None, score=.95)
        with patch('desktop.bounds', return_value=(0, 0, 400, 300)):
            for _ in range(5):
                r.learn(s, dict(found))
        keys = r.learned[s['id']]
        self.assertEqual(len(keys), 3)
        self.assertEqual(len(set(keys)), 3)
        learned = [k for k in r.templates if k.startswith('learned:')]
        self.assertEqual(sorted(learned), sorted(keys))

    def test_a_changed_screen_is_not_remembered(self):
        frame = screen()
        frame.paste(pattern(2), (100, 100))      # something else is there now
        r, s = self.runner(frame)
        found = dict(found=True, box=(100, 100, 40, 28), point=(120, 114), scale=1.2, method=None, score=.95)
        with patch('desktop.bounds', return_value=(0, 0, 400, 300)):
            r.learn(s, found)
        self.assertFalse(r.learned.get(s['id']))


class Gates(unittest.TestCase):
    def test_click_recheck_applies_the_text_veto(self):
        frame = screen((120, 80))
        frame.paste(pattern(3), (40, 20))
        model = Model(pattern(3))
        previous = dict(found=True, box=(40, 20, 40, 28), point=(60, 34), scale=1., score=1.)
        self.assertTrue(recheck(frame, model, previous, .9, (.5, .5))['found'])
        with patch('recognition_text.text_contradicts', return_value=True):
            self.assertFalse(recheck(frame, model, previous, .9, (.5, .5))['found'])

    def test_rival_elsewhere_finds_a_second_look_alike(self):
        frame = screen()
        frame.paste(pattern(4), (40, 40))
        frame.paste(pattern(4), (250, 200))
        model = Model(pattern(4))
        result = dict(found=True, box=(40, 40, 40, 28), point=(60, 54), scale=1., score=.97, method=None)
        self.assertIsNotNone(rival_elsewhere(frame, model, result, (0, 0), .9, True))
        alone = screen()
        alone.paste(pattern(4), (40, 40))
        self.assertIsNone(rival_elsewhere(alone, model, result, (0, 0), .9, True))

    def test_exact_methods_skip_the_rival_check(self):
        model = Model(pattern(4))
        result = dict(found=True, box=(40, 40, 40, 28), point=(60, 54), scale=1., score=1., method='exact_rgb')
        self.assertIsNone(rival_elsewhere(screen(), model, result, (0, 0), .9, True))

    def test_uia_box_must_look_like_the_image(self):
        p = core.project()
        p['images']['t'] = dict(name='t', data=core.encode_image(pattern(5)))
        s = dict(core.step('image'), image='t', window=dict(title='a', cls='b', exe='c'),
                 uia=dict(type=1, name='', aid='', frac=[0, 0, 1, 1]))
        p['steps'] = [s]
        frame = screen()
        r = core.Runner(p, lambda *_: None, capture=lambda roi: frame.crop(
            (roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3])), output=lambda *_: None)
        r.native_capture = True
        finder = type('F', (), {'find': lambda self, *a: (100, 100, 40, 28)})()
        r.ui_finder = finder
        with patch('window_scope.window_handle', return_value=1), \
             patch('desktop.bounds', return_value=(0, 0, 400, 300)), \
             patch('search_scope.contains', return_value=True):
            self.assertIsNone(r.probe_control(s))          # nothing like it there
            frame.paste(pattern(5), (100, 100))
            hit = r.probe_control(s)
        self.assertTrue(hit and hit['found'])


class Epochs(unittest.TestCase):
    def test_input_advances_the_epoch(self):
        p = core.project()
        p['steps'] = [core.step('key')]
        r = core.Runner(p, lambda *_: None, output=lambda *_: None)
        before = r.epoch
        r.send('key', 'enter')
        self.assertEqual(r.epoch, before + 1)


class MaskedAndStrict(unittest.TestCase):
    def test_mask_ignores_the_background(self):
        target = icon((255, 255, 255))
        mask = masks.auto(target)
        self.assertLess(masks.ratio(mask), .6)
        frame = screen(color=(30, 90, 160))           # another background
        frame.paste(icon((30, 90, 160)), (200, 120))
        plain = search_regions(frame, Model(target), REGION, (0, 0), (1.,), 96, .9, (.5, .5), fast=True)
        masked = search_regions(frame, Model(target, mask=mask), REGION, (0, 0), (1.,), 96, .9, (.5, .5))
        self.assertFalse(plain['found'])
        self.assertTrue(masked['found'])
        self.assertEqual(masked['box'][:2], (200, 120))
        self.assertEqual(masked['method'], 'masked')

    def test_mask_does_not_accept_another_color(self):
        target = icon((255, 255, 255))
        frame = screen(color=(30, 90, 160))
        frame.paste(icon((30, 90, 160), fill=(40, 160, 60)), (200, 120))
        masked = search_regions(frame, Model(target, mask=masks.auto(target)), REGION, (0, 0), (1.,), 96, .9,
                                (.5, .5))
        self.assertFalse(masked['found'])

    def test_masked_recheck_uses_the_mask(self):
        target = icon((255, 255, 255))
        model = Model(target, mask=masks.auto(target))
        frame = screen(color=(30, 90, 160))
        frame.paste(icon((30, 90, 160)), (52, 41))
        previous = dict(box=(50, 40, 32, 32), point=(66, 56), scale=1., method='masked')
        r = recheck(frame, model, previous, .9, (.5, .5))
        self.assertTrue(r['found'])
        self.assertEqual(r['box'][:2], (52, 41))

    def test_strict_needs_the_same_pixels_and_one_place(self):
        target = pattern(6)
        model = Model(target, strict=True)
        frame = screen()
        frame.paste(target, (60, 60))
        found = search_regions(frame, model, REGION, (0, 0), (1.,), 96, .9, (.5, .5))
        self.assertTrue(found['found'])
        self.assertEqual(found['method'], 'strict')
        shifted = Image.fromarray(np.clip(np.asarray(target).astype(int) + 20, 0, 255).astype(np.uint8))
        other = screen()
        other.paste(shifted, (60, 60))
        self.assertFalse(search_regions(other, model, REGION, (0, 0), (1.,), 96, .9, (.5, .5))['found'])
        frame.paste(target, (250, 200))
        self.assertEqual(search_regions(frame, model, REGION, (0, 0), (1.,), 96, .9, (.5, .5))['status'],
                         'ambiguous')


class MaskStorage(unittest.TestCase):
    def project_with(self, **asset):
        p = core.project()
        p['images']['t'] = dict(name='t', data=core.encode_image(icon((255, 255, 255))), **asset)
        p['steps'] = [dict(core.step('image'), image='t')]
        return p

    def test_old_projects_without_mask_load_unchanged(self):
        p = core.validate(self.project_with())
        self.assertNotIn('mask', p['images']['t'])
        self.assertIsNone(core.model_for(p['images']['t']).mask)

    def test_mask_round_trip_and_checks(self):
        mask = masks.auto(icon((255, 255, 255)))
        p = core.validate(self.project_with(mask=core.encode_mask(mask), mask_source='auto', strict=True))
        model = core.model_for(p['images']['t'])
        self.assertIsNotNone(model.mask)
        self.assertTrue(model.strict)
        tiny = Image.new('L', (32, 32), 0)
        with self.assertRaises(ValueError):
            core.validate(self.project_with(mask=core.encode_mask(tiny)))
        with self.assertRaises(ValueError):
            core.validate(self.project_with(mask=core.encode_mask(Image.new('L', (10, 10), 255))))

    def test_alpha_becomes_a_mask(self):
        rgba = Image.new('RGBA', (20, 20), (0, 0, 0, 0))
        ImageDraw.Draw(rgba).rectangle((4, 4, 15, 15), fill=(255, 0, 0, 255))
        mask = masks.from_alpha(rgba)
        self.assertAlmostEqual(masks.ratio(mask), 144 / 400)
        self.assertIsNone(masks.from_alpha(Image.new('RGBA', (8, 8), (1, 2, 3, 255))))

    def test_brush_erases_and_restores(self):
        mask = masks.full((20, 20))
        mask = masks.brush(mask, 10, 10, 3, False)
        self.assertLess(masks.ratio(mask), 1)
        self.assertEqual(masks.ratio(masks.brush(mask, 10, 10, 4, True)), 1)
        self.assertIsNone(masks.stored(masks.full((5, 5))))


class OcrCache(unittest.TestCase):
    def test_the_same_patch_is_read_once(self):
        calls = []

        class Line:
            text = 'ab'
            words = []

        class Result:
            lines = []

        async def fake(bitmap):
            calls.append(1)
            return Result()
        text_ocr._cache.clear()
        patch_ = np.full((30, 60, 3), 200, np.uint8)
        with patch('text_ocr._load', return_value=True), patch('text_ocr._recognize', fake), \
             patch('text_ocr._bitmap', return_value=None):
            text_ocr.read_lines(patch_)
            text_ocr.read_lines(patch_)
        self.assertEqual(len(calls), 1)


class SharedFrames(unittest.TestCase):
    def test_several_templates_prepare_the_screen_once(self):
        frame = screen()
        frame.paste(pattern(7), (10, 10))
        made = []
        real = recognition.Screen

        def counted(*args):
            made.append(1)
            return real(*args)
        with patch('recognition.Screen', counted):
            with recognition.shared_frames():
                for seed in (7, 8, 9):
                    search_regions(frame, Model(pattern(seed)), REGION, (0, 0), (1.,), 96, .9, (.5, .5),
                                   quick=True, fast=True)
        self.assertLessEqual(len(made), 2)   # the frame and its one crop, not once per template


class Diagnostics(unittest.TestCase):
    def tearDown(self):
        diagnostics.ENABLED = False
        diagnostics.reset()

    def test_off_by_default_writes_nothing(self):
        self.assertFalse(diagnostics.ENABLED)
        self.assertIsNone(diagnostics.flush())

    def test_summary_counts_codes_and_refusals(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {'LOCALAPPDATA': home}):
            diagnostics.reset()
            diagnostics.enable()
            diagnostics.search('abcdef123', 12, dict(found=False, status='not_found', reason='모양은 같지만 색이 다름'))
            diagnostics.search('abcdef123', 8, dict(found=True, score=.97, second=.5, method='pose'))
            diagnostics.refuse('abcdef123', 'moved')
            path = diagnostics.flush()
            data = json.loads(path.read_text(encoding='utf-8'))
        t = data['targets']['abcdef12']
        self.assertEqual((t['searches'], t['found']), (2, 1))
        self.assertEqual(t['fail_codes'], {'color': 1})
        self.assertEqual(t['refusals'], {'moved': 1})
        self.assertEqual(t['methods'], {'pose': 1})
        self.assertNotIn('name', json.dumps(data))


class BoardValidation(unittest.TestCase):
    def test_board_tabs_take_combo_groups(self):
        p = core.project()
        for k in ('t', 'u'):
            p['images'][k] = dict(name=k, data=core.encode_image(pattern(1)))
        p['steps'] = [dict(core.step('combo'), conditions=[dict(image='t', state='on'), dict(image='u', state='off')])]
        p['board'] = True
        core.validate(p)

    def test_board_tabs_hold_only_image_cards(self):
        p = core.project()
        p['images']['t'] = dict(name='t', data=core.encode_image(pattern(1)))
        p['steps'] = [dict(core.step('image'), image='t'), core.step('key')]
        p['board'] = True
        with self.assertRaises(ValueError):
            core.validate(p)
        p['steps'].pop()
        core.validate(p)
        p['steps'][0]['priority'] = 12
        with self.assertRaises(ValueError):
            core.validate(p)


class Board(unittest.TestCase):
    """Two cards on one board, frames replayed in order; inputs recorded."""

    def run_board(self, frames, steps, seconds=2.5, hook=None, outputs=None):
        from watch_board import BoardRunner
        p = core.project()
        for key, seed in (('a', 11), ('b', 12)):
            p['images'][key] = dict(name=key, data=core.encode_image(pattern(seed)))
        p['steps'] = steps
        p['board'] = True
        p['workflow_repeats'] = 1
        clicks = []
        started = time.monotonic()

        def capture(roi):
            index = min(len(frames) - 1, int((time.monotonic() - started) / .25))
            frame = frames[index]
            return frame if roi is None else frame.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))
        r = BoardRunner(p, lambda *_: None, capture=capture,
                        output=lambda kind, *args: clicks.append((round(time.monotonic() - started, 2), kind, args[:2])))
        if hook:
            hook(r, started)
        thread = threading.Thread(target=r.run)
        thread.start()
        time.sleep(seconds)
        r.cancel.set()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        if outputs is not None:
            outputs.extend(clicks)
        return [c for c in clicks if c[1] == 'configured_click']

    def card(self, key, **values):
        return dict(core.step('image'), image=key, image_action='click', **values)

    def combo_group(self):
        key = dict(core.step('key'), key='f6')
        return dict(core.step('combo'), conditions=[dict(image='a', state='on'), dict(image='b', state='off')],
                    children=[key])

    def test_a_combo_group_on_the_board_acts_once_per_true_period(self):
        # F1 on the board: A shown and B absent on the same read, held on two
        # reads, confirmed fresh, then its actions once; again only after the
        # group was definitely false (B shown) in between.
        only_a, both, empty = screen(), screen(), screen()
        only_a.paste(pattern(11), (40, 40))
        both.paste(pattern(11), (40, 40))
        both.paste(pattern(12), (250, 200))
        frames = [empty, only_a, only_a, only_a, only_a, both, both, only_a, only_a, only_a, only_a]
        out = []
        self.run_board(frames, [self.combo_group(), self.card('a')], seconds=2.9, outputs=out)
        keys = [c for c in out if c[1] == 'key']
        self.assertEqual(len(keys), 2, out)
        # The card on the same board still acts on its own.
        self.assertTrue(any(c[1] == 'configured_click' for c in out), out)

    def test_a_combo_group_never_acts_while_a_must_be_absent_image_shows(self):
        both = screen()
        both.paste(pattern(11), (40, 40))
        both.paste(pattern(12), (250, 200))
        out = []
        self.run_board([both], [self.combo_group()], seconds=1.5, outputs=out)
        self.assertFalse([c for c in out if c[1] == 'key'], out)

    def test_each_visible_card_acts_once_until_it_reappears(self):
        empty = screen()
        both = screen()
        both.paste(pattern(11), (40, 40))
        both.paste(pattern(12), (250, 200))
        frames = [empty, both, both, both, both, empty, empty, both, both, both, both]
        clicks = self.run_board(frames, [self.card('a'), self.card('b')], seconds=2.9)
        points = [c[2] for c in clicks]
        self.assertEqual(points.count((60, 54)), 2)    # a: before and after it reappeared
        self.assertEqual(points.count((270, 214)), 2)

    def test_a_clicked_card_rearms_when_it_comes_back_elsewhere(self):
        # Found in the 1-hour soak: after a click, a quick search said only
        # 'not found quickly' and the precise pass skipped unarmed cards, so
        # the card never re-armed and its next appearance was never clicked.
        empty = screen()
        first = screen()
        first.paste(pattern(11), (40, 40))
        second = screen()
        second.paste(pattern(11), (330, 250))
        frames = [empty, first, first, first, first, empty, empty, empty, empty] + [second] * 8
        clicks = self.run_board(frames, [self.card('a')], seconds=4.2)
        points = [c[2] for c in clicks]
        self.assertEqual(points.count((60, 54)), 1)
        self.assertEqual(points.count((350, 264)), 1)
        # The precise pass itself: a card waiting to re-arm gets it in its
        # turn (longest wait first); a card set to re-arm on a timer does not.
        from watch_board import BoardRunner, Target
        r = BoardRunner.__new__(BoardRunner)
        waiting, armed, timer = (Target(self.card('a'), 0), Target(self.card('b'), 1),
                                 Target(self.card('a', rearm='interval'), 2))
        waiting.armed = timer.armed = False
        r.targets, r.seq, r.limit, r.heavy_limit = [waiting, timer], 5, 8, 2
        r.heavy_tokens, r.tokens_at = 2., time.monotonic()
        self.assertIs(r.heavy_due(time.monotonic()), waiting)
        waiting.heavy_seq = -1
        armed.heavy_at = -1e9
        r.targets = [waiting, armed, timer]
        self.assertIs(r.heavy_due(time.monotonic()), armed)
        # Found by a quick search, then a whole quick pass finds it nowhere:
        # re-armed at once. Found only by the precise pass: it waits for that.
        r.emit, r.area = (lambda *a: None), (lambda step: None)
        empty = dict(found=False, status='incomplete', code='quick_done')
        for quick, rearmed in ((True, True), (False, False)):
            t = Target(self.card('a'), 0)
            t.armed, t.quick_found, t.future_heavy = False, quick, False
            r.update(t, empty, time.monotonic())
            self.assertIs(t.armed, rearmed)

    def board_stub(self, *targets):
        from watch_board import BoardRunner
        r = BoardRunner.__new__(BoardRunner)
        r.targets, r.seq, r.limit, r.heavy_limit = list(targets), 5, 2, 2
        r.heavy_tokens, r.tokens_at = 2., time.monotonic()
        r.emit, r.area = (lambda *a: None), (lambda step: None)
        r.epoch = 0
        r.stats = dict(behind=0)
        r.volatile_tokens, r.volatile_tokens_at = 0., time.monotonic()
        return r

    def test_a_late_nowhere_from_before_the_detector_found_it_never_rearms(self):
        # engine-rework 43d0b09: the order that clicked cards twice, forced.
        # 1. a card search starts on screen 8 (image not there yet);
        # 2. the detector finds the image on screen 10; the card acts (its
        #    result is cleared) and its place changes afterwards (screen 12);
        # 3. the search from screen 8 ends: 'nowhere'. It must not re-arm.
        # Then a real disappearance (a search of screen 13 finds nothing)
        # re-arms it, and the image shown again is acted on again.
        from concurrent.futures import Future
        from watch_board import Target
        t = Target(self.card('a'), 0)
        r = self.board_stub(t)
        r.stats = dict(behind=0, searches=0, heavy=0, heavy_ms=0., quick_ms=0., wait_ms=0., wait_max_ms=0.,
                       newer_screen=0, batch_late=0)
        r.quick_covers = lambda step, result: True
        found = dict(found=True, status='found', point=(5, 5), box=(0, 0, 10, 10), method=None, scale=1.)
        empty = dict(found=False, status='incomplete', code='quick_done')

        def finish(result, seq):
            future = Future()
            future.set_result((dict(result), seq, 0, 0., 1., False, None, time.monotonic()))
            t.future, t.future_heavy = future, False
            r.collect(time.monotonic())

        r.update(t, found, time.monotonic(), 10, 0)               # 2. the detector, screen 10
        t.quick_found = True
        t.armed, t.result, t.hits = False, None, 0                 # it acted (dispatch clears the result)
        t.acted_seq, t.left_seq, t.acted_box = 10, -1, (0, 0, 10, 10)
        t.left_seq = 12                                            # its place changed after the click
        finish(empty, 8)                                           # 3. the late 'nowhere'
        self.assertFalse(t.armed)
        self.assertEqual(r.stats['batch_late'], 1)
        finish(empty, 13)                                          # really gone on a newer screen
        self.assertTrue(t.armed)
        finish(found, 15)                                          # shown again: found, to act again
        self.assertTrue(t.armed)
        self.assertIsNotNone(t.result)
        self.assertEqual(t.seen_seq, 15)

    def test_found_by_the_precise_pass_with_plain_pixels_rearms_on_a_quick_miss(self):
        # Soak 2026-12-18 phase 3 (18 of 34 misses): a button the precise pass
        # happened to find first (exact pixels) was clicked, left, and every
        # quick search after said 'not found quickly' only: it never re-armed
        # and its next appearance elsewhere was never clicked.
        from watch_board import Target
        r = self.board_stub()
        empty = dict(found=False, status='incomplete', code='quick_done')
        for method, rearmed in (('exact_rgb', True), ('scaled_rgb', True), ('feature', False), (None, True)):
            t = Target(self.card('a'), 0)
            t.future_heavy = True
            r.update(t, dict(found=True, status='found', point=(5, 5), box=(0, 0, 10, 10), method=method),
                     time.monotonic())
            t.armed, t.future_heavy = False, False          # it acted
            r.update(t, empty, time.monotonic())
            self.assertIs(t.armed, rearmed, method)

    def test_a_redrawn_125_button_found_by_size_rearms_when_quick_tries_that_size(self):
        # Soak phase 3: 125 % buttons are found by template matching at 1.25
        # (method None). With the size remembered (F01) the quick search
        # tries it too, so a quick miss shows the button left.
        from watch_board import Target
        r = self.board_stub()
        r.scale_memory = {}
        empty = dict(found=False, status='incomplete', code='quick_done')
        found = dict(found=True, status='found', point=(5, 5), box=(0, 0, 10, 10), method=None, scale=1.25)
        for remembered, rearmed in ((None, False), (1.25, True)):
            r.scale_memory = {'a': remembered} if remembered else {}
            t = Target(self.card('a'), 0)
            t.future_heavy = True
            r.update(t, found, time.monotonic())
            t.armed, t.future_heavy = False, False
            r.update(t, empty, time.monotonic())
            self.assertIs(t.armed, rearmed)
        t = Target(self.card('a'), 0)
        t.future_heavy = True
        r.update(t, dict(found, scale=1.1), time.monotonic())   # a size of the card itself
        self.assertTrue(t.quick_found)

    def test_never_rearmed_while_the_acted_place_is_unchanged(self):
        # Soak fix2 (5 duplicates): a quick miss on pixels that had not
        # changed (an empty record made before the size was remembered)
        # re-armed a visible 125 % button and it was clicked twice.
        from watch_board import Target
        r = self.board_stub()
        empty = dict(found=False, status='incomplete', code='quick_done')
        t = Target(self.card('a'), 0)
        r.update(t, dict(found=True, status='found', point=(5, 5), box=(0, 0, 10, 10), method='exact_rgb'),
                 time.monotonic())
        t.armed, t.acted_box, t.acted_seq, t.left_seq = False, (0, 0, 10, 10), 5, -1
        r.update(t, empty, time.monotonic())
        self.assertFalse(t.armed)                 # its place did not change
        t.left_seq = 6                            # the pixels there changed after it acted
        r.update(t, empty, time.monotonic())
        self.assertTrue(t.armed)

    def test_remembered_size_is_part_of_the_cached_search(self):
        # The same pixels searched without and then with a remembered size
        # are two different searches (the empty record of the first must not
        # answer the second).
        r = core.Runner.__new__(core.Runner)
        r.scale_memory = {}
        before = r.preferred_scale('a')
        r.remember_scale('a', dict(found=True, scale=1.25, method=None))
        self.assertNotEqual(before, r.preferred_scale('a'))
        import inspect, core_search
        self.assertIn('self.preferred_scale(image or s[\'image\'])', inspect.getsource(core_search.SearchMixin.probe_one))

    def test_an_animation_next_to_a_result_does_not_void_it(self):
        # Soak phase 4 (119 of 192 misses): buttons just above the moving
        # strip shared a 32 px tile with it, so their result was voided on
        # every screen and they were never clicked.
        import numpy as np
        from watch_board import TILE
        r = self.board_stub()
        old = np.zeros((200, 200, 3), np.uint8)
        new = old.copy()
        new[150:160] = 255                      # strip 4 px below the box (+ margin 2)
        r.last_pixels = new
        tiles = np.zeros((200 // TILE + 1, 200 // TILE + 1), bool)
        tiles[150 // TILE, :] = True
        result = dict(box=(20, 120, 40, 26))    # bottom at 146
        self.assertTrue(r.box_changed(result, tiles, (0, 0)))           # tiles only: changed
        self.assertFalse(r.box_changed(result, tiles, (0, 0), old))    # its pixels: unchanged
        new[140:142, 30:40] = 9                 # now its own pixels change
        self.assertTrue(r.box_changed(result, tiles, (0, 0), old))

    def test_a_card_whose_acted_place_changed_is_looked_at_before_others(self):
        from watch_board import Target
        cards = [Target(self.card('a'), i) for i in range(4)]
        for i, t in enumerate(cards):
            t.checked_at = i
        cards[2].armed, cards[2].left_seq = False, 9
        r = self.board_stub(*cards)
        r.seq = 9
        order = []
        r.submit = lambda t, heavy, now: (order.append(t.order), setattr(t, 'future', object()))
        r.heavy_due = lambda now, reserved=False: None
        r.schedule(time.monotonic())
        self.assertEqual(order[0], 2)

    def test_a_precise_pass_runs_even_when_quick_searches_are_behind(self):
        # Soak phase 3 (16 of 34 misses): a 125 % redrawn button is found only
        # by the precise pass, which a full quick queue starved for 7 s+.
        from watch_board import Target

        class Done:
            def done(self):
                return False
        cards = [Target(self.card('a'), i) for i in range(6)]
        r = self.board_stub(*cards)
        submitted = []
        r.submit = lambda t, heavy, now: (submitted.append((t.order, heavy)),
                                          setattr(t, 'future', Done()), setattr(t, 'future_heavy', heavy))
        r.schedule(time.monotonic())
        self.assertEqual(sum(1 for _, heavy in submitted if not heavy), 2)
        self.assertEqual(sum(1 for _, heavy in submitted if heavy), 1)
        r.schedule(time.monotonic())                   # one already running: no second one
        self.assertEqual(sum(1 for _, heavy in submitted if heavy), 1)

    def test_the_precise_pass_looks_first_at_a_card_whose_acted_place_changed(self):
        # Soak fix6 (89 misses): a resized button found only by the precise
        # pass was clicked and left; the pass went to cards waiting longer
        # and came 3 s later, after the button was back elsewhere.
        from watch_board import Target
        cards = [Target(self.card('a'), i) for i in range(4)]
        for i, t in enumerate(cards):
            t.armed, t.heavy_at = False, -10. + i
        cards[2].acted_seq, cards[2].left_seq = 2, 4   # acted on screen 2, its place changed on 4
        r = self.board_stub(*cards)
        self.assertIs(r.heavy_due(time.monotonic()), cards[2])
        # Looked at precisely since the change: back to the longest wait.
        cards[3].acted_seq, cards[3].left_seq, cards[3].heavy_seq = 2, 4, 5
        r.seq = 6
        self.assertIs(r.heavy_due(time.monotonic() + 1), cards[0])

    def test_a_waiting_card_takes_a_precise_pass_only_when_it_can_prove_it_left(self):
        # 2026-12-19 (soak phase 4, 180 of 180 misses): waiting cards took a
        # precise pass on every new screen although their place had not
        # changed (they cannot re-arm then); on a busy screen the pass gave
        # way again and again and held the card's search slot, so no quick
        # look ran while the image was gone.
        from watch_board import Target
        still, left_quick, left_precise = (Target(self.card('a'), i) for i in range(3))
        for t in (still, left_quick, left_precise):
            t.armed, t.acted_seq, t.acted_box, t.heavy_at = False, 2, (10, 10, 20, 20), -10.
        still.left_seq = -1                                  # its place did not change
        left_quick.left_seq, left_quick.quick_found = 4, True   # a quick look proves it first
        left_precise.left_seq, left_precise.quick_found = 4, False
        r = self.board_stub(still, left_quick, left_precise)
        self.assertFalse(r.proof_due(still))
        self.assertFalse(r.proof_due(left_quick))
        self.assertTrue(r.proof_due(left_precise))
        self.assertIs(r.heavy_due(time.monotonic()), left_precise)
        left_quick.checked_seq = 4                          # quick look done, still not proven
        self.assertTrue(r.proof_due(left_quick))

    def test_a_waiting_card_is_not_searched_until_its_acted_place_changes(self):
        # 2026-12-19 (soak phase 4, 177 misses): every change anywhere searched
        # all waiting cards again, a third of all searches found a clicked
        # image still in place, and others leaving went unseen.
        from watch_board import Target
        waiting, unknown, armed = Target(self.card('a'), 0), Target(self.card('b'), 1), Target(self.card('c'), 2)
        for t in (waiting, unknown):
            t.armed, t.acted_seq, t.changed_seq, t.checked_seq = False, 3, 8, 4
        waiting.acted_box, unknown.acted_box = (10, 10, 20, 20), None
        armed.changed_seq, armed.checked_seq = 8, 4
        r = self.board_stub(waiting, unknown, armed)
        self.assertFalse(r.wants_search(waiting))     # its place did not change: nothing to learn
        self.assertTrue(r.wants_search(unknown))      # no known place: as before
        self.assertTrue(r.wants_search(armed))
        waiting.left_seq = 7                          # its place changed
        self.assertTrue(r.wants_search(waiting))

    def test_a_pass_proving_a_card_left_does_not_give_way(self):
        import watch_board
        from watch_board import Target, GaveWay
        waiting, armed = Target(self.card('a'), 0), Target(self.card('b'), 1)
        waiting.armed = False
        seen = {}
        r = self.board_stub(waiting, armed)

        class F:
            seq, epoch, cache, origin, at, image = 3, 0, {}, (0, 0), 0., None
        r.latest = F()
        r.cancel, r.paused = threading.Event(), threading.Event()

        def probe(step, checkpoint=None, **kw):
            try:
                checkpoint()
                seen[step['id']] = 'ran'
            except GaveWay:
                seen[step['id']] = 'gave way'
                raise
            return dict(found=False, status='not_found')
        r.probe = probe
        r.probe_cache = threading.local()
        for t in (waiting, armed):
            t.changed_seq = 9                                # its area changed after the screen
            try:
                r.search_job(t.step, True, time.monotonic(), 3, None, None, t, None)
            except GaveWay:
                pass
        self.assertEqual(seen[waiting.step['id']], 'ran')
        self.assertEqual(seen[armed.step['id']], 'gave way')

    def test_a_pass_begun_before_the_card_acted_gives_way(self):
        # 12-24 (test windows anywhere on two monitors): N2 clicked while a
        # precise pass of the screen before the click still ran, 2.1 s more:
        # its search slot was taken, the 2.5 s its button was gone went by
        # unseen, and the button shown next elsewhere was never clicked.
        from watch_board import Target, GaveWay
        acted, later = Target(self.card('a'), 0), Target(self.card('b'), 1)
        for t, seq in ((acted, 3), (later, 2)):      # handed over on that screen
            t.armed, t.acted_seq = False, seq
        r = self.board_stub(acted, later)

        class F:
            seq, epoch, cache, origin, at, image = 3, 0, {}, (0, 0), 0., None
        r.latest = F()
        r.cancel, r.paused = threading.Event(), threading.Event()
        r.probe = lambda step, checkpoint=None, **kw: checkpoint() or dict(found=False, status='not_found')
        r.probe_cache = threading.local()
        with self.assertRaises(GaveWay):             # a screen from before it acted proves nothing any more
            r.search_job(acted.step, True, time.monotonic(), 3, None, None, acted, None)
        r.search_job(later.step, True, time.monotonic(), 3, None, None, later, None)      # read after it acted: proof

    def test_gone_seen_quickly_while_it_ran_needs_no_precise_pass_first(self):
        # 12-24 (test windows anywhere, N4 at 1.5 and 2 x): quick looks saw its
        # button gone while the node ran; then a precise pass held its slot
        # 1.6-1.9 s, ended at its candidate limit, and the button was back
        # elsewhere before the next quick look: never clicked.
        from watch_board import Target
        t, other = Target(self.card('a'), 0), Target(self.card('b'), 1)
        r = self.board_stub(other, t)
        t.armed, t.running, t.quick_found, t.acted_seq, t.acted_box = False, True, True, 3, (0, 0, 10, 10)
        t.left_seq, t.heavy_at = 4, -10.
        t.checked_seq = 5                                        # (as collect notes it)
        r.update(t, dict(found=False, status='incomplete', code='quick_done'), time.monotonic(), 5, 0)
        self.assertIsNotNone(t.gone_in_run)
        self.assertFalse(r.proof_due(t))                         # quick looks can tell: no pass while it runs
        t.running, t.changed_seq = False, 6
        self.assertFalse(r.proof_due(t))                         # nor before the first quick look after it
        order = []
        other.changed_seq, other.checked_at, t.checked_at = 6, 0., 5.      # the other one waits longer
        r.detect_future, r.heavy_due = None, lambda now, reserved=False: None
        r.submit = lambda x, heavy, now: (order.append(x.order), setattr(x, 'future', object()))
        r.limit = 1
        r.schedule(time.monotonic())
        self.assertEqual(order, [t.order])                       # which comes first of all
        t.future = None
        r.quick_looked(t)                                        # that look could not tell (covered): the pass is due
        self.assertTrue(r.proof_due(t))

    def test_a_pass_at_its_candidate_limit_proves_gone_by_the_clicked_pixels(self):
        # 12-24 (N5, a small button found at .67 x): on a screen full of
        # shapes every precise pass ends at its candidate limit, so a picture
        # whose text cannot be read never counted as gone.
        from types import SimpleNamespace
        from recognition import _result
        from watch_board import Target
        rng = np.random.default_rng(3)
        image = Image.fromarray(np.repeat(np.repeat(rng.integers(60, 200, (8, 12, 3), np.uint8), 5, 0), 5, 1))
        wall = Image.fromarray(np.repeat(np.repeat(rng.integers(0, 255, (30, 50, 3), np.uint8), 10, 0), 10, 1))

        def page(*items):
            frame = wall.copy()
            for picture, at in items:
                frame.paste(picture, at)
            return frame
        place = (200, 100)
        grey = Image.blend(image, Image.new('RGB', image.size, (128, 128, 128)), .6)
        half = image.copy()
        half.paste((255, 255, 225), (30, 0, 60, 40))
        limit = _result('incomplete', '후보 검사 한도 도달')
        self.assertEqual(limit['code'], 'budget')
        low, top_left = image.copy(), Image.new('RGB', image.size, (255, 255, 225))
        low.paste((255, 255, 225), (0, 18, 60, 40))
        top_left.paste(image.crop((0, 0, 24, 18)), (0, 0))
        zoomed = image.resize((90, 60), Image.BICUBIC)
        cases = [('empty place', page(), limit, 5, 'not_found'),
                 ('its lower half under a tip', page((low, place)), limit, 5, 'incomplete'),
                 ('all but a corner under a tip', page((top_left, place)), limit, 5, 'incomplete'),
                 ('moved, the page zoomed', page((zoomed, (330, 60))), limit, 5, 'incomplete'),
                 ('still there', page((image, place)), limit, 5, 'incomplete'),
                 ('greyed', page((grey, place)), limit, 5, 'incomplete'),
                 ('half under a tip', page((half, place)), limit, 5, 'incomplete'),
                 ('moved', page((image, (350, 60))), limit, 5, 'incomplete'),
                 ('a weak candidate left', page(), dict(limit, box=(1, 2, 3, 4), score=.7), 5, 'incomplete'),
                 ('read before its place changed', page(), limit, 3, 'incomplete')]
        for name, screen, outcome, seq, status in cases:
            with self.subTest(name):
                t = Target(self.card('a'), 0)
                r = self.board_stub(t)
                r.templates = {t.step['image']: Model(image)}
                t.armed, t.acted_seq, t.left_seq, t.acted_image = False, 2, 4, t.step['image']
                t.acted_box, t.acted_pixels = (*place, 60, 40), np.asarray(page((image, place)))
                r.latest = SimpleNamespace(seq=seq, epoch=0, cache={}, origin=(0, 0), at=0., image=screen)
                r.cancel, r.paused, r.probe_cache = threading.Event(), threading.Event(), threading.local()
                r.probe = lambda step, **kw: dict(outcome)
                self.assertEqual(r.search_job(t.step, True, time.monotonic(), seq, None, None, t, None)[0]['status'], status)

    def test_a_pass_at_its_limit_never_overrules_a_label_or_a_transparent_picture(self):
        # T113: a button greyed inside its own margin (light, dark, light) reads
        # the same label but no longer looks alike; it comes back: two clicks.
        from types import SimpleNamespace
        from watch_board import Target
        from test_accuracy import button
        shown, small = button('설정', (52, 120, 246), 1.25), button('설정', (52, 120, 246), 1.1)
        place = (200, 100)

        def page(picture=None, at=place):
            frame = Image.new('RGB', (500, 300), (246, 248, 251))
            if picture is not None:
                frame.paste(picture, at)
            return frame
        t = Target(self.card('a'), 0)
        r = self.board_stub(t)
        r.templates = {'a': Model(button('설정', (52, 120, 246)))}
        t.armed, t.acted_seq, t.left_seq, t.acted_image = False, 2, 4, 'a'
        t.acted_box, t.acted_pixels = (*place, *shown.size), np.asarray(page(shown))
        limit = dict(found=False, status='incomplete', code='budget', box=None)
        frame = SimpleNamespace(seq=5, cache={}, origin=(0, 0), image=page(small, (205, 103)))
        with patch.object(r, 'picture_gone', return_value=True):        # whatever the pixels say
            self.assertIs(r.label_gone(frame, t), False)
            self.assertEqual(r.left_or_there(dict(limit), frame, t, True)['status'], 'incomplete')
        # Transparent: its rectangle holds the old background, which changes without it.
        # So does one whose background was cleared in the editor (a mask).
        frame.image, plain = page(), dict(alpha=None, mask=None, strict=False, expected_text='')
        for model, gone in ((plain, True), (dict(plain, alpha=np.zeros((4, 4))), False), (dict(plain, mask=np.ones((4, 4))), False)):
            r.templates = {'a': SimpleNamespace(**model)}
            self.assertIs(r.picture_gone(frame, t), gone)

    def test_a_label_under_a_tip_with_words_is_not_gone(self):
        # T113: the tip over its lower half reads as other words; its upper half is still there.
        from types import SimpleNamespace
        from test_accuracy import button
        from watch_board import BoardRunner, Target
        shown = button('설정', (52, 120, 246), 1.5)
        tip = button('도움말 보기', (90, 60, 40), 1.)
        page = Image.new('RGB', (500, 300), (246, 248, 251))
        page.paste(shown, (200, 100))
        under = page.copy()
        under.paste(Image.new('RGB', (260, 90), (255, 255, 225)), (170, 100 + shown.height // 2))
        under.paste(tip, (205, 102 + shown.height // 2))
        r = BoardRunner.__new__(BoardRunner)
        r.templates = {'a': Model(button('설정', (52, 120, 246)))}
        t = Target(self.card('a'), 0)
        t.acted_seq, t.left_seq, t.acted_image = 3, 4, 'a'
        t.acted_box, t.acted_pixels = (200, 100, *shown.size), np.asarray(page)
        self.assertIsNot(r.label_gone(SimpleNamespace(cache={}, image=under, seq=5, origin=(0, 0)), t), True)

    def test_at_most_two_precise_passes_during_a_detector_job(self):
        # T113 9: with the share counted beside them a third could start and starve the detector.
        from watch_board import Target

        class Busy:
            def done(self):
                return False
        cards = [Target(self.card('a'), i) for i in range(5)]
        r = self.board_stub(*cards)
        r.limit, r.heavy_limit, r.detect_future = 12, 3, Busy()
        for t in cards:
            t.needs, t.changed_seq, t.checked_seq, t.heavy_at = False, 5, 5, -10.
        submitted = []
        r.submit = lambda t, heavy, now: (submitted.append(heavy), setattr(t, 'future', Busy()), setattr(t, 'future_heavy', heavy))
        for _ in range(4):
            r.heavy_tokens = 2.
            r.schedule(time.monotonic())
        self.assertEqual(submitted, [True, True])

    def test_a_screen_read_while_the_node_ran_is_judged_as_such_when_its_look_ends_later(self):
        # T113 5 B: the button blinks (pressed, .2 s) as its node ends; the look
        # at that screen is handed over after the end: not at once 'new again'.
        from types import SimpleNamespace
        from watch_board import RUN_GONE, Target
        empty = dict(found=False, status='incomplete', code='quick_done')
        back = dict(found=True, status='found', point=(5, 5), box=(0, 0, 10, 10), method=None, scale=1.)
        for gone, armed in ((.2, False), (RUN_GONE + .5, True)):
            with self.subTest(gone=gone):
                t = Target(self.card('a'), 0)
                r = self.board_stub(t)
                t.armed, t.running, t.quick_found, t.acted_seq, t.acted_box, t.left_seq = False, False, True, 3, (0, 0, 10, 10), 4
                now = time.monotonic()
                r.contexts = {t.step['id']: SimpleNamespace(ended_at=now, input_at=now - .5, took=None)}
                r.update(t, dict(empty), now + .1, 5, 0, now - .05)          # read .05 s before the end
                self.assertFalse(t.armed)
                self.assertTrue(t.quick_tells)                              # and the next look comes first
                t.place_changes.append((6, now - .05 + gone, now - .05 + gone))
                t.back_at = now - .05 + gone
                r.update(t, dict(back), now + gone + .1, 7, 0, now + gone)
                self.assertEqual(t.armed, armed)
        # The screen stood still since then: read again after the end, still gone.
        t = Target(self.card('a'), 0)
        r = self.board_stub(t)
        t.armed, t.quick_found, t.acted_seq, t.acted_box, t.left_seq = False, True, 3, (0, 0, 10, 10), 4
        r.contexts = {t.step['id']: SimpleNamespace(ended_at=10., input_at=9.5, took=None)}
        r.seq, r.last_read = 5, 10.2
        r.update(t, dict(empty), 10.3, 5, 0, 9.9)
        self.assertTrue(t.armed)

    def test_a_window_that_is_gone_does_not_keep_the_first_place(self):
        # T113 7: its look fails each time (window closed): others go first again.
        from concurrent.futures import Future
        from automation_errors import CaptureError
        from watch_board import Target
        t = Target(self.card('a'), 0)
        r = self.board_stub(t)
        t.quick_tells, t.future = True, Future()
        t.future.set_exception(CaptureError('closed'))
        r.collect(time.monotonic())
        self.assertFalse(t.quick_tells)

    def test_a_quick_look_runs_beside_the_precise_pass_during_a_detector_job(self):
        # 12-24, the same run: while the detector compares a large change one
        # card search may run; the precise pass took it each time and no
        # quick look ran for 1.4 s.
        from watch_board import DETECT_SHARE, Target

        class Busy:
            def done(self):
                return False
        cards = [Target(self.card('a'), i) for i in range(5)]
        r = self.board_stub(*cards)
        r.limit, r.detect_future = 12, Busy()
        cards[0].future, cards[0].future_heavy = Busy(), True
        cards[3].armed, cards[3].left_seq = False, 9      # it acted and its place changed: first
        submitted = []
        r.submit = lambda t, heavy, now: (submitted.append((t.order, heavy)),
                                          setattr(t, 'future', Busy()), setattr(t, 'future_heavy', heavy))
        r.schedule(time.monotonic())
        self.assertEqual(submitted, [(3, False)][:DETECT_SHARE])
        r.schedule(time.monotonic())                  # that one is still running: no more
        self.assertEqual(len(submitted), DETECT_SHARE)

    def test_a_found_card_waiting_to_act_is_searched_first(self):
        from watch_board import Target
        cards = [Target(self.card('a'), i) for i in range(4)]
        for i, t in enumerate(cards):
            t.checked_at = i
        cards[3].result = dict(found=True)          # found, result went stale
        r = self.board_stub(*cards)
        order = []
        r.submit = lambda t, heavy, now: (order.append(t.order), setattr(t, 'future', object()))
        r.heavy_due = lambda now, reserved=False: None
        r.schedule(time.monotonic())
        self.assertEqual(order[0], 3)

    def test_board_click_on_a_vanished_image_never_waits_or_ends_the_run(self):
        from watch_board import BoardRunner
        r = self.board_stub()
        self.assertFalse(r.retry_image_click(self.card('a')))
        r.confirm_target = lambda s, previous: None   # gone at the click
        r.report_wait = lambda *a: None
        src = self.card('a')
        r.own_step = src['id']
        with self.assertRaises(core.ImageLeft):
            r.locate_click(src, dict(found=True, box=(0, 0, 4, 4), point=(1, 1)), src, True)

    def test_scale_memory_kept_and_shared_on_the_screen(self):
        # F01: a 1.0 find no longer erases a remembered 125 %, and an image
        # without a size of its own tries the size another image was just
        # found at on this screen first.
        r = core.Runner.__new__(core.Runner)
        r.scale_memory = {}
        r.remember_scale('a', dict(found=True, scale=1.25, method=None))
        r.remember_scale('a', dict(found=True, scale=1.0, method='exact_rgb'))
        self.assertEqual(r.preferred_scale('a'), 1.25)
        self.assertEqual(r.preferred_scale('b'), 1.25)        # shared first look
        r.remember_scale('a', dict(found=False, scale=2.0))
        self.assertEqual(r.preferred_scale('a'), 1.25)        # a miss never changes it
        r.scale_memory[core.SCREEN_SCALE] = (1.5, time.monotonic() - core.SCREEN_SCALE_AGE - 1)
        self.assertIsNone(r.preferred_scale('b'))             # too old

    def test_always_changing_tiles_are_searched_at_a_limited_rate(self):
        # Found in the 1-hour soak (50 cards, a strip changing every frame):
        # every card was searched on every screen and new images waited
        # seconds behind them.
        import numpy as np
        import watch_board
        from watch_board import BoardRunner, Target
        r = BoardRunner.__new__(BoardRunner)
        r.heat, r.p = None, dict(images={})
        r.area = lambda step: None
        strip = np.zeros((10, 20), bool)
        strip[9] = True
        for _ in range(6):
            volatile = r.update_heat(strip)
        self.assertTrue(volatile[9].all() and not volatile[:9].any())
        t = Target(self.card('a'), 0)
        self.assertEqual(r.target_changed(t, strip, (0, 0), volatile), 'volatile')
        fresh = strip.copy()
        fresh[2, 3] = True
        self.assertIs(r.target_changed(t, fresh, (0, 0), volatile), True)
        # the shared rate: 40 cards waiting on the strip, one second of tokens
        cards = [Target(self.card('a'), k) for k in range(40)]
        for c in cards:                    # searched on screen 2, nothing new since
            c.volatile_seq, c.checked_seq, c.changed_seq, c.needs = 3, 2, 2, False
        r.targets, r.seq, r.limit = cards, 3, 999
        r.volatile_tokens, r.volatile_tokens_at = 0., time.monotonic() - 1.
        r.submit = lambda target, heavy, now: setattr(target, 'future', object())
        r.heavy_due = lambda now: None
        r.stats = dict(behind=0)
        r.schedule(time.monotonic())
        promoted = sum(c.changed_seq == 3 for c in cards)
        self.assertEqual(promoted, int(watch_board.VOLATILE_RATE))

    def test_card_states_follow_the_cycle(self):
        from watch_board import Target, state_of
        a, b = Target(self.card('a', stable=2), 0), Target(self.card('b'), 1)
        self.assertEqual(state_of(a), 'idle')
        a.result, a.hits = dict(box=(0, 0, 4, 4)), 1
        self.assertEqual(state_of(a), 'seen')
        a.hits = 2
        self.assertEqual(state_of(a), 'confirmed')
        # 12-22: queued only while every action slot is taken
        from unittest import mock
        import watch_board
        self.assertEqual(state_of(a, action_target=b), 'confirmed')
        with mock.patch.object(watch_board, 'ACTION_SLOTS', 1):
            self.assertEqual(state_of(a, action_target=b), 'queued')
            self.assertEqual(state_of(a, action_target=[b]), 'queued')
        a.armed, a.running, a.result = False, True, None
        self.assertEqual(state_of(a, action_target=a), 'running')
        a.running = False
        self.assertEqual(state_of(a), 'cooldown')
        a.armed = True
        self.assertEqual(state_of(a), 'idle')

    def test_what_it_waits_for_is_said_again_after_its_steps(self):
        """12-27: the steps of a node write over the status; '실행 중' stayed while it waited for the picture to come back."""
        from concurrent.futures import Future
        from watch_board import BoardRunner, Target
        r, t, done = BoardRunner.__new__(BoardRunner), Target(self.card('a'), 0), Future()
        done.set_result(True)
        said = []
        r.emit = lambda kind, value: said.append((kind, value))
        r.actions, t.running, t.armed, t.shown = {t: done}, True, False, 'board_rearm'
        r.finish_action()
        self.assertEqual((t.running, r.actions), (False, {}))
        self.assertEqual(said, [('waiting', (t.step['id'], 0, 'board_rearm', ''))])      # at once: no look may follow

    def test_priority_decides_who_acts_first(self):
        both = screen()
        both.paste(pattern(11), (40, 40))
        both.paste(pattern(12), (250, 200))
        clicks = self.run_board([screen(), both, both, both], [self.card('a', priority=7), self.card('b', priority=2)],
                                seconds=1.4)
        self.assertGreaterEqual(len(clicks), 2)
        self.assertEqual(clicks[0][2], (270, 214))

    def test_the_place_at_the_input_gate_follows_the_priority(self):
        from unittest import mock
        from watch_board import BoardRunner, Target
        r = BoardRunner.__new__(BoardRunner)
        r.targets = [Target(self.card(k, priority=p), n) for n, (k, p) in enumerate((('a', 7), ('b', 2), ('c', 7), ('d', 2)))]
        ranks = []
        for target in r.targets:
            ctx = mock.Mock()
            r.hand_over(ctx, target)
            ranks.append(ctx.row_rank)
            ctx.gate().reserve.assert_called_once()
        self.assertEqual(sorted(range(4), key=ranks.__getitem__), [1, 3, 0, 2])     # b, d, a, c
        self.assertLess(max(ranks), 1)

    def test_a_found_image_waits_a_little_for_one_of_better_priority(self):
        import watch_board
        from watch_board import BoardRunner, Target
        late, first = Target(self.card('a', priority=2), 0), Target(self.card('b', priority=7), 1)
        r = BoardRunner.__new__(BoardRunner)
        r.targets = [late, first]
        first.result, first.result_seq, first.seen_first, late.checked_seq = dict(box=(0, 0, 4, 4)), 5, 5, 4
        self.assertTrue(r.gives_way(first, 10.))
        self.assertFalse(r.gives_way(first, 10.01 + watch_board.GIVE_WAY))     # never longer than that
        first.seen_first = first.result_seq = 6                                # it came up anew
        self.assertTrue(r.gives_way(first, 20.))
        late.checked_seq = 6                                                   # looked at and not there
        self.assertFalse(r.gives_way(first, 20.))
        late.checked_seq = 4
        late.step['priority'] = 7                                              # the same priority: nobody waits
        self.assertFalse(r.gives_way(first, 20.))

    def test_nothing_is_clicked_on_an_empty_screen(self):
        self.assertEqual(self.run_board([screen()], [self.card('a'), self.card('b')], seconds=.8), [])


    def test_watching_goes_on_while_a_card_waits(self):
        a_only = screen()
        a_only.paste(pattern(11), (40, 40))
        both = a_only.copy()
        both.paste(pattern(12), (250, 200))
        seen = {}

        def hook(r, started):
            probe = r.probe

            def watched(s, image=None, **options):
                found = probe(s, image, **options)
                if found['found']:
                    seen.setdefault(s['image'], time.monotonic() - started)
                return found
            r.probe = watched
        wait = dict(core.step('delay'), seconds=1.5)
        key = dict(core.step('key'), key='f5')     # 12-22: a keeps its turn (a key follows its wait)
        clicks = self.run_board([screen(), a_only, a_only, both], [self.card('a', children=[wait, key]), self.card('b')],
                                seconds=2.8, hook=hook)
        a_click = next(t for t, _, point in clicks if point == (60, 54))
        b_click = next(t for t, _, point in clicks if point == (270, 214))
        self.assertLess(seen['b'], a_click + 1.2)       # found during a's wait
        self.assertGreaterEqual(b_click, a_click + 1.4)  # inputs still one after another

    def test_results_from_before_an_input_cannot_click(self):
        from watch_board import BoardRunner, Target
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        p['steps'] = [self.card('a')]
        p['board'] = True
        r = BoardRunner(p, lambda *_: None, capture=lambda roi: screen(), output=lambda *a: None)
        target = Target(r.p['steps'][0], 0)
        target.result, target.hits, target.result_epoch = dict(found=True, point=(1, 1)), 1, 0
        target.result_seq = target.changed_seq = r.seq = 3
        r.targets = [target]
        self.assertEqual(r.ready(), [target])
        target.box_changed_seq = r.seq = 4   # the pixels at its place changed after that screen
        self.assertEqual(r.ready(), [])
        target.box_changed_seq = 3            # a change elsewhere: fine while the result is recent
        target.result['read_at'] = time.monotonic()
        self.assertEqual(r.ready(), [target])
        target.result['read_at'] = time.monotonic() - 1   # ... but not once it is old
        self.assertEqual(r.ready(), [])
        r.seq = 3
        r.epoch = 1                      # an input was sent after its search started
        self.assertEqual(r.ready(), [])

    def test_a_result_counts_after_an_input_only_if_its_place_did_not_change(self):
        from watch_board import BoardRunner, Target, Frame
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        p['steps'] = [self.card('a')]
        p['board'] = True
        r = BoardRunner(p, lambda *_: None, capture=lambda roi: screen(), output=lambda *a: None)
        r.stats = dict(revalidated=0)
        target = Target(r.p['steps'][0], 0)
        target.result, target.hits = dict(found=True, point=(1, 1), read_at=time.monotonic()), 1
        target.result_seq, target.result_epoch, target.changed_seq = 5, 0, 5
        r.targets, r.epoch, r.seq = [target], 1, 6
        target.box_changed_seq = 6                           # its place changed on the screen read after the input
        r.latest = Frame(screen(), 6, {}, 0, (0, 0), 1)
        r.revalidate()
        self.assertEqual(r.ready(), [])
        target.box_changed_seq = 5                           # only elsewhere changed: its place is unchanged
        r.revalidate()
        self.assertEqual(r.ready(), [target])
        target.result_epoch = 0
        r.latest = Frame(screen(), 6, {}, 0, (0, 0), 0)      # no screen read since the input yet
        r.revalidate()
        self.assertEqual(r.ready(), [])

    def test_paused_board_sends_nothing_until_resumed(self):
        a_only = screen()
        a_only.paste(pattern(11), (40, 40))
        moments = {}

        def hook(r, started):
            r.paused.set()

            def resume():
                time.sleep(1.0)
                moments['resumed'] = time.monotonic() - started
                r.paused.clear()
            threading.Thread(target=resume, daemon=True).start()
        clicks = self.run_board([a_only], [self.card('a')], seconds=2.0, hook=hook)
        self.assertEqual(len(clicks), 1)
        self.assertGreaterEqual(clicks[0][0], moments['resumed'])

    def test_results_carry_their_scope_and_a_full_recheck_comes_due(self):
        import watch_board
        from watch_board import BoardRunner, Target
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        p['steps'] = [self.card('a')]
        p['board'] = True
        r = BoardRunner(p, lambda *_: None, capture=lambda roi: screen(), output=lambda *a: None)
        r.stats = dict(full_rechecks=0)
        target = Target(r.p['steps'][0], 0)
        r.targets, r.seq = [target], 1
        r.update(target, dict(found=True, point=(5, 5), box=(0, 0, 10, 10), status='found'), 1.0, 1, 0)
        self.assertEqual(target.result['scope'], 'screen')
        self.assertEqual((target.result['frame_id'], target.result['epoch']), (1, 0))
        target.result = None
        target.changes['old'] = 1
        target.needs = False
        r.full_recheck(target.full_at + watch_board.FULL_RECHECK + 1)
        self.assertEqual(target.changes, {})
        self.assertTrue(target.needs)

    def test_no_input_after_the_board_is_stopped(self):
        a_only = screen()
        a_only.paste(pattern(11), (40, 40))
        later = [dict(core.step('delay'), seconds=1.0), dict(core.step('key'), key='f5')]
        outputs = []
        self.run_board([screen(), a_only], [self.card('a', children=later)], seconds=.9, outputs=outputs)
        time.sleep(1.2)
        self.assertEqual([o for o in outputs if o[1] == 'key'], [])

    def test_a_label_clicked_at_another_size_is_gone_only_when_it_left(self):
        # Soak phase 3, 2026-12-19: cards read at 1.25 x never re-armed (11 of
        # 16 misses). What proves it left, and what must not (second click).
        from types import SimpleNamespace
        from test_accuracy import button
        from watch_board import BoardRunner, Target
        blue, green = (52, 120, 246), (22, 130, 80)
        shown = button('설정', blue, 1.25)
        place = (60, 50)

        def page(*items):
            frame = Image.new('RGB', (500, 300), (246, 248, 251))
            for image, at in items:
                frame.paste(image, at)
            return frame
        r = BoardRunner.__new__(BoardRunner)
        r.templates = {'a': Model(button('설정', blue))}
        t = Target(self.card('a'), 0)
        t.armed, t.quick_found = False, False
        t.acted_seq, t.left_seq, t.acted_image = 3, 4, 'a'
        t.acted_box = (*place, shown.width, shown.height)
        t.acted_pixels = np.asarray(page((shown, place)))
        cases = [('empty place', page(), True),
                 ('another label there', page((button('취소', blue, 1.25).resize(shown.size), place)), True),
                 ('moved', page((shown, (300, 200))), False),
                 ('moved, another label there',
                  page((shown, (300, 200)), (button('취소', blue, 1.25).resize(shown.size), place)), False),
                 ('only its color changed', page((button('설정', green, 1.25), place)), False),
                 ('still there', page((shown, place)), False)]
        for name, frame, gone in cases:
            with self.subTest(name):
                self.assertIs(r.label_gone(SimpleNamespace(cache={}, image=frame, seq=5, origin=(0, 0)), t), gone)
        # Clicked at the very edge of the monitor (12-24: 'cannot tell', never re-armed).
        for at in ((0, 0), (500 - shown.width, 300 - shown.height)):
            e = Target(self.card('a'), 0)
            e.acted_seq, e.left_seq, e.acted_image, e.acted_box = 3, 4, 'a', (*at, shown.width, shown.height)
            e.acted_pixels = np.asarray(page((shown, at)))
            for frame, gone in ((page(), True), (page((shown, at)), False), (page((button('설정', green, 1.25), at)), False)):
                self.assertIs(r.label_gone(SimpleNamespace(cache={}, image=frame, seq=5, origin=(0, 0)), e), gone)
        # Its box a pixel over the edge (12-24: 1441 of 1440), and one half outside.
        at = (100, 300 - shown.height)
        for box, gone in (((99, at[1] - 1, shown.width + 2, shown.height + 2), True), ((100, 280, shown.width, 40), None)):
            e.acted_box, e.acted_pixels = box, np.asarray(page((shown, at)))
            self.assertIs(r.label_gone(SimpleNamespace(cache={}, image=page(), seq=5, origin=(0, 0)), e), gone)
        # A screen read before its place changed, or a photo without a label, proves nothing.
        self.assertIsNone(r.label_gone(SimpleNamespace(cache={}, image=page(), seq=3, origin=(0, 0)), t))
        plain = Image.radial_gradient('L').resize((60, 40)).convert('RGB')
        r.templates = {'a': Model(plain)}
        self.assertIsNone(r.label_gone(SimpleNamespace(cache={}, image=page(), seq=5, origin=(0, 0)), t))

    def test_an_image_swapped_while_waiting_to_click_is_not_clicked(self):
        # engine-rework §5: card a is found together with b; b acts first and
        # holds the input for 1.2 s; meanwhile another image takes a's place.
        # The click for a must not be sent on what is now another image.
        both = screen()
        both.paste(pattern(11), (40, 40))
        both.paste(pattern(12), (250, 200))
        swapped = both.copy()
        swapped.paste(pattern(13), (40, 40))
        hold = dict(core.step('delay'), seconds=1.2)
        # 12-22: a key after the wait, so b keeps the input turn through it (a
        # card that waits before a click gives way: test_complex.CardsAtOnce)
        key = dict(core.step('key'), key='f5')
        clicks = self.run_board([screen(), both, both] + [swapped] * 10,
                                [self.card('a', priority=5), self.card('b', priority=1, children=[hold, key])],
                                seconds=2.8)
        points = [c[2] for c in clicks]
        self.assertIn((270, 214), points)
        # a may be first by a moment, while its image is there (12-25, a busy
        # computer); from .75 s on another image is in its place.
        self.assertFalse([c for c in clicks if c[2] == (60, 54) and c[0] >= .75], clicks)

    def test_an_image_that_only_moves_is_never_clicked_at_its_old_place(self):
        # engine-rework §5: the image moves without disappearing first. A
        # click on the old place after the move, or two clicks on one place,
        # would be a stale or duplicate click.
        first, moved = screen(), screen()
        first.paste(pattern(11), (40, 40))
        moved.paste(pattern(11), (250, 200))
        clicks = self.run_board([screen(), first, first, first] + [moved] * 8, [self.card('a')], seconds=3.0)
        old = [t for t, _, point in clicks if point == (60, 54)]
        new = [t for t, _, point in clicks if point == (270, 214)]
        self.assertEqual(len(old), 1, clicks)
        self.assertLessEqual(len(new), 1, clicks)
        self.assertLess(old[0], 1.0 + .5)          # the old place only while it was shown there

    def test_a_board_run_again_after_stop_starts_clean(self):
        # engine-rework §5 (restart after exit): the second run acts on the
        # image once like the first, and no thread of the first run is left.
        a_only = screen()
        a_only.paste(pattern(11), (40, 40))
        def own():        # (the search and OCR threads are shared by all tabs and stay)
            return [t.name for t in threading.enumerate() if not t.name.startswith(
                ('Image Macro search', 'Image Macro OCR'))]
        before = own()
        for run in range(2):
            with self.subTest(run=run):
                clicks = self.run_board([screen(), a_only], [self.card('a')], seconds=1.2)
                self.assertEqual(len(clicks), 1, clicks)
        # (a search running when it stopped ends on its own; none may stay)
        until = time.monotonic() + 10
        while len(own()) > len(before) and time.monotonic() < until:
            time.sleep(.05)
        self.assertLessEqual(len(own()), len(before), own())


if __name__ == '__main__':
    unittest.main()
