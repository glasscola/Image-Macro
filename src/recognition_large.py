"""Large pictures: found on a much smaller screen, then followed to their place.

The other stages were made for buttons. They compare a 450 x 590 picture with a
2880 x 1800 screen at half size, once for every size and stage: .3 s, and 2 s
for a cut-out one (12-25: a number shown for .7 s in a video was missed). A
large picture still has plenty to show at an eighth of its size, so here

  1. every size is compared once with a screen reduced to where the picture's
     shorter side is about 14 px (about 1 ms a size);
  2. the best places are followed level by level to their exact place and size,
     looking at a few hundred points of the picture only;
  3. what is left is judged at full size by the checks every match has to pass
     (verify and judge: no limit is lower here than for any other picture).

It says 'found' or 'several alike', never 'absent': the precise search does.
"""
import cv2
import numpy as np

SHORT = 14               # px: the picture's shorter side on the smallest screen compared
SMALLEST = 80            # px: the picture's shorter side from which this stage is used
LEVELS = (16, 8, 4)      # how much smaller that screen may be; a picture that needs 2 is not large
PLACES = 8               # places followed (of all sizes together)
RIVALS = 40              # and once one is found: every other that may be another one of it
FLOOR = .55              # correlation at the smallest screen from which a place is followed
FAR = 48.                # cut-out: mean colour distance up to which one is
KEEP = .72               # correlation after the first following below which a place is dropped
CLOSE = .80              # and at its exact place, before the full-size check (real ones: .91 and more)
CLEAR = .7               # a shape of one colour is looked for at a level where it is this much itself
CROWD, MANY = .15, 400    # so near to the best in gray, and so many of them, places are chosen by their colours
APART = .12              # so much less alike on the smallest screen: no rival of a place found
SURE = .99               # and from which no other size is tried
SIZES = 3                # sizes tried at one spot
POINTS = 420             # points of the picture looked at while following
# So near to one another that following (at most 6 % off) reaches every size between them: a file half as
# large again as on the screen (.667) lay too far from .625 and .75 (12-26).
WIDE = (.5, .55, .605, .667, .73, 1.25, 1.37, 1.5, 1.65, 1.82, 2.)


