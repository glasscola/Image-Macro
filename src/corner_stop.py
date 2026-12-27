"""I01: stop a run by moving the mouse into a screen corner (option, off by default).

While a run is going, a small thread reads the pointer every 50 ms. When it
stays within CORNER px of a corner of any monitor for HOLD seconds, the run
is stopped (the same way as the stop button). The hold time keeps a click the
macro itself makes near a corner from stopping it, and the program's own
pointer moves last far less than that.
"""
import ctypes
import threading
import time
from ctypes import wintypes

CORNER = 3
HOLD = .3
EVERY = .05


def at_corner(point, rects, margin=CORNER):
    """True when point lies within margin px of a corner of any rect (x, y, w, h)."""
    px, py = point
    for x, y, w, h in rects:
        for cx, cy in ((x, y), (x+w-1, y), (x, y+h-1), (x+w-1, y+h-1)):
            if abs(px-cx) <= margin and abs(py-cy) <= margin:
                return True
    return False


def _cursor():
    p = wintypes.POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(p)):
        return None
    return p.x, p.y


class CornerStop:
    def __init__(self, on_stop, *, rects=None, cursor=_cursor, hold=HOLD):
        self.on_stop = on_stop
        self.rects = rects
        self.cursor = cursor
        self.hold = hold
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._watch, daemon=True, name='Image Macro corner stop')

    def start(self):
        self.thread.start()
        return self

    def close(self):
        self.done.set()

    def _monitors(self):
        if self.rects is not None:
            return self.rects
        try:
            from desktop import monitors
            return [m['rect'] for m in monitors()]
        except Exception:
            return []

    def _watch(self):
        since = None
        rects, read = self._monitors(), time.monotonic()
        while not self.done.wait(EVERY):
            if time.monotonic() - read > 2:      # monitors may change during a run
                rects, read = self._monitors(), time.monotonic()
            point = self.cursor()
            if point is not None and at_corner(point, rects):
                since = since or time.monotonic()
                if time.monotonic() - since >= self.hold:
                    self.done.set()
                    self.on_stop()
                    return
            else:
                since = None
