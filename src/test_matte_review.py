"""Counter-examples of the second independent review (T09, 2026-12-19):
pictures with transparency and places refused as another label, up to the
second click they led to."""
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import core
import gate
import recognition
from recognition import Model, search_regions
from test_accuracy import button
from test_matte import SIZE, logo, look, page, photo, registered

SCALES = (.8, .9, 1., 1.1, 1.2)


def regions_of(*rects):
    return [dict(rect=r, dpi=96, device=str(i)) for i, r in enumerate(rects)]


def stick(screen, mark, at):
    screen = screen.copy()
    screen.paste(mark, at, mark if mark.mode == 'RGBA' else None)
    return screen


class Coordinates(unittest.TestCase):
    def test_two_alike_places_are_held_on_any_monitor(self):
        target = button('저장', (52, 120, 246))
        model = Model(target)
        wide = Image.new('RGB', (1280, 400), (246, 248, 251))
        for x in (700, 1000):
            wide.paste(target, (x, 150))
        for origin in ((0, 0), (-640, 0), (-640, -200)):
            ox, oy = origin
            for name, regions in dict(
                    two=regions_of((ox, oy, 640, 400), (ox + 640, oy, 640, 400)),
                    part=regions_of((ox + 660, oy + 100, 600, 200))).items():
                for quick in (True, False):
                    with self.subTest(origin=origin, regions=name, quick=quick):
                        r = search_regions(wide, model, regions, origin, SCALES, 96, .9, (.5, .5),
                                           quick=quick, fast=True)
                        self.assertEqual(r['status'], 'ambiguous', r['reason'])

    def test_refused_places_are_told_in_screen_coordinates(self):
        mark, other = logo('작업 18'), logo('작업 10')
        model, _ = registered(mark)
        screen = stick(stick(page(), other, (40, 120)), other, (330, 220))
        for origin in ((0, 0), (-640, 30)):
            for quick in (True, False):
                with self.subTest(origin=origin, quick=quick):
                    r = search_regions(screen, model, regions_of((*origin, *SIZE)), origin, SCALES, 96, .9, (.5, .5),
                                       quick=quick, fast=True)
                    self.assertFalse(r['found'])
                    places = gate.refused_places(r)
                    for at in ((40, 120), (330, 220)):
                        self.assertTrue(any(abs(b[0] - origin[0] - at[0]) <= 8 and abs(b[1] - origin[1] - at[1]) <= 8
                                            for b in places), places)


