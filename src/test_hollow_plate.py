"""What is inside a frame: a plate of its own stays, a see-through one goes (12-25, a PIZZA label with waves)."""
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw

import masks


def ground(seed=3, size=(520, 260)):
    """A busy soft background, like a photo."""
    rng = np.random.default_rng(seed)
    return Image.fromarray(cv2.resize(rng.integers(20, 235, (7, 14, 3), dtype=np.uint8), size, interpolation=cv2.INTER_CUBIC))


def label(plate, back):
    """(screen, the box in it, the kept frame and word) of a white frame with a word on this plate."""
    screen, frame = back.copy(), Image.new('L', back.size, 0)
    shape = (110, 80, 410, 180)
    inside = Image.new('L', back.size, 0)
    ImageDraw.Draw(inside).rounded_rectangle(shape, 50, fill=255)
    screen.paste(plate, (0, 0), inside)
    for image, white in ((screen, (255, 255, 255)), (frame, 255)):
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(shape, 50, outline=white, width=9)
        draw.rectangle((220, 115, 300, 145), fill=white)
    box = (90, 60, 430, 200)
    return screen, box, np.asarray(frame.crop(box)) > 127


def waves(size=(520, 260)):
    plate = Image.new('RGB', size, (145, 60, 215))
    draw = ImageDraw.Draw(plate)
    for x in range(0, size[0], 44):
        draw.polygon([(x, 0), (x + 22, 0), (x + 40, 130), (x + 22, 260), (x, 260), (x + 18, 130)], fill=(190, 120, 235))
    return plate


def cleaned(screen, box, keep):
    seen, beyond = np.asarray(screen), np.ones((screen.height, screen.width), bool)
    beyond[box[1]:box[3], box[0]:box[2]] = ~keep
    return masks._without_false_holes(np.asarray(screen.crop(box)), np.zeros(keep.shape, np.float32), keep, seen, beyond, box[:2])


class HollowPlate(unittest.TestCase):
    def test_a_plate_with_a_pattern_of_its_own_stays(self):
        stays = 0
        for seed in range(3, 11):
            screen, box, keep = label(waves(), ground(seed))
            stays += bool(cleaned(screen, box, keep)[70, 60:110].all())
        self.assertGreaterEqual(stays, 5)       # where it cannot be told, it goes as before

    def test_a_plate_that_shows_the_background_goes(self):
        for seed in range(3, 11):
            for share in (.35, .55):
                with self.subTest(seed=seed, share=share):
                    back = ground(seed)
                    screen, box, keep = label(Image.blend(back, Image.new('RGB', back.size, (90, 40, 200)), share), back)
                    np.testing.assert_array_equal(cleaned(screen, box, keep), keep)

    def test_strokes_that_are_not_lit_go_with_the_dark_ground(self):
        image = Image.new('RGB', (160, 200), (6, 8, 6))
        draw = ImageDraw.Draw(image)
        draw.rectangle((40, 30, 120, 50), fill=(120, 255, 40))
        draw.rectangle((40, 150, 120, 170), fill=(120, 255, 40))
        draw.rectangle((40, 90, 120, 110), fill=(18, 30, 16))
        shape = np.asarray(image).max(axis=2) > 12
        kept = masks._without_plain_ground(image, None, shape)
        self.assertTrue(kept[40, 80] and kept[160, 80])
        self.assertFalse(kept[92:108, 45:115].any())


class APieceOfTheNeighbour(unittest.TestCase):
    def test_goes_on_outside_the_box_or_ends_there(self):
        screen = np.full((200, 300, 3), (180, 210, 220), np.uint8)
        cv2.circle(screen, (250, 100), 40, (250, 190, 180), 8)       # a ring that lies half in the box
        cv2.rectangle(screen, (60, 60), (100, 140), (240, 50, 90), -1)   # a letter that ends at the box
        x, y, w, h = 60, 40, 190, 120
        pixels = screen[y:y+h, x:x+w]
        ring, letter = (np.abs(pixels.astype(int) - c).max(axis=2) < 10 for c in ((250, 190, 180), (240, 50, 90)))
        self.assertTrue(ring[:, -1].any() and letter[:, 0].any())
        self.assertTrue(masks._goes_on(pixels, ring, screen, (x, y)))
        self.assertFalse(masks._goes_on(pixels, letter, screen, (x, y)))


if __name__ == '__main__':
    unittest.main()
