"""One sign of a large picture is another one: a digit in a table, a number on
the axis of a chart (12-26: 661 for 667 was taken at every size of the file).

The likeness of the whole picture does not notice it, and what may change in a
captured window without making it another one (dots that go round, a pointer, a
badge) is as large. So only an exchange counts: where the picture has a sign,
the place has another of the same height on the same line, in the same colour.
Whatever lies over the picture has other edges, and what came or went leaves
no second sign.

How much two drawings of the same sign differ depends on the file (its size,
its JPEG) and on the screen (a video). But that is so for all signs of the
picture alike: the one that is another differs far more than the others do.
"""
import cv2
import numpy as np

LOW, HIGH = 6, 64       # heights of a sign, in pixels of the smaller of the two pictures
INK = .4                # of the contrast: this far from the page is a stroke
RIM = 4
PIECE, ROUND, OFF = 72, 28, 4      # looked at in pieces, with so much around each, moved by so much
FITS = .5               # a piece less alike is another thing: others judge that
ALIKE = .72             # by itself, where nothing was resized: the same sign is more alike than this
PAGE = 20               # a table, a page of text: so many signs
SURE = .97              # less alike than this: what differs is looked at ...
SOLID = ((32, .55), (20, .7), (14, .8))        # ... another sign from this height on when it is so many of its strokes thick
STROKE = .2             # of a sign's height: no stroke is thicker (light signs on a light part of the picture hang together with it)
HARDLY = .5             # and smaller ones only when it is half a stroke
OTHERS = 2              # so many other signs at least tell how alike the same ones are here
FARTHER = 4.            # so many times as far off as they are ...
CHANGED = 3             # up to so many may be others (661 and 657 for 667 and 651) ...
APART = 3.5             # ... if they are so many times as far off as the worst of the rest ...
CLOSE = .92             # ... and less alike than this: another sign
MANY, FEW = 60, 20      # signs compared: those that differ most, and of the rest
WORST, SOME = 12, 6     # pieces looked at: those with the largest difference in one spot, and of the rest
EXCHANGED, AS_MUCH = 2, 1       # another sign in its place; or other strokes with as much ink (they hang together otherwise)
LABEL = 12              # so few signs: a label, no window whose dots go round
AS_FILE, PLAIN, APART_ENOUGH = .98, .65, .8       # the other signs so much alike: only the size of a file differs, no font was drawn again
TILE, NOTHING = 48000, .4               # a tile up to so many pixels; strokes less alike than this have nothing in common
COVERED, BESIDE = -1, -2        # something lies over the sign: it says nothing; or what changed goes on a little beyond its line
MERELY = .975           # of the pixels of its strokes as in the file: nothing was drawn again
CALM = .6               # so many signs without any stroke changed: the file has another size, no more
HALF, SHARP, UNLIKE = .3, .96, .8      # so many signs to the point, and one this unlike: nothing was drawn again, a word was changed ...
ONE_LESS = ((.85, .9, .1, 0.), (.7, .7, .2, .65), (.8, .88, .2, .6))      # one sign less alike than, the next at least, so far apart, so solid: 0 for O
ANOTHER = .68           # ... or all of them together so little alike: the same word in another size of its font is more
SPOT = .46              # of the contrast: a pixel so far off is another stroke; softer edges are .42 and less, a changed letter .51 and more
TALL = .6               # of the usual height of the signs: a letter of the same word
READ = 5                # a place found by reading: its lines may lie so many times two pixels off
ENDS = 6                # gray levels from one row to the next, at nine of ten columns: a scene ends there
SLIGHT = 14             # gray levels no sign is changed by


def _gray(image, size):
    if image.shape[1::-1] != size:
        image = cv2.resize(np.ascontiguousarray(image), size, interpolation=cv2.INTER_AREA if image.shape[1] > size[0] else cv2.INTER_CUBIC)
    return image if image.ndim == 2 else cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2GRAY)


def _unexplained(a, b):
    """How much of each pixel's difference no neighbour explains: an edge a pixel off or softer is none."""
    near = np.ones((3, 3), np.uint8)
    out = None
    for one, other in ((a, b), (b, a)):
        away = cv2.max(cv2.subtract(cv2.erode(other, near), one), cv2.subtract(one, cv2.dilate(other, near)))
        out = away if out is None else cv2.max(out, away)
    return out