class Large:
    """What is prepared once of one picture."""

    def __init__(self, model):
        self.pixels, self.mask = model.pixels, model.mask
        self.width, self.height = model.width, model.height
        self.needles, self.points, self.ends = {}, {}, 0
        # A cut-out shape of one colour has no pattern: only its outline says where it is.
        self.even = None
        if model.mask is not None:
            inside = cv2.erode((model.mask > 127).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            inside = inside if inside.sum() >= 60 else model.mask > 127
            if float(model.pixels[inside].astype(np.float32).std(axis=0).max()) < 12:
                self.even = np.median(model.pixels[inside], axis=0).astype(np.float32)

    def needle(self, w, h, level):
        """The picture at this size on the smaller screen: (float pixels, mask or None), or None."""
        key = w, h, level
        if key not in self.needles:
            if len(self.needles) > 48:
                self.needles.clear()
            made = self.needles[key] = self._needle(w, h, level)
            return made             # (another thread may have emptied it just now)
        return self.needles[key]

    def _needle(self, w, h, level):
        size = max(4, round(w / level)), max(4, round(h / level))
        small = cv2.resize(self.pixels, size, interpolation=cv2.INTER_AREA)
        if self.mask is None:
            return cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), None
        share = cv2.resize(self.mask, size, interpolation=cv2.INTER_AREA)
        if self.even is not None:
            inside, around = (share >= 128).astype(np.float32), cv2.dilate(share, np.ones((3, 3), np.uint8))
            around = ((around >= 128) & (share < 60)).astype(np.float32)
            if inside.sum() < 24 or around.sum() < 12:
                return None
            # Its own strokes, on a background 200 away: too thin for this level, they would not be known again.
            near = np.maximum(0, 1 - (255 - share.astype(np.float32)) * (200 / 255 / 60))
            clear = float((near * inside).sum() / inside.sum() - (near * around).sum() / around.sum())
            return (inside, around) if clear >= CLEAR else None
        whole = (share >= 250).astype(np.float32)
        if whole.sum() < max(24, .45 * (self.mask > 127).mean() * whole.size):
            return None                      # thin lines: too little of it is left at this size
        return small.astype(np.float32), whole

    def spread(self, level):
        """Points of the picture and their colours on this level: (u, v, colours) in its own pixels."""
        if level not in self.points:
            h, w = self.height, self.width
            pixels = self.pixels if level == 1 else cv2.blur(self.pixels, (level, level))
            step = max(1., (w * h * (1. if self.mask is None else max(.05, float((self.mask > 127).mean()))) / POINTS) ** .5)
            v, u = (a.ravel() for a in np.meshgrid(np.arange(step / 2, h, step), np.arange(step / 2, w, step), indexing='ij'))
            iu, iv = u.astype(int), v.astype(int)
            if self.mask is not None:
                inner = cv2.erode((self.mask > 127).astype(np.uint8), np.ones((2 * (level // 2) + 1,) * 2, np.uint8),
                                  borderType=cv2.BORDER_CONSTANT, borderValue=0)
                keep = inner[iv, iu] > 0
                if keep.sum() < 60:
                    keep = self.mask[iv, iu] > 127
                iu, iv = iu[keep], iv[keep]
                if self.even is not None:            # and as many just outside, which must look different
                    out = cv2.dilate((self.mask > 127).astype(np.uint8), np.ones((2 * level + 3,) * 2, np.uint8))
                    y, x = np.nonzero((out > 0) & (cv2.dilate(self.mask, np.ones((3, 3), np.uint8)) < 60))
                    some = slice(None, None, max(1, len(x) // max(60, len(iu))))
                    outside = np.r_[np.zeros(len(iu), bool), np.ones(len(x[some]), bool)]
                    iu, iv = np.r_[iu, x[some]], np.r_[iv, y[some]]
                    self.points[level] = iu.astype(np.float32) + .5, iv.astype(np.float32) + .5, outside
                    return self.points[level]
            self.points[level] = (iu.astype(np.float32) + .5, iv.astype(np.float32) + .5, pixels[iv, iu].astype(np.float32))
        return self.points[level]


def of(model):
    """The prepared picture, or None when it is not for this stage."""
    kept = model.__dict__.get('_large', 0)
    if kept == 0:
        plain = not model.flat and model.alpha is None and not model.strict and not getattr(model, 'expected_text', '')
        kept = Large(model) if plain and min(model.width, model.height) >= SMALLEST else None
        model.__dict__['_large'] = kept
    return kept


def sizes(model, scales, width, height):
    """{(w, h): scale} that fit, and the level on which they are compared."""
    out = {}
    for scale in scales:
        w, h = round(model.width * scale), round(model.height * scale)
        if min(w, h) >= 40 and w <= width and h <= height:
            out.setdefault((w, h), scale)
    return out


def prepare(large, scales, *, wide=False):
    for w, h in sizes(large, sorted(set(scales) | set(WIDE if wide else ())), 1 << 20, 1 << 20):
        large.needle(w, h, level_for(w, h))
    level = LEVELS[0]
    while level:
        large.spread(level)
        level //= 2


def level_for(w, h):
    return next(level for level in LEVELS if min(w, h) >= SHORT * level or level == LEVELS[-1])


class Look:
    """One screen, reduced as often as needed (kept with the screen's other maps)."""

    def __init__(self, pixels):
        self.pixels, self.made = pixels, {1: pixels}

    def at(self, level):
        if level not in self.made:
            source = self.at(level // 2) if level > 4 else self.pixels
            by = 2 if level > 4 else level
            h, w = source.shape[0] // by, source.shape[1] // by
            self.made[level] = cv2.resize(source[:h * by, :w * by], (w, h), interpolation=cv2.INTER_AREA)
        return self.made[level]

    def gray(self, level):
        key = 'gray', level
        if key not in self.made:
            self.made[key] = cv2.cvtColor(self.at(level), cv2.COLOR_RGB2GRAY)
        return self.made[key]

    def near(self, level, colour):
        key = 'near', level, tuple(colour)
        if key not in self.made:
            away = cv2.absdiff(self.at(level).astype(np.float32), (*map(float, colour), 0.))
            r, g, b = cv2.split(away)
            near = np.maximum(1 - cv2.max(cv2.max(r, g), b) / 60, 0)            # as like(), three times as fast
            self.made[key] = near, cv2.boundingRect((near > 0).astype(np.uint8))
        return self.made[key]

    def floats(self, level):
        key = 'float', level
        if key not in self.made:
            f = self.at(level).astype(np.float32)
            self.made[key] = f, (f * f).sum(axis=2)
        return self.made[key]


def like(colours, one):
    """1 where the colour is the one, 0 from 60 off."""
    away = np.abs(colours - one)
    away = np.maximum(np.maximum(away[..., 0], away[..., 1]), away[..., 2])         # (three times as fast as max(axis=-1))
    return np.clip(1 - away / 60, 0, 1)


def answers(look, large, needle, level):
    """How alike every place is on this level, 1 best."""
    small, kept = needle
    if large.even is not None:
        near, (x, y, w, h) = look.near(level, large.even)
        nh, nw = small.shape
        out = np.zeros((near.shape[0] - nh + 1, near.shape[1] - nw + 1), np.float32)
        if w and h:                 # away from its colour every place is worth 0: only what touches it is compared
            l, t, r, b = max(0, x - nw + 1), max(0, y - nh + 1), min(near.shape[1], x + w + nw - 1), min(near.shape[0], y + h + nh - 1)
            part = near[t:b, l:r]
            if part.shape[0] >= nh and part.shape[1] >= nw:
                out[t:b - nh + 1, l:r - nw + 1] = (cv2.matchTemplate(part, small, cv2.TM_CCORR) / float(small.sum())
                                                   - cv2.matchTemplate(part, kept, cv2.TM_CCORR) / float(kept.sum()))
        return out
    if kept is None:
        return cv2.matchTemplate(look.gray(level), small, cv2.TM_CCOEFF_NORMED)
    f, squares = look.floats(level)
    apart = (cv2.matchTemplate(squares, kept, cv2.TM_CCORR)
             - 2 * cv2.matchTemplate(f, small * kept[..., None], cv2.TM_CCORR)
             + float((small * small * kept[..., None]).sum())) / (3 * float(kept.sum()))
    return 1 - np.sqrt(np.maximum(apart, 0)) / 128


def of_its_colour(found, best, screen, large, size):
    """Where more places are about as alike in gray as are followed, those of the picture's own colours: one yellow peach
    among 151 red ones, a green button in a grid of gray ones (12-26). [(likeness, x, y)], or [] when they are few."""
    w, h = size
    peak = (found >= max(FLOOR, best - CROWD)) & (found >= cv2.dilate(found, np.ones((h // 2 | 1, w // 2 | 1), np.uint8)))
    ys, xs = np.nonzero(peak)
    if len(xs) <= PLACES:
        return []
    order = np.argsort(-found[ys, xs])[:MANY]
    # (their mean colour: pixel by pixel a place half a pixel off this coarse grid is as far away as another colour)
    own = cv2.mean(large.pixels)
    out = [(float(found[y, x]) - max(abs(a - b) for a, b in zip(cv2.mean(screen[y:y + h, x:x + w]), own)) / 100, int(x), int(y))
           for y, x in zip(ys[order].tolist(), xs[order].tolist())]
    return sorted(out, reverse=True)[:PLACES]


def places(look, large, wanted, check):
    """[(likeness, [(x, y, scale, level)])], the best spots with the sizes that
    looked best there, and whether some more were left out."""
    out = []
    for (w, h), scale in wanted.items():
        check()
        level = level_for(w, h)
        needle = large.needle(w, h, level)
        while needle is None and level > LEVELS[-1]:
            level //= 2
            needle = large.needle(w, h, level)
        if needle is None:
            continue
        nh, nw = needle[0].shape[:2]
        screen = look.at(level)
        if nh > screen.shape[0] or nw > screen.shape[1]:
            continue
        found = answers(look, large, needle, level)
        floor = FLOOR if large.mask is None or large.even is not None else 1 - FAR / 128
        crowd = [] if large.mask is None else None
        for n in range(PLACES):
            _, best, _, (x, y) = cv2.minMaxLoc(found)
            if not best >= floor:
                break
            if n == 0 and crowd is not None:
                crowd = of_its_colour(found, best, screen, large, (nw, nh))
            if crowd:
                best, x, y = crowd[n]
            out.append((best, x * level, y * level, scale, level))
            rx, ry = max(1, nw // 4), max(1, nh // 4)
            found[max(0, y - ry):y + ry + 1, max(0, x - rx):x + rx + 1] = -1
    out.sort(reverse=True)
    kept = []
    for likeness, x, y, scale, level in out:
        w, h = large.width * scale, large.height * scale
        cx, cy = x + w / 2, y + h / 2
        spot = next((k for k in kept if abs(k[2] - cx) < w / 4 and abs(k[3] - cy) < h / 4), None)
        if spot is None:
            kept.append((likeness, [(x, y, scale, level)], cx, cy))
        elif len(spot[1]) < SIZES and likeness >= spot[0] - APART:
            spot[1].append((x, y, scale, level))
    return [k[:2] for k in kept[:RIVALS]], len(kept) > RIVALS


def nearest(look, large, sizes, low, high):
    """(likeness, x, y, scale) of the best of these sizes at one spot, or None:
    each as it is and as registered first (next to the right size every other
    one looks nearly as good), then around the best."""
    tried, best = set(), None
    for x, y, scale, level in sizes:
        cx, cy = x + large.width * scale / 2, y + large.height * scale / 2
        for s in (1., scale) if abs(scale - 1) < .15 and low <= 1 <= high else (scale,):
            if s in tried:
                continue
            tried.add(s)
            at = follow(look, large, cx - large.width * s / 2, cy - large.height * s / 2, s, level, STAY)
            if at is not None and (best is None or at[0] > best[0]):
                best = at
                if best[0] >= SURE:
                    return best
    x, y, scale, level = sizes[0] if best is None else (*best[1:], LEVELS[-1])
    at = follow(look, large, x, y, scale, level)
    return at if at is not None and (best is None or at[0] > best[0]) else best


GRID = [(dx, dy, ds) for ds in (-1, 0, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
STAY = [turn for turn in GRID if turn[2] == 0]


def follow(look, large, x, y, scale, level, grid=GRID):
    """(likeness, x, y, scale) nearest to where it began, from level to level."""
    cx, cy = x + large.width * scale / 2, y + large.height * scale / 2       # the middle stays while the size changes
    side = max(large.width, large.height)
    step = level
    likeness = 0.
    while level >= 1:
        u, v, colours = large.spread(max(1, level))
        screen = look.at(level)
        u0, v0 = u - large.width / 2, v - large.height / 2
        for _ in range(3 if level == LEVELS[0] or step == level else 2):
            turn = np.array(grid, np.float32)
            s = scale + turn[:, 2] * step * 1.5 / side
            px = (cx + turn[:, 0] * step)[:, None] + u0[None] * s[:, None]
            py = (cy + turn[:, 1] * step)[:, None] + v0[None] * s[:, None]
            seen = cv2.remap(screen, (px / level - .5).astype(np.float32), (py / level - .5).astype(np.float32),
                             cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
            scores = alike(seen, colours) if large.even is None else shaped(seen, colours, large.even)
            best = int(np.argmax(scores + np.where((turn == 0).all(axis=1), 1e-6, 0)))
            likeness = float(scores[best])
            cx, cy, scale = cx + grid[best][0] * step, cy + grid[best][1] * step, float(s[best])
            if grid[best] == (0, 0, 0):
                step /= 2
        if likeness < (KEEP if level > 1 or large.even is not None else CLOSE):
            return None
        level //= 2
        step = min(step, max(level, .5))
    return likeness, cx - large.width * scale / 2, cy - large.height * scale / 2, scale


def shaped(seen, outside, colour):
    """Its colour inside and another just outside."""
    near = like(seen, colour)
    return near[:, ~outside].mean(axis=1) - near[:, outside].mean(axis=1)


def alike(seen, colours):
    """Correlation of the points, all colours together."""
    a = seen.reshape(len(seen), -1)
    b = colours.reshape(-1)
    a = a - a.mean(axis=1, keepdims=True)
    b = b - b.mean()
    return (a @ b) / np.maximum(1e-3, np.sqrt((a * a).sum(axis=1) * float(b @ b)))


def tries(large, x, y, scale):
    """Places and sizes to judge: the registered size first when it is that or a pixel or two off."""
    middle = x + large.width * scale / 2, y + large.height * scale / 2
    out = []
    if abs(scale - 1) < .02:
        out.append(1.)
    if abs(scale - 1) * max(large.width, large.height) >= 1:
        out.append(scale)
    for s in out:
        w, h = round(large.width * s), round(large.height * s)
        yield round(middle[0] - w / 2), round(middle[1] - h / 2), w, h, s


def proposed(look, large, x, y, scale):
    """tries, and once these are refused the size told by the drawing's ends."""
    yield from tries(large, x, y, scale)
    other = by_its_ends(look, large, x, y, scale)
    if other is not None:
        yield other


def _ends(pixels, mask=None):
    """Where a drawing on an even page begins and ends: (x, y, w, h), or None (it reaches the rim, or there is no such page)."""
    if mask is None:
        rim = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]]).astype(np.int16)
        page = np.median(rim, axis=0)
        if np.mean(np.abs(rim - page).max(axis=1) > 25) > .02:
            return None
        r, g, b = cv2.split(cv2.absdiff(np.ascontiguousarray(pixels), (*map(float, page), 0.)))
        mask = cv2.max(cv2.max(r, g), b)
        mask = cv2.compare(mask, 60, cv2.CMP_GT)
    x, y, w, h = cv2.boundingRect(mask)
    return (x, y, w, h) if min(w, h) >= 20 else None


def by_its_ends(look, large, x, y, scale):
    """The place and size told by where the drawing ends: next to the right size a drawing of thin lines looks no more
    like itself than far from it (a bar at 67 % was taken for 64 %, 12-26). None when that says nothing new."""
    if large.ends == 0:
        large.ends = _ends(large.pixels, None if large.mask is None else cv2.compare(large.mask, 127, cv2.CMP_GT))
    if large.ends is None:
        return None
    w, h = large.width * scale, large.height * scale
    beside, above = max(8, .05 * w), max(8, .05 * h)
    l, t = max(0, round(x - beside)), max(0, round(y - above))
    there = _ends(look.pixels[t:round(y + h + above), l:round(x + w + beside)])
    if there is None:
        return None
    (ax, ay, aw, ah), (bx, by, bw, bh) = large.ends, there
    sx, sy = bw / aw, bh / ah
    if abs(sx / sy - 1) > .04 or abs(sx / scale - 1) > .12 or abs(sx - scale) * max(large.width, large.height) < 2:
        return None
    return round(l + bx - ax * sx), round(t + by - ay * sx), round(large.width * sx), round(large.height * sx), sx


def settled(cost, x, y, reach=3):
    """The (x, y) next to which no place costs less, at most reach steps away."""
    known = {}

    def at(a, b):
        if (a, b) not in known:
            known[a, b] = cost(a, b)
        return known[a, b]
    for _ in range(reach):
        best = min(((at(x + dx, y + dy), abs(dx) + abs(dy), x + dx, y + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)))
        if best[2:] == (x, y):
            break
        x, y = best[2:]
    return x, y


def apart(view, pixels, mask=None):
    """cost(x, y): how far some of the (kept) pixels are from the screen there."""
    h, w = pixels.shape[:2]
    step = min(4, max(2, min(w, h) // 80, int((w * h / 20000) ** .5)))           # 1,600 points or more
    want = np.ascontiguousarray(pixels[::step, ::step])
    keep = None if mask is None else np.uint8(mask[::step, ::step] > 0)
    kept = 0 if keep is None else 3 * cv2.countNonZero(keep)
    if keep is None:
        rest = want.astype(np.float32)
        rest = np.ascontiguousarray(rest - rest.mean(axis=(0, 1), dtype=np.float64).astype(np.float32))

    def cost(x, y):
        if x < 0 or y < 0 or y + h > view.shape[0] or x + w > view.shape[1]:
            return np.inf
        if keep is None:                    # brighter or darker as a whole is still the same picture
            seen = np.ascontiguousarray(view[y:y + h:step, x:x + w:step])
            seen = cv2.subtract(seen, cv2.mean(seen), dtype=cv2.CV_32F)
            return cv2.norm(seen, rest, cv2.NORM_L1) / rest.size
        seen = np.ascontiguousarray(view[y:y + h:step, x:x + w:step])
        return cv2.norm(seen, want, cv2.NORM_L1, keep) / kept if kept else np.inf
    return cost


def search(look, model, scales, judge, check, *, wide=False, doubted=None):
    """([match], more) on one screen; judge(x, y, w, h) -> (score, x, y) or None is the
    full-size check. more: a place left out looked about as much like it as one found.
    doubted: gets the exact boxes the full-size check refused."""
    large = of(model)
    h, w = look.pixels.shape[:2]
    wanted = sizes(model, sorted(set(scales) | set(WIDE if wide else ())), w, h)
    found, seen = [], 1.
    if not wanted:
        return found, False
    low, high = min(s for s in wanted.values()) * .95, max(s for s in wanted.values()) * 1.05
    spots, left = places(look, large, wanted, check)
    for n, (likeness, near) in enumerate(spots):
        check()
        if likeness < seen - APART if found else n >= PLACES:
            left = False                 # what follows is no rival of the one found
            break
        at = nearest(look, large, near, low, high)
        if at is None or not low <= at[3] <= high:
            continue
        for a, b, tw, th, s in proposed(look, large, *at[1:]):
            if not low <= s <= high:
                continue
            hit = judge(a, b, tw, th)
            if hit is not None:
                tw, th = hit[3:] or (tw, th)            # (it may lie there at the usual size nearby)
                found.append(dict(score=hit[0], box=(hit[1], hit[2], tw, th), scale=tw / model.width))
                seen = min(seen, likeness)
                break
        else:
            if doubted is not None:
                _, x, y, s = at
                doubted.append((round(x), round(y), round(large.width * s), round(large.height * s)))
    return found, bool(found) and left
