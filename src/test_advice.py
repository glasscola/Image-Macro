import time
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import core
import image_advice


def label(text, width=None, color=(36, 78, 208)):
    font = ImageFont.truetype('malgun.ttf', 18)
    w = width or 16 + round(font.getlength(text))
    im = Image.new('RGB', (w, 34), color)
    ImageDraw.Draw(im).text((8, 5), text, font=font, fill='white')
    return im


def photo(seed=3, size=(120, 90)):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (size[1] // 6, size[0] // 6, 3), np.uint8)
    im = Image.fromarray(base).resize(size, Image.BICUBIC)
    d = ImageDraw.Draw(im)
    for k in range(12):
        d.ellipse((k * 9, k * 5, k * 9 + 30, k * 5 + 22), outline=tuple(int(v) for v in rng.integers(0, 255, 3)), width=2)
    return im


def project(**images):
    p = core.project()
    for key, im in images.items():
        p['images'][key] = dict(name=key, data=core.encode_image(im), dpi=96)
        p['steps'].append(dict(core.step('image'), image=key, name=key))
    return p


class Analyze(unittest.TestCase):
    def test_kinds_and_advice(self):
        p = project(plain=Image.new('RGB', (40, 30), (200, 200, 200)), pic=photo(),
                    tiny=label('x', 9).crop((0, 0, 9, 9)))
        steps = {s['image']: s for s in p['steps']}
        plain = image_advice.analyze(p, steps['plain'])
        self.assertEqual(plain['kind'], 'plain')
        self.assertIn('anchor', [a['key'] for a in plain['advice']])
        self.assertEqual(image_advice.analyze(p, steps['pic'])['kind'], 'photo')
        self.assertIn('small', [a['key'] for a in image_advice.analyze(p, steps['tiny'])['advice']])

    def test_small_label_is_advised_to_include_its_surroundings(self):
        # F6 measurement: no automatic enlarging; small labels (< 24 px) are
        # advised to be captured with their surroundings, icons >= 12 px not.
        lab = Image.new('RGB', (60, 20), (250, 250, 252))
        ImageDraw.Draw(lab).text((4, 0), '저장', font=ImageFont.truetype('malgun.ttf', 14), fill=(20, 20, 20))
        p = project(lab=lab, icon=photo().resize((20, 20)))
        steps = {s['image']: s for s in p['steps']}
        r = image_advice.analyze(p, steps['lab'])
        self.assertEqual(r['kind'], 'text')
        self.assertIn('small', [a['key'] for a in r['advice']])
        r = image_advice.analyze(p, steps['icon'])
        self.assertNotIn('small', [a['key'] for a in r['advice']])

    def test_recommendations_carry_values_and_change_nothing(self):
        p = project(btn=label('저장하기'))
        s = p['steps'][0]
        s.update(threshold=.7, color_match=False)
        before = dict(s)
        out = image_advice.analyze(p, s, monitors_dpi=[120])
        advice = {a['key']: a for a in out['advice']}
        self.assertEqual(advice['threshold']['values'], dict(threshold=.9))
        self.assertEqual(advice['color']['values'], dict(color_match=True))
        self.assertNotIn('dpi120', advice)                # with the usual sizes this one is tried anyway (12-26)
        self.assertEqual(s, before)
        s['scales'] = [1.]
        advice = {a['key']: a for a in image_advice.analyze(p, s, monitors_dpi=[120])['advice']}
        self.assertIn(1.25, advice['dpi120']['values']['scales'])
        s.update(before)
        self.assertNotIn('mask', advice)                  # a plain button: its edge is the button
        icon = Image.new('RGB', (40, 40), 'white')
        ImageDraw.Draw(icon).ellipse((6, 6, 34, 34), fill=(200, 40, 40))
        q = project(icon=icon)
        self.assertIn('mask', [a['key'] for a in image_advice.analyze(q, q['steps'][0])['advice']])


class Conflicts(unittest.TestCase):
    def test_inside_and_same(self):
        save, save_more = label('저장', 60), label('저장하기', 100)
        save_more.paste(save.crop((0, 0, 60, 34)), (0, 0))      # '저장' is the left part of '저장하기'
        p = project(save=save, more=save_more, other=label('취소'), twin=label('취소'), pic=photo())
        found = {(c['a'], c['b']): c for c in image_advice.conflicts(p)}
        self.assertIn(('save', 'more'), found)
        self.assertEqual(found[('save', 'more')]['kind'], 'inside')
        self.assertIn(('other', 'twin'), found)
        self.assertEqual(found[('other', 'twin')]['kind'], 'same')
        self.assertFalse(any('pic' in k for k in found))
        im = image_advice.compare_image(p, 'other', 'twin')
        self.assertGreater(im.width, 100)

    def test_board_holds_the_smaller_card_on_the_larger_image(self):
        from watch_board import BoardRunner, Target, inside_pairs
        save, save_more = label('저장', 60), label('저장하기', 100)
        save_more.paste(save.crop((0, 0, 60, 34)), (0, 0))
        p = project(save=save, more=save_more)
        self.assertEqual(inside_pairs(p, p['steps']), {('save', 'more')})
        r = BoardRunner.__new__(BoardRunner)
        small, large = Target(p['steps'][0], 0), Target(p['steps'][1], 1)
        r.targets, r.conflict_pairs, r.epoch, r.seq = [small, large], {('save', 'more')}, 0, 3
        for t, box in ((small, (100, 50, 60, 34)), (large, (100, 50, 100, 34))):
            t.result = dict(box=box, point=(box[0] + 10, box[1] + 10), read_at=time.monotonic())
            t.box, t.hits, t.result_seq, t.result_epoch = box, 1, 3, 0
        self.assertEqual(r.ready(), [large])          # '저장' is held on '저장하기'
        large.box = (400, 300, 100, 34)                # seen elsewhere: both may act
        large.result['box'] = large.box
        self.assertEqual(set(r.ready()), {small, large})


class MaskQuality(unittest.TestCase):
    def test_quality_warns_about_erased_text_and_pieces(self):
        import masks
        icon = Image.new('RGB', (60, 40), 'white')
        d = ImageDraw.Draw(icon)
        d.rounded_rectangle((6, 6, 54, 34), radius=6, fill=(36, 78, 208))
        d.text((14, 10), 'OK', fill='white', font=ImageFont.truetype('malgun.ttf', 16))
        good = masks.auto(icon)
        self.assertEqual(masks.quality(icon, good), [])
        bad = masks.brush(good, 30, 20, 14, False)           # the label erased
        self.assertTrue(masks.quality(icon, bad))
        dots = Image.new('L', (60, 40), 0)
        for k in range(20):
            dots.paste(255, (3 * k, (k % 4) * 9, 3 * k + 2, (k % 4) * 9 + 2))
        self.assertTrue(any('조각' in w for w in masks.quality(icon, dots)))
        self.assertEqual(masks.quality(icon, None), [])



class Bulk(unittest.TestCase):
    def test_only_changed_fields_are_written(self):
        import bulk_edit
        steps = [dict(core.step('image'), image='a', threshold=.8, priority=3),
                 dict(core.step('image'), image='b', threshold=.95), dict(core.step('key'))]
        chosen = bulk_edit.image_steps(steps, {s['id'] for s in steps})
        self.assertEqual(len(chosen), 2)                       # the key step has no image
        values = bulk_edit.values_of(dict(threshold='0.9 · 기본', color_match=bulk_edit.KEEP,
                                          scales='넓게 (0.5~2배)'))
        self.assertEqual(set(values), {'threshold', 'scales'})
        bulk_edit.apply(chosen, values)
        self.assertEqual([s['threshold'] for s in chosen], [.9, .9])
        self.assertEqual(chosen[0]['priority'], 3)              # untouched
        self.assertIsNot(chosen[0]['scales'], chosen[1]['scales'])



class StoredDescription(unittest.TestCase):
    def test_kind_and_text_are_stored_and_reused(self):
        from unittest import mock
        import recognition_text
        asset = dict(name='a', data=core.encode_image(label('저장하기')))
        core.describe_asset(asset)
        self.assertIn(asset['kind'], image_advice.KIND_TEXT)
        self.assertIsInstance(asset['text'], str)
        asset['text'] = '저장하기'
        with mock.patch.object(recognition_text.text_ocr, 'read_text', side_effect=AssertionError('OCR')):
            self.assertEqual(recognition_text.stable_text(core.model_for(asset)), '저장하기')
        old = dict(name='b', data=asset['data'])            # projects saved before v67
        self.assertFalse(hasattr(core.model_for(old), '_stable_text'))

    def test_a_work_with_any_kind_of_picture_is_saved_opened_run_and_kept(self):
        """12-25: a photo or a nearly plain picture could be put in a work that
        then could not be saved or run, and the library called it damaged."""
        import copy
        import tempfile
        from pathlib import Path
        import numpy as np
        from PIL import ImageFilter
        import image_library
        noise = np.random.default_rng(1).integers(0, 255, (24, 40, 3), np.uint8)
        photo = Image.fromarray(noise).resize((360, 160), Image.BICUBIC)
        pictures = dict(photo=photo, plain=photo.filter(ImageFilter.GaussianBlur(60)), text=label('저장하기'),
                        icon=photo.crop((0, 0, 30, 30)), button=photo.crop((0, 0, 100, 34)))
        cut = Image.new('L', photo.size, 0)
        cut.paste(255, (40, 30, 300, 130))
        found = set()
        with tempfile.TemporaryDirectory() as box:
            for name, im in pictures.items():
                for mask in (None, cut.resize(im.size)):
                    asset = dict(name=name, data=core.encode_image(im), dpi=144)
                    if mask:
                        asset.update(mask=core.encode_mask(mask), mask_source='manual')
                    core.describe_asset(asset)
                    found.add(asset.get('kind'))
                    p = core.project()
                    p['images']['a'], step = asset, dict(core.step('image'), image='a')
                    p['steps'].append(step)
                    path = Path(box) / 'work.imacro'
                    core.save(p, path)
                    self.assertEqual(core.load(path)['images']['a']['data'], asset['data'])
                    core.Runner(copy.deepcopy(p), lambda *_: None, output=lambda *_: None)
                    store = image_library.Store(Path(box) / 'library')
                    self.assertIsNotNone(store.small(store.add(asset)), (name, asset.get('kind')))
        self.assertLessEqual({'photo', 'plain'}, found)
        import inspect
        import re
        import image_kind
        self.assertLessEqual(set(re.findall(r"return '(\w+)'", inspect.getsource(image_kind.kind_of))), set(core.IMAGE_KINDS))


if __name__ == '__main__':
    unittest.main()