class Sizes(unittest.TestCase):
    def test_an_exact_match_on_one_monitor_does_not_end_the_other(self):
        # Two of them, one enlarged on the second monitor: both are looked at.
        mark = logo()
        model, _ = registered(mark)
        wide = Image.new('RGB', (1280, 400), (70, 150, 90))
        wide = stick(wide, mark, (100, 100))
        wide = stick(wide, mark.resize((144, 53), Image.LANCZOS), (900, 200))
        import recognition_matte
        hits = recognition_matte.search(np.asarray(wide), model, regions_of((0, 0, 640, 400), (640, 0, 640, 400)), (0, 0),
                                        lambda r: (1., 1.2), .9, (.5, .5), point=lambda b, o: b[:2])
        self.assertEqual({h['monitor'] for h in hits}, {'0', '1'})

    def test_kept_sizes_are_bounded(self):
        import recognition_matte
        model, _ = registered(logo())
        for w in range(300, 1500, 50):
            recognition_matte.variant(model, w, w // 3)
        kept = model._matte_variants.values()
        self.assertLessEqual(sum(a.size for _, a in kept), recognition_matte.VARIANT_PIXELS)


class ChangedPart(unittest.TestCase):
    def test_a_refusal_in_the_changed_part_is_not_lost(self):
        from types import SimpleNamespace
        from core_search import SearchMixin
        mark, other = logo('작업 18'), logo('작업 10')
        model, _ = registered(mark)
        r = SearchMixin.__new__(SearchMixin)
        r.probe_cache = SimpleNamespace()
        s = dict(scales=SCALES, threshold=.9, offset=(.5, .5))

        def see(screen):
            return r.search_changed(screen, model, regions_of((0, 0, *SIZE)), (0, 0), s, 96, 'k', lambda: None,
                                    dict(quick=True, fast=True))
        self.assertEqual(gate.refused_places(see(page())), [])
        shown = stick(page(), other, (40, 120))
        self.assertTrue(gate.refused_places(see(shown)))
        # Another part changes: the refused place is still known.
        elsewhere = stick(shown, Image.new('RGB', (30, 30), (200, 30, 30)), (580, 360))
        self.assertTrue(gate.refused_places(see(elsewhere)))
        # It goes: no longer told.
        self.assertEqual(gate.refused_places(see(page())), [])


class ReviewT11(unittest.TestCase):
    def test_a_refused_place_cut_by_the_searched_part_is_kept(self):
        from types import SimpleNamespace
        from core_search import SearchMixin
        from recognition import _result
        r = SearchMixin.__new__(SearchMixin)
        r.probe_cache = SimpleNamespace()
        model, _ = registered(logo())
        s = dict(scales=(1.,), threshold=.9, offset=(.5, .5))
        place, answers = (100, 100, 120, 44), []
        answers += [_result('incomplete', '기본 후보 확인 · 정밀 검색 대기', dict(recognition.NO_MATCH, refused_boxes=[place])),
                    _result('incomplete', '기본 후보 확인 · 정밀 검색 대기')]
        parts = []

        def searched(frame, template, regions, *a, **k):
            parts.append(regions[0]['rect'])
            return answers[len(parts) - 1]
        with patch.dict(SearchMixin.search_changed.__globals__, search_regions=searched):
            def see(screen):
                return r.search_changed(screen, model, regions_of((0, 0, 2400, 1400)), (0, 0), s, 96, 'k', lambda: None, {})
            wide = Image.new('RGB', (2400, 1400), (235, 235, 238))
            see(wide)
            got = see(stick(wide, Image.new('RGB', (12, 12), (200, 30, 30)), (520, 110)))
        x, y, w, h = parts[1]
        self.assertTrue(x < 220 and x > 100, parts)          # the part cuts the place
        self.assertEqual(gate.refused_places(got), [place])

    def test_the_thorough_look_tells_what_it_refuses(self):
        mark = logo()
        model, _ = registered(mark)
        hit = recognition._result('found', '발견', dict(score=.9, box=(211, 147, 120, 44), point=(271, 169), scale=1.,
                                                      method='matte'))

        def only_thorough(*a, thorough=False, **k):
            return dict(hit) if thorough else recognition._result('not_found', '일치하는 이미지 없음')
        with patch.object(recognition, 'matte_search', only_thorough), \
                patch.object(gate, 'swapped_glyph', lambda *a, **k: True):
            r = search_regions(photo(), model, regions_of((0, 0, *SIZE)), (0, 0), SCALES, 96, .9, (.5, .5),
                               quick='proof', fast=True)
        self.assertFalse(r['found'])
        self.assertEqual(gate.refused_places(r), [(211, 147, 120, 44)])

    def test_a_masked_match_on_nothing_is_dropped(self):
        mark = logo()
        model, _ = registered(mark)
        model.mask = np.where(np.asarray(mark)[..., 3] > 127, 255, 0).astype(np.uint8)
        hit = recognition._result('found', '발견', dict(score=.96, box=(100, 90, 120, 44), point=(160, 112), scale=1.,
                                                      method='masked'))
        for shown, expected in ((page(), False), (stick(page(), mark, (100, 90)), True)):
            with patch.object(recognition, 'matte_search', lambda *a, **k: recognition._result('not_found', '')), \
                    patch.object(recognition, 'masked_search', lambda *a, **k: dict(hit)):
                r = search_regions(shown, model, regions_of((0, 0, *SIZE)), (0, 0), SCALES, 96, .9, (.5, .5), fast=True)
            self.assertEqual(r['found'], expected)

    def test_too_large_pictures_are_stopped_at_the_header(self):
        import os
        import tempfile
        import image_files
        folder = tempfile.mkdtemp()
        wide, big = os.path.join(folder, 'w.png'), os.path.join(folder, 'b.png')
        Image.new('L', (8001, 4)).save(wide)
        with self.assertRaises(ValueError):
            image_files.load_image(wide)
        Image.new('RGBA', (2500, 1700), (9, 9, 9, 100)).save(big)
        self.assertIsNone(image_files.load_alpha(big))


class PausedBeforeTheFirstInput(unittest.TestCase):
    def run_card(self, leaves):
        from test_v67 import Board, pattern, screen
        import watch_board
        shown = screen()
        shown.paste(pattern(11), (40, 40))
        now = dict(frame=shown)
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        p['steps'] = [dict(core.step('image'), image='a', image_action='actions', before=.6,
                           children=[dict(core.step('key'), key='f6')])]
        p['board'], p['workflow_repeats'] = True, 1
        sent = []
        r = watch_board.BoardRunner(p, lambda *_: None, capture=lambda roi: now['frame'] if roi is None else now['frame'].crop(
            (roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3])), output=lambda kind, *a: sent.append(kind))
        acted = threading.Event()
        confirm = r.confirm_target

        def confirmed(*a, **k):
            out = confirm(*a, **k)
            if out is not None and not acted.is_set():
                r.paused.set()
                acted.set()
            return out
        r.confirm_target = confirmed
        thread = threading.Thread(target=r.run)
        thread.start()
        self.assertTrue(acted.wait(5))
        time.sleep(.2)
        if leaves:
            now['frame'] = screen()
        self.assertEqual(sent, [])
        r.paused.clear()
        time.sleep(1.5)
        r.cancel.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        return sent

    def test_no_key_for_an_image_that_left_while_paused(self):
        self.assertEqual(self.run_card(True), [])

    def test_the_key_when_it_is_still_there(self):
        self.assertEqual(self.run_card(False), ['key'])


