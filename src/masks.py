"""Masks for registered images: which pixels take part in recognition.

255 = compare, 0 = ignore (background, transparency, changing surroundings).
The original image is never changed; the mask is stored next to it.
"""
import cv2
import numpy as np
from PIL import Image

import see_through

FLOOR = .15   # at least this share of the image must stay compared
SAME, FAINT = 5, 16   # colours this near are one; what is this near its background is hardly seen
NEARLY = .75          # of a thing that hangs together: the rest was missed
UNLIT = .1            # ... or so little of what the thing itself differs (the dark strokes of a lit clock)


def full(size):
    return Image.new('L', size, 255)


def from_alpha(rgba):
    """Mask of an image with transparency: alpha < 128 is ignored. None when
    nothing is transparent."""
    if 'A' not in rgba.getbands():
        return None
    alpha = np.asarray(rgba.getchannel('A'))
    mask = np.where(alpha >= 128, 255, 0).astype(np.uint8)
    return None if mask.min() == 255 else Image.fromarray(mask, 'L')


def _border_colors(pixels, count=3):
    """Most common colors (quantized) on the image's outer ring."""
    ring = np.concatenate((pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1])).astype(np.int16)
    keys = (ring[:, 0] // 12) * 10000 + (ring[:, 1] // 12) * 100 + ring[:, 2] // 12
    values, counts = np.unique(keys, return_counts=True)
    colors = []
    for key in values[np.argsort(-counts)][:count]:
        members = ring[keys == key]
        if len(members) >= max(3, len(ring) // 20):
            colors.append(np.median(members, axis=0))
    return colors


def auto(image, tolerance=26, outside=None):
    """_by_color(), or a second opinion where that leaves too little or all."""
    mask = _by_color(image, tolerance, outside)
    if min(image.size) >= 6 and not FLOOR <= ratio(mask) <= .985:
        return grabcut(image) or full(image.size)
    return mask


def _by_color(image, tolerance=26, outside=None):
    """Background removed automatically: pixels close to the colors of the
    border (and of the screen just outside the selection, when given) that
    are connected to the border are ignored. The result is cleaned of specks.
    Returns an 'L' mask; the full mask when nothing sensible was found."""
    pixels = np.asarray(image.convert('RGB')).astype(np.int16)
    h, w = pixels.shape[:2]
    if min(w, h) < 6:
        return full(image.size)
    colors = _border_colors(pixels)
    if outside is not None:
        colors += _border_colors(np.asarray(outside.convert('RGB')))
    if not colors:
        return full(image.size)
    near = np.zeros((h, w), bool)
    for color in colors:
        near |= np.abs(pixels - color).max(axis=2) <= tolerance
    # Only background that touches the border: the same color inside a
    # button's label stays compared.
    count, labels = cv2.connectedComponents(near.astype(np.uint8), connectivity=4)
    touching = set(np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))) - {0}
    # Background enclosed by the object (inside a ring icon) also goes when
    # it is large; small holes, like the inside of a letter, stay compared.
    sizes = np.bincount(labels.ravel(), minlength=count)
    enclosed = {i for i in range(1, count) if i not in touching and sizes[i] >= .03 * h * w}
    background = np.isin(labels, list(touching | enclosed)) & near
    keep = np.where(background, 0, 255).astype(np.uint8)
    # Specks of background inside the object stay out (no closing: it would
    # put background pixels back into the comparison).
    return Image.fromarray(keep, 'L')


def grabcut(image, iterations=3):
    """Second opinion when the border colors do not separate the object."""
    pixels = cv2.cvtColor(np.asarray(image.convert('RGB')), cv2.COLOR_RGB2BGR)
    h, w = pixels.shape[:2]
    if min(w, h) < 12:
        return None
    mask = np.zeros((h, w), np.uint8)
    rect = (2, 2, w - 4, h - 4)
    try:
        cv2.grabCut(pixels, mask, rect, np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64),
                    iterations, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return None
    keep = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    ratio = (keep > 127).mean()
    return Image.fromarray(keep, 'L') if FLOOR <= ratio <= .985 else None