def _laid(here, part, x, y):
    """What lies at the piece's place, laid where it fits best: the size a place was found at is a hundredth off."""
    ph, pw = part.shape
    around = here[y:y + ph + 2 * OFF, x:x + pw + 2 * OFF]
    _, best, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(around, part, cv2.TM_CCOEFF_NORMED))
    return np.ascontiguousarray(around[dy:dy + ph, dx:dx + pw]) if best >= FITS else None


def _thick(where):
    return 2 * cv2.minMaxLoc(cv2.distanceTransform(cv2.copyMakeBorder(np.uint8(where), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0), cv2.DIST_L2, 3))[1]


def _strokes(ink):
    """Written with strokes: a hole in a cheese, a dot or an icon is no sign."""
    return _thick(ink) <= max(3., .36 * ink.shape[0])


def _of_a_frame(strength, part, box):
    """The corner of a button's frame, whose rest was paler than the word beside it: under the pointer it gets darker (12-26)."""
    x, y, w, h = box
    if h < 12 or w < 4 or part[3:-3, 3:-3].sum() > .1 * part.sum():
        return False
    level = .6 * float(np.median(strength[y:y + h, x:x + w][part]))
    # Its upper and its lower line go on beside it, both to the same side.
    upper, lower = (strength[max(0, t):t + 3].max(axis=0) > level for t in (y, y + h - 3))
    for go in (np.s_[x + w:x + w + h], np.s_[max(0, x - h):x]):
        on = (upper & lower)[go]
        if len(on) >= .5 * h and on.mean() >= .95:
            return True
    lines = cv2.connectedComponents(np.uint8(strength[max(0, y - 2):y + h + 2] > level), connectivity=8)[1]
    row, col = np.argwhere(part)[0]
    own = lines == lines[row + y - max(0, y - 2), col + x]
    across = np.flatnonzero(own.any(axis=0))
    wide = across[-1] - across[0] + 1
    on = own[:, 0].any() or own[:, -1].any()            # (it goes on beside the piece looked at)
    return wide > (1.5 if on else 2.5) * h and own[4:-4].any(axis=0).sum() < .3 * wide


def _signs(gray, page):
    """What hangs together, darker and lighter than the page, of a sign's size: (box, darker?, written with strokes or a
    shape: a small triangle beside a word)."""
    off = gray.astype(np.int16) - page
    for dark in (True, False):
        strength = np.uint8(np.clip(-off if dark else off, 0, 255))
        most = cv2.minMaxLoc(strength)[1]
        if most < 40:
            continue
        # (each against what is around it: gray words beside black ones)
        around = cv2.dilate(strength, np.ones((15, 15), np.uint8))
        ink = np.uint8((strength > INK * around.astype(np.float32)) & (around >= 40))
        _, own, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        for n, (x, y, w, h, area) in enumerate(stats.tolist()):
            if n and LOW <= h <= HIGH and w <= 2.5 * h and area >= h and ((stroke := _strokes(ink[y:y + h, x:x + w])) or w >= LOW) and not _of_a_frame(
                    strength, own[y:y + h, x:x + w] == n, (x, y, w, h)):
                yield (x, y, x + w, y + h), dark, stroke


def _alike(part, there, box):
    """(likeness of the sign in the box, how solid what differs is), the place moved in steps of a third by up to two
    pixels, a tall one by an eighth (a word drawn again at another size has its letters a pixel or two elsewhere).
    Drawn again, resized or blurred a stroke is thinner or softer at its edges; another sign has a piece of a stroke
    more or less. In strokes of the sign (measured: 12 words, 6 fonts, 12 to 90 px, half to twice the size: the same
    sign to .46 from 32 px on, .67 from 20, .72 from 14; one letter apart .8 to 1.2)."""
    l, t, r, b = box
    by = max(3, (b - t) // 8)
    size = lambda v: (v.shape[1] * 3, v.shape[0] * 3)
    mine, seen = part[t - 1:b + 1, l - 1:r + 1], there[max(0, t - by):b + by, max(0, l - by):r + by]
    mine, seen = (cv2.resize(v, size(v), interpolation=cv2.INTER_CUBIC) for v in (mine, seen))
    if mine.std() < 4 or seen.std() < 4:
        return 0., 0.
    _, likeness, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(seen, mine, cv2.TM_CCOEFF_NORMED))
    if likeness >= SURE:
        return likeness, 0.
    page, (low, high) = float(np.median(part)), cv2.minMaxLoc(mine)[:2]
    half = .5 * max(high - page, page - low)
    ink = cv2.absdiff(mine, np.full_like(mine, round(page))) > half
    return likeness, _thick(cv2.absdiff(mine, seen[y:y + mine.shape[0], x:x + mine.shape[1]]) > half) / max(1., min(_thick(ink), STROKE * 3 * (b - t)))


