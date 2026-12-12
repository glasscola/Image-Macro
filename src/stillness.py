"""Is the screen a waiting step looks at standing still?

Real screens are rarely identical from one frame to the next: a clock ticks,
a text cursor blinks, a video or spinner plays. Each check shrinks the frame
to cells of CELL x CELL pixels and notes which cells changed. Cells that keep
changing are learned as noise; the screen counts as still while nothing
changes outside them. A picture appearing changes cells that were quiet, so
it is noticed at once.

update() returns True (a real change), False (still) or None (no answer yet).
"""
import numpy as np

CELL = 16          # pixels per side of one cell
LEVEL = 24         # a cell changed when a channel's average moved this much
DECAY = .8         # how fast a cell's noise score fades
NOISY = 1.5        # score above which a cell is treated as noise
MAX_CELLS = 400_000


class Stillness:
    def __init__(self):
        self.previous = None
        self.noise = None

    def update(self, frame):
        try:
            if frame.width * frame.height // (CELL * CELL) > MAX_CELLS:
                return None
            small = np.asarray(frame.reduce(CELL), dtype=np.int16)
        except (AttributeError, ValueError, OSError):
            return None
        previous, self.previous = self.previous, small
        if previous is None or previous.shape != small.shape:
            self.noise = np.zeros(small.shape[:2], np.float32)
            return None
        changed = (np.abs(small - previous) > LEVEL).any(axis=2)
        real = bool((changed & (self.noise <= NOISY)).any())
        self.noise *= DECAY
        self.noise += changed
        return real
