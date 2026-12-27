import threading
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

import read_ahead

RECT = (0, 0, 8, 6)


class Screen:
    """Stands in for RuntimeCapture: the same picture object until it is changed."""
    def __init__(self):
        self.image = self.picture('white')
        self.closed = False
        self.error = None

    @staticmethod
    def picture(colour):
        return Image.new('RGB', RECT[2:], colour)

    def read(self, *_, **__):
        if self.error:
            raise self.error
        return self.image

    def close(self):
        self.closed = True


class ReadAheadTests(TestCase):
    def setUp(self):
        self.screen, self.epoch = Screen(), 0
        self.direct = Mock()
        self.direct.read.return_value = Screen.picture('blue')
        started = patch.object(read_ahead, 'RuntimeCapture', return_value=self.screen)
        started.start()
        self.addCleanup(started.stop)
        self.reader = read_ahead.ReadAhead(lambda: self.epoch, self.direct)
        self.addCleanup(self.reader.close)

    def show(self, colour, seconds=.1):
        self.screen.image = Screen.picture(colour)
        time.sleep(seconds)
        return self.screen.image

    def read(self):
        return self.reader.read(RECT, None)

    def test_what_came_and_went_during_a_search_is_still_seen_in_order(self):
        self.read()
        shown = [self.show(colour) for colour in ('red', 'green', 'yellow')]
        for image in shown:
            self.assertIs(self.read(), image)
        self.assertIs(self.read(), shown[-1])       # nothing new: the same picture, read again
        self.direct.read.assert_not_called()

    def test_a_screen_from_before_an_own_input_or_a_pause_is_not_used(self):
        self.read()
        self.show('red')
        now = self.show('green')
        self.epoch += 1
        self.assertIs(self.read(), now)
        self.show('red')
        now = self.show('yellow')
        self.reader.forget()
        self.assertIs(self.read(), now)

    def test_old_screens_are_dropped_and_only_a_few_are_kept(self):
        self.read()
        self.assertEqual(self.reader.frames.maxlen, read_ahead.KEEP)
        self.show('red')
        with patch.object(read_ahead, 'OLD', .05):
            now = self.show('green', .2)
            self.assertIs(self.read(), now)

    def test_a_screen_that_cannot_be_read_ahead_is_read_by_the_step(self):
        self.screen.error = OSError()
        self.assertIs(self.read(), self.direct.read.return_value)
        self.assertIs(self.read(), self.direct.read.return_value)

    def test_the_thread_ends_when_nobody_asks_and_starts_again(self):
        with patch.object(read_ahead, 'IDLE', .1):
            self.read()
            self.reader.thread.join(2)
            self.assertFalse(self.reader.thread.is_alive())
            self.assertTrue(self.screen.closed)
        self.assertIs(self.read(), self.screen.image)          # with its usual time: .1 s could pass on a busy PC

    def test_close_leaves_no_thread(self):
        self.read()
        self.reader.close()
        self.assertFalse([t for t in threading.enumerate() if t is self.reader.thread])