def cut(image, around=None):
    """The background removed for the editor. A small network says what the
    thing in the box is (cutout_net); without it the colours decide. around:
    (the screen around the picture, where the picture is in it). None when
    nothing sensible was found; the result is always shown before it is used."""
    outside = None
    if around is not None:
        screen, (x, y) = around
        outside = screen.crop((x - 3, y - 3, x + image.width + 3, y + image.height + 3))
    shape = _nearer(image, around, _learned(image, around))
    if shape is not None:
        shape = _without_plain_ground(image, around, shape)
        if shape.mean() <= .985:
            return Image.fromarray(np.uint8(shape) * 255, 'L')
        mask = _by_color(image, 26, outside)    # the box holds nothing but a button: its words or picture
        return mask if FLOOR <= ratio(mask) <= .985 else None
    for look in (lambda: auto(image, outside=outside), lambda: _from_around(image, around),
                 lambda: auto(image, tolerance=10, outside=outside), lambda: _from_edges(image)):
        mask = stored(look())
        if mask is not None and FLOOR <= ratio(mask) <= .985:
            return mask
    return None


def _without_plain_ground(image, around, shape):
    """On a background of one plain colour, what has that very colour and runs
    on into the background is background too (the black between the strokes of
    a lit clock), and so is what can hardly be told from it."""
    pixels = np.asarray(image.convert('RGB')).astype(np.int16)
    seen, (x, y) = (pixels, (0, 0)) if around is None else (np.asarray(around[0].convert('RGB')).astype(np.int16), around[1])
    beyond = np.ones(seen.shape[:2], bool)
    beyond[y:y + image.height, x:x + image.width] = ~shape
    ground = seen[beyond]
    if len(ground) < 30:
        return shape
    key = (ground[:, 0].astype(np.int32) >> 3 << 10) | (ground[:, 1] >> 3 << 5) | ground[:, 2] >> 3
    color = np.median(ground[key == np.bincount(key).argmax()], axis=0)
    if np.mean(np.abs(ground - color).max(axis=1) <= SAME) < .5:
        return shape
    away = np.abs(pixels - color).max(axis=2)
    clear = shape & (away > 60)
    near, far = (cv2.dilate(clear.astype(np.uint8), np.ones((n, n), np.uint8)) > 0 for n in (5, 13))
    # Drawn right on the ground, not on a pale card or button that lies on it.
    beside = away[far & ~near]
    bare = beside.size and np.mean(beside <= SAME) >= .25
    faint = max(FAINT, min(2 * FAINT, UNLIT * np.median(away[clear]))) if bare else SAME
    count, labels = cv2.connectedComponents((away <= faint).astype(np.uint8), connectivity=4)
    joined = np.zeros(count, bool)
    joined[np.unique(labels[~shape])] = True
    joined[0] = False
    keep = shape & ~joined[labels]
    keep = keep if keep.sum() >= .1 * shape.sum() else shape
    beside_it = np.abs(seen - color).max(axis=2)
    return keep | _drawn_within(keep, away, beyond, beside_it, (x, y)) | _drawn_whole(pixels, keep, away, beyond, beside_it, (x, y), color)


def _even_page(drawn, beyond, seen_away, at):
    """Around what is drawn there is one colour only. Not counting the soft edges beside it: in a file alone, without the
    screen around it, they were a tenth of all the page there is, the page counted as uneven and the number above a bar or
    in a ring was lost (12-26)."""
    outside = beyond.copy()
    soft = max(2, round(min(drawn.shape) / 50))
    near = cv2.dilate(drawn.astype(np.uint8), np.ones((2 * soft + 1, 2 * soft + 1), np.uint8)) > 0
    outside[at[1]:at[1] + drawn.shape[0], at[0]:at[0] + drawn.shape[1]] &= ~near
    ground = seen_away[outside]
    # (or rough all over, but nowhere anything else: a JPEG of small letters)
    return len(ground) >= 30 and (np.mean(ground <= SAME) >= .95 or np.mean(ground <= SAME) >= .7 and np.mean(ground <= 3 * SAME) >= .99)