class Clicks(unittest.TestCase):
    """Whole board runs on a replayed native screen: how often is it clicked?"""
    def clicks(self, frames, asset, seconds):
        import desktop
        from watch_board import BoardRunner
        p = core.project()
        p['images']['a'] = asset
        p['steps'] = [dict(core.step('image'), image='a', image_action='click')]
        p['board'], p['workflow_repeats'] = True, 1
        clicks, started = [], time.monotonic()
        full = (0, 0, *SIZE)

        def capture(roi):
            frame = frames[min(len(frames) - 1, int((time.monotonic() - started) / .4))]
            return frame if roi is None else frame.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))
        with patch.object(desktop, 'bounds', lambda: full), \
                patch.object(desktop, 'monitors', lambda: regions_of(full)), \
                patch.object(desktop, 'capture_metadata', lambda roi=None: dict(dpi=96)):
            r = BoardRunner(p, lambda *_: None, capture=capture,
                            output=lambda kind, *args: clicks.append((round(time.monotonic() - started, 2), kind, args[:2])))
            r.native_capture = True
            r.read_screen = lambda: capture(None)      # (native reads the real desktop)
            thread = threading.Thread(target=r.run)
            thread.start()
            time.sleep(seconds)
            r.cancel.set()
            thread.join(5)
            self.assertFalse(thread.is_alive())
        return [c for c in clicks if c[1] == 'configured_click']

    def test_a_photo_behind_it_now_is_no_second_appearance(self):
        mark = logo()
        _, asset = registered(mark)
        for seed in (3, 8):
            with self.subTest(seed=seed):
                plain, behind = stick(page(), mark, (211, 147)), stick(photo(seed), mark, (211, 147))
                clicks = self.clicks([page(), plain, plain, behind, behind, behind, plain, plain], asset, 4.2)
                self.assertEqual(len(clicks), 1, clicks)

    def test_moved_onto_a_photo_is_no_second_appearance(self):
        mark = logo()
        _, asset = registered(mark)
        plain, moved = stick(page(), mark, (211, 147)), stick(photo(), mark, (60, 300))
        clicks = self.clicks([page(), plain, plain, moved, moved, moved, plain, plain], asset, 4.2)
        self.assertEqual(len(clicks), 1, clicks)

    def test_gone_and_back_is_clicked_again(self):
        mark = logo()
        _, asset = registered(mark)
        plain = stick(page(), mark, (211, 147))
        clicks = self.clicks([page(), plain, plain, page(), page(), page(), plain, plain, plain], asset, 4.6)
        self.assertEqual(len(clicks), 2, clicks)


class Options(unittest.TestCase):
    def test_color_off_and_thin_logo_without_a_mask(self):
        thin = logo('', (200, 60, 40, 255))
        model, asset = registered(thin)
        screen = stick(page((70, 150, 90)), thin, (200, 150))
        self.assertTrue(look(screen, model)['found'])
        self.assertFalse(look(page((70, 150, 90)), model)['found'])
        gray = logo('', (110, 110, 110, 255))
        shown = stick(page(), gray, (200, 150))
        r = search_regions(shown, model, regions_of((0, 0, *SIZE)), (0, 0), SCALES, 96, .9, (.5, .5), fast=True, color=True)
        self.assertFalse(r['found'])

    def test_exact_pixels_mode_does_not_use_the_transparency(self):
        mark = logo()
        _, asset = registered(mark)
        model = core.model_for(dict(asset, strict=True))
        self.assertTrue(model.strict)
        self.assertFalse(look(stick(photo(), logo('작업 10'), (211, 147)), model)['found'])

    def test_the_comparison_in_the_editor_searches_like_the_run(self):
        import capture_mode
        mark = logo(color=(255, 255, 255, 255))
        _, asset = registered(mark)
        screen = stick(page((30, 60, 120)), mark, (100, 200))
        image, mask = core.decode_image(asset['data']), core.decode_mask(asset.get('mask'))
        r = capture_mode.compare(screen, image, mask, alpha=core.decode_mask(asset['alpha']))
        self.assertIn(r['verdict'].split('+')[0], ('found', 'both', 'cutout_only'))


if __name__ == '__main__':
    unittest.main()
