"""The detector of the many-image watch (change_detector, watch_board)."""
import unittest
from types import SimpleNamespace

import numpy as np
from PIL import Image

from change_detector import Card, detect
from dirty_tiles import changed_tiles
from recognition import Model
from test_accuracy import button
from watch_board import BoardRunner

BLUE, GREEN = (52, 120, 246), (40, 160, 90)
PAGE = (246, 248, 251)


def look(words, shown, color=BLUE, deliver=None):
    cards = [Card(i, w, Model(button(w, color)), .9, (.5, .5), True, (1.,), None) for i, w in enumerate(words)]
    before = Image.new('RGB', (1400, 700), PAGE)
    after = before.copy()
    places = {}
    for n, (word, c) in enumerate(shown):
        at = (40 + n % 4 * 330, 40 + n // 4 * 160)
        after.paste(button(word, c), at)
        places.setdefault((word, c), []).append(at)
    old, new = np.asarray(before), np.asarray(after)
    results, _, stats = detect(after, new, old, changed_tiles(old, new), (0, 0), cards, (), lambda: None,
                               budget=60, deliver=deliver)
    return {words[k]: r['box'][:2] for k, r in results}, places, stats


class Detector(unittest.TestCase):
    def test_buttons_of_one_style_appearing_together_each_find_their_own_place(self):
        words = ['저장', '삭제', '설정', '확인', '취소', '열기']
        found, places, _ = look(words, [(w, BLUE) for w in words])
        self.assertGreaterEqual(len(found), 5, found)
        for word, at in found.items():
            near = places[word, BLUE][0]
            self.assertLessEqual(max(abs(at[0] - near[0]), abs(at[1] - near[1])), 1, word)

    def test_the_same_button_twice_is_left_to_the_card_search(self):
        found, _, _ = look(['저장', '삭제'], [('저장', BLUE), ('저장', BLUE), ('삭제', BLUE)])
        self.assertNotIn('저장', found)

    def test_a_label_seen_twice_stays_held_whatever_else_fits_there(self):
        # A small picture matching inside one of two redrawn buttons does not
        # make that place its own.
        import change_detector
        words, big = ['저장', 'x'], button('저장', BLUE, 1.25)
        cards = [Card(0, '저장', Model(button('저장', BLUE)), .9, (.5, .5), True, (1.,), None),
                 Card(1, 'x', Model(big.crop((0, 0, 40, 24))), .5, (.5, .5), False, (1.,), None)]
        before = Image.new('RGB', (900, 500), PAGE)
        after = before.copy()
        for at in ((100, 100), (500, 300)):
            after.paste(big, at)
        # (a small change below the second one: the part around it is searched)
        after.paste(Image.new('RGB', (12, 12), (200, 30, 30)), (500, 300 + big.height + 14))
        old, new = np.asarray(before), np.asarray(after)
        label = change_detector.label_card
        change_detector.label_card = lambda patch, cards, w, h, deadline: (cards[0], 1.25)
        try:
            results, _, _ = detect(after, new, old, changed_tiles(old, new), (0, 0), cards, (), lambda: None, budget=60)
        finally:
            change_detector.label_card = label
        self.assertNotIn(0, [k for k, _ in results])

    def test_another_label_or_color_alone_is_not_found(self):
        self.assertEqual(look(['저장'], [('저정', BLUE)])[0], {})
        found, _, stats = look(['저장'], [('저장', GREEN)])
        self.assertEqual(found, {})
        self.assertGreaterEqual(stats['other_color'], 1)

    def test_results_are_handed_over_one_by_one(self):
        early = []
        found, _, _ = look(['저장', '삭제'], [('저장', BLUE), ('삭제', BLUE)], deliver=lambda k, r: early.append(k))
        self.assertEqual(len(early), len(found))

    def test_the_first_change_is_compared_with_the_screen_before_it(self):
        r = BoardRunner.__new__(BoardRunner)
        r.last_pixels, r.detect_ref, r.detect_pool = None, None, SimpleNamespace()
        empty = Image.new('RGB', (640, 400), PAGE)
        shown = empty.copy()
        shown.paste(button('저장', BLUE), (200, 150))
        r.changed_areas(None, empty)
        self.assertTrue(r.changed_areas(empty, shown).any())
        self.assertTrue(np.array_equal(r.detect_ref, np.asarray(empty)))


if __name__ == '__main__':
    unittest.main()
