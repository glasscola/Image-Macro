"""A button that is drawn in another colour under the pointer is clicked once (12-27: it was clicked four times a second)."""
import time
import types
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

import watch_board
from watch_board import HOVER_KEEP, HOVER_LOOK, BoardRunner, Target

BOX = (100, 80, 160, 56)
GONE = dict(found=False, status='not_found', code='color')


def page(fill, text='저장', ink='white'):
    im = Image.new('RGB', (400, 300), '#F4F6FA')
    if fill:
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((BOX[0] + 4, BOX[1] + 4, BOX[0] + BOX[2] - 5, BOX[1] + BOX[3] - 5), 8, fill=fill)
        d.text((BOX[0] + BOX[2] / 2, BOX[1] + BOX[3] / 2), text, ink, ImageFont.truetype('malgun.ttf', 22), 'mm')
    return im


class Hover(unittest.TestCase):
    def after_a_click(self, now_shown, ended=.1, pointer=(0, 0), running=False):
        """The card clicked the blue button; a look at a screen `ended` s after its run found it nowhere."""
        import numpy as np
        now = time.monotonic()
        step = dict(watch_board.core.step('image'), id='a', name='저장', image='p')
        t = Target(step, 0)
        r = BoardRunner.__new__(BoardRunner)
        r.targets, r.seq, r.epoch, r.stats = [t], 12, 0, {}
        r.emit, r.area, r.tell = (lambda *a: None), (lambda s: None), (lambda *a: None)
        r.contexts = {'a': types.SimpleNamespace(ended_at=None if running else now - ended)}
        r.latest = types.SimpleNamespace(image=now_shown, origin=(0, 0), seq=12, cache={})
        t.armed, t.needs, t.running, t.quick_found = False, False, running, True
        t.acted_seq, t.left_seq, t.still_seq = 10, 12, 10
        t.acted_box, t.acted_pixels = BOX, np.asarray(page('#2F6FDE'))
        with patch.object(watch_board, 'Mouse', lambda: types.SimpleNamespace(position=pointer)):
            r.update(t, dict(GONE), now, 12, 0, now)
        return t, now

    def test_darker_right_after_its_click_is_not_gone(self):
        t, now = self.after_a_click(page('#2455AD'))
        self.assertFalse(t.armed)
        self.assertAlmostEqual(t.look_at, now + HOVER_LOOK)         # looked at again although nothing changes

    def test_other_ways_to_show_the_pointer(self):
        for fill, ink in (('#5B8FF0', 'white'), ('white', '#2F6FDE'), ('#1E1E1E', '#DDDDDD')):
            with self.subTest(fill=fill):
                self.assertFalse(self.after_a_click(page(fill, ink=ink))[0].armed)

    def test_the_pointer_stays_on_it(self):
        inside = (BOX[0] + 20, BOX[1] + 20)
        self.assertFalse(self.after_a_click(page('#2455AD'), ended=30, pointer=inside)[0].armed)
        t = self.after_a_click(page('#2455AD'), pointer=inside, running=True)[0]
        self.assertIsNone(t.gone_in_run)

    def test_a_lamp_of_another_colour_has_left(self):
        self.assertTrue(self.after_a_click(page('#9AA0A6'), ended=HOVER_KEEP + .1)[0].armed)

    def test_really_gone_or_another_word(self):
        self.assertTrue(self.after_a_click(page(None))[0].armed)
        self.assertTrue(self.after_a_click(page('#2F6FDE', '완료'))[0].armed)
        self.assertTrue(self.after_a_click(page('#2455AD', '다음 장'))[0].armed)

    def test_the_first_screen_keeps_its_pixels(self):
        """It has no array yet; without the pixels the first click could not be judged."""
        import threading
        import numpy as np
        shown = page('#2F6FDE')
        r = BoardRunner.__new__(BoardRunner)
        r.cancel, r.paused, r.probe_cache, r.stats = threading.Event(), threading.Event(), threading.local(), {}
        r.latest = watch_board.Frame(shown, 1, {}, time.monotonic(), (0, 0), 0)
        r.probe = lambda *a, **k: dict(found=True, status='found', box=BOX, point=(180, 108))
        pixels = r.search_newest(dict(watch_board.core.step('image'), id='a', image='p'), False, time.monotonic(), 1)[6]
        self.assertTrue(np.array_equal(pixels, np.asarray(shown)))


if __name__ == '__main__':
    unittest.main()
