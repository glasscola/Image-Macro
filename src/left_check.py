"""Has a clicked picture left the screen? Judged by its own clicked pixels.

Used by watch_board before a card may act on its picture again. Every doubt
counts as 'still there': a wrong 'gone' is a second click, a wrong 'there'
only a later one.
"""
import cv2
import numpy as np

SIZES = (.5, .67, .71, .75, .8, .9, 1.1, 1.25, 1.4, 1.5, 1.75, 2.)     # page zoom and screen scales

MARGIN = 2


def gray(pixels):
    return cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2GRAY)


def best(image, part):
    return float(cv2.matchTemplate(image, part, cv2.TM_CCOEFF_NORMED).max())


def clicked(old, new, box, origin):
    """(clicked pixels, the same place now and MARGIN px around it, that place's
    slices), or None: another screen size, too small, plain. A box found a
    pixel over the edge of the screen is cut there (12-24: such a card was
    'cannot tell' and never clicked again)."""
    if box is None or old is None or old.shape != new.shape:
        return None
    high, wide = new.shape[:2]
    x, y = box[0] - origin[0], box[1] - origin[1]
    l, t, r, b = max(0, x), max(0, y), min(wide, x + box[2]), min(high, y + box[3])
    if r - l < 12 or b - t < 12 or (r - l) * (b - t) < .9 * box[2] * box[3]:
        return None
    at = slice(t, b), slice(l, r)
    try:
        crop = gray(old[at])
    except IndexError:           # only its place is kept, not this one
        return None
    if crop.std() < 4:
        return None
    return crop, gray(new[max(0, t - MARGIN):b + MARGIN, max(0, l - MARGIN):r + MARGIN]), at


def alike(place, crop):
    """How much the place looks like it in any colour (greyed, inverted)."""
    if place.std() < 1:
        return 0.
    return float(np.abs(cv2.matchTemplate(place, crop, cv2.TM_CCOEFF_NORMED)).max())


def recolored(place, crop, at):
    """The same words or drawing in another colour, also light on dark turned round.
    Only its middle: the edge against the page is alike whatever the button says."""
    h, w = crop.shape
    y, x = round(h * .15), round(w * .1)
    top, left = min(MARGIN, at[0].start), min(MARGIN, at[1].start)
    part, around = crop[y:h - y, x:w - x], place[y:h - y + 2 * top, x:w - x + 2 * left]
    if min(part.shape) < 8 or part.std() < 4:
        return alike(place, crop) >= .9
    return alike(around, part) >= .9


def shrunk(place, crop):
    """As alike, at the sizes a pressed button is drawn at (.9-1.05). Another
    word on the same button is below .67, the same word at 95 % above .7
    (5 % of 210 below .73)."""
    h, w = crop.shape
    sizes = [(round(w * s), round(h * s)) for s in (.9, .93, .95, .97, 1., 1.03, 1.05)]
    return max((alike(place, cv2.resize(crop, size, interpolation=cv2.INTER_AREA)) for size in sizes
                if size[0] <= place.shape[1] and size[1] <= place.shape[0]), default=0.)


def part_left(place, crop, at, limit, pieces):
    """A half of it still where it was: covered (a tooltip), not gone.
    pieces: also each of nine, whatever side the cover came from (T113)."""
    h, w = crop.shape
    top, left = min(MARGIN, at[0].start), min(MARGIN, at[1].start)      # what the place shows before it
    parts = [(0, h, 0, w // 2), (0, h, w - w // 2, w), (0, h // 2, 0, w), (h - h // 2, h, 0, w)]
    if pieces:
        parts += [(h * i // 3, h * (i + 1) // 3, w * k // 3, w * (k + 1) // 3) for i in range(3) for k in range(3)]
    for y, y2, x, x2 in parts:
        part = crop[y:y2, x:x2]
        around = place[max(0, y + top - MARGIN):y2 + top + MARGIN, max(0, x + left - MARGIN):x2 + left + MARGIN]
        if min(part.shape) >= 4 and part.std() >= 4 and best(around, part) >= limit:
            return True
    return False


def anywhere(new, crop, limit, sizes=()):
    """The clicked pixels somewhere on the screen, also at these other sizes
    (at half resolution: a zoomed page, a window on a screen of another scale)."""
    screen = gray(new)
    if best(screen, crop) >= limit:
        return True
    half = cv2.resize(screen, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA) if sizes else None
    h, w = crop.shape
    for s in sizes:
        on, f = (half, s / 2) if min(w, h) * s >= 16 else (screen, s)     # small: as it is
        size = round(w * f), round(h * f)
        if min(size) >= 6 and size[0] <= on.shape[1] and size[1] <= on.shape[0] \
                and best(on, cv2.resize(crop, size, interpolation=cv2.INTER_AREA)) >= .8:
            return True
    return False


def picture_gone(old, new, box, origin):
    """For a picture no label tells about: True only when its place shows no
    like shape in any colour and no piece of it, and it is nowhere on the
    screen, at no usual size."""
    seen = clicked(old, new, box, origin)
    if seen is None:
        return False
    crop, place, at = seen
    return alike(place, crop) < .5 and not part_left(place, crop, at, .9, True) and not anywhere(new, crop, .9, SIZES)
