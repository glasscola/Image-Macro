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
from word_there import reads_alike

SCALES = (.75, .8, .85, .9, .95, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6)
_NONE = object()
SMALL_RETRY = True


def template_text(model):
    """Normalized label text of the template ('' when none), cached on the model. Where OCR had no answer (a busy PC,
    12-26) it is '' too, but asked again the next time: kept, the picture had no word for the rest of the run."""
    text = getattr(model, '_ocr_text', _NONE)
    if text is _NONE:
        text = ''
        if not model.flat and 8 <= model.height <= 120 and model.width <= 600 and text_ocr.available():
            read = text_ocr.read_text(model.pixels)
            if SMALL_RETRY and (not read or len(read) < 2) and model.height < 24:
                # Small labels: OCR often needs them larger than usual.
                read = text_ocr.read_text(model.pixels, 80)
            model._unanswered = read is None
            if read is None:
                return ''
            # One character is too weak a key: any 'x' or '1' would match.
            text = read if read and len(read) >= 2 else ''
        model._ocr_text = text
    return text


def _fill(a):
    return np.median(a.reshape(-1, 3), axis=0)


def _sized(image, w, h):
    return cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA if w < image.shape[1] else cv2.INTER_CUBIC)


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
        t = _sized(template_gray, hw, hh)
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
    """Snap a half-resolution proposal to the best full-resolution position, and to a size some hundredths off: only laid
    where they belong can the letters be compared (O for 0 lay 3 px beside it, 12-26)."""
    x, y, w, h = box
    best = -1., box
    for by in (1., .92, .94, .96, .98, 1.02, 1.04, 1.06, 1.08):
        c, d = round(w*by), round(h*by)
        pad = 3 + round(abs(by-1)*w)
        l, t = max(0, x-pad), max(0, y-pad)
        area = gray[t:min(gray.shape[0], y+h+pad), l:min(gray.shape[1], x+w+pad)]
        if area.shape[0] < d or area.shape[1] < c:
            continue
        _, alike, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, _sized(template_gray, c, d), cv2.TM_CCOEFF_NORMED))
        if alike > best[0] + .01:
            best = alike, (l+dx, t+dy, c, d)
    return best[1]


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
        if reads_alike(patch, model):
            found.append((score, x, y, w, h))
    return found


# Methods that compare the exact pixels or the text itself need no veto.
_TRUSTED = {'exact_rgb', 'text', 'uia', 'tiny_rgb', 'glyph', 'label'}


def stable_text(model):
    """The template's text when OCR reads it identically at three sizes
    ('' otherwise). Cut-off or tiny labels read differently each time and
    must not veto anything. Cached on the model."""
    text = getattr(model, '_stable_text', _NONE)
    if text is _NONE:
        text = ''
        if template_text(model):
            reads = {text_ocr.read_text(model.pixels, size) for size in (36, 48, 72)}
            model._unanswered = None in reads
            if model._unanswered:
                return ''               # asked again the next time
            if len(reads) == 1:
                text = reads.pop() or ''
        elif getattr(model, '_unanswered', False):
            return ''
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
    other = lambda read: SequenceMatcher(None, expected, read or '').ratio() < .34
    if not all(map(other, reads)):
        return False
    # Letters too low to be read in the file (a menu at two thirds of its size): misread alike at the same size (12-26).
    if w > 1.03 * model.width and not other(text_ocr.read_text(np.ascontiguousarray(cv2.resize(
            np.ascontiguousarray(patch), (model.width, model.height), interpolation=cv2.INTER_AREA)), 48)):
        return False
    return not other(text_ocr.read_text(np.ascontiguousarray(model.variant(w, h)[0]), 48))


def reads_as_another(pixels, model, box):
    """A match at another size whose label is another word, one letter apart
    ('Nest' for 'Next': 12-24, a decoy clicked at .97; 44 of 160 such buttons
    were taken when the size was not known yet). The registered picture is
    brought to the size of the place and both are read the same way, so what
    OCR misreads it misreads in both. True only when the place reads clearly
    (two of three sizes alike) and never as the picture does, there or at its
    own size. Not for a picture larger than a label (as template_text)."""
    x, y, w, h = box
    if w < 8 or h < 8 or x < 0 or y < 0 or y + h > pixels.shape[0] or x + w > pixels.shape[1]:
        return False
    if model.height > 120 or model.width > 600:
        return False
    cache = model.__dict__.setdefault('_label_reads', {})
    known = cache.get((w, h))
    if known is None:
        known = [] if _cut_at_the_edge(model.gray) else None
        if known is None:
            own, sized = _readings(model.pixels), _readings(np.ascontiguousarray(model.variant(w, h)[0]))
            if own is None or sized is None:
                return False          # no answer this time: not kept (T114)
            known = own + sized
        if len(cache) >= 32:
            cache.clear()
        cache[(w, h)] = known
    if len(known) < 2:            # no label, or one that cannot be read
        return False
    reads = _readings(pixels[y:y + h, x:x + w]) or []
    return any(reads.count(r) >= 2 for r in reads) and not set(known) & set(reads)


def clearly_another(old, new):
    """The new pixels read clearly, as a word never read in the old ones."""
    known, reads = _readings(old), _readings(new)
    return bool(known and reads) and len(known) > 1 and any(reads.count(r) > 1 for r in reads) and not set(known) & set(reads)


