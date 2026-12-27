"""FrameHub (D01 / D06): one preparation per screen read, shared program-wide.

A screen read (one PIL image object) is prepared once - RGB array, gray,
reduced and gradient maps (recognition.Screen), changed-area crops, SIFT
features of the photo stage - and every search on that same image reuses it:
the steps of an ordered tab, the alternates and watch images of one step, the
cards of a watch board and the other tabs of a parallel run that got the same
frame from SharedCapture.

Only the newest KEEP frames keep their preparation, so memory stays bounded
(a 1920x1080 preparation is about 20-40 MB). A frame is never prepared twice
while it is among them; an older frame falls back to a private, per-search
preparation (the pre-v67 behavior), never to a wrong one: the caches are
keyed by the frame object, and the hub holds a reference to it so its id
cannot be reused while cached.
"""
import threading
from collections import OrderedDict

KEEP = 3


class FrameHub:
    def __init__(self, keep=KEEP):
        self.keep = keep
        self.lock = threading.Lock()
        self.frames = OrderedDict()      # id(frame) -> (frame, cache dict)
        self.stats = dict(frames=0, reused=0)

    def cache(self, frame):
        key = id(frame)
        with self.lock:
            hit = self.frames.get(key)
            if hit is not None and hit[0] is frame:
                self.frames.move_to_end(key)
                self.stats['reused'] += 1
                return hit[1]
            cache = {}
            self.frames[key] = (frame, cache)
            self.stats['frames'] += 1
            while len(self.frames) > self.keep:
                self.frames.popitem(last=False)
            return cache

    def clear(self):
        from recognition_photo import forget_screens
        forget_screens()
        with self.lock:
            self.frames.clear()


HUB = FrameHub()
