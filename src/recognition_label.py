"""Label identity for images drawn again at another size (another DPI).

An app redrawn at 125 % draws its buttons with a larger font: the registered
image scaled up no longer matches pixel for pixel (2026-12-19, load test
'dpi': best gray correlation 0.73 against a 0.9 threshold), and features or
outlines do not tell '작업 01 실행' from '작업 09 실행' (a local feature match
accepted 23 wrong cards of 35 same-colored ones). The label itself does:

- the place is read once (OCR, about 3 ms) and the registered image, scaled to
  the very same box, is read the same way, so both readings share the OCR's
  quirks at that size (a cut last letter reads the same on both);
- every clearly read character must be identical (same length); one glyph
  misread as a mark next to a graphic passes, '정지' for '실행', '저정' for
  '저장' or '저장됨' for '저장' do not (see same_label);
- the colors at low resolution must agree as well (same button style).

Measured (load scenario dpi, 50 labels '작업 NN 실행' at 1.25): 49 of 50
identified, 0 wrong, look-alike labels '정지' / '취소' rejected.
"""
import re
import threading
from collections import OrderedDict

import cv2
import numpy as np

SIGNATURE = (24, 8)
SIGNATURE_LIMIT = 14.     # mean absolute difference (0-255) of the low-resolution colors
_lock = threading.Lock()


def signature(pixels):
    s = cv2.resize(np.ascontiguousarray(pixels), SIGNATURE, interpolation=cv2.INTER_AREA).astype(np.float32)
    return cv2.GaussianBlur(s, (3, 3), 0)


def signature_distance(a, b):
    return float(np.abs(a - b).mean())


def template_signature(model):
    sig = getattr(model, '_label_signature', None)
    if sig is None:
        sig = model._label_signature = signature(model.pixels)
    return sig


def read(pixels, size=48):
    import text_ocr
    text = text_ocr.read_text(np.ascontiguousarray(pixels), size)
    return None if text is None else text if len(text) >= 2 else ''


def template_label(model, w, h):
    """The registered image's label read at size w x h ('' if unreadable)."""
    # Kept on the model itself (T84): the old program-wide cache was keyed by
    # id(model), and a model made after another was freed can get the same id,
    # so it could have been handed the other image's label. It also kept
    # entries for models long gone.
    key = (w, h)
    with _lock:
        labels = model.__dict__.setdefault('_labels', OrderedDict())
        if key in labels:
            return labels[key]
    interpolation = cv2.INTER_CUBIC if w > model.width else cv2.INTER_AREA
    text = read(cv2.resize(model.pixels, (w, h), interpolation=interpolation))
    if text is None:
        return ''                       # no answer: not kept, asked again the next time
    with _lock:
        labels[key] = text
        while len(labels) > 32:
            labels.popitem(last=False)
    return text


def _clear(ch):
    """A glyph OCR read as a real character: Hangul syllable, Latin letter or
    digit. Anything else ('』', '鞏', stray marks) is a misread glyph."""
    return '\uac00' <= ch <= '\ud7a3' or ch.isascii() and ch.isalnum()


def same_label(found, expected):
    """The same text, spaces aside: equal length, every clearly read character
    equal, and at most one place where either reading is a misread glyph (a
    graphic next to the last letter: '작업01실』' for '작업01실행'). A near
    reading of other real characters is never the same label: '저장' /
    '저장됨' (length), '저장' / '저정', '실행' / '실패' (2026-12-19 soak: the
    ratio rule clicked the decoy '저장됨' for '저장').
    """
    if not found or not expected:
        return False
    a, b = re.sub(r'\s+', '', found), re.sub(r'\s+', '', expected)
    if len(a) != len(b) or len(a) < 2:
        return False
    unsure = 0
    for x, y in zip(a, b):
        if x == y:
            continue
        if _clear(x) and _clear(y):
            return False
        unsure += 1
    return unsure <= 1 and unsure < len(a) - 1


def label_agrees(pixels, model, box, text=None):
    """Does the place (x, y, w, h) in pixels show this image's label in its
    colors? text: the place's reading if already made."""
    x, y, w, h = box
    if w < 8 or h < 8 or x < 0 or y < 0 or y + h > pixels.shape[0] or x + w > pixels.shape[1]:
        return False
    patch = pixels[y:y + h, x:x + w]
    if signature_distance(signature(patch), template_signature(model)) > SIGNATURE_LIMIT:
        return False
    expected = template_label(model, w, h)
    if not expected:
        return False
    return same_label(read(patch) if text is None else text, expected)