def _cut_at_the_edge(gray):
    """Something crosses the edge of the picture (corners aside: a rounded
    button on its page): a word cut there is read differently every time
    (10 of 990 true places were refused for it). Something: a step between
    neighbours, not the slow shade of a button (T114)."""
    h, w = gray.shape
    y, x = max(1, h // 5), max(1, w // 8)
    sides = gray[0, x:w - x], gray[-1, x:w - x], gray[y:h - y, 0], gray[y:h - y, -1]
    return any(side.size < 4 or float(np.abs(side[3:].astype(np.float32) - side[:-3]).max()) > 24 for side in sides)


def _folded(read):
    """Letters OCR mixes up are one letter; which of them it is, the strokes say (other_sign)."""
    return (read or '').translate(MIXED_UP)


def _readings(pixels):
    """What OCR reads at three sizes, spaces aside, where it reads two letters
    or more; None: no answer. A tall label is made smaller for it (else one
    reading counts as three), and letters it mixes up are one letter: a true
    button drawn again by the app was another word for 98 of 2,016 (24 now),
    with as many decoys refused (T114)."""
    reads = []
    for size in OCR_SIZES:
        at = pixels
        if at.shape[0] > size:
            at = cv2.resize(at, (max(4, round(at.shape[1] * size / at.shape[0])), size), interpolation=cv2.INTER_AREA)
        read = text_ocr.read_text(at, size)
        if read is None:
            return None
        read = ''.join(read.split())
        if len(read) >= 2:
            reads.append(_folded(read.replace('이', '10')))
    return reads


SMALL_LABEL = 32    # a picture up to this height, filled by its word (BARE), must line up stroke by
BARE = .6           # stroke at another size; a button around the word is compared with it and tells more
STROKE_LIMIT = .10  # largest difference over about one stroke, as a share of the label's contrast ...
LARGER, LARGER_LIMIT = 12, .14      # ... of a label this high in the smaller of the two pictures: .14
READABLE = 16       # lower labels: OCR guesses the word
OCR_SIZES = (36, 48, 72)
MIXED_UP = str.maketrans('il\\/!osqv', '11111059r')        # (r and v: 'pvint', 'shave' of a thin font, 12-26)
DRAWN_AGAIN = .90   # below this likeness the app drew the label again (another font size, another page)


def unsure_small_label(pixels, model, box, any_size=False):
    """A small label found at another size than it was registered at, whose
    strokes do not line up with the registered ones: it may be another word
    ('다믐' for '다음'), so the caller holds instead of clicking. The
    registered picture is laid over the place at the size and position that
    fit best, and the largest difference over about a stroke's width decides.
    Reading cannot (OCR corrects '다믐' to '다음'). It speaks only for an image
    whose phrase the user wrote down (글자만), where the app drew the label
    again at another size and no strokes can line up: both must read the same
    at three sizes. Any other label drawn again is held: capture it there as
    another look, or with its surroundings.
    Measured 2026-12-20 (benchmarks/small, 8-24 px, 50-200 %, words one letter
    apart): other words .11 and more (187 of 187), the label itself .05 in the
    middle. Numbers with and without this hold: docs/editor-checklist.md, S8.
    Both are laid over on a grid three times as fine as the smaller of them, equally soft (12-26: a label from a file
    two thirds as large was .19 off for half a pixel, and always held). Measured on 10 words, 6 fonts, 10 to 22 px, files
    of half to twice the size: other words .126 and more, the label itself up to .07 (larger file), .11 (two thirds); see _to_a_part."""
    x, y, w, h = box
    mw, mh = model.width, model.height
    if min(mh, h) > SMALL_LABEL or ((w, h) == (mw, mh) and not any_size) or w < 4 or h < 4:
        return False
    if not _bare_label(model):
        return False
    x0, y0 = max(0, x - w // 6 - 3), max(0, y - h // 6 - 3)
    area = pixels[y0:y + h + h // 6 + 3, x0:x + w + w // 6 + 3]
    if area.shape[0] < 4 or area.shape[1] < 4:
        return True
    by = 3 * min(1., mw / w, mh / h)
    area = _softly(cv2.cvtColor(np.ascontiguousarray(area), cv2.COLOR_RGB2GRAY), by, by)
    best = _laid_over(area, _softly(model.gray, by * w / mw, by * h / mh), round(by * w), round(by * h), _highest, fine=True)
    if best is None:
        return True
    limit = ONE_SIGN_LIMIT if getattr(model, '_one_sign', False) else LARGER_LIMIT if min(mh, h) >= LARGER else STROKE_LIMIT
    much = _stroke_off(best[1], best[2])
    if much < limit or much < 2 * limit and _stroke_off(best[1], _to_a_part(area, best[1])) < limit:
        return False
    return not (getattr(model, 'expected_text', '') and best[0] < DRAWN_AGAIN and _reads_the_same(pixels, model, box))


def _stroke_off(laid, seen):
    """The largest difference over about a stroke's width, as a share of the label's contrast."""
    laid, seen = laid - laid.mean(), seen - seen.mean()
    gain = float((seen * laid).sum()) / max(1., float((laid * laid).sum()))     # its contrast here
    off = np.abs(seen - gain * laid) / max(8., abs(gain) * float(laid.max() - laid.min()))
    width = max(3, round(laid.shape[0] / 6))
    return float(cv2.blur(off, (width, width)).max())


def _to_a_part(area, laid):
    """What lies under the picture when it is laid over to a part of a pixel. Measured 12-26 (1,484 labels, 5 fonts, files of
    half to twice the size, 12 px and higher): the label itself up to .13 (.145 before), one letter apart .148 and more."""
    _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, laid, cv2.TM_CCOEFF_NORMED))
    at = np.float32([[1, 0, x], [0, 1, y]])
    try:
        _, at = cv2.findTransformECC(laid, area, at, cv2.MOTION_AFFINE, (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5), None, 5)
    except cv2.error:
        at = np.float32([[1, 0, x], [0, 1, y]])
    if max(abs(at[0, 0] - 1), abs(at[1, 1] - 1)) > .06 or max(abs(at[0, 1]), abs(at[1, 0])) > .02:
        at = np.float32([[1, 0, x], [0, 1, y]])                 # stretched or turned: not the same drawing
    return cv2.warpAffine(area, at, laid.shape[::-1], flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


def _softly(gray, x, y):
    size = max(1, round(gray.shape[1] * x)), max(1, round(gray.shape[0] * y))
    return cv2.GaussianBlur(cv2.resize(gray.astype(np.float32), size, interpolation=cv2.INTER_AREA if x < 1 else cv2.INTER_CUBIC), (0, 0), 1.5)


EVEN_PAGE = 4.      # mean gray difference of the page behind a cut-out word
CUT_OUT_LIMIT = .30
CUT_OUT_SURE = .12
CUT_OUT_WIDE = 300
FINE_FROM = 16          # words from this height on were measured for _fine_gap ...
FINE = ((27, .30), (22, .24), (0, .2))      # ... and may differ so much, their letters so high (548 words of 14 to 40 px: itself <= .18
                        # from 22 px on, one letter apart .30 and more; lower ones .22 and more)


def _laid_over(area, ref, w, h, score, once=False, fine=False):
    """(likeness, ref at its best size, the part of area under it): sizes 2 %
    apart first, then pixel by pixel (a long word is 1 % off at 250 px).
    once: only at the size it was found at."""
    mh, mw = ref.shape
    best = None

    def test(tw, th):
        nonlocal best
        if min(tw, th) < 6 or tw > area.shape[1] or th > area.shape[0]:
            return
        laid = cv2.resize(ref, (tw, th), interpolation=cv2.INTER_AREA if tw * th < mw * mh else cv2.INTER_CUBIC)
        alike, (ax, ay) = score(cv2.matchTemplate(area, laid, cv2.TM_CCOEFF_NORMED))
        if best is None or alike > best[0]:
            best = alike, laid, area[ay:ay + th, ax:ax + tw]
    test(w, h)
    if once:
        return best
    for scale in np.linspace(.82, 1.22, 21) * (w / mw + h / mh) / 2:
        test(round(mw * scale), round(mh * scale))
    if best is not None:
        bh, bw = best[1].shape
        reach = max(1, round(bw * .012))
        for tw in range(bw - reach, bw + reach + 1):
            for th in (bh - 1, bh, bh + 1):
                test(tw, th)
        if fine:                    # (a third of a pixel each: the height of a file is rounded by itself)
            bh, bw = best[1].shape
            for th in range(bh - 3, bh + 4):
                test(bw, th)
    return best


def _highest(m):
    _, high, _, at = cv2.minMaxLoc(m)
    return high, at


def _either(m):
    low, high, at_low, at_high = cv2.minMaxLoc(m)
    return (high, at_high) if high >= -low else (-low, at_low)


def unsure_cut_out(pixels, model, box):
    """A word (or drawing in one color) cut out of its background, over an
    even page, with strokes that are not the registered ones ('확언' for
    '확인'). Measured 2026-12-20 for transparent pictures (8 pairs one letter
    apart, ring or not, two colors, at 100 and 125 %, plain / JPEG 75 / blur
    .7): other words .298 and more (125), the picture itself up to .15 plain,
    .29 blurred. So near the limit it is no proof of another word: held, not
    'absent'. Over a photo nothing is said.
    Measured along the page-to-ink color line (12-22), not in gray: like
    gray it is linear in how much of a pixel the drawing covers (black on
    white gives the same 0-255), but a drawing as bright as its page (a gold
    star, gray 162, on a blue box, gray 156) does not vanish. A third color,
    neither page nor ink nor a mix of the two (another object touching the
    picture), says nothing about the strokes and is taken as page; a page of
    a few flat colors is measured from the nearest of them. With much of a
    third color, or without the ink's own color on screen, the gray is used
    as before, unless the ink has about the gray of the page (_gray_blind)."""
    x, y, w, h = box
    if _whole_window(model):
        return False
    cover = _cover(model)
    if w < 6 or h < 6 or cover is None:
        return False
    x0, y0 = max(0, x - 5), max(0, y - 5)
    color = pixels[y0:y + h + 5, x0:x + w + 5]
    if color.shape[0] < 6 or color.shape[1] < 6:
        return False
    area = _ink_amount(color.astype(np.float32), model, cover)
    if area is None:
        if _gray_blind(color.astype(np.float32), model, cover):
            return False                # in gray the drawing cannot be seen here: nothing is said
        area = cv2.cvtColor(np.ascontiguousarray(color), cv2.COLOR_RGB2GRAY).astype(np.float32)
    place = wide = w > CUT_OUT_WIDE and (area, _full_cover(model, cover), (x - x0, y - y0, w, h))
    if wide:                            # a large word is laid over at the size this was measured at
        by = CUT_OUT_WIDE / w
        area = cv2.resize(area, None, fx=by, fy=by, interpolation=cv2.INTER_AREA)
        cover = cv2.resize(cover, (round(cover.shape[1] * by), round(cover.shape[0] * by)), interpolation=cv2.INTER_AREA)
        w, h = round(w * by), round(h * by)
    # Plainly the picture's own strokes at the size it was found at: no other size needs a look.
    gap = _stroke_gap(_laid_over(area, cover, w, h, _either, once=True))
    if gap is None or gap >= CUT_OUT_SURE:
        gap = _stroke_gap(_laid_over(area, cover, w, h, _either))
    if gap is None or gap < CUT_OUT_LIMIT:
        return False
    if not wide and h >= FINE_FROM and (w, h) != (model.width, model.height):
        wide = area, _full_cover(model, cover), (x - x0, y - y0, w, h)       # (from a small file: laid over to a part of a pixel)
    ink = np.flatnonzero((model._full_cover if hasattr(model, '_full_cover') else cover).max(axis=1) > .3)
    high = (ink[-1] - ink[0] + 1) * box[3] / model.height if len(ink) else 0
    if wide and _fine_gap(*wide) < next(limit for tall, limit in FINE if high >= tall):
        return False
    if model.width < .9 * box[2]:       # a small file: strokes thinner than its pixels are compared as wide as they are there
        place = place or (area, _full_cover(model, cover), (x - x0, y - y0, w, h))
        if _fine_gap(*place, at_file=True) < (FILE_LIMIT if high >= 22 else .75 * FILE_LIMIT):
            return False
    return not _strokes_in_color(pixels, model, box)


CUT_OUT_FINE = 700


def _full_cover(model, cover):
    """The cover with the soft edge just outside the mask, which belongs to the strokes too: without it a line of 7 px is
    held to be 5 px thin, and a bar was held at its own size (12-26)."""
    if model.mask is None or cover.shape != model.pixels.shape[:2]:
        return cover
    if not hasattr(model, '_full_cover'):
        kept, rgb = model.mask > 127, model.pixels.astype(np.float32)
        part = _between(rgb, np.median(rgb[~kept], axis=0), kept)
        model._full_cover = cover if part is None else part * (cv2.dilate(np.uint8(kept), np.ones((3, 3), np.uint8)) > 0)
    return model._full_cover


FILE_LIMIT = .2         # (measured on 672 cut-out words, 12 to 60 px high, from files at 50 and 67 %: one letter apart .25 and more
                        # from 22 px on, .16 below; the picture itself .11 where it was .42)


def _fine_gap(area, cover, place, at_file=False):
    """_stroke_gap of a wide drawing laid over to a part of a pixel. At 300 px wide a thin line half a pixel off weighs as
    much as another letter: a bar shown at 67 or 150 % was held (12-26). Measured on 147 words of 40 to 110 px at 67 to 150 %:
    the picture itself up to .12 (before: .33), one letter apart .33 and more (.38). 1. where it cannot be laid over.
    at_file: at twice the size of the file, both a little softened."""
    x, y, w, h = place
    by = 2 * cover.shape[1] / w if at_file else min(1., CUT_OUT_FINE / w)
    if by != 1:
        area = cv2.resize(area, None, fx=by, fy=by, interpolation=cv2.INTER_AREA if by < 1 else cv2.INTER_CUBIC)
    size = round(w * by), round(h * by)
    laid = cv2.resize(cover, size, interpolation=cv2.INTER_AREA if size[0] < cover.shape[1] else cv2.INTER_CUBIC)
    if at_file:
        area, laid = (cv2.GaussianBlur(v, (0, 0), 1.) for v in (area, laid))
    # Only the drawing and what is close to it: a logo at the edge of a video had the page beside it weighed too (12-26).
    rows, cols = (np.flatnonzero((laid > .3).any(axis=k)) for k in (1, 0))
    if not len(rows):
        return 1.
    room = max(6, round(.15 * (rows[-1] - rows[0])))
    top, left = max(0, rows[0] - room), max(0, cols[0] - room)
    laid = np.ascontiguousarray(laid[top:rows[-1] + room + 1, left:cols[-1] + room + 1])
    size, off = laid.shape[::-1], (max(0, round(x * by) + left - 5), max(0, round(y * by) + top - 5))
    area = np.ascontiguousarray(area[off[1]:off[1] + size[1] + 10, off[0]:off[0] + size[0] + 10])
    for sign in (1, -1):                                        # brighter than its page, or darker
        at = np.float32([[1, 0, x * by + left - off[0]], [0, 1, y * by + top - off[1]]])
        try:
            _, at = cv2.findTransformECC(laid, sign * area, at, cv2.MOTION_AFFINE,
                                         (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-5), None, 5)
        except cv2.error:
            continue
        if max(abs(at[0, 0] - 1), abs(at[1, 1] - 1)) > .05 or max(abs(at[0, 1]), abs(at[1, 0])) > .01:
            return 1.                                           # turned or stretched: not the same drawing
        seen = cv2.warpAffine(area, at, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        gap = _stroke_gap((0, laid, seen))
        return 1. if gap is None else gap
    return 1.


WEAK_GRAY = .5      # gray shows less than this share of the ink's distance from the page


def _strokes_in_color(pixels, model, box):
    """A drawing that differs from its page in color far more than in gray (a
    green check on light blue, 12-25): pale things drifting behind it weighed
    .31 to .35 of its strokes in gray, and it was held over its own scene. On
    the line from the page's color to the ink's a stroke more or less weighs
    as much as ever, what is no ink hardly. True: these are its own strokes."""
    x, y, w, h = box
    x0, y0 = max(0, x - 5), max(0, y - 5)
    color = pixels[y0:y + h + 5, x0:x + w + 5].astype(np.float32)
    cover = _cover(model)
    if model.mask is None or cover.shape != model.pixels.shape[:2]:
        return False
    ink = _ink(model, cover)
    far = color[np.linalg.norm(color - ink, axis=2) > THIRD_COLOR]
    if len(far) < 20:
        return False
    way = ink - np.median(far, axis=0)
    if abs(float(way @ np.float32([.299, .587, .114]))) >= WEAK_GRAY * float(np.linalg.norm(way)) / np.sqrt(3.):
        return False
    area = _ink_amount(color, model, cover, True)
    gap = None if area is None else _stroke_gap(_laid_over(area, cover, w, h, _either))
    return gap is not None and gap < CUT_OUT_LIMIT


def _whole_window(model):
    """A cut-out that is a window or a picture with straight sides: only the
    page around it was taken away, so it is judged as one that was not cut out
    (the moving dots of a 'please wait' window were taken for other letters)."""
    if model.mask is None or min(model.width, model.height) < 80:
        return False
    if '_whole' not in model.__dict__:
        keep = np.uint8(model.mask > 127)
        _, _, w, h = cv2.boundingRect(keep)
        model.__dict__['_whole'] = min(w, h) >= 80 and int(keep.sum()) >= .97 * w * h
    return model.__dict__['_whole']


def _stroke_gap(best):
    """The largest difference of the strokes over about their width; None where nothing can be said (not an even page)."""
    if best is None:
        return None
    laid, seen = best[1].clip(0, 1), best[2]
    bare = laid < .02
    if bare.sum() < 20 or float(np.abs(seen[bare] - np.median(seen[bare])).mean()) >= EVEN_PAGE:
        return None
    laid, seen = laid - laid.mean(), seen - seen.mean()
    gain = float((seen * laid).sum()) / max(1e-3, float((laid * laid).sum()))
    width = max(3, round(laid.shape[0] / 14))
    return float(cv2.blur(np.abs(seen - gain * laid) / max(8., abs(gain)), (width, width)).max())


THIRD_COLOR = 40.        # RGB distance from the page-ink line
THIRD_COLOR_SHARE = .25  # more of the page in none of its colors: the gray judges
MAX_PAGES = 3            # flat page colors told apart under one drawing
PAGE_SHARE = .1          # a page color covers at least this much of the page


def _ink(model, cover):
    """The drawing's own color (where it covers the pixel fully)."""
    return np.median(model.pixels.astype(np.float32)[cover > .9], axis=0)


GRAY_BASIS = 24.         # gray difference of ink and page the gray judgement needs


def _gray_blind(rgb, model, cover):
    """A transparent drawing whose ink has about the gray of the page around
    it (12-22: a gold star, gray 162, where pink 158, teal 170 and green 167
    boxes meet): the gray comparison would read the page's own edges as other
    strokes. Pictures without their own transparency keep the gray as before."""
    if model.alpha is None or (cover > .9).sum() < 6 or cover.shape != model.pixels.shape[:2]:
        return False
    ink = _ink(model, cover)
    far = np.linalg.norm(rgb - ink, axis=2) > THIRD_COLOR
    if far.sum() < 20:
        return False
    gray = np.array([.299, .587, .114], np.float32)
    return abs(float(np.median(rgb[far] @ gray)) - float(ink @ gray)) < GRAY_BASIS


def _ink_amount(rgb, model, cover, masked=False):
    """Each pixel's way from the page's color to the ink's, on a gray-like
    scale (page 0). The page may be up to MAX_PAGES flat colors (each pixel
    on the line from the nearest); pixels of none of them nor the ink (another
    object, grown by one pixel for its soft edge) are set to page. None when the ink's own color is not on screen
    (shaded, tinted), page and ink are too close, or much of the page is in
    other colors: the gray judges those as before (review 12-22: two pages
    of one brightness must not let '확언' pass for '확인')."""
    solid = cover > .9
    if model.alpha is None and not masked or solid.sum() < 6 or cover.shape != model.pixels.shape[:2]:
        # Only for pictures with their own transparency: words cut out in the
        # editor (mask) kept the gray path, S8 12-22 found 212 of 300 with it
        # against 255 in gray (no wrong click either way).
        return None
    ink = _ink(model, cover)
    far = np.linalg.norm(rgb - ink, axis=2) > THIRD_COLOR
    if far.sum() < 20 or (~far).sum() < .5 * solid.mean() * max(1, rgb.shape[0] - 10) * max(1, rgb.shape[1] - 10):
        return None
    # The page may be made of a few flat colors (boxes meeting under the
    # drawing, 12-22): each pixel is measured on the line from the nearest of
    # them to the ink, so the soft edge over the second box is read as edge.
    pages, rest = [], far.copy()
    while len(pages) < MAX_PAGES and rest.sum() >= max(20, PAGE_SHARE * far.sum()):
        page = np.median(rgb[rest], axis=0)
        if np.linalg.norm(ink - page) < 60.:
            return None                 # a page this close to the ink is partly 'near ink' itself
        pages.append(page)
        rest &= np.linalg.norm(rgb - page, axis=2) > THIRD_COLOR
    if not pages:
        return None
    best_off = np.full(rgb.shape[:2], np.inf, np.float32)
    amount = np.zeros(rgb.shape[:2], np.float32)
    for page in pages:
        way = ink - page
        length = float(np.sqrt(way @ way))
        part = np.clip(((rgb - page) @ way) / (length * length), 0., 1.)
        off = np.linalg.norm(rgb - page - part[..., None] * way, axis=2)
        nearer = off < best_off
        best_off[nearer], amount[nearer] = off[nearer], part[nearer]
    other = cv2.dilate((best_off > THIRD_COLOR).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & far
    if other[far].mean() > THIRD_COLOR_SHARE:
        return None
    amount[other] = 0.
    scale = float(np.mean([np.linalg.norm(ink - page) for page in pages])) / np.sqrt(3.)
    return np.ascontiguousarray(amount * scale, dtype=np.float32)


def _cover(model):
    """How much of each pixel the drawing covers, or None when it is not a
    drawing in one color on nothing."""
    cover = getattr(model, '_drawn_cover', _NONE)
    if cover is _NONE:
        cover, rgb = None, model.pixels.astype(np.float32)
        if model.alpha is not None:
            solid = model.alpha > 200
            part = model.alpha.astype(np.float32) / 255.
            if solid.sum() >= 12:
                ink = (rgb[solid] - (1. - part[solid][:, None]) * 255.) / part[solid][:, None]    # (kept flattened on white)
                cover = part if ink.std(axis=0).max() < 14 else None
        elif model.mask is not None:
            kept = model.mask if model.mask.dtype == bool else model.mask > 127
            if kept.sum() >= 12 and (~kept).sum() >= 20:
                part = _between(rgb, np.median(rgb[~kept], axis=0), kept)
                cover = None if part is None else part * kept
        model._drawn_cover = cover
    return cover


def _between(rgb, paper, where):
    """Each pixel's way from the paper's color to the ink's (0-1), or None
    when the pixels of `where` are not mixtures of these two."""
    far = np.abs(rgb - paper).sum(axis=2) * where
    if far.max() < 60:
        return None
    ink = np.median(rgb[far >= .85 * far.max()], axis=0)
    way = ink - paper
    part = ((rgb - paper) @ way) / float(way @ way)
    off = np.abs(rgb - paper - part[..., None] * way).max(axis=2)
    return part.clip(0, 1).astype(np.float32) if float(np.percentile(off[where], 98)) < 24 else None


def _one_sign(model, off):
    """One letter or digit filling its picture ('1', '확'): no wider than
    ONE_SIGN x its height, its ink one block of columns with no wide gap.
    Stabilisation P0-02 (2026-12-21): such pictures were never 'bare', so
    no stroke check ran and '7' was clicked for '1' (19 of 30 S8 clicks)."""
    if not ONE_SIGN or model.width > ONE_SIGN * model.height or model.height > SMALL_LABEL:
        return False
    cols = np.flatnonzero(off.any(axis=0))
    if len(cols) == 0:
        return False
    gaps = np.diff(cols)
    rows = np.flatnonzero(off.any(axis=1))
    # Strokes, not a filled shape: a sign's ink covers under half of its
    # box (measured .17-.48 for '1', '확', '가', 'X'); flat icons cover .51
    # and more (990 accuracy set: 15 icons were held when this was missing).
    # The page is the colour of the picture's edge (the median would be a
    # shape's colour when the shape fills most of it).
    g = model.gray.astype(np.float32)
    page = float(np.median(np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])))
    inked = np.abs(g - page) > .3 * max(20., float(g.max() - g.min()))
    ys, xs = np.nonzero(inked)
    if len(ys) == 0:
        return False
    ink = float(inked[ys.min():ys.max() + 1, xs.min():xs.max() + 1].mean())
    return bool(gaps.max(initial=1) <= max(2, model.height // 4) and ink < ONE_SIGN_INK)


ONE_SIGN = 1.3      # widest single sign, as a share of its height
ONE_SIGN_INK = .5   # most of its box a sign's ink may cover
ONE_SIGN_LIMIT = .10 # measured 2026-12-21 (more.py): .10 no other sign clicked, 258/300 found; .12 one '7' clicked


def _bare_label(model):
    """A word or a sign cut out with next to nothing around it."""
    bare = getattr(model, '_bare_label', None)
    if bare is None:
        gray = model.gray.astype(np.float32)
        inner = gray[:, model.width // 10:model.width - model.width // 10 or None]
        off = np.abs(inner - np.median(inner)) > .3 * max(20., float(inner.max() - inner.min()))
        edge = off.mean(axis=1) >= .6
        edge[2:-2] = False                              # (a button's edge is not its word)
        rows = np.flatnonzero(off.any(axis=1) & ~edge)
        filled = len(rows) > 0 and rows[-1] - rows[0] + 1 >= BARE * model.height
        said = template_text(model)
        if not said and getattr(model, '_unanswered', False):
            return filled           # the reader was busy: taken for a word now, asked again the next time (T134)
        bare = filled and bool(said or (model.silhouette is not None and model.width >= 1.25 * model.height)
                               or _one_sign(model, off))
        model._one_sign = filled and not said and _one_sign(model, off)
        model._bare_label = bare
    return bare


def _reads_the_same(pixels, model, box):
    x, y, w, h = box
    if min(h, model.height) < READABLE:
        return False
    patch = pixels[max(0, y):y + h, max(0, x):x + w]
    same = cv2.resize(model.pixels, (w, h), interpolation=cv2.INTER_CUBIC if w > model.width else cv2.INTER_AREA)
    said = {text_ocr.read_text(np.ascontiguousarray(im), size) for im in (patch, same) for size in (36, 48, 72)}
    return len(said) == 1 and len(said.pop() or '') >= 2


SAME_SHARE = .65    # share of the drawn pixels that are the template's own
EXACT_SHARE = .35   # ... or not changed at all ('8' for '3': half the glyph is equal);
                    # degraded true labels <= .29 (or no strong difference)
SAME_LEVEL = .03    # ... equal within 3 % of the template's gray range
AROUND = 10         # pixels a match may be off (its corners are estimated from points); the proof is to the pixel
BESIDE = 12         # a strip this narrow beside a button holds no name or price of its own
LEVEL = .3          # a line this strong, of the label's own contrast, may be a dim letter
ROUND = 24          # largest rounded corner outside which the page may be seen
SAME_PIXEL = 6      # a pixel that is the registered one, each color channel (of 255)
OTHER_LEVEL = .25   # a pixel of another glyph differs by more than 25 %


def _page_around(changed):
    """Where another page shows around the button (12-24: a button captured with
    a little of the moving game scene around it, 13 of 14 true places refused
    for a patch of that scene that did not reach the rim). The button's own
    face is the largest unbroken part that did not change; the page is what
    lies between it and the rim. A changed letter is a hole in the face.
    Nothing when the page goes on into the middle of the picture (a face the
    scene shines through): a letter could be in it."""
    h, w = changed.shape
    count, parts, stats, _ = cv2.connectedComponentsWithStats((~changed).astype(np.uint8), connectivity=4)
    if count < 2:
        return np.zeros_like(changed)
    face = parts == 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
    _, parts = cv2.connectedComponents((~face).astype(np.uint8), connectivity=4)
    rim = np.unique(np.concatenate([parts[0], parts[-1], parts[:, 0], parts[:, -1]]))
    page = np.isin(parts, rim[rim > 0])
    return np.zeros_like(page) if page[h // 3:h - h // 3, w // 4:w - w // 4].any() else page


def same_button(pixels, model, box):
    return button_place(pixels, model, box) is not None


def _middle_stays(area, model):
    """button_place takes a picture only when nothing changed in its middle,
    wherever it lies in the area: its 256 most drawn pixels there tell that at
    once for a large picture that is not the same to the pixel (a video, 12-25:
    12 ms for nothing with every number)."""
    mw, mh = model.width, model.height
    kept = model.__dict__.get('_middle_points')
    if kept is None:
        t, l = max(mh // 3, BESIDE + ROUND), max(mw // 4, BESIDE + ROUND)      # (clear of rounded corners)
        if min(mh - 2 * t, mw - 2 * l) < 16:
            return True
        edge = cv2.morphologyEx(np.ascontiguousarray(model.pixels[t:mh - t, l:mw - l]), cv2.MORPH_GRADIENT,
                                np.ones((3, 3), np.uint8)).max(axis=2).ravel()
        most = np.argpartition(edge, max(0, len(edge) - 256))[-256:]
        ys, xs = np.divmod(most, mw - 2 * l)
        kept = model.__dict__['_middle_points'] = ys + t, xs + l, model.pixels[ys + t, xs + l].astype(np.int16)
    ys, xs, colors = kept
    dy, dx = (v.ravel() for v in np.mgrid[:area.shape[0] - mh + 1, :area.shape[1] - mw + 1])
    for part in (slice(None, None, 16), slice(None)):              # (a few of them leave few places)
        seen = area[ys[part][None] + dy[:, None], xs[part][None] + dx[:, None]].astype(np.int16)
        stays = np.abs(seen - colors[part]).reshape(len(dy), -1).max(axis=1) <= SAME_PIXEL
        dy, dx = dy[stays], dx[stays]
        if not len(dy):
            return False
    return True


def button_place(pixels, model, box):
    """The button itself is the registered one to the pixel, colors too, and
    only the page around it is another (12-24: '확인' over a game scene, equal
    in every pixel, refused for what OCR made of the scene in the corners).
    Proof, not likeness: no changed pixel inside, an outline on the screen on
    each side where the page begins ('저장' at the start of '저장하기' has
    none), something drawn inside. Its (x, y); None says nothing."""
    x, y, w, h = box
    mw, mh = model.width, model.height
    if model.mask is not None or model.alpha is not None or max(abs(w - mw), abs(h - mh)) > AROUND or min(mw, mh) < 20:
        return None
    x0, y0 = max(0, x + (w - mw) // 2 - AROUND), max(0, y + (h - mh) // 2 - AROUND)
    area = np.ascontiguousarray(pixels[y0:y0 + mh + 2 * AROUND + 1, x0:x0 + mw + 2 * AROUND + 1])
    if area.shape[0] < mh or area.shape[1] < mw:
        return None
    if not _middle_stays(area, model):
        return None
    middle = np.ascontiguousarray(model.pixels[mh // 4:mh - mh // 4, mw // 4:mw - mw // 4])
    at = cv2.minMaxLoc(cv2.matchTemplate(area[mh // 4:, mw // 4:], middle, cv2.TM_SQDIFF))[2]
    here = area[at[1]:at[1] + mh, at[0]:at[0] + mw]
    if here.shape[:2] != (mh, mw):
        return None
    changed = cv2.absdiff(here, np.ascontiguousarray(model.pixels)).max(axis=2) > SAME_PIXEL
    page = _page_around(changed)
    if not page.any():
        return None
    rows = np.flatnonzero((~page).mean(axis=1) > .5)
    cols = np.flatnonzero((~page)[rows].mean(axis=0) > .5) if len(rows) else rows
    if len(rows) < 10 or len(cols) < 10:
        return None
    top, low, left, right = rows[0], rows[-1], cols[0], cols[-1]
    if (low - top + 1) * (right - left + 1) < .35 * mw * mh or page[top:low + 1, left:right + 1].mean() > .2:
        return None
    # What stands beside it is not compared, so there may be room for no word
    # (T119: '철검' over the same '구매' had become '금검').
    if max(top, left, mh - 1 - low, mw - 1 - right) > BESIDE:
        return None
    # What changed inside its outline: nothing may, but outside the rounding of
    # a corner, where the page is seen (a number or a check mark in a corner
    # reaches over that: T119).
    inside = changed[top:low + 1, left:right + 1].copy()
    r = min((low - top) // 2, (right - left) // 2, ROUND)
    away = r - np.arange(r)
    corner = away[:, None] ** 2 + away[None] ** 2 > (r - 1) ** 2
    inside[:r, :r] &= ~corner; inside[:r, -r:] &= ~corner[:, ::-1]
    inside[-r:, :r] &= ~corner[::-1]; inside[-r:, -r:] &= ~corner[::-1, ::-1]
    if inside.any():
        return None
    edge, old = (cv2.morphologyEx(np.ascontiguousarray(v), cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)).max(axis=2) > 16
                 for v in (here, model.pixels))
    if edge[top + 5:low - 4, left + 5:right - 4].sum() < 12:
        return None
    y1, x1 = slice(top + (low - top) // 5, low - (low - top) // 5), slice(left + (right - left) // 5, right - (right - left) // 5)
    walls = [(top, 0, (top, x1)), (low, mh - 1, (low, x1)), (left, 0, (y1, left)), (right, mw - 1, (y1, right))]
    walls = [along for line, end, along in walls if line != end]
    # A straight line over or under it, here and in the registered picture, is
    # what a bare word never has ('2028' was taken for '2026' without that).
    if not any(isinstance(along[1], slice) and right - left >= 24 for along in walls):
        return None
    return (x0 + at[0], y0 + at[1]) if all(edge[along].mean() > .8 and old[along].mean() > .5 for along in walls) else None


def _other_strokes(here, ref, stays, near, level):
    """Lines on the glass, in the registered picture or on the screen, that are
    not in the other one: another line of the label, a small number, one in
    another color, a check mark (T119, T120). A scene as strong as a dim letter
    cannot be told from one: then nothing is proved. Only what lies outside the
    outline of the glass, which stayed, is the page around the button."""
    def rim(lines):
        first = np.flatnonzero(lines[:AROUND + 4] > .5)
        return int(first[0]) + 4 if len(first) else 0
    h, w = stays.shape
    rows = stays.mean(axis=1)
    top, low = rim(rows), h - rim(rows[::-1])
    cols = stays[top:low].mean(axis=0)
    left, right = rim(cols), w - rim(cols[::-1])
    inner = np.s_[top:low, left:right]
    if top:                                 # ... and the outline where it goes round the corners
        line = np.median(ref[top - 4][stays[top - 4]], axis=0)
        outline = stays & (np.abs(ref.astype(np.float32) - line).max(axis=2) <= SAME_PIXEL)
        outline[top + ROUND:low - ROUND] = outline[:, left + ROUND:right - ROUND] = False
        near = near | (cv2.dilate(outline.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    lines = [cv2.morphologyEx(np.ascontiguousarray(v), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).max(axis=2) for v in (ref, here)]
    return any((~near & ~stays & (v > level))[inner].sum() >= 6 for v in lines)


def same_strokes(pixels, model, box):
    """The label on a face the scene shines through ('건너뛰기' on a dark glass
    over a game, 13 of 14 refused: the scene in the face was taken for other
    letters). Its ink covers what is behind it, so it stays to the pixel: no
    stroke of the registered label is missing on the screen and nothing new
    in the ink's color stands in its line. False says nothing."""
    x, y, w, h = box
    mw, mh = model.width, model.height
    if model.mask is not None or model.alpha is not None or max(abs(w - mw), abs(h - mh)) > AROUND or min(mw, mh) < 14:
        return False
    x0, y0 = max(0, x + (w - mw) // 2 - AROUND), max(0, y + (h - mh) // 2 - AROUND)
    area = np.ascontiguousarray(pixels[y0:y0 + mh + 2 * AROUND + 1, x0:x0 + mw + 2 * AROUND + 1])
    ref = np.ascontiguousarray(model.pixels)
    if area.shape[0] < mh or area.shape[1] < mw:
        return False
    edge = cv2.morphologyEx(model.gray.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    drawn = (edge > .5 * edge.max()).astype(np.uint8)
    at = cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_SQDIFF, mask=np.dstack([drawn] * 3)))[2]
    here = area[at[1]:at[1] + mh, at[0]:at[0] + mw]
    stays = cv2.absdiff(here, ref).max(axis=2) <= SAME_PIXEL
    gray = model.gray.astype(np.float32)
    far = np.abs(gray - np.median(gray)) * (stays & (cv2.dilate(drawn, np.ones((3, 3), np.uint8)) > 0))
    if far.max() < 60:
        return False
    color = np.median(ref[far >= .9 * far.max()].astype(np.float32), axis=0)
    from_ink, now = (np.abs(v.astype(np.float32) - color).max(axis=2) for v in (ref, here))
    old, new = from_ink <= 40, now <= 40
    count, parts, stats, _ = cv2.connectedComponentsWithStats(old.astype(np.uint8), connectivity=8)
    cut = set(np.concatenate([parts[0], parts[-1], parts[:, 0], parts[:, -1]]).tolist())      # a bright piece of the scene, seldom a letter
    kept = [n for n in range(1, count) if n not in cut and stats[n, cv2.CC_STAT_AREA] >= 6 and stays[parts == n].mean() > .9]
    label = np.isin(parts, kept)
    if len(kept) < 2 or label.sum() < 60:
        return False
    if _other_strokes(here, ref, stays, cv2.dilate(label.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0, LEVEL * far.max()):
        return False
    rows, cols = np.flatnonzero(label.any(axis=1)), np.flatnonzero(label.any(axis=0))
    high = rows[-1] - rows[0] + 1
    if high < 16 or high > .8 * mh:      # (thinner strokes never reach the ink's color)
        return False
    line = np.s_[max(0, rows[0] - high // 4):rows[-1] + 1 + high // 4, max(0, cols[0] - high * 2 // 3):cols[-1] + 1 + high * 2 // 3]
    # The scene behind the letters did change; over a page that stayed, what
    # changed is a letter ('6' and '8' differ by few pixels).
    if (~stays[line])[from_ink[line] > 64].mean() < .15:
        return False
    gone, came = old & (now > 64), new & (from_ink > 64)
    return not gone[line].any() and not came[line].any() and bool(stays[label].mean() > .97)


def other_glyph(pixels, model, box, flattened=False):
    """At the registered size most of the label's drawn pixels are exactly the
    template's, yet some differ strongly: the same button with one letter or
    digit changed ('작업 18' for '작업 10', '실정' for '설정'). A true label
    that a JPEG, blur, noise or a brightness change touched is changed in all
    its strokes at once, so it never has both. No OCR decides here (it
    misreads true labels). Measured: decoys drawn by the same app 296 of 296
    (9-24 px, 4 fonts) with >= 70 % equal pixels and >= 1 strongly different
    one; 225 true labels of the accuracy sets at their size: none.
    Says nothing (False) at another size or on a degraded screen.
    flattened: compare a transparent picture as it was flattened (the ordinary
    search matched that copy).
    A match up to 5 % off the registered size is compared at that size too:
    the search's +-2.5 / 5 % sizes else bring the refused place back."""
    x, y, w, h = box
    mw, mh = model.width, model.height
    if abs(w - mw) > max(3, .06 * mw) or abs(h - mh) > max(3, .06 * mh):
        return False
    if model.silhouette is None and not template_text(model) and not getattr(model, '_unanswered', False):
        return False      # no drawn shape (a photo): nothing that could be another glyph (while OCR has no answer: as a label)
    pad = 3
    cx, cy = x + (w - mw) / 2, y + (h - mh) / 2
    x0, y0 = max(0, int(cx) - pad), max(0, int(cy) - pad)
    x1, y1 = min(pixels.shape[1], int(cx) + mw + pad + 1), min(pixels.shape[0], int(cy) + mh + pad + 1)
    if x1 - x0 < mw or y1 - y0 < mh:
        return False
    area = cv2.cvtColor(np.ascontiguousarray(pixels[y0:y1, x0:x1]), cv2.COLOR_RGB2GRAY)
    ref = model.gray.astype(np.uint8)
    spread = float(ref.max()) - float(ref.min())
    if spread < 20:
        return False
    kept = None
    if flattened or (model.mask is None and model.alpha is None):
        _, alike, _, (ax, ay) = cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_CCOEFF_NORMED))
        if alike < .75:
            return False      # not lined up (drawn at 105 %): nothing to compare pixel by pixel
    else:
        if model.alpha is not None:
            kept = model.alpha >= 250       # (the rest shows the page behind it)
        else:
            kept = model.mask if model.mask.dtype == bool else model.mask > 127
            # (its soft edge shows the page behind it)
            kept = cv2.erode(kept.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        if not kept.any():
            return False
        _, _, (ax, ay), _ = cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_SQDIFF, mask=kept.astype(np.uint8)))
    diff = cv2.absdiff(area[ay:ay + mh, ax:ax + mw], ref)
    edge = cv2.morphologyEx(ref, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    drawn = edge > .25 * edge.max()
    if kept is not None:
        drawn &= kept
        diff[~kept] = 0
    strong = (diff > OTHER_LEVEL * spread).astype(np.uint8)
    if not strong.any() or not drawn.any():
        return False
    level = diff[drawn]
    if float((level == 0).mean()) < EXACT_SHARE and float((level <= SAME_LEVEL * spread).mean()) < SAME_SHARE:
        return False
    # What reaches the rim is the page around it (the corners of a rounded
    # button on another background, an overlapping window), not its label.
    count, parts = cv2.connectedComponents(strong, connectivity=8)
    rim = set(np.concatenate([parts[0], parts[-1], parts[:, 0], parts[:, -1]]).tolist())
    if kept is not None:
        rim |= set(parts[kept & ~(cv2.erode(kept.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)].tolist())
    inside = strong > 0
    inside &= ~np.isin(parts, sorted(rim))
    if not inside.any():
        return False
    here = area[ay:ay + mh, ax:ax + mw]
    inside &= ~_softer_edge(here, ref, .1 * spread)
    return bool(inside.any()) and not _moved_edge(here, ref, inside, .1 * spread)


def _moved_edge(here, ref, changed, slack):
    """Whether all that changed is the straight edge of a wide filled area, moved by no more than a hundredth of the
    picture that way (a column of a chart 12 % higher was let pass by the picture's width, 12-26): a progress bar at the same percentage (video of 12-26: 4 px of 1,480). On both sides of the strip lie an
    even area and an even page, wider than the strip, in both pictures: a letter's stroke has no such room."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(changed.astype(np.uint8), connectivity=8)
    for x, y, w, h, area in stats[1:].tolist():
        most = min(16, ref.shape[0 if w > h else 1] // 100)
        if most < 2 or min(w, h) > most or max(w, h) < 3 * most or area < .6 * w * h:
            return False
        a, b = here, ref
        if w > h:
            x, y, w, h, a, b = y, x, h, w, here.T, ref.T
        room, end = most + 3, h // 8
        if x < room or x + w + room > a.shape[1]:
            return False
        sides = []
        for image in (a, b):
            rows = image[y + end:y + h - end]
            for side in (rows[:, x - room:x - 2], rows[:, x + w + 2:x + w + room]):
                if int(side.max()) - int(side.min()) > 2 * slack:
                    return False
                sides.append(float(np.median(side)))
        if max(abs(sides[0] - sides[2]), abs(sides[1] - sides[3])) > slack or abs(sides[0] - sides[1]) < 3 * slack:
            return False
    return count > 1


def _softer_edge(here, ref, slack):
    """Where a wide stroke's edge is only a pixel off or softer, as each frame of a video draws it anew ('7' refused at
    a likeness of .9999, 12-25): both pictures have the other's pixel right beside it, and the stroke and the page next to
    it are wide (7 px). A thin stroke, or one that came or went, is never that."""
    near, wide = np.ones((3, 3), np.uint8), np.ones((7, 7), np.uint8)
    slack = int(slack)          # (in whole gray levels: five times as fast as in floats)
    out = cv2.compare(cv2.dilate(cv2.max(cv2.morphologyEx(ref, cv2.MORPH_TOPHAT, wide), cv2.morphologyEx(ref, cv2.MORPH_BLACKHAT, wide)), near),
                      slack, cv2.CMP_GT)
    for one, other in ((ref, here), (here, ref)):
        away = cv2.max(cv2.subtract(cv2.erode(other, near), one), cv2.subtract(one, cv2.dilate(other, near)))
        out = cv2.bitwise_or(out, cv2.compare(away, slack, cv2.CMP_GT))
    return out == 0
