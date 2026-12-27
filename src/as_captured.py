"""The place shows the captured picture as it was, background and all: the
strongest proof there is, told in a few ms.

A video shows a number for .03 to .1 s; comparing every stroke of a place that
is the same pixel by pixel took .2 to 1.4 s (a wide loading bar, 12-26), and
the next number was gone. What a video's compression changes is allowed: a
little noise, the soft edge of a wide stroke, and the edge of a progress bar
that went on by a hundredth. Anything else (another letter, a stroke more or
less, another background) is left to the full comparison: this never says that
the picture is not there.
"""
import cv2
import numpy as np

from another_state import apart
from another_thing import other_page
from recognition_text import _moved_edge, _softer_edge

NOISE = .12         # of the picture's own contrast: so much a pixel may differ anywhere
MOST = .03          # of the pixels: more differ, nothing is proven


def as_captured(pixels, model, box):
    x, y, w, h = box
    if (w, h) != (model.width, model.height) or model.alpha is not None or x < 0 or y < 0:
        return False
    here = np.ascontiguousarray(pixels[y:y + h, x:x + w])
    if here.shape != model.pixels.shape:
        return False
    if '_contrast' not in model.__dict__:
        low, high = cv2.minMaxLoc(np.ascontiguousarray(model.pixels).reshape(h, -1))[:2]
        gray = cv2.cvtColor(np.ascontiguousarray(model.pixels), cv2.COLOR_RGB2GRAY)
        model.__dict__['_contrast'] = high - low, gray, float(gray.max()) - float(gray.min())
    contrast, ref, spread = model.__dict__['_contrast']
    if spread < 40:
        return False
    strong = cv2.compare(apart(here, np.ascontiguousarray(model.pixels)), NOISE * contrast, cv2.CMP_GT)
    many = cv2.countNonZero(strong)
    # (its even ground a little yellower: a filled cell, 12-26)
    some = max(1, min(w, h) // 200)
    if cv2.countNonZero(cv2.compare(apart(here[::some, ::some], np.ascontiguousarray(model.pixels[::some, ::some])), 12, cv2.CMP_GT)) * 5 > \
            w * h // some ** 2 and other_page(here[::some, ::some], model.pixels[::some, ::some]):
        return False
    if not many:
        return True
    if many > MOST * w * h:
        return False
    # In each colour by itself: a green lamp for a red one has the same gray (12-26).
    gray = cv2.cvtColor(here, cv2.COLOR_RGB2GRAY)
    left = np.zeros(gray.shape, bool)
    for mine, own in zip(cv2.split(here), cv2.split(np.ascontiguousarray(model.pixels))):
        left |= ~_softer_edge(mine, own, .1 * contrast)
    left &= strong > 0
    return not left.any() or _moved_edge(gray, ref, left, .1 * spread)


NEAR = 4            # pixels: so far off a place found by its features may be


def lies_there(pixels, model, box):
    """The picture as it was captured, a pixel or two off a place told by its features (x, y, w, h), or None. A button
    found at 181 x 61 for 180 x 60 was refused for its word, though not one pixel of it was another (12-26)."""
    x, y, w, h = box
    wide, high = model.width, model.height
    if model.mask is not None or model.alpha is not None or abs(w - wide) > NEAR or abs(h - high) > NEAR:
        return None
    left, top = max(0, x - NEAR), max(0, y - NEAR)
    area = np.ascontiguousarray(pixels[top:y + h + NEAR, left:x + w + NEAR])
    if area.shape[0] < high or area.shape[1] < wide:
        return None
    apart_there = cv2.matchTemplate(area, np.ascontiguousarray(model.pixels), cv2.TM_SQDIFF)
    a, b = cv2.minMaxLoc(apart_there)[2]
    place = left + a, top + b, wide, high
    return place if as_captured(pixels, model, place) else None