def _drawn_within(keep, away, beyond, seen_away, at):
    """What is drawn on the plain ground inside a hollow thing (the number in
    a ring, 12-25): behind it there is nothing but that ground, so whatever
    clearly differs from it there was drawn with the thing. Not when some of
    it goes under the thing: words of the page behind a frame."""
    shapes, _ = cv2.findContours(keep.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    filled = cv2.drawContours(np.zeros(keep.shape, np.uint8), shapes, -1, 1, -1) > 0
    if not _even_page(filled, beyond, seen_away, at):
        return np.zeros_like(keep)
    around = lambda v: cv2.dilate(v.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    parts = cv2.connectedComponents(keep.astype(np.uint8), connectivity=8)[1]
    outer = around(np.isin(parts, np.unique(parts[tuple(np.concatenate(shapes)[:, 0].T[::-1])])))
    found = filled & ~keep & (away > 60)
    count, labels = cv2.connectedComponents(found.astype(np.uint8), connectivity=8)
    more = np.zeros(count, bool)
    more[np.unique(labels[found & ~around(keep)])] = True        # not only the soft edge of what is kept
    more[0] = False
    found = more[labels]
    return found if not (found & outer).any() else np.zeros_like(keep)


def _drawn_whole(pixels, keep, away, beyond, seen_away, at, page):
    """On a plain ground, a drawing that lies wholly inside the box was meant
    with it when it is drawn in the same colour (the number above a bar,
    12-26), and so is all of one that was kept in part only. Another colour,
    or one cut by the frame, may belong to something else."""
    clear = away > 60
    count, labels, stats, _ = cv2.connectedComponentsWithStats(clear.astype(np.uint8), connectivity=8)
    x, y, w, h, size = stats.T
    whole = (x > 0) & (y > 0) & (x + w < keep.shape[1]) & (y + h < keep.shape[0]) & (size >= max(3, .001 * keep.sum()))
    whole[0] = False
    shapes, _ = cv2.findContours(keep.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    filled = cv2.drawContours(np.zeros(keep.shape, np.uint8), shapes, -1, 1, -1) > 0
    whole[np.setdiff1d(np.unique(labels[filled]), np.unique(labels[keep]))] = False     # inside a hollow thing: _drawn_within says
    if not _even_page(filled | clear, beyond, seen_away, at):
        return np.zeros_like(keep)
    # One thing that hangs together and was nearly all kept is kept in full (12-26: the "95%" that stands before the foot
    # of a bar was lost in a small file), but for its shadow: the page itself, only darker.
    kept, had = np.bincount(labels[keep], minlength=count), np.zeros_like(keep)
    most = whole & (kept >= NEARLY * size)
    if most.any():
        shade = (pixels * page).sum(axis=2) / max(1., float((page * page).sum()))
        shadow = (np.abs(pixels - shade[..., None] * page).max(axis=2) <= 25) & (shade > .3) & (shade < 1)
        had = most[labels] & ~shadow
        keep = keep | had
    own = pixels[keep & clear]
    if not len(own):
        return had
    color = np.median(own, axis=0)
    alike = np.abs(pixels - color).max(axis=2) <= 40
    if 2 * cv2.minMaxLoc(cv2.distanceTransform(np.uint8(keep & clear), cv2.DIST_L2, 3))[1] <= 6:
        # Letters so thin that a third of them is ink and page mixed (12-26: the dot of an i, the last two letters of a line).
        strong = np.abs(own - page).max(axis=1)
        way = np.median(own[strong >= np.percentile(strong, 85)], axis=0) - page
        part = ((pixels - page) @ way) / max(1., float(way @ way))
        alike = (np.abs(pixels - page - part[..., None] * way).max(axis=2) <= 30) & (part > .2)
    if np.mean(alike[keep & clear]) < .8:         # not drawn in one colour
        return had
    apart = np.setdiff1d(np.flatnonzero(whole), np.unique(labels[keep]))
    apart = [n for n in apart if np.mean(alike[labels == n]) > .5]
    return had | whole[labels] & alike | np.isin(labels, apart)           # beside it in full; of its own piece not the shadow


def _nearer(image, around, shape):
    """A thing far smaller than the box is looked at once more from close by."""
    if shape is None or not shape.any():
        return shape
    ys, xs = (np.flatnonzero(shape.any(axis=n)) for n in (1, 0))
    room = max(4, round(.15 * min(np.ptp(xs) + 1, np.ptp(ys) + 1)))
    a, b = max(0, int(xs[0]) - room), max(0, int(ys[0]) - room)
    c, d = min(image.width, int(xs[-1]) + 1 + room), min(image.height, int(ys[-1]) + 1 + room)
    if (c - a) * (d - b) >= .5 * image.width * image.height or min(c - a, d - b) < 6:
        return shape
    screen, (x, y) = (image, (0, 0)) if around is None else around
    m = max(12, min(c - a, d - b) // 3)
    left, top = max(0, x + a - m), max(0, y + b - m)
    area = screen.crop((left, top, min(screen.width, x + c + m), min(screen.height, y + d + m)))
    near = _learned(image.crop((a, b, c, d)), (area, (x + a - left, y + b - top)))
    if near is None:
        return shape
    out = np.zeros_like(shape)
    out[b:d, a:c] = near
    return out


def _learned(image, around):
    """What the network takes for the thing (bool pixels); None when it cannot
    be used or sees nothing."""
    import cutout_net
    if min(image.size) < 6:
        return None
    area, (x, y) = (image, (0, 0)) if around is None else around
    share = cutout_net.share(np.asarray(area.convert('RGB')), (x, y, image.width, image.height))
    if share is None:
        return None
    pixels = np.asarray(image.convert('RGB'))
    keep = share > .5
    count, labels, stats, _ = cv2.connectedComponentsWithStats(keep.astype(np.uint8), connectivity=8)
    if count > 2:                           # crumbs beside the thing
        x0, y0, w0, h0, sizes = stats[1:].T
        at_edge = (x0 == 0) | (y0 == 0) | (x0 + w0 == keep.shape[1]) | (y0 + h0 == keep.shape[0])
        least = np.where(at_edge, .06 * sizes.max(), max(3, .004 * sizes.sum()))      # at the edge: a neighbour's piece
        belief = np.bincount(labels.ravel(), share.ravel(), count)[1:] / sizes
        for n in np.flatnonzero((belief < .75) & (sizes >= least) & (sizes < .1 * sizes.max())):
            if _pale(pixels, labels == n + 1, keep):
                sizes[n] = 0                # half believed and hardly seen: a bit of a see-through plate
        seen = np.asarray(area.convert('RGB'))
        for n in np.flatnonzero(at_edge & (sizes >= least) & (sizes <= .06 * sizes.sum())):
            if _goes_on(pixels, labels == n + 1, seen, (x, y)):
                sizes[n] = 0                # a bit of something that lies beside the box
        keep = np.isin(labels, 1 + np.flatnonzero(sizes >= least))
    seen = np.asarray(area.convert('RGB'))
    beyond = np.ones(seen.shape[:2], bool)
    beyond[y:y + image.height, x:x + image.width] = ~keep
    keep = _without_false_holes(pixels, share, keep, seen, beyond, (x, y))
    return keep if keep.mean() >= .01 else None


def _goes_on(pixels, piece, seen, at):
    """Whether a piece cut by the frame goes on outside it (12-25: the ring of
    an icon that lies beside a title). seen: the screen, the picture at `at`."""
    h, w = piece.shape
    alike = cut = 0
    for dx, dy, line in ((-1, 0, piece[:, 0]), (1, 0, piece[:, -1]), (0, -1, piece[0]), (0, 1, piece[-1])):
        along = np.flatnonzero(line)
        xs = along if dy else np.full(len(along), 0 if dx < 0 else w - 1)
        ys = along if dx else np.full(len(along), 0 if dy < 0 else h - 1)
        out_x, out_y = xs + at[0] + 3 * dx, ys + at[1] + 3 * dy
        there = (out_x >= 0) & (out_y >= 0) & (out_x < seen.shape[1]) & (out_y < seen.shape[0])
        cut += len(along)
        alike += (np.abs(seen[out_y[there], out_x[there]].astype(np.int16) - pixels[ys[there], xs[there]]).max(axis=1) <= 30).sum()
    return cut > 0 and alike >= .5 * cut


def _pale(pixels, piece, keep):
    """Whether a piece hardly differs from what is right around it."""
    ring = (cv2.dilate(piece.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0) & ~keep
    return ring.any() and np.abs(np.median(pixels[piece], axis=0) - np.median(pixels[ring], axis=0)).max() < 50


def _without_false_holes(pixels, share, keep, seen, beyond, at):
    """A hole in the thing shows the background behind it. One that shows
    other colours than the background is a part of the thing, unless it varies
    like a background seen through a glass (and does go on behind it).
    seen, beyond: the screen around, the picture at (x, y) in it."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats((~keep).astype(np.uint8), connectivity=4)
    open_ = set(np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))))
    holes = [n for n in range(1, count) if n not in open_]
    if not holes:
        return keep
    outer = cv2.connectedComponents(beyond.astype(np.uint8), connectivity=4)[1]
    outside = np.unique(np.concatenate((outer[0], outer[-1], outer[:, 0], outer[:, -1])))
    background = seen[beyond & np.isin(outer, outside[outside > 0])]
    if len(background) < 30:
        return keep
    background = background[::max(1, len(background) // 4000)].astype(np.int16)
    varies = background.std(axis=0).max()
    known = np.unique(background // 10, axis=0) * 10 + 5
    first, keep = keep, keep.copy()
    for n in holes:
        x, y, w, h = stats[n, :4]
        mine = labels[y:y + h, x:x + w] == n
        core = cv2.erode(np.pad(mine, 1).astype(np.uint8), np.ones((3, 3), np.uint8))[1:-1, 1:-1] > 0     # not its soft edge
        inside = pixels[y:y + h, x:x + w][core if core.sum() >= 12 else mine].astype(np.int16)
        spread = inside.std(axis=0).max()
        glass = varies > 12 and mine.sum() > .02 * keep.sum() and spread > max(5, .2 * varies)
        rare = spread < 4 and np.mean(np.abs(background - np.median(inside, axis=0)).max(axis=1) <= 10) < .02
        inside = inside[::max(1, len(inside) // 60)]
        away = np.abs(inside[:, None] - known[None]).max(axis=2).min(axis=1)
        other = np.mean(away > 14) > .5
        if other and glass:
            big = [np.zeros(beyond.shape, bool) for _ in range(2)]
            for whole, part in zip(big, (labels == n, first)):
                whole[at[1]:at[1] + first.shape[0], at[0]:at[0] + first.shape[1]] = part
            glass = not see_through.stops(seen, *big)
        if share[y:y + h, x:x + w][mine].mean() > .35 or rare or not glass and other:
            keep[y:y + h, x:x + w] |= mine
    return keep


def closer(mask, crop=True):
    """(box, mask) for a cut-out that is too little of its picture (a box
    dragged far too wide, or thin letters): the picture comes closer to the
    thing (crop), then thin lines keep a pixel or two of what is around them."""
    box = (0, 0, *mask.size)
    if not problem(mask):
        return box, mask
    if crop:
        a, b, c, d = mask.point(lambda v: 255 * (v > 127)).getbbox() or box
        a, b, c, d = max(0, a - 3), max(0, b - 3), min(mask.width, c + 3), min(mask.height, d + 3)
        if min(c - a, d - b) >= 6:
            box = a, b, c, d
            mask = mask.crop(box)
    for _ in range(2):
        if problem(mask):
            mask = Image.fromarray(cv2.dilate(np.asarray(mask), np.ones((3, 3), np.uint8)), 'L')
    return box, mask


def _filled(keep):
    """The outer shapes with all that lies inside them (letters and pictures
    in a button stay); specks beside them go. None when nothing is left."""
    shapes, _ = cv2.findContours(keep, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    big = [c for c in shapes if cv2.contourArea(c) >= .004 * keep.size]
    if not big:
        return None
    out = np.zeros_like(keep)
    cv2.drawContours(out, big, -1, 255, -1)
    return Image.fromarray(out, 'L') if FLOOR <= (out > 127).mean() <= .985 else None


def _from_around(image, around, longest=240):
    """grabCut that knows what the background looks like: the screen around
    the picture. Worked on a small copy, so that a big picture is quick too."""
    if around is None or min(image.size) < 12:
        return None
    screen, (x, y) = around
    if x + y + (screen.width - x - image.width) + (screen.height - y - image.height) < 8:
        return None                         # the picture is the whole screen
    k = min(1., longest / max(screen.size))
    small = screen.convert('RGB').resize((max(8, round(screen.width * k)), max(8, round(screen.height * k))), Image.Resampling.BOX)
    pixels = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2BGR)
    box = [round(v * k) for v in (x, y, x + image.width, y + image.height)]
    mask = np.full(pixels.shape[:2], cv2.GC_BGD, np.uint8)
    mask[box[1]:box[3], box[0]:box[2]] = cv2.GC_PR_FGD
    if (mask == cv2.GC_BGD).sum() < 20 or (mask == cv2.GC_PR_FGD).sum() < 60:
        return None
    try:
        cv2.setRNGSeed(1)                   # the same picture gives the same answer
        cv2.grabCut(pixels, mask, None, np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64), 4, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    keep = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)[box[1]:box[3], box[0]:box[2]]
    return _filled(cv2.resize(np.ascontiguousarray(keep), image.size, interpolation=cv2.INTER_NEAREST))


def _from_edges(image):
    """The shapes the lines of the picture close."""
    if min(image.size) < 12:
        return None
    gray = cv2.cvtColor(np.asarray(image.convert('RGB')), cv2.COLOR_RGB2GRAY)
    lines = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 40, 120)
    return _filled(cv2.morphologyEx(lines, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)))


def brush(mask, x, y, radius, keep):
    """Paint a round brush: keep=True restores, keep=False erases."""
    array = np.array(mask, np.uint8)
    cv2.circle(array, (int(x), int(y)), max(0, int(radius)), 255 if keep else 0, -1)
    return Image.fromarray(array, 'L')


def ratio(mask):
    return float((np.asarray(mask) > 127).mean())


def problem(mask):
    """Why a mask cannot be used ('' when it can)."""
    if mask is None:
        return ''
    if ratio(mask) < FLOOR:
        return '남은 부분이 그림에 비해 너무 작아요. 대상에 더 가깝게 다시 캡처하세요.'
    return ''


def stored(mask):
    """None for a mask that ignores nothing (the plain rectangle)."""
    if mask is None or np.asarray(mask).min() > 127:
        return None
    return mask


def preview(image, mask, scale=1):
    """The image with ignored pixels shown as a gray checkerboard."""
    rgb = np.asarray(image.convert('RGB')).copy()
    if mask is not None:
        h, w = rgb.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w]
        board = np.where(((xx // 4 + yy // 4) % 2)[..., None] == 0, 205, 235).astype(np.uint8)
        hidden = np.asarray(mask) <= 127
        rgb[hidden] = board.repeat(3, axis=2)[hidden]
    out = Image.fromarray(rgb)
    if scale != 1:
        out = out.resize((out.width * scale, out.height * scale), Image.Resampling.NEAREST)
    return out


def quality(image, mask):
    """Warnings about a mask (empty list when it looks right): the eraser
    took colors that are not the background (text, inner colors, borders),
    or what is kept fell apart into many pieces."""
    if mask is None:
        return []
    out = []
    pixels = np.asarray(image.convert('RGB')).astype(np.int16)
    keep = np.asarray(mask) > 127
    erased = ~keep
    if erased.any():
        colors = _border_colors(pixels)
        if colors:
            far = np.ones(keep.shape, bool)
            for color in colors:
                far &= np.abs(pixels - color).max(axis=2) > 40
            share = float((far & erased).sum() / max(1, far.sum()))
            if far.sum() >= 12 and share > .2:
                out.append(f'배경색과 다른 부분(글자·안쪽 색·테두리)이 {share:.0%} 지워졌어요. 복원 붓으로 되살리세요.')
        gray = cv2.cvtColor(np.asarray(image.convert('RGB')), cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray, 60, 160) > 0
        inner = np.zeros_like(edges)
        inner[2:-2, 2:-2] = True
        lost = float((edges & erased & inner).sum() / max(1, (edges & inner).sum()))
        if (edges & inner).sum() >= 20 and lost > .35:
            out.append(f'모양의 윤곽선 {lost:.0%}가 지워졌어요. 글자나 테두리가 빠지면 잘 못 찾아요.')
    count, _, stats, _ = cv2.connectedComponentsWithStats(keep.astype(np.uint8), connectivity=8)
    pieces = int((stats[1:, cv2.CC_STAT_AREA] >= 4).sum()) if count > 1 else 0
    if pieces > 12:
        out.append(f'남긴 부분이 {pieces}조각으로 나뉘어 있어요. 대상 모양이 한 덩어리로 남도록 다듬으세요.')
    return out
