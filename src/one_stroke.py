"""A label that is there to the pixel, but for one stroke: another word.

'취쇼' lies .955 like '취소' and '엽기' .957 like '열기': one small stroke of a
short word, less than what another drawing of the same word changes, so the
comparison of signs (other_sign) leaves it open. But where the same program
drew both, all the other strokes are the same to the pixel, and then the one
that is not is the proof. Where the rest differs too (a video, another
program's letters, another size) nothing is said here. Not a stroke: the caret
of a field, the underline of a shortcut key, the frame around a button that has
the focus, a badge in another colour, the bar of a player that went on. Measured: docs/editor-checklist.md."""
import cv2
import numpy as np

AREA = 72_000           # pixels: a label or a button, no page
HIGH = 72               # of what is drawn on it: a line of text
SAME = .06              # of the label's contrast: a pixel is the same
OTHER = .5              # ... and another one
REST = .35              # of all that is drawn is the same
FEW = 4                 # pixels of the other stroke
WIDE = .62              # of what is drawn: more is not one syllable
LONG = 12               # times as long as thick: a bar or a line, no stroke of a letter
OFF = .2                # so far off the picture's size a place told by features may be


def another_stroke(pixels, model, box):
    """Whether the place (x, y, w, h) shows the label with a stroke of it changed."""
    if model.width * model.height > AREA or model.mask is not None or model.alpha is not None or model.flat:
        return False
    seen = _at_own_size(pixels, model, box)
    return seen is not None and _but_a_stroke(seen, np.ascontiguousarray(model.pixels))


def _at_own_size(pixels, model, box):
    x, y, w, h = box
    wide, high = model.width, model.height
    if x < 0 or y < 0 or abs(w / wide - 1) > OFF or abs(h / high - 1) > OFF:
        return None
    rx, ry = 2 + abs(w - wide), 2 + abs(h - high)
    left, top = max(0, x - rx), max(0, y - ry)
    area = np.ascontiguousarray(pixels[top:y + h + ry, left:x + w + rx])
    if area.shape[0] < high or area.shape[1] < wide:
        return None
    a, b = cv2.minMaxLoc(cv2.matchTemplate(area, np.ascontiguousarray(model.pixels), cv2.TM_SQDIFF))[2]
    return area[b:b + high, a:a + wide]


def _span(where):
    """(first, last + 1) of the true ones."""
    at = np.flatnonzero(where)
    return (int(at[0]), int(at[-1]) + 1) if len(at) else (0, 0)


def _bars(drawn, tall):
    """The bars and lines among it, longer than the text is tall: the played part of a video's line goes on (12-26: 130 for
    100 pixels of 620)."""
    _, parts, stats, _ = cv2.connectedComponentsWithStats(np.uint8(drawn), connectivity=8)
    wide, high = stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]
    bars = np.maximum(wide, high) >= np.maximum(LONG * np.minimum(wide, high), 1.5 * tall)
    bars[0] = False
    return bars[parts]


def _but_a_stroke(seen, own):
    seen, own = seen.astype(np.int16), own.astype(np.int16)
    h, w = own.shape[:2]
    edge = max(1, min(h, w) // 8)
    inner = own[edge:-edge, edge:-edge]
    if inner.size == 0:
        return False
    ground = np.median(inner.reshape(-1, 3), axis=0)
    mine, there = (np.abs(v - ground).max(axis=2) for v in (own, seen))
    contrast = float(mine[edge:-edge, edge:-edge].max())
    if contrast < 60:
        return False
    off = np.abs(seen - own).max(axis=2)
    drawn, now = mine > .3 * contrast, there > .3 * contrast
    drawn[:edge], drawn[-edge:], drawn[:, :edge], drawn[:, -edge:] = False, False, False, False        # (its frame is no letter)
    (top, bottom), (left, right) = _span(drawn.any(axis=1)), _span(drawn.any(axis=0))
    if not 6 <= bottom - top <= HIGH or right - left < 6:
        return False
    either = drawn | now & (off > SAME * contrast)
    bars = _bars(drawn | now, bottom - top)
    other = (off > OTHER * contrast) & ~bars
    if int(other.sum()) < FEW or float((off[either] <= SAME * contrast).mean()) < REST:
        return False
    (t, b), (l, r) = _span(other.any(axis=1)), _span(other.any(axis=0))
    if t < top - 2 or b > bottom + 2 or l < left - 2 or r > right + 2 or r - l > WIDE * (right - left):
        return False                    # around it, or all over it
    if r - l <= 3 and b - t >= .9 * (bottom - top) or b - t <= 2 and t >= bottom - 2:
        return False                    # a caret; an underline
    # In the label's own two colours: anything else lies over it.
    strong = mine > .8 * contrast
    ink = np.median(own[strong & ~bars if (strong & ~bars).any() else strong].reshape(-1, 3), axis=0)
    line = ink - ground
    part = np.clip(((seen[other] - ground) @ line) / float(line @ line), 0, 1)[:, None]
    return float((np.abs(seen[other] - ground - part * line).max(axis=1) < .35 * contrast).mean()) > .8
