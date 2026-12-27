"""The same drawing in another state (video of 12-25: a ring at 25 % for the
one at 24 % or at 0 %): a large part of it, a digit or a piece of the ring,
shows another of the picture's own colours. Small things (the dots of a
waiting window, round ones of any size, a letter of a long text) and new colours (a badge, a pointer)
say nothing here."""
import cv2
import numpy as np

LOOK = 320              # the short side it is looked at with
AREA = 400_000          # and no more pixels than this; made smaller, the thin strokes of a cut-out bar were missed
NEAR, APART = 40, 60    # RGB distance: one colour, clearly another
LARGE = .08             # of the short side: a part so large counts
BROAD = .2              # of the short side of a low picture: a bar less thick is only a part of it (the line of a player)
CHANGED = .04           # of that part: so much of it is a change
LOWEST, SMALL = 24, 80   # the picture's short side; of one below the second only the end of a bar is judged
END = .012              # of the picture's length: the end of a bar further on than this is another state (97 % for 100 %)
MOVES = .06             # so much else differs: the scene behind it moves (measured: .042 and less, .06 to .28 behind neon and glass)
FLAT = .7               # of the picture in its few colours: a drawing, not a photo


def _colors(pixels, where, least=None):
    """The flat colours of a drawing, the commonest first; None for a photo. least: the share that makes a colour: a
    hundredth, of a large picture so much as a short column of a chart has (12-26: one of five, at 100 of 300)."""
    least = least or min(.01, max(.002, 450 / max(1, np.count_nonzero(where))))
    all_ = pixels[where]
    all_ = all_[::max(1, len(all_) // 20000)]
    own = all_ >> 4
    many = np.bincount((own[:, 0].astype(np.int32) << 8) | (own[:, 1].astype(np.int32) << 4) | own[:, 2], minlength=4096)
    out, all_ = [], all_.astype(np.int16)
    left = np.ones(len(all_), bool)
    for key in np.argsort(many)[::-1][:24]:
        if many[key] < least * len(all_) or len(out) == 8:
            break
        middle = np.array([key >> 8, key >> 4 & 15, key & 15]) * 16 + 8
        if any(np.abs(middle - c).max() <= NEAR for c in out):
            continue
        near = left & (np.abs(all_ - middle).max(axis=1) <= NEAR)
        if near.sum() >= least * len(all_):
            out.append(np.median(all_[near], axis=0))
            left &= ~near
    return out if out and left.mean() <= 1 - FLAT else None


def _named(image, colors):
    """Which of the colours each pixel has (from 1; 0: none of them)."""
    best, name = np.full(image.shape[:2], NEAR + 1, np.uint8), np.zeros(image.shape[:2], np.uint8)
    for n, color in enumerate(colors):
        away = apart(image, color)
        nearer = cv2.compare(away, best, cv2.CMP_LT)
        cv2.copyTo(away, nearer, best)
        name = cv2.max(cv2.bitwise_and(name, cv2.bitwise_not(nearer)), cv2.bitwise_and(nearer, n + 1))
    return name


def apart(image, other):
    """The largest difference of the three channels at each pixel."""
    if np.ndim(other) == 1:
        a, b, c = cv2.split(cv2.absdiff(image, (*map(float, np.uint8(other)), 0.)))
    else:
        a, b, c = cv2.split(cv2.absdiff(image, other))
    return cv2.max(cv2.max(a, b), c)


def _away(seen, pixels, small):
    """apart. Seen smaller than the picture (small: its size there) the thin black strokes of a text are gray, as the
    picture's own are at that size (12-26: the gray of a button's frame was seen in them)."""
    away = apart(seen, pixels)
    if small[0] < pixels.shape[1] and small[1] < pixels.shape[0]:
        away = cv2.min(away, apart(seen, _at(_at(pixels, small), pixels.shape[1::-1])))
    return away


def _more(image, limit, where):
    """255 where the image is above the limit, within `where` (0 or 255)."""
    return cv2.bitwise_and(cv2.compare(image, limit, cv2.CMP_GT), where)


def _solid(where):
    return cv2.morphologyEx(where, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def _page(seen, outside):
    """The one colour around a cut-out, or None."""
    around = seen[::4, ::4][outside[::4, ::4]]
    if len(around) < 30:
        return None
    key = (around[:, 0].astype(np.int32) >> 4 << 8) | (around[:, 1].astype(np.int32) >> 4 << 4) | around[:, 2] >> 4
    color = np.median(around[key == np.bincount(key).argmax()], axis=0)
    return color if np.mean(np.abs(around - color).max(axis=1) <= NEAR) >= .5 else None


def _drawing(pixels, mask, size):
    """What is prepared once of a picture: (pixels, kept, filled, colours) at the size it is looked at, None for a photo."""
    pixels = _at(pixels, size)
    own = where = np.ones(pixels.shape[:2], bool)
    if mask is not None:
        own = cv2.resize(np.uint8(mask > 0), size, interpolation=cv2.INTER_NEAREST) > 0
        if own.sum() < 100:
            return None
        shapes, _ = cv2.findContours(own.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        where = cv2.drawContours(np.zeros(own.shape, np.uint8), shapes, -1, 1, -1) > 0
    colors = _colors(pixels, own)
    return None if colors is None else (pixels, own, np.uint8(own) * 255, np.uint8(where) * 255, colors)


def _at(image, size):
    if image.shape[1::-1] == size:
        return np.ascontiguousarray(image)
    return cv2.resize(np.ascontiguousarray(image), size, interpolation=cv2.INTER_AREA if image.shape[1] > size[0] else cv2.INTER_CUBIC)


def another_state(seen, pixels, mask=None, memo=None):
    """seen: the place in RGB, of any size; pixels: the picture; mask: what is
    kept of a cut-out (255), None for a whole picture. memo: a dict that stays
    with this picture and mask."""
    h, w = pixels.shape[:2]
    if min(w, h) < LOWEST:
        return False
    memo = {} if memo is None else memo
    if 'drawing' not in memo:
        by = min(1., LOOK / min(w, h), (AREA / (w * h)) ** .5)
        memo['drawing'] = _drawing(pixels, mask, (round(w * by), round(h * by)))
    if memo['drawing'] is None:
        return False
    pixels, own, kept, where, colors = memo['drawing']
    captured, small = pixels, seen.shape[1::-1]
    seen = _at(seen, pixels.shape[1::-1])
    page, colors = (None, colors) if mask is None else _on_its_page(seen, captured, own, colors)
    if mask is not None and page is None:
        where = kept
    key = None if page is None else tuple(page)
    if memo.get('page', (0,))[0] != key:            # what is not kept: the page shows there
        if page is not None:
            pixels, colors = np.where(own[..., None], pixels, np.uint8(page)), [*colors, page]
        memo['page'] = key, pixels, colors, _named(pixels, colors)
    _, pixels, colors, was = memo['page']
    if len(colors) < 2:
        return False
    away = _away(seen, pixels, small)
    other = _solid(_more(away, APART, where))
    if page is not None and cv2.countNonZero(other) >= 12:
        other = _but_the_lost(other, seen, captured, kept, page)
    beside = None if page is None else _solid(_more(away, APART, cv2.bitwise_not(where)))
    if beside is not None and cv2.countNonZero(beside) >= 12:
        # (what the removal of the background left out of the thing itself is there as it was captured)
        beside = _solid(_more(apart(seen, captured), APART, beside))
    if cv2.countNonZero(other) < 12 and (beside is None or cv2.countNonZero(beside) < 12):
        return False                        # (nearly always: nothing changed)
    now = _named(seen, colors)
    both = cv2.bitwise_and(cv2.compare(was, 0, cv2.CMP_GT), cv2.compare(now, 0, cv2.CMP_GT))
    if beside is not None and _longer(cv2.bitwise_and(beside, both), was, now, own, len(colors)):
        return True
    other = _solid(cv2.bitwise_and(other, cv2.bitwise_and(both, cv2.compare(was, now, cv2.CMP_NE))))
    if cv2.countNonZero(other) < 12:
        return False
    rest = cv2.bitwise_and(where, cv2.bitwise_not(cv2.dilate(other, np.ones((7, 7), np.uint8))))
    if not rest.any():
        return False
    if cv2.countNonZero(_more(away, 30, rest)) > MOVES * cv2.countNonZero(rest):
        fresh = [c for c in _colors(seen, where > 0, .05) or () if min(np.abs(c - k).max() for k in colors) > NEAR]
        if fresh:                           # one even new colour over a large part is no moving scene
            rest = cv2.bitwise_and(rest, cv2.compare(_named(seen, fresh), 0, cv2.CMP_EQ))
        if not fresh or cv2.countNonZero(_more(away, 30, rest)) > MOVES * cv2.countNonZero(rest):
            return False
    # What the drawing stands on: the page around a cut-out, else its commonest colour.
    ground = len(colors) if page is not None else 1 + int(
        cv2.calcHist([was], [0], where, [len(colors)], [1, len(colors) + 1]).argmax())
    for image in (was, now):
        for n in np.flatnonzero(cv2.calcHist([image], [0], other, [len(colors) + 1], [0, len(colors) + 1])):
            if n == ground or not n:
                continue
            piece = cv2.compare(image, int(n), cv2.CMP_EQ)
            if mask is not None and page is None:        # (the page around it is near to one of its colours: 54 % for 50 %)
                piece = cv2.bitwise_and(piece, where)
            _, labels, stats, _ = cv2.connectedComponentsWithStats(piece, connectivity=8)
            # (a line one pixel thin is the soft edge between two others, a pixel further)
            changed = np.bincount(labels[cv2.bitwise_and(other, _solid(piece)) > 0], minlength=len(stats))
            changed[0] = 0
            _, _, wide, high, area = stats.T
            large = np.maximum(wide, high) >= LARGE * min(pixels.shape[:2])
            # A dot that went on to the next place (a wide low waiting window): all of it came or went.
            dot = (np.minimum(wide, high) >= .6 * np.maximum(wide, high)) & (area >= .6 * wide * high) & (changed >= .5 * area)
            if min(w, h) >= SMALL and (large & ~dot & (changed >= 12) & (changed >= CHANGED * area)).any():
                return True
            broad = np.minimum(wide, high) >= (0 if min(w, h) >= SMALL else BROAD * min(pixels.shape[:2]))
            if any(_end_moved(cv2.bitwise_and(other, np.uint8(labels == n) * 255), wide[n], high[n], area[n])
                   for n in np.flatnonzero(large & broad & ~dot & (changed >= 12))):
                return True
    return False


def _on_its_page(seen, captured, own, colors):
    """(the page around the cut-out or None, its colours without those of the page)."""
    page = _page(seen, ~own)
    if page is not None and min(np.abs(page - c).max() for c in colors) <= APART:
        # (a rare one near it is the soft edge a JPEG leaves around a column)
        page = page if min(np.abs(page - c).max() for c in _colors(captured, own, .01) or colors) > APART else None
        colors = colors if page is None else [c for c in colors if np.abs(page - c).max() > APART]
    return page, colors


def _but_the_lost(other, seen, captured, kept, page):
    """Without what the removal of the background took away and is there as it was captured: the number inside a ring
    (12-26). Not the soft rim of what was kept, it belongs to that."""
    beyond = cv2.bitwise_not(cv2.dilate(kept, np.ones((5, 5), np.uint8)))
    lost = _more(apart(captured, page), APART, beyond)
    return cv2.bitwise_and(other, cv2.bitwise_not(cv2.bitwise_and(lost, cv2.compare(apart(seen, captured), APART, cv2.CMP_LE))))


def _longer(beside, was, now, own, ground):
    """A bar or a column of a cut-out goes on where the picture has its page: one higher than it was (12-26)."""
    for n in np.flatnonzero(cv2.calcHist([now], [0], beside, [ground + 1], [0, ground + 1])):
        if n in (0, ground):
            continue
        _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.compare(now, int(n), cv2.CMP_EQ), connectivity=8)
        for k in np.unique(labels[beside > 0]):
            piece = labels == k
            if k and (own & piece & (was == n)).sum() >= .3 * stats[k, cv2.CC_STAT_AREA] and _end_moved(
                    cv2.bitwise_and(beside, np.uint8(piece) * 255), *stats[k, 2:5].tolist()):
                return True
    return False


def _end_moved(changed, wide, high, area):
    """The end of a bar or a column lies elsewhere: a strip as broad as it is (12-26: 97 % for 100 %, 50 % for 54 %).
    Up to a hundredth it is the same percentage; found at another size it may lie some pixels off."""
    if area < .7 * wide * high:
        return False
    rows, cols = changed.shape
    # (each strip by itself: found some pixels off, the other end shows a thin one)
    for _, _, w, h, filled in cv2.connectedComponentsWithStats(changed, connectivity=8)[2][1:].tolist():
        if filled >= .7 * w * h and (h >= .8 * high and wide > w >= max(4, END * cols) or w >= .8 * wide and high > h >= max(4, END * rows)):
            return True
    return False