def _exchange(old, new):
    """Another sign in the same place of the line: boxes of about the same height, top and width."""
    high = old[3] - old[1]
    slack = max(1, round(.12 * high))
    if abs(old[1] - new[1]) > slack or abs(old[3] - new[3]) > slack:
        return False
    shared = min(old[2], new[2]) - max(old[0], new[0])
    return shared >= .5 * min(old[2] - old[0], new[2] - new[0]) and max(old[2], new[2]) - min(old[0], new[0]) <= 1.6 * max(
        old[2] - old[0], new[2] - new[0], .5 * high)


def _covered(part, there, box, much=.25):
    """What changed goes on above or below the line, by so much of its height: a pointer or a window over the sign."""
    l, t, r, b = box
    l, y = max(0, l - (b - t)), max(0, t - (b - t))
    at = np.s_[y:b + (b - t), l:r + (b - t)]
    away = cv2.absdiff(there[at], part[at])
    changed = np.uint8(away > max(24, .3 * cv2.minMaxLoc(away)[1]))
    _, spots, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(changed, np.ones((3, 3), np.uint8)), connectivity=8)
    slack = max(3, round(much * (b - t)))
    for n in np.unique(spots[t - y:b - y, box[0] - l:r - l]):
        top, high = stats[n, cv2.CC_STAT_TOP] + y, stats[n, cv2.CC_STAT_HEIGHT]
        if n and (top < t - slack or top + high > b + slack):
            return True
    return False


def _changed_word(signs):
    """A label or a tile whose word is another one, at another size of the file (reviewer 1, 12-26: 'Defend' on the tile of
    'Attack', whose letters are no pairs). Measured on 32 labels in 6 fonts at .8 to 2 times: of 1,440 with another word
    787 are told (296 before), of 1,440 merely resized none, of 1,440 drawn again by the app 37 (their outline had
    another thickness)."""
    if not OTHERS < len(signs) < PAGE:
        return False
    alike = [v[0] for v in signs]
    (low, other, high, solid), after = sorted(signs)[0], sorted(alike)[1]
    if other == EXCHANGED and high >= 9 and any(low < a and after >= b and after - low >= c and solid >= max(d, HARDLY * (high >= 14)) for a, b, c, d in ONE_LESS):
        return True
    tall = TALL * float(np.median([v[2] for v in signs]))      # (a small icon behind a title goes and nothing comes: 'PUZZLE 03', 12-26)
    return float(np.mean(alike)) < ANOTHER or any(v < UNLIKE and solid >= .9 and (other > 0 or high >= tall) for v, other, high, solid in signs) and (
        sum(v >= SHARP for v in alike) >= max(1, HALF * len(alike)))


