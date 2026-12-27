"""The screen is read on while a search looks at it.

A step that waits for a large picture used to read the screen, search it (.1 to
.3 s) and read again: what came and went in between was never seen (12-25: a
number shown for .23 s in a video). Here one thread reads all the time while
such a step waits and keeps the changed screens in order; the step looks at them
one after another. The same rules as for a screen the step reads itself: one
finished before the run's last input is not used, nor one older than OLD; a click
still looks at the screen of that moment first (confirm_target).
"""
import threading
import time
from collections import deque

import desktop
from runtime_capture import RuntimeCapture

KEEP = 5            # changed screens kept (15 MB each at 2880 x 1800)
OLD = .6            # s: an older one is not looked at any more
PERIOD = .05        # s from one reading to the next while the step is searching
QUICK = .014        # and while its looks take less than PERIOD: every picture of a 60 Hz screen
SOON = .008         # and while it waits for a screen
AFTER = 2.          # s the step reads by itself after an error here
IDLE = .7           # s without anyone asking: the thread ends


class ReadAhead:
    def __init__(self, epoch, direct):
        """epoch(): inputs sent so far. direct: read(roi, fallback), used whenever reading ahead does not work."""
        self.epoch, self.direct = epoch, direct
        self.news, self.pace = threading.Condition(), threading.Event()
        self.frames = deque(maxlen=KEEP)        # (began, epoch, image)
        self.rect = self.current = self.thread = None
        self.count = self.given = 0             # readings finished, and those the step knows of
        self.last = (0., -1)                    # (began, epoch) of the last reading
        self.since = self.asked = self.told = 0.
        self.took = PERIOD                      # s the step's last look at a screen
        self.closed = self.waiting = False
        self.broken = -1e9
        self.fallback = None

    def read(self, roi, fallback):
        rect = tuple(roi or desktop.bounds())
        self.fallback = fallback
        self.took = time.monotonic() - self.told
        image = None if time.monotonic() - self.broken < AFTER else self._next(rect)
        self.told = time.monotonic()
        return self.direct.read(roi, fallback) if image is None else image

    def forget(self):
        """The step paused, or its macro waited on purpose: only screens from now on."""
        with self.news:
            self.since = time.monotonic()
            self.frames.clear()

    def _fresh(self, began, epoch):
        return epoch == self.epoch() and began >= self.since

    def _next(self, rect):
        now = self.asked = time.monotonic()
        with self.news:
            if self.rect != rect:
                self.rect, self.current = rect, None
                self.frames.clear()
                self.given = self.count
            if self.thread is None or not self.thread.is_alive():
                self.frames.clear()
                self.given = self.count
                self.thread = threading.Thread(target=self._run, name='ImageMacro screen reader', daemon=True)
                self.thread.start()
            while self.broken < now and not self.closed and time.monotonic() - now < .5:
                while self.frames:
                    began, epoch, image = self.frames.popleft()
                    if self._fresh(began, epoch) and now - began <= OLD:
                        if not self.frames:
                            self.given = self.count
                        return image
                if self.count > self.given and self._fresh(*self.last) and self.current is not None:
                    self.given = self.count     # read again since, and nothing changed
                    return self.current
                self.waiting = True
                self.pace.set()
                self.news.wait(.05)
                self.waiting = False
        return None

    def _run(self):
        capture = RuntimeCapture()
        try:
            while not self.closed and time.monotonic() - self.asked < IDLE:
                rect, began = self.rect, time.monotonic()
                image = capture.read(rect, self.fallback)
                # Under way while the run typed, done after it: as good as one
                # begun right after (no window redraws sooner), and a reading
                # (60 ms by the plain copy) is not lost with every input.
                epoch = self.epoch()
                with self.news:
                    if rect == self.rect:
                        if image is not self.current:
                            self.current = image
                            self.frames.append((began, epoch, image))
                        self.count, self.last = self.count + 1, (began, epoch)
                        self.news.notify_all()
                self.pace.clear()
                if not self.waiting:
                    looking = max(self.took, time.monotonic() - self.told)      # a long look: few screens, further apart, are kept
                    self.pace.wait((QUICK if looking < PERIOD else PERIOD) - (time.monotonic() - began))
                time.sleep(max(0., SOON - (time.monotonic() - began)))
        except Exception:                       # the step reads the screen itself, as before, and reports it
            self.broken = time.monotonic()
        finally:
            capture.close()
            with self.news:
                self.frames.clear()
                self.current = None
                self.news.notify_all()

    def close(self):
        self.closed = True
        self.pace.set()
        with self.news:
            self.frames.clear()
            self.news.notify_all()
        if self.thread is not None:
            self.thread.join(.5)
