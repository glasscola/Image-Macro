"""v67 stage 2: one judgement (gate.py), result codes, collect-then-decide, masked checks."""
import unittest
import numpy as np
from PIL import Image, ImageDraw

import gate
import recognition as R
from recognition import Model


def regions(im):
    return [dict(rect=(0, 0, im.width, im.height), dpi=96, device='t')]


class Codes(unittest.TestCase):
    def test_every_result_has_a_code(self):
        r = R._result('not_found', '일치하는 이미지 없음')
        self.assertEqual(r['code'], 'none')
        self.assertEqual(R._result('ambiguous', '여러 모니터에서 후보 여러 개')['code'], 'rival')
        self.assertEqual(R._result('not_found', '글자가 다름')['code'], 'text')

    def test_empty_reads_the_code_not_the_text(self):
        r = R._result('incomplete', '기본 후보 확인 · 정밀 검색 대기')
        self.assertTrue(gate.empty(r))
        r['reason'] = 'reworded message'           # D14: rewording changes nothing
        self.assertTrue(gate.empty(r))
        self.assertFalse(gate.empty(R._result('not_found', '모양은 같지만 색이 다름')))
        self.assertFalse(gate.empty(R._result('incomplete', '후보 검사 한도 도달')))

    def test_dirty_tiles_uses_gate(self):
        import dirty_tiles
        self.assertTrue(dirty_tiles.empty(R._result('not_found', '추가 후보 없음')))


class Recheck(unittest.TestCase):
    def test_radius_is_at_least_8_and_a_quarter_of_the_short_side(self):
        self.assertEqual(gate.recheck_radius(20, 20), 8)
        self.assertEqual(gate.recheck_radius(200, 60), 15)


class Tiles(unittest.TestCase):
    def test_a_changed_part_fails_even_when_the_whole_correlates(self):
        rng = np.random.default_rng(1)
        ref = rng.integers(0, 255, (40, 160)).astype(np.float32)
        same = ref + rng.normal(0, 5, ref.shape).astype(np.float32)
        self.assertTrue(gate.tiles_agree(same, ref))
        other = same.copy()
        other[:20, 120:] = 255 - other[:20, 120:]    # one tile inverted
        self.assertFalse(gate.tiles_agree(other, ref))


class CollectThenDecide(unittest.TestCase):
    def test_direct_hit_decides_at_once(self):
        calls = []

        def examine(stage):
            calls.append(stage)
            return R._result('found', '발견', dict(score=1., box=(0, 0, 10, 10), point=(5, 5), scale=1,
                                                method='exact_rgb'))
        self.assertTrue(R.collect_then_decide(examine, ['a', 'b'])['found'])
        self.assertEqual(calls, ['a'])

    def test_indirect_hit_elsewhere_is_a_hold(self):
        boxes = {'a': (0, 0, 10, 10), 'b': (200, 0, 10, 10)}

        def examine(stage):
            return R._result('found', '발견', dict(score=.95, box=boxes[stage], point=(0, 0), scale=1,
                                                method='silhouette'))
        self.assertEqual(R.collect_then_decide(examine, ['a', 'b'])['status'], 'ambiguous')

    def test_indirect_hit_confirmed_at_the_same_place(self):
        def examine(stage):
            return R._result('found', '발견', dict(score=.95, box=(2, 1, 10, 10), point=(7, 6), scale=1,
                                                method='silhouette'))
        self.assertTrue(R.collect_then_decide(examine, ['a', 'b'])['found'])


class Masked(unittest.TestCase):
    def shape(self, color):
        im = Image.new('RGB', (40, 40), (255, 255, 255))
        mask = Image.new('L', (40, 40), 0)
        ImageDraw.Draw(im).ellipse((4, 4, 35, 35), fill=color)
        ImageDraw.Draw(mask).ellipse((4, 4, 35, 35), fill=255)
        return im, mask

    def test_plain_shape_is_not_found_inside_a_large_area_of_its_color(self):
        im, mask = self.shape((200, 30, 30))
        screen = Image.new('RGB', (400, 300), (240, 240, 240))
        ImageDraw.Draw(screen).rectangle((100, 80, 300, 220), fill=(200, 30, 30))
        r = R.search_regions(screen, Model(im, mask=mask), regions(screen), (0, 0), (1.,), 96, .9, (.5, .5))
        self.assertFalse(r['found'])

    def test_plain_shape_on_another_background_is_found(self):
        im, mask = self.shape((200, 30, 30))
        screen = Image.new('RGB', (400, 300), (30, 30, 90))
        ImageDraw.Draw(screen).ellipse((154, 104, 185, 135), fill=(200, 30, 30))
        r = R.search_regions(screen, Model(im, mask=mask), regions(screen), (0, 0), (1.,), 96, .9, (.5, .5))
        self.assertTrue(r['found'])
        self.assertLessEqual(abs(r['point'][0] - 170), 3)


class DiagnosticsResources(unittest.TestCase):
    def test_samples_cpu_memory_threads(self):
        import diagnostics
        diagnostics.reset()
        last = diagnostics.sample_resources()
        sum(range(200000))
        diagnostics.sample_resources(last)
        r = diagnostics._resource_summary()
        self.assertEqual(r['samples'], 2)
        self.assertGreater(r['mem_start'], 10)
        self.assertGreaterEqual(r['threads_max'], 1)
        diagnostics.reset()



class DetailCheck(unittest.TestCase):
    def test_a_plain_strip_with_the_same_layout_is_refused(self):
        # Found in the photo set: a notebook edge (light over dark) matched a
        # panorama (sky over town) at 0.75 x; the fine detail did not agree.
        import numpy as np
        from gate import detail_agrees
        rng = np.random.default_rng(5)
        ref = np.zeros((45, 128), np.float32)
        ref[:20] = 200
        ref[20:] = 60
        ref += rng.normal(0, 18, ref.shape).astype(np.float32)
        strip = np.zeros_like(ref)
        strip[:22] = 190
        strip[22:] = 50
        self.assertFalse(detail_agrees(strip + rng.normal(0, 1, ref.shape).astype(np.float32), ref))
        self.assertTrue(detail_agrees(ref * .8 + 10, ref))


    def test_masked_color_compares_the_pattern_in_its_own_color(self):
        # Found in the photo set: a mostly white logo with grey letters was
        # clicked on a pale area where a purple bar lay under its letters.
        import numpy as np
        from recognition import _masked_color
        logo = np.full((40, 120, 3), 250, np.uint8)
        logo[15:25, 10:110] = 128                     # grey letters
        mask = np.full((40, 120), 255, np.uint8)
        bar = np.full((40, 120, 3), (226, 234, 233), np.uint8)
        bar[15:25, 10:110] = (140, 100, 150)          # purple
        self.assertTrue(_masked_color(bar, logo, mask))
        same = logo.astype(np.int16) - 6
        self.assertFalse(_masked_color(same.clip(0, 255).astype(np.uint8), logo, mask))


if __name__ == '__main__':
    unittest.main()