def _measured(seen, pixels, keep, by=1., shapes=None):
    """(likeness, exchanged for another sign?, height, how solid what differs is) of the signs of the picture. Those with
    most that no neighbour explains are compared, and some of the rest to know how alike the same ones are here: a
    window of 500 signs has its last line looked at too, and takes no longer than one of 80. shapes: a list the shapes
    are added to."""
    size = w, h = tuple(round(by * min(a, b)) for a, b in zip(seen.shape[1::-1], pixels.shape[1::-1]))
    if min(size) < 2 * LOW:
        return []
    # (with a rim: the signs of a closely cut word touch its edge)
    here, ref = (cv2.copyMakeBorder(_gray(v, size), RIM, RIM, RIM, RIM, cv2.BORDER_REPLICATE) for v in (seen, pixels))
    w, h = w + 2 * RIM, h + 2 * RIM
    away = _unexplained(here, ref)
    if keep is not None:
        away[cv2.copyMakeBorder(cv2.resize(np.uint8(keep), size, interpolation=cv2.INTER_NEAREST), RIM, RIM, RIM, RIM, cv2.BORDER_CONSTANT, value=0) == 0] = 0
    if cv2.minMaxLoc(away)[1] < SLIGHT:
        return []
    spots = cv2.blur(away, (5, 5))
    pieces = sorted(((t, l) for t in range(0, h, PIECE) for l in range(0, w, PIECE)),
                    key=lambda at: -cv2.minMaxLoc(spots[at[0]:at[0] + PIECE, at[1]:at[1] + PIECE])[1])
    others = pieces[WORST:]
    signs, parts = [], {}
    for t, l in pieces[:WORST] + others[::max(1, -(-len(others) // SOME))]:
        y, x = max(0, t - ROUND), max(0, l - ROUND)
        part = np.ascontiguousarray(ref[y:t + PIECE + ROUND, x:l + PIECE + ROUND])
        low, high = cv2.minMaxLoc(part)[:2]
        if high - low < 40:
            continue
        page = float(np.median(part))
        parts[x, y] = part, page
        for (a, b, c, d), dark, stroke in _signs(part, page):
            if l <= x + (a + c) / 2 < l + PIECE and t <= y + (b + d) / 2 < t + PIECE and (
                    a >= 3 and b >= 3 and c <= part.shape[1] - 3 and d <= part.shape[0] - 3):
                much = away[y + b - 1:y + d + 1, x + a - 1:x + c + 1]
                signs.append((cv2.minMaxLoc(much)[1], cv2.mean(much)[0], (x, y), (a, b, c, d), dark, stroke))
    wide, there = cv2.copyMakeBorder(here, OFF, OFF, OFF, OFF, cv2.BORDER_REPLICATE), {}
    if shapes is not None:
        shapes += [v for v in (_compared(s, parts, wide, there) for s in signs if not s[5] and s[0] >= SLIGHT) if v]
    signs = [v for v in signs if v[5]]
    clear = [v for v in signs if v[0] >= SLIGHT]
    clear.sort(key=lambda v: -v[1])
    out = [(1., False, v[3][3] - v[3][1], 0.) for v in signs if v[0] < SLIGHT]
    rest = clear[MANY:]
    for n, sign in enumerate(clear[:MANY] + rest[::max(1, len(rest) // FEW)]):
        got = _compared(sign, parts, wide, there)
        if got is not None:
            out += [got] * (1 if n < MANY else max(1, len(rest) // FEW))
    return out


def _compared(sign, parts, wide, there):
    _, _, at, box, dark, stroke = sign
    part, page = parts[at]
    if at not in there:
        laid = _laid(wide, part, *at)
        if laid is None or abs(float(np.median(laid)) - page) > 24:
            there[at] = None, ()
        else:
            there[at] = laid, list(_signs(laid, float(np.median(laid))))
    laid, others = there[at]
    if laid is None:
        return None
    a, b, c, d = box
    partners = [o for o, k, s in others if k == dark and s == stroke and _exchange(box, o)]
    # What came may lie beside the old stroke: both boxes ('ㅣ' is all there in 'ㅓ').
    both = [(max(3, min(a, o[0])), max(3, min(b, o[1])), min(part.shape[1] - 3, max(c, o[2])), min(part.shape[0] - 3, max(d, o[3])))
            for o in partners]
    looked = [_alike(part, laid, box), *(_alike(part, laid, z) for z in both if z != box)][:3]
    likeness, solid = min(looked)[0], max(v for _, v in looked)
    other = likeness < SURE and (EXCHANGED if partners else AS_MUCH if .6 <= _much(laid, box, dark) / max(1, _much(part, box, dark)) <= 1.7 else 0)
    if likeness < SURE and _covered(part, laid, box):       # (a tall letter for a low one goes on above it too: 'h' for 'o')
        other = COVERED if _covered(part, laid, box, .9) else BESIDE
    return likeness, other, d - b, solid


def _much(gray, box, dark):
    """Pixels of ink in and right around the box."""
    a, b, c, d = box
    page, there = float(np.median(gray)), gray[max(0, b - 1):d + 1, max(0, a - 1):c + 1].astype(np.float32)
    return np.count_nonzero((page - there if dark else there - page) > 48)


def exchanged(seen, pixels, keep=None, itself=None, read=False, loose=False):
    """seen: the place (RGB); pixels: the picture; keep: what is kept of a cut-out (bool). Of any size, each.
    itself: whether the place has the picture's own size (it may have been brought to it). read: the place was found by
    reading its words, so these are the same, and it is not laid to the pixel. loose: the box may be a pixel or two off, or turned: only what
    needs no exact place is asked. Large signs (a word 90 px
    high) are looked at in half the size, when there are any."""
    itself = seen.shape[:2] == pixels.shape[:2] if itself is None else itself
    signs = _measured(seen, pixels, keep, shapes=(shapes := []))
    if _one_changed(signs, seen, pixels) or _one_shape_changed(shapes, _calm(signs)):
        return True
    if loose:
        return False
    return _told(signs, itself) or not itself and keep is None and _another_stroke(seen, pixels, READ if read else 1) or min(*seen.shape[:2], *pixels.shape[:2]) >= HIGH and _told(
        _measured(seen, pixels, keep, .5), itself)


def _calm(signs):
    return len(signs) > OTHERS and sum(solid == 0 for *_, solid in signs) >= CALM * len(signs)


def _one_changed(signs, seen, pixels):
    """Where the file has only another size (or none) no stroke of any sign differs by its thickness; in one that was
    exchanged some do: 'Mall' for 'Mail', 'Gate 85' for 'B5', the last word of a name on a card (reviewer 2, 12-26).
    Measured on 17 pairs at 1, .8, 1.25 and 1.5 times. Drawn again by the app, or laid a pixel off, some signs of the
    same picture differ a little (up to .53 of a stroke): so either much, or only one where nothing was drawn again."""
    if len(signs) <= OTHERS:
        return False
    tall = TALL * float(np.median([v[2] for v in signs]))
    # A word on a card, drawn again or not: two of its letters have nothing alike there, and nothing lies over them.
    # (1,446 scenes of the videos: none of the same picture)
    if len(signs) > LABEL and sum(other in (0, EXCHANGED) and v < NOTHING and high >= tall for v, other, high, _ in signs) >= 2:
        return True
    if not _calm(signs):
        return False
    if any(other == EXCHANGED and solid >= .7 and v < .85 for v, other, _, solid in signs):
        return True
    (v, other, high, solid), second = sorted(signs)[0], sorted(signs)[1][0]
    here = other >= (AS_MUCH if len(signs) <= LABEL else EXCHANGED) and solid >= .3 or (
        len(signs) <= LABEL and other == 0 and .6 <= v and solid >= .7 and high >= tall)       # (what is behind the word goes: nothing like it is there)
    return here and v <= second - .02 and second >= .93 and sum(s > 0 for *_, s in signs) == 1 and _resized_but_for_a_spot(seen, pixels)


def _resized_but_for_a_spot(seen, pixels):
    """Nothing was drawn again, for nearly every pixel in and around the strokes is as the file has it; but one is
    plainly another (a window seen at .6 of its size has letters of six pixels, whose soft edges look like half a stroke). Measured on 330 words
    and pictures drawn again by the app <= .968 of them, half of them .73; resized or as a JPEG half of them 1."""
    size = tuple(min(a, b) for a, b in zip(seen.shape[1::-1], pixels.shape[1::-1]))
    here, ref = cv2.copyMakeBorder(_gray(seen, size), RIM, RIM, RIM, RIM, cv2.BORDER_REPLICATE), _gray(pixels, size)
    _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(here, ref, cv2.TM_CCOEFF_NORMED))
    off = cv2.absdiff(ref, np.full_like(ref, round(float(np.median(ref)))))
    ink = cv2.dilate(np.uint8(off > 40), np.ones((3, 3), np.uint8)) > 0
    away = cv2.absdiff(ref, here[y:y + size[1], x:x + size[0]])
    if not ink.any():
        return False
    (usual, most), away = np.percentile(off[ink], (90, 99)), away[ink]
    return float((away <= .25 * usual).mean()) >= MERELY and float(away.max()) >= SPOT * most


def _one_shape_changed(shapes, calm):
    """The small triangle beside the same word points the other way (folded and unfolded). Drawn again by the app it is
    .95 alike and more, the other way round .57 and less, by one and a half strokes."""
    return any(other == EXCHANGED and (v < UNLIKE and calm or v < .7 and solid >= 1 and high > LOW) for v, other, high, solid in shapes)


def _another_stroke(seen, pixels, by=1):
    """A tile whose word is another one, seen on both as strokes that have nothing in common anywhere near ('Shield' for
    'Sword', of whose letters half are no pairs). by: looked for so many times two pixels around. Measured at .8 to 2 times on 720 tiles: merely resized >= .89."""
    size = tuple(min(a, b) for a, b in zip(seen.shape[1::-1], pixels.shape[1::-1]))
    if min(size) < 24 or size[0] * size[1] > TILE:
        return False
    here, ref = (cv2.GaussianBlur(_gray(v, size), (0, 0), .8).astype(np.float32) for v in (seen, pixels))
    local = lambda v: cv2.blur(v, (15, 15))
    mean = local(ref)
    drawn = local(ref * ref) - mean * mean
    most = float(drawn.max())
    where = drawn >= max(36., .25 * most)
    if not where.any() or where.mean() > .5:
        return False                        # nothing drawn, or a photo: no strokes on something even
    best, wide = np.full(ref.shape, -1, np.float32), cv2.copyMakeBorder(here, 2 * by, 2 * by, 2 * by, 2 * by, cv2.BORDER_REPLICATE)
    strokes = np.zeros(ref.shape, bool)
    for y in range(5):
        for x in range(5):
            laid = wide[by * y:by * y + size[1], by * x:by * x + size[0]]
            middle = local(laid)
            spread = local(laid * laid) - middle * middle
            strokes |= spread >= .25 * most
            np.maximum(best, (local(laid * ref) - middle * mean) / np.sqrt(np.maximum(spread, 1) * np.maximum(drawn, 1)), out=best)
    inner = np.s_[8:-8, 8:-8]               # (at its rim the page beside the scene may show, 12-26: a logo at the edge of a video)
    return bool((best[inner][(where & strokes & ~_beside_an_end(here, ref))[inner]] < NOTHING).any())


def _beside_an_end(here, ref):
    """Where an edge goes straight through the place that the picture has not: the scene ends there and the page begins,
    which is no stroke of a word (12-26: a logo whose empty rim reached 9 rows beyond the video)."""
    near = np.zeros(ref.shape, bool)
    for axis in (0, 1):
        steps = [np.percentile(np.abs(np.diff(v, axis=axis)), 10, axis=1 - axis) for v in (here, ref)]      # (no tall letter in a low row)
        for at in np.flatnonzero((steps[0] >= ENDS) & (steps[0] >= 4 * steps[1])):
            near[(slice(max(0, at - 9), at + 11),) if axis == 0 else (slice(None), slice(max(0, at - 9), at + 11))] = True
    return near


def _told(signs, itself):
    """itself: the place has the picture's own size. At another one the app may have drawn its words again, and then
    many signs differ, not one: only how solid the difference is tells."""
    if any(other == EXCHANGED and high >= tall and solid >= much for _, other, high, solid in signs for tall, much in SOLID):
        return True
    every = sorted(v for v, *_ in signs)
    if len(every) > OTHERS and np.median(every) >= AS_FILE and any(
            other >= (AS_MUCH if len(every) <= LABEL else EXCHANGED) and v < (CLOSE if itself else APART_ENOUGH) and solid >= PLAIN for v, other, _, solid in signs):
        return True
    if not itself and _changed_word([v for v in signs if v[1] != COVERED]):
        return True
    doubted = [v for v, other, _, solid in signs if other == EXCHANGED and v < CLOSE and solid >= HARDLY]
    if not doubted:
        return False
    if itself and min(doubted) < ALIKE:
        return True
    if len(every) <= OTHERS:
        return False
    if not itself and len(every) < PAGE:                # a label: only what no other font size explains
        return every[0] < ALIKE and every[1] > .95
    usual, worst = 1 - float(np.median(every)), 1 - every[min(max(CHANGED, len(doubted)), len(every) // 3)]
    return 1 - min(doubted) > max(FARTHER * max(usual, .01), APART * worst)
