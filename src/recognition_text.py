"""Text-label recovery: find a label re-rendered at another size by reading it.

Pixel stages reject a label drawn again at another DPI (different hinting and
anti-aliasing). Here loosely similar places are proposed by grayscale
correlation at half resolution, filtered by color and fill, and accepted only
when Windows OCR reads exactly the template's text. Measured on the offline
benchmark (990 cases): recovers 25 cases v60 missed or held, 0 wrong clicks,
0 negative screens clicked.
"""
import cv2
import numpy as np
import text_ocr

SCALES = (.75, .8, .85, .9, .95, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6)
_NONE = object()
SMALL_RETRY = True


def template_text(model):
    """Normalized label text of the template ('' when none), cached on the model."""
    text = getattr(model, '_ocr_text', _NONE)
    if text is _NONE:
        text = ''
        if not model.flat and 8 <= model.height <= 120 and model.width <= 600 and text_ocr.available():
            read = text_ocr.read_text(model.pixels)
            if SMALL_RETRY and (not read or len(read) < 2) and model.height < 24:
                # Small labels: OCR often needs them larger than usual.
                read = text_ocr.read_text(model.pixels, 80)
            # One character is too weak a key: any 'x' or '1' would match.
            text = read if read and len(read) >= 2 else ''
        model._ocr_text = text
    return text


def _fill(a):
    return np.median(a.reshape(-1, 3), axis=0)


def _proposals(gray, template_gray, scales, check, floor=.55, per_scale=6):
    """Peaks of correlation at half resolution, returned in full-size coordinates."""
    half = cv2.resize(gray, (gray.shape[1]//2, gray.shape[0]//2), interpolation=cv2.INTER_AREA)
    out = []
    H, W = gray.shape
    for s in scales:
        check()
        w, h = round(template_gray.shape[1]*s), round(template_gray.shape[0]*s)
        hw, hh = w//2, h//2
        if w > W or h > H or hh < 6:
            continue
        t = cv2.resize(template_gray, (hw, hh), interpolation=cv2.INTER_AREA)
        if t.std() < 3:
            continue
        r = cv2.matchTemplate(half, t, cv2.TM_CCOEFF_NORMED)
        for _ in range(per_scale):
            _, v, _, (x, y) = cv2.minMaxLoc(r)
            if v < floor:
                break
            out.append((v, 2*x, 2*y, w, h))
            r[max(0, y-hh//2):y+hh//2+1, max(0, x-hw//2):x+hw//2+1] = -1
    out.sort(reverse=True)
    return out


def _refine(gray, template_gray, box):
    """Snap a half-resolution proposal to the best full-resolution position."""
    x, y, w, h = box
    pad = 3
    l, t = max(0, x-pad), max(0, y-pad)
    area = gray[t:min(gray.shape[0], y+h+pad), l:min(gray.shape[1], x+w+pad)]
    ref = cv2.resize(template_gray, (w, h), interpolation=cv2.INTER_AREA)
    if area.shape[0] < h or area.shape[1] < w:
        return box
    _, _, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_CCOEFF_NORMED))
    return l+dx, t+dy, w, h


def text_candidates(pixels, model, scales, color_mismatch, check, limit=8):
    """[(score, x, y, w, h)] places whose label reads as the template's text."""
    text = template_text(model)
    if not text:
        return []
    gray = cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2GRAY)
    template_gray = model.gray if model.gray.dtype == np.uint8 else model.gray.astype(np.uint8)
    wanted = tuple(sorted(set(SCALES) | {round(s, 3) for s in scales if .7 <= s <= 1.7 and abs(s-1) >= .04}))
    found, tried = [], 0
    for score, x, y, w, h in _proposals(gray, template_gray, wanted, check):
        if tried >= limit:
            break
        if any(abs(x+w/2-(a+c/2)) < c/2 and abs(y+h/2-(b+d/2)) < d/2 for _, a, b, c, d in found):
            continue
        x, y, w, h = _refine(gray, template_gray, (x, y, w, h))
        patch = pixels[y:y+h, x:x+w]
        if patch.shape[:2] != (h, w):
            continue
        ref = cv2.resize(model.pixels, (w, h), interpolation=cv2.INTER_AREA)
        if color_mismatch(pixels, model, (x, y, w, h)) or \
                float(np.abs(_fill(patch.astype(np.float32))-_fill(ref.astype(np.float32))).max()) > 18:
            continue
        tried += 1
        check()
        if text_ocr.read_text(patch) == text or (
                SMALL_RETRY and h < 24 and text_ocr.read_text(patch, 80) == text):
            found.append((score, x, y, w, h))
    return found


# Methods that compare the exact pixels or the text itself need no veto.
_TRUSTED = {'exact_rgb', 'text', 'uia', 'tiny_rgb', 'glyph'}


def stable_text(model):
    """The template's text when OCR reads it identically at three sizes
    ('' otherwise). Cut-off or tiny labels read differently each time and
    must not veto anything. Cached on the model."""
    text = getattr(model, '_stable_text', _NONE)
    if text is _NONE:
        text = ''
        if template_text(model):
            reads = {text_ocr.read_text(model.pixels, size) for size in (36, 48, 72)}
            if len(reads) == 1:
                text = reads.pop() or ''
        model._stable_text = text if len(text) >= 2 else ''
    return model._stable_text


def text_contradicts(pixels, model, result):
    """A resized or reshaped match whose label reads as clearly different text
    (e.g. '다음 이미지' found on a '구간 반복' button of the same style).
    Only clear disagreement counts: the template must read the same at three
    sizes, and none of three readings of the found place may resemble it.
    Measured on the offline benchmark (990 cases): removes 2 of 4 negative
    screens clicked, no correct match lost."""
    from difflib import SequenceMatcher
    if not result.get('found') or not result.get('box') or result.get('method') in _TRUSTED:
        return False
    if result.get('method') == 'silhouette':
        return False
    if result.get('method') != 'pose' and abs((result.get('scale') or 1) - 1) < .03:
        return False
    x, y, w, h = result['box']
    if w < 8 or h < 8 or x < 0 or y < 0 or y + h > pixels.shape[0] or x + w > pixels.shape[1]:
        return False
    expected = stable_text(model)
    if not expected:
        return False
    patch = pixels[y:y + h, x:x + w]
    reads = [text_ocr.read_text(patch, size) for size in (36, 48, 72)]
    if sum(1 for r in reads if r and len(r) >= 2) < 2:
        return False
    return all(SequenceMatcher(None, expected, r or '').ratio() < .34 for r in reads)
