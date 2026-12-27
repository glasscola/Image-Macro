"""Much alike and yet another thing: a window with another title, a digit of a
clock with one more stroke lit (videos of 12-25). The likeness of the whole
picture hardly changes there; these look at the part that must differ."""
import cv2
import numpy as np

PAGE, DRAWN_AGREE = .25, .97   # share of blank parts that makes a page of a picture; share of its drawn parts that must be there
RESIZED_AGREE = .93
COVERED = .08           # at most this much of a page may lie under something else
EVEN = 24                # RGB distance within which a page is one colour
CHANGED = 24            # gray levels: another stroke
PART = .03              # a stroke this large, of all that is kept, makes another shape


def drawn_agrees(a, b, valid, agree, least=DRAWN_AGREE):
    """A window or a page (much of it blank): what is drawn on it must be
    there, the title and each line. Its blank parts alone had made AGREE true
    for another window of the same kind (12-25: 'badapp.exe has stopped' of
    Windows 8 for 'Bad Application has stopped' of Windows 7). Measured: the
    same window at .75 to 1.25 and blurred >= .993, other ones .755 to .856.
    A photo has hardly a blank part and is judged as before.
    agree: the pixels that are alike. Where they are not, the blank ones around
    the letters included, something small lies over it and nothing is said there."""
    def local(v):
        return cv2.blur(v, (21, 21))
    ma, mb = local(a), local(b)
    va, vb = local(a*a)-ma*ma, local(b*b)-mb*mb
    if not valid.any() or float((vb[valid] < 4).mean()) < PAGE:
        return True
    drawn = (vb >= 36) & valid
    over = cv2.morphologyEx((valid & ~agree).astype(np.uint8), cv2.MORPH_OPEN, np.ones((15, 15), np.uint8))
    if 0 < over.sum() <= COVERED*valid.sum():
        drawn &= cv2.dilate(over, np.ones((31, 31), np.uint8)) == 0
    alike = (local(a*b)-ma*mb) / np.sqrt(np.maximum(va, 1)*np.maximum(vb, 1))
    drawn &= ~_cut_corners(b, drawn & (alike <= .4), np.abs(a - b))
    return not drawn.any() or float((alike[drawn] > .4).mean()) >= least


