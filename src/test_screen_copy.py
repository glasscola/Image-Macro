from unittest import TestCase
from unittest.mock import patch

import numpy as np

import screen_copy
from desktop_capture import capture_rectangle
from runtime_capture import RuntimeCapture


class Monitor:
    """Stands in for screen_copy.Output."""
    def __init__(self, rect, colour):
        self.rect, self.count, self.serial = rect, 0, next(screen_copy.SERIAL)
        self.colour, self.new, self.puts, self.closed, self.error = colour, True, 0, False, None

    def newest(self, wait=0):
        if self.error:
            raise self.error
        self.count += self.new
        self.new = False

    def draw(self, colour):
        self.colour, self.new = colour, True

    def put(self, rgb, left, top):
        x, y, x2, y2 = self.rect
        rgb[max(0, y - top):max(0, y2 - top), max(0, x - left):max(0, x2 - left)] = self.colour
        self.puts += 1

    def close(self):
        self.closed = True


class ScreenCopyTests(TestCase):
    def setUp(self):
        self.screens = screen_copy.Screens()
        self.left, self.right = Monitor((-8, 0, 0, 6), 50), Monitor((0, 0, 8, 6), 90)
        self.opened = 0

        def opening():
            self.opened += 1
            self.screens.at = screen_copy.layout()
            self.screens.outputs[:] = [self.left, self.right]
        self.screens._open = opening
        started = patch.object(screen_copy, 'SCREENS', self.screens)
        started.start()
        self.addCleanup(started.stop)
        self.reader = screen_copy.ScreenReader()

    def test_nothing_drawn_gives_the_same_picture_without_reading(self):
        first = self.reader.read((0, 0, 8, 6))
        self.assertEqual(self.right.puts, 1)
        self.assertIs(self.reader.read((0, 0, 8, 6)), first)
        self.assertEqual((self.right.puts, self.left.puts), (1, 0))
        self.right.draw(90)                          # drawn over with the same colours
        self.assertIs(self.reader.read((0, 0, 8, 6)), first)
        self.right.draw(10)
        now = self.reader.read((0, 0, 8, 6))
        self.assertIsNot(now, first)
        self.assertEqual((first.getpixel((0, 0)), now.getpixel((0, 0))), ((90,) * 3, (10,) * 3))

    def test_an_area_over_two_monitors(self):
        image = self.reader.read((-4, 1, 8, 4))
        self.assertEqual([image.getpixel((x, 0))[0] for x in (0, 3, 4, 7)], [50, 50, 90, 90])
        self.left.draw(20)
        self.assertEqual(self.reader.read((-4, 1, 8, 4)).getpixel((0, 0))[0], 20)

    def test_two_readers_both_see_a_change(self):
        other = screen_copy.ScreenReader()
        a, b = self.reader.read((0, 0, 8, 6)), other.read((0, 0, 8, 6))
        self.right.draw(5)
        self.assertIsNot(self.reader.read((0, 0, 8, 6)), a)
        self.assertIsNot(other.read((0, 0, 8, 6)), b)
        self.reader.close()
        self.assertFalse(self.right.closed)
        other.close()
        self.assertTrue(self.right.closed)

    def test_an_error_closes_it_and_it_is_not_tried_at_every_reading(self):
        self.reader.read((0, 0, 8, 6))
        self.right.error = OSError()
        for _ in range(3):
            with self.assertRaises(OSError):
                self.reader.read((0, 0, 8, 6))
        self.assertTrue(self.right.closed)
        self.assertEqual(self.opened, 1)
        self.right.error, self.right.new, self.screens.again = None, True, 0
        self.right.colour = 7                        # opened anew: never taken for unchanged
        self.assertEqual(self.reader.read((0, 0, 8, 6)).getpixel((0, 0))[0], 7)

    def test_monitors_changed_and_it_is_opened_anew(self):
        self.reader.read((0, 0, 8, 6))
        with patch.object(screen_copy, 'layout', return_value=(0, 0, 1, 1, 1)):
            self.reader.read((0, 0, 8, 6))
        self.assertEqual(self.opened, 2)

    def test_a_run_reads_the_plain_way_when_it_does_not_work(self):
        capture = RuntimeCapture()
        plain = screen_copy.ScreenReader().read((0, 0, 8, 6))
        with (patch.object(self.screens, 'read', side_effect=OSError),
              patch.object(capture.cpu_buffer, 'read', return_value=plain) as read):
            self.assertIs(capture.read((0, 0, 8, 6), None), plain)
        read.assert_called_once()
        capture.close()


class RealScreenTests(TestCase):
    def test_same_colours_as_the_plain_copy(self):
        screens = screen_copy.Screens()
        rect = (3, 5, 400, 300)
        try:
            mark, rgb = screens.read(rect)
        except OSError as error:
            self.skipTest(str(error))
        finally:
            screens.leave()
        plain = capture_rectangle(*rect, include_layered=False).pixels
        self.assertGreater(float((np.abs(rgb.astype(int) - plain).max(2) <= 6).mean()), .5)
