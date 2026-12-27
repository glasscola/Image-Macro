"""A captured screen that is its RGB array.

The searches read a screen as an array and a few places as a Pillow image, so
every screen was in memory twice: 26 MB of Pillow pixels (four bytes each) and
an 18.5 MB array for two monitors, about 400 MB with the nine screens a busy
board reads and searches at once (12-24, an ordinary user's game macro). This
image makes its Pillow pixels only when something asks for them, and a part of
it is a view of the same array."""
import numpy as np
from PIL import Image


class ScreenImage(Image.Image):
    def __init__(self, pixels):
        super().__init__()
        pixels.setflags(write=False)
        self.pixels = self._first = pixels      # (_first: views of it outlive a drawing on the image)
        self._mode, self._size = 'RGB', (pixels.shape[1], pixels.shape[0])

    @property
    def im(self):
        if self._im is None:
            self._im = Image.fromarray(np.ascontiguousarray(self.pixels)).im
        return self._im

    @im.setter
    def im(self, value):
        self._im, self.pixels = value, None      # drawn over by Pillow: the array is not it any more

    def load(self):
        self.im
        return super().load()

    def _ensure_mutable(self):
        self.im
        self.pixels = None
        super()._ensure_mutable()

    @property
    def __array_interface__(self):
        return super().__array_interface__ if self.pixels is None else self.pixels.__array_interface__

    def crop(self, box=None):
        if self.pixels is None or box is None:
            return super().crop(box)
        l, t, r, b = (int(round(v)) for v in box)
        if not (0 <= l < r <= self.width and 0 <= t < b <= self.height):
            return super().crop(box)
        part = self.pixels[t:b, l:r]
        # (a small part must not keep the whole screen in memory)
        return ScreenImage(part if part.size * 2 > self.pixels.size else part.copy())

    def getbbox(self, *, alpha_only=True):
        p = self.pixels
        if p is not None and p[0].any() and p[-1].any() and p[:, 0].any() and p[:, -1].any():
            return 0, 0, self.width, self.height
        return super().getbbox(alpha_only=alpha_only)