def _cut_corners(ref, unlike, away):
    """The unlike pieces in a corner of the picture whose strokes run out of it on both sides: they belong to what is
    around the thing (12-26: the ring that goes round behind the numbers of a countdown). A title, an icon or the
    frame of a window does not run out of its picture there and counts. away: how much each pixel changed."""
    H, W = ref.shape
    out = np.zeros(ref.shape, bool)
    for down in (False, True):
        for right in (False, True):
            piece = np.s_[H - H // 8:H] if down else np.s_[:H // 8], np.s_[W - W // 8:W] if right else np.s_[:W // 8]
            here = unlike[piece]
            if min(here.shape) < 8 or not here.any():
                continue
            _, spots = cv2.connectedComponents(np.uint8(away[piece] >= CHANGED), connectivity=8)
            row, col = -1 if down else 0, -1 if right else 0
            both = np.setdiff1d(np.intersect1d(spots[row], spots[:, col]), 0)
            if ref[piece][row].std() < 6 or ref[piece][:, col].std() < 6 or not len(both):
                continue
            around = lambda what: cv2.dilate(np.uint8(what), np.ones((21, 21), np.uint8)) > 0
            out[piece] = here & around(np.isin(spots, both)) & ~around((spots > 0) & ~np.isin(spots, both))
    return out


WITHIN = .025           # of the picture: a piece this large in its middle that is not its own makes it another one


def middle_differs(valid, agree, ref=None):
    """A solid piece in the middle of a picture shows something else: the same scene without its animal, or with
    another one (12-26). Six tenths of a picture may lie under another window, but such a window comes in over the
    rim; what lies wholly within took the place of what the picture is about. ref (gray floats): of a window or a page,
    much of it blank, drawn_agrees says that; its button under the pointer or its advertisement may differ."""
    if ref is not None and valid.any():
        mean = cv2.blur(ref, (21, 21))
        if np.mean((cv2.blur(ref * ref, (21, 21)) - mean * mean)[valid] < 4) >= PAGE:
            return False
    size = max(3, min(valid.shape) // 24) | 1
    other = cv2.morphologyEx(np.uint8(valid & ~agree), cv2.MORPH_OPEN, np.ones((size, size), np.uint8))
    if other.sum() < WITHIN * valid.sum():
        return False
    count, parts, stats, _ = cv2.connectedComponentsWithStats(other, connectivity=8)
    inner = cv2.erode(np.uint8(valid), np.ones((5, 5), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
    rim = np.unique(parts[~inner])
    return any(stats[n, cv2.CC_STAT_AREA] >= WITHIN * valid.sum() for n in range(1, count) if n not in rim)


def page_differs(patch, ref, resized=False):
    """drawn_agrees for a place as large as the picture (gray floats). resized:
    it may be a pixel or two off its size. Measured on 24 windows at .72 to
    1.35: the right place .998, once .961; other windows and places <= .79."""
    a, b = (cv2.GaussianBlur(v, (0, 0), 1.) for v in (patch, ref))
    valid = np.ones(ref.shape, bool)
    return not drawn_agrees(a, b, valid, np.abs(a - b - float(np.median(a - b))) < 24, RESIZED_AGREE if resized else DRAWN_AGREE)


def drawn_inside(patch, ref, keep):
    """drawn_agrees for the inside of a cut-out (gray; keep: its own pixels).
    Found larger it is judged at its registered size, found smaller at that one:
    a stroke more or less within it makes it another picture (12-25: the icon
    whose antenna was missing, among eight that have one). Nothing outside
    counts. Measured on the cut-outs of ten videos: 93 right places >= .984,
    the icon with the antenna .948 to .950 (its correlation is .978)."""
    if min(keep.shape) < 80 or not keep.any():
        return True
    n = 21
    if patch.size > ref.size:
        patch = cv2.resize(patch, ref.shape[::-1], interpolation=cv2.INTER_AREA)
    elif patch.shape != ref.shape:
        n = max(7, round(21*patch.shape[1]/ref.shape[1]) | 1)
        ref, keep = (cv2.resize(v, patch.shape[::-1], interpolation=how) for v, how in ((ref, cv2.INTER_AREA), (keep, cv2.INTER_NEAREST)))
    keep = keep > 0
    share = np.maximum(cv2.blur(keep.astype(np.float32), (n, n)), 1e-3)
    a, b = (cv2.GaussianBlur(np.float32(v), (0, 0), 1.)*keep for v in (patch, ref))
    def local(v):
        return cv2.blur(v, (n, n)) / share
    ma, mb = local(a), local(b)
    vb = local(b*b)-mb*mb
    drawn = (vb >= 36) & keep
    if not drawn.any():
        return True
    alike = (local(a*b)-ma*mb) / np.sqrt(np.maximum(local(a*a)-ma*ma, 1)*np.maximum(vb, 1))
    return float((alike[drawn] > .4).mean()) >= DRAWN_AGREE


MORE = .005             # of all that is kept, a solid new stroke of at least this


def stroke_more(seen, pixels, keep):
    """The share of the kept part that is a solid stroke in one of the
    picture's own colors, where the picture itself is plain: an antenna, a
    check, another line (12-25). Something in other colors (a red badge, a
    pointer) is nothing the picture could have been drawn with: not counted,
    nor is anything in a whole window (the dots of a waiting one go round).
    Measured on 57 cut-outs of ten videos: the right place 0 (once .0011),
    the icon with the antenna .0123 and more. A large one is looked at small."""
    h, w = keep.shape
    if min(w, h) < 80 or not .02 < np.count_nonzero(keep) / keep.size < .95:
        return 0.
    by = min(1., 200. / min(w, h))
    size = round(w*by), round(h*by)
    pixels, seen, keep = (v if v.shape[1::-1] == size else cv2.resize(np.ascontiguousarray(v), size, interpolation=how) for v, how in (
        (pixels, cv2.INTER_AREA), (seen, cv2.INTER_AREA if seen.shape[1] > size[0] else cv2.INTER_CUBIC), (np.uint8(keep > 0), cv2.INTER_NEAREST)))
    square = lambda n: np.ones((2*n+1, 2*n+1), np.uint8)
    step = max(1, round(min(keep.shape) / 100))
    keep = np.uint8(keep > 0)
    plain = (cv2.dilate(pixels, square(step)).astype(np.int16) - cv2.erode(pixels, square(step))).max(axis=2) < EVEN
    new = plain & (cv2.erode(keep, square(step)) > 0) & (np.abs(seen.astype(np.int16) - pixels).max(axis=2) > 60)
    new = cv2.morphologyEx(np.uint8(new), cv2.MORPH_OPEN, square(max(2, step))) > 0
    if new.sum() < MORE * keep.sum():
        return 0.
    own = pixels[(keep > 0) & plain] >> 4
    many = np.bincount((own[:, 0].astype(np.int32) << 8) | (own[:, 1].astype(np.int32) << 4) | own[:, 2], minlength=4096)
    colors = np.flatnonzero(many >= .01 * keep.sum())
    colors = np.stack([colors >> 8, colors >> 4 & 15, colors & 15], axis=1) * 16 + 8
    there = seen[new].astype(np.int16)
    mine = np.zeros(len(there), bool)
    for color in colors:
        mine |= np.abs(there - color).max(axis=1) <= 36
    return float(mine.sum() / keep.sum())


def other_shape(seen, pixels, mask):
    """A shape cut out of its background, over an even page: a stroke of it
    shows the page instead (gone, not covered), or a stroke of its own colour
    has come between the others. seen, pixels: RGB, as large as the mask."""
    keep = np.uint8(mask > 127)
    size = min(keep.shape)
    if size < 24 or not keep.any():
        return False
    step = max(1, round(size / 100))
    square = lambda n: np.ones((2 * n + 1, 2 * n + 1), np.uint8)
    beside = cv2.dilate(keep, square(step)) > 0
    around = (cv2.dilate(keep, square(6 * step)) > 0) & ~beside
    if around.sum() < 30:
        return False
    page = seen[around].astype(np.int32)
    key = (page[:, 0] >> 4 << 8) | (page[:, 1] >> 4 << 4) | page[:, 2] >> 4
    page = np.median(page[key == np.bincount(key).argmax()], axis=0)
    off = lambda image, color: np.abs(image.astype(np.int16) - np.int16(color)).max(axis=2)
    from_page = off(seen, page)
    if np.mean(from_page[around] <= EVEN) < .5:
        return False
    ink = (keep > 0) & (off(pixels, page) > 60)
    least = PART * ink.sum()
    if not least:
        return False
    solid = lambda where: cv2.morphologyEx(np.uint8(where), cv2.MORPH_OPEN, square(max(2, step))).sum() >= least
    if solid(ink & (from_page <= EVEN)):
        return True
    color = np.median(pixels[ink], axis=0)
    mine = off(pixels, color) <= 36
    if np.mean(mine[ink]) < .7:
        return False
    hull = np.zeros_like(keep)
    cv2.fillConvexPoly(hull, cv2.convexHull(cv2.findNonZero(keep)), 1)
    had = cv2.dilate(np.uint8(mine), square(step)) > 0
    return bool(solid((hull > 0) & ~beside & ~had & (off(seen, color) <= 36)))


PALE = 10               # Lab a/b a large even piece of the picture may differ by
LAMP = 16               # pixels of one colour inside its rim
DOT, HUE = 250, .5      # a coloured dot has at most so many; cosine of 60 degrees between two hues


def _other_dot(a, b, mask):
    """A coloured dot of a few pixels, too small for an even inside, has another hue (the lamp of a list, 7 px high).
    a, b: Lab a/b of the picture and the place. The dot must be there in both, all of it: a badge over a corner says nothing."""
    kept = np.ones(a.shape[:2], bool) if mask is None else mask > 127
    a, b = (v - np.int16(np.median(v[kept], axis=0)) for v in (a, b))
    count, parts, stats, _ = cv2.connectedComponentsWithStats(np.uint8((np.abs(a).max(axis=2) > 20) & kept), connectivity=8)
    for n in range(1, count):
        x, y, w, h, area = stats[n].tolist()
        if not (LAMP <= area <= DOT and .5 <= w / h <= 2 and area >= .6 * w * h):
            continue
        piece = parts[y:y + h, x:x + w] == n
        mine, there = a[y:y + h, x:x + w][piece].astype(np.float32), b[y:y + h, x:x + w][piece].astype(np.float32)
        size = np.linalg.norm(there, axis=1) * np.linalg.norm(mine, axis=1)
        if np.mean((np.abs(there).max(axis=1) > 12) & ((mine * there).sum(axis=1) < HUE * size)) >= .8:
            # (a lamp again, no part of something larger that moved there: the page behind a title, 12-26)
            top, left = max(0, y - h), max(0, x - w)
            area = np.uint8(np.abs(b[top:y + 2 * h, left:x + 2 * w]).max(axis=2) > 12)
            around = cv2.connectedComponents(area, connectivity=8)[1]
            own = np.bincount(around[y - top:y - top + h, x - left:x - left + w][piece & (area[y - top:y - top + h, x - left:x - left + w] > 0)]).argmax()
            if np.count_nonzero(around == own) <= 3 * piece.sum():
                return True
    return False


def recoloured(seen, pixels, mask=None):
    """One even piece of the drawing has another colour: the lamp beside a word is green, not red (12-26, cut out
    with its word; the letters are most of the picture). Even in both, so nothing that lies over it (a pointer, a badge
    with a sign) is meant, and no photo; nor a dot that came or went, which shows the page around it."""
    h, w = pixels.shape[:2]
    if min(h, w) < 12:
        return False
    lab, now = (cv2.cvtColor(np.ascontiguousarray(v), cv2.COLOR_RGB2LAB) for v in (pixels, seen))
    near = np.ones((3, 3), np.uint8)
    even = cv2.morphologyEx(np.ascontiguousarray(pixels), cv2.MORPH_GRADIENT, near).max(axis=2) < EVEN
    if mask is not None:
        even &= cv2.erode(np.uint8(mask > 127), near) > 0
    a, b = (v[..., 1:].astype(np.int16) for v in (lab, now))
    if _other_dot(a, b, mask):
        return True
    away = np.abs(a - b).max(axis=2)
    if np.count_nonzero((away > PALE) & even) < LAMP:
        return False
    count, parts, stats, _ = cv2.connectedComponentsWithStats(np.uint8(even), connectivity=4)
    found, rest = [], np.uint8(away > 25)
    for n in range(1, count):
        area = stats[n, cv2.CC_STAT_AREA]
        if area < max(LAMP, .002 * h * w):
            continue
        x, y, bw, bh = stats[n, :4].tolist()
        at = np.s_[y:y + bh, x:x + bw]
        piece = parts[at] == n
        # (a cell filled pale yellow, and the same one white: so large a piece need not differ by much, nor from the
        # page around it, 12-26)
        large = area >= .1 * h * w
        if (away[at][piece] > (PALE if large else 25)).mean() < .9 or max(a[at][piece].std(axis=0).max(), b[at][piece].std(axis=0).max()) > 6:
            continue
        wide = np.s_[max(0, y - 5):y + bh + 5, max(0, x - 5):x + bw + 5]
        beside = cv2.dilate(np.uint8(parts[wide] == n), np.ones((9, 9), np.uint8)) == 0
        ring = (cv2.dilate(np.uint8(parts[wide] == n), np.ones((11, 11), np.uint8)) > 0) & beside
        if mask is not None:
            ring &= mask[wide] > 127
        # (by its brightness too: a gray lamp on a white page)
        if large or ring.sum() < 8 or all(np.abs(np.median(v[wide][ring].astype(np.int16), axis=0) - np.median(v[at][piece], axis=0)).max() > 25
                                 for v in (lab, now)):
            found.append((x, y, bw, bh, area))
            glow = 2 * max(2, round(.35 * min(bw, bh))) + 1         # (a lamp's light around it changed with it)
            lit = np.s_[max(0, y - glow):y + bh + glow, max(0, x - glow):x + bw + glow]
            rest[lit][cv2.dilate(np.uint8(parts[lit] == n), np.ones((glow, glow), np.uint8)) > 0] = 0
    # (where as much beside it changed too, something moved behind the drawing: an icon seen between two letters, 12-26)
    return any(np.count_nonzero(rest[max(0, y - bh):y + 2 * bh, max(0, x - bw):x + 2 * bw]) <= .25 * area for x, y, bw, bh, area in found)


def other_page(seen, pixels, kept=None):
    """The even ground of a small picture has another colour: a filled cell of a table for the empty one, a chosen
    row (12-26: pale yellow for white, 17 of Lab). A pointer over a button changes it by at most 9."""
    kept = np.ones(pixels.shape[:2], bool) if kept is None else kept
    key = (pixels[..., 0].astype(np.int32) >> 4 << 8) | (pixels[..., 1].astype(np.int32) >> 4 << 4) | pixels[..., 2] >> 4
    page = np.median(pixels[kept & (key == np.bincount(key[kept]).argmax())], axis=0)
    even = kept & (np.abs(pixels.astype(np.int16) - np.int16(page)).max(axis=2) <= 12)
    ground = cv2.erode(np.uint8(even), np.ones((3, 3), np.uint8)) > 0
    if even.sum() < .2 * kept.sum() or ground.sum() < 40:
        return False                        # a photo: no page of one colour
    a, b = (cv2.cvtColor(np.ascontiguousarray(v), cv2.COLOR_RGB2LAB)[..., 1:][ground].astype(np.float32) for v in (pixels, seen))
    return max(a.std(axis=0).max(), b.std(axis=0).max()) < 3 and float(np.abs(a.mean(axis=0) - b.mean(axis=0)).max()) > 13


def other_color(seen, pixels, mask=None):
    """The drawing itself in another colour. Over the whole picture a small
    logo on a wide black page hardly counts: a purple one was taken for a blue
    one (a video of 12-25). seen, pixels: RGB of one size; mask: what is kept
    of a cut-out. Inside the strokes the colours must be the same; strokes too
    thin for an inside are mixed with their page, so only which way their
    colour leaves the page is compared."""
    h, w = pixels.shape[:2]
    if min(h, w) < 8:
        return False
    if recoloured(seen, pixels, mask) or other_page(seen, pixels, None if mask is None else mask > 127):
        return True
    if mask is None:
        key = (pixels[..., 0].astype(np.int32) >> 4 << 8) | (pixels[..., 1].astype(np.int32) >> 4 << 4) | pixels[..., 2] >> 4
        page = np.median(pixels[key == np.bincount(key.ravel()).argmax()], axis=0)
        away = np.abs(pixels.astype(np.int16) - np.int16(page)).max(axis=2)
        if np.mean(away <= 12) < .35:
            return False                    # a photo: no page of one colour
        drawn = np.uint8(away > 40)
    else:
        drawn = np.uint8(mask > 127)
    if drawn.sum() < 40:
        return False
    if _other_ink(seen, pixels):
        return True
    # A JPEG keeps one colour for four pixels: beside a thin stroke it is on the page (12-26: 54 of 90 coloured words were
    # refused for it). Seen as softly in both, the same ink differs by 9.9 at most.
    a, b = (cv2.blur(cv2.cvtColor(np.ascontiguousarray(v), cv2.COLOR_RGB2LAB).astype(np.float32)[..., 1:], (5, 5)) for v in (pixels, seen))
    core = cv2.erode(drawn, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
    ground = drawn == 0
    if ground.any():                        # dark blue for black: little colour, but most of what there is
        beside = [np.median(v[ground], axis=0) for v in (a, b)]
        ink, now = (v[drawn > 0].mean(axis=0) - page for v, page in zip((a, b), beside))
        away = float(np.abs(ink - now).max())
        if (mask is None or np.abs(beside[0] - beside[1]).max() < INK_AWAY) and away > INK_AWAY and away > INK_SHARE * max(float(np.linalg.norm(ink)), float(np.linalg.norm(now))):
            return True
    if core.sum() >= max(40, .15 * drawn.sum()):
        a, b = a[core], b[core]
        return float(np.abs(a - b).mean()) > 11 and float(np.abs(a.mean(axis=0) - b.mean(axis=0)).max()) > 11
    if mask is not None:
        return False
    a, b = (v[drawn > 0].mean(axis=0) - np.median(v[ground], axis=0) for v in (a, b))
    much = float(a @ a)
    if max(much, float(b @ b)) < 15 ** 2:
        return False
    part = np.clip(float(a @ b) / much, .4, 1.6) if much > 1 else 1.
    return float(np.abs(b - part * a).max()) > 11


INK_AWAY, INK_SHARE = 2.5, .6       # Lab a/b two inks differ by, and of the colour they have (4,860 pairs of words, one a JPEG: the same ink .51)
INK_HUE = .6            # radians between the hues of two inks on one page


def _other_ink(seen, pixels):
    """Thin letters in another ink on their page: the small blue heading below the black one with the same word (12-26).
    Mixed with the page, and washed out by a JPEG (it halves the colour of a thin stroke, not its brightness: most of the
    coloured labels were lost by comparing both), they have little of their own colour, but its hue stays."""
    way, page, drawn = [], [], None
    for v in (pixels, seen):
        lab = cv2.cvtColor(np.ascontiguousarray(v), cv2.COLOR_RGB2LAB).astype(np.float32).reshape(-1, 3)
        page.append(np.median(lab, axis=0))
        lab -= page[-1]
        strong = (lab ** 2).sum(axis=1)
        if drawn is None:       # (only there: a logo at the edge of a video has the light page beside the video in its box, 12-26)
            drawn = cv2.dilate(np.uint8(strong > 400).reshape(v.shape[:2]), np.ones((5, 5), np.uint8)).ravel()
        strong *= drawn
        way.append(np.average(lab, axis=0, weights=strong) if strong.any() else np.zeros(3))
    # (on another page a cut-out word leaves it another way)
    if np.abs(page[0] - page[1]).max() > 16 or min(float(np.linalg.norm(v)) for v in way) < 50:
        return False
    a, b = way[0][1:], way[1][1:]
    size = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if min(size) < 6:
        return max(size) > 18               # one is gray or black
    return float(np.arccos(np.clip(a @ b / size[0] / size[1], -1, 1))) > INK_HUE


def goes_on(full, x, y, mask, captured=None):
    """Beyond two straight sides of the kept shape the screen goes on in the colour of that side: a bar found a tenth
    smaller lies inside itself, and there one filled to 54 % looks like the one at 50 % (12-26).
    captured (the picture at this size): beyond one side is enough, where the picture shows its page beyond that side (a
    pale bar of 250 for the one of 200, reviewer 1)."""
    h, w = mask.shape
    if x < 4 or y < 4 or x + w + 4 > full.shape[1] or y + h + 4 > full.shape[0]:
        return False
    area = full[y - 4:y + h + 4, x - 4:x + w + 4].astype(np.int16)
    own = area if captured is None else np.pad(captured.astype(np.int16), ((4, 4), (4, 4), (0, 0)), mode='edge')
    inside = 0
    for keep, seen, file in ((mask > 0, area, own), ((mask > 0).T, area.transpose(1, 0, 2), own.transpose(1, 0, 2))):
        for keep, seen, file in ((keep, seen, file), (keep[:, ::-1], seen[:, ::-1], file[:, ::-1])):
            rows, first = keep.any(axis=1), keep.argmax(axis=1)
            if not rows.any() or keep.shape[1] < 12:
                continue
            end = int(first[rows].min())
            blunt = np.flatnonzero(rows & (first <= end + 2))
            # (solid behind that side: between the letters of a word the page is the same inside and out, 12-26)
            if len(blunt) < .6 * rows.sum() or keep[blunt, end + 2:end + 9].mean() < .95:
                continue
            beyond, within = seen[blunt + 4, end:end + 2].mean(axis=1), seen[blunt + 4, end + 7:end + 9].mean(axis=1)
            apart = np.abs(beyond - within).max(axis=1)
            inside += np.mean(apart <= 16) >= .8
            if captured is not None and end >= 2:
                was = np.abs(file[blunt + 4, end + 2:end + 4].mean(axis=1) - file[blunt + 4, end + 7:end + 9].mean(axis=1)).max(axis=1)
                if np.median(was) >= 8 and np.mean(apart <= np.minimum(16, .3 * was)) >= .8:
                    return True
    return inside >= 2
