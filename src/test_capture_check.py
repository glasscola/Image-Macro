import unittest
from PIL import Image
from capture_check import advice, check_capture
from test_accuracy import button, screen


class CaptureCheckTests(unittest.TestCase):
    regions = [dict(rect=(0, 0, 900, 500), dpi=96, device='test')]

    def test_unique_image_passes(self):
        target = button('설정', (40, 167, 69))
        frame = screen((target, (500, 300)), (button('취소', (40, 167, 69)), (100, 100)))
        result = check_capture(frame, (0, 0), self.regions, (500, 300, *target.size), target)
        self.assertEqual(result, dict(plain=False, elsewhere=False, in_window=None, itself=True))
        self.assertIn('한 곳', advice(result))

    def test_repeated_button_is_reported(self):
        target = button('설정', (40, 167, 69))
        frame = screen((target, (500, 300)), (target, (100, 100)))
        result = check_capture(frame, (0, 0), self.regions, (500, 300, *target.size), target)
        self.assertTrue(result['elsewhere'])

    def test_window_scope_separates_a_copy_in_another_window(self):
        target = button('설정', (40, 167, 69))
        frame = screen((target, (500, 300)), (target, (100, 100)))
        result = check_capture(frame, (0, 0), self.regions, (500, 300, *target.size), target,
                               window_rect=(450, 250, 400, 200))
        self.assertEqual((result['elsewhere'], result['in_window']), (True, False))
        self.assertIn('창 안에서만', advice(result, '게임'))

    def test_plain_image_is_reported(self):
        plain = Image.new('RGB', (40, 20), (90, 90, 90))
        frame = screen((plain, (300, 300)))
        result = check_capture(frame, (0, 0), self.regions, (300, 300, 40, 20), plain)
        self.assertTrue(result['plain'])


if __name__ == '__main__':
    unittest.main()
