"""Search for a registered picture with transparency (a PNG logo, an icon).

On the screen every pixel of such a picture is   a*C + (1-a)*B   : its own
color C, its opacity a, and whatever is behind it, B. The registered copy is
flattened on white, so its soft edges and thin strokes carry white; compared
with the screen as they are, they differ as soon as the page is not white
(real logos on another background: 52-69 % found). Here B is read from the
screen itself, right around the shape, and the picture is put on it the way
the screen did: what must be seen there is known for every pixel.

The evidence is only what the picture adds to its background. A place
showing nothing but background adds nothing and scores 0; a picture that
cannot be told from what is behind it is never accepted.
"""
import cv2
import numpy as np

MIN_SEEN = 24       # opacity summed over the picture, in pixels
MIN_CONTRAST = 12.  # mean difference the picture must make on its background
OUTLINE = .7        # share of the outline that must be visible, unless its own pattern is there
VARIANT_PIXELS = 1_000_000   # sizes of one picture kept ready (16 bytes a pixel)
TILE_SCORE = .45    # every part of the picture must be there, not only most


def variant(model, w, h):
    """(a*C as float RGB, a) of the registered picture at w x h."""
    cache = model.__dict__.setdefault('_matte_variants', {})
    made = cache.get((w, h))
    if made is None:
        a = model.alpha.astype(np.float32) / 255.
        own = np.clip(model.pixels.astype(np.float32) - (1. - a)[..., None] * 255., 0, 255)
        if (w, h) != (model.width, model.height):
            way = cv2.INTER_AREA if w * h < a.size else cv2.INTER_CUBIC
            a = np.clip(cv2.resize(a, (w, h), interpolation=way), 0, 1)
            own = np.clip(cv2.resize(own, (w, h), interpolation=way), 0, 255)
        made = own, a
        # Several threads search one model: only whole-dict copies and pops.
        for old in list(cache):
            if sum(v[1].size for v in list(cache.values())) + a.size <= VARIANT_PIXELS:
                break
            cache.pop(old, None)
        cache[w, h] = made
    return made


def _gray(rgb):
    return rgb[..., 0] * .299 + rgb[..., 1] * .587 + rgb[..., 2] * .114


def fit_map(gray, own, a):
    """Share (0..1) of the variation at every place explained by the picture
    on ANY plain background: least squares on a*C and a, from plain
    correlation maps (no mask, so as fast as an ordinary search)."""
    t1, t2 = _gray(own).astype(np.float32), a.astype(np.float32)
    s1, s2 = float(t1.std()), float(t2.std())
    r1 = cv2.matchTemplate(gray, t1, cv2.TM_CCOEFF_NORMED) if s1 > 1. else None
    r2 = cv2.matchTemplate(gray, t2 * 255., cv2.TM_CCOEFF_NORMED) if s2 > .01 else None
    if r1 is None and r2 is None:
        return None
    if r1 is None or r2 is None:
        out = r1 if r2 is None else r2
        out = out * out
    else:
        c = float(((t1 - t1.mean()) * (t2 - t2.mean())).mean() / (s1 * s2))
        out = r2 * r2 if 1. - c * c < .02 else (r1 * r1 + r2 * r2 - 2. * c * r1 * r2) / (1. - c * c)
    return np.nan_to_num(np.clip(out, 0, 1), nan=0., posinf=0., neginf=0.)


def plain_map(gray, own, a, sums):
    """sums: cv2.integral2 of gray. Like fit_map with the picture's own brightness fixed, only the page
    behind it free: S = a*C + (1-a)*B has one unknown, B. Any two-tone edge
    'fits' the free map; it does not have the picture's own brightness."""
    h, w = a.shape
    t, u = _gray(own).astype(np.float32), (1. - a).astype(np.float32)
    uu = float((u * u).sum())
    total, square = [(v[h:, w:] - v[h:, :-w] - v[:-h, w:] + v[:-h, :-w]).astype(np.float32) for v in sums]
    rest = cv2.addWeighted(square, 1., cv2.matchTemplate(gray, t, cv2.TM_CCORR), -2., float((t * t).sum()))
    if uu > 1.:
        side = cv2.matchTemplate(gray, u, cv2.TM_CCORR)
        side = cv2.threshold(cv2.subtract(side, float((t * u).sum())), 0, 0, cv2.THRESH_TOZERO)[1]
        rest = cv2.subtract(rest, cv2.multiply(side, side, scale=1. / uu))
    spread = cv2.subtract(square, cv2.multiply(total, total, scale=1. / (w * h)))
    return cv2.subtract(1., cv2.divide(rest, cv2.max(spread, 4. * w * h)))


def behind(patch, a, rim):
    """What is behind the picture, from the pixels where it is see-through.
    The outer rim px of the patch lie outside the picture's box: the page may
    be another one there, so they are asked last."""
    clear = np.clip(1. - a * 8., 0, 1).astype(np.float32)
    inner = clear.copy()
    inner[:rim], inner[a.shape[0]-rim:], inner[:, :rim], inner[:, a.shape[1]-rim:] = 0, 0, 0, 0
    out = np.zeros(patch.shape, np.float32)
    left = np.ones(a.shape, np.float32)
    # The nearest background first; wider only where there was none near.
    for weight, size in ((inner, 5), (inner, 11), (clear, 11), (clear, 25), (clear, 61)):
        k = (size, size)
        seen = cv2.blur(weight, k, borderType=cv2.BORDER_CONSTANT)
        color = cv2.blur(patch * weight[..., None], k, borderType=cv2.BORDER_CONSTANT)
        use = left * (seen > .06)
        out += use[..., None] * color / np.maximum(seen, 1e-6)[..., None]
        left -= use
    rest = left > .5
    if rest.any():
        base = patch[clear > .5]
        out[rest] = np.median(base, axis=0) if len(base) else 127.
    return out


def judge(full, model, x, y, w, h, color=True, least=MIN_SEEN):
    """dict(score, contrast, tile) of the picture at this place, or None.
    color=False: only the brightness is compared."""
    own, a = variant(model, w, h)
    if a.sum() < least:
        return None
    m = 4
    l, t, r, b = max(0, x - m), max(0, y - m), min(full.shape[1], x + w + m), min(full.shape[0], y + h + m)
    if x < 0 or y < 0 or x + w > full.shape[1] or y + h > full.shape[0]:
        return None
    patch = full[t:b, l:r].astype(np.float32)
    A = np.zeros(patch.shape[:2], np.float32)
    P = np.zeros(patch.shape, np.float32)
    A[y-t:y-t+h, x-l:x-l+w] = a
    P[y-t:y-t+h, x-l:x-l+w] = own
    back = behind(patch, A, m)
    adds = P - A[..., None] * back               # what the picture adds
    seen = patch - back                          # what the screen adds
    if not color:
        adds, seen = [np.repeat(_gray(v)[..., None], 3, 2) for v in (adds, seen)]
    part = A > .1
    size = np.abs(adds)[part]
    total = float(size.sum())
    if total <= 0:
        return None
    # Faded as a whole (a disabled or half transparent picture) is the same
    # picture: one common strength, within limits.
    gain = float((adds[part] * seen[part]).sum() / max(1e-6, (adds[part] ** 2).sum()))
    gain = min(1.08, max(.6, gain))
    miss = np.abs(seen - gain * adds).mean(2) * part
    want = np.abs(gain * adds).mean(2) * part
    # Inside its solid parts the pattern itself must agree (a button with
    # round corners: another label changes little of the whole).
    solid, inside = A > .97, 0.
    if solid.sum() >= 64:
        p, q = _gray(P)[solid], _gray(patch)[solid]
        if p.std() >= 12:
            inside = float(np.corrcoef(p, q)[0, 1]) if q.std() >= 3 else 0.
            if inside < .8:
                return None
            if solid.sum() < 80:
                inside = 0.         # too small a pattern to stand alone
    n = max(6, round(max(w, h) / 8))
    tw, tm = [cv2.blur(v, (n, n), borderType=cv2.BORDER_CONSTANT) for v in (want, miss)]
    heavy = tw > max(1.5, .35 * float(tw.max()))
    tile = float((1. - tm[heavy] / tw[heavy]).min()) if heavy.any() else 0.
    contrast = float(want.sum() / max(1., (A * part).sum()))
    own_color = cv2.blur(P, (7, 7)) / np.maximum(cv2.blur(A, (7, 7)), .02)[..., None]
    swapped = least == MIN_SEEN and _swapped(patch - back - gain * adds, np.abs(patch - own_color), A, contrast)
    # How much of the outline can be seen at all: a white shape fits anywhere
    # inside a white area; only its outline says that it is there.
    edge = (A > .3) & (cv2.dilate((A < .1).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    level = np.abs(gain * adds).mean(2)[edge] / A[edge]
    outline = float((level > max(6., .25 * contrast)).mean()) if edge.any() else 1.
    return dict(score=1. - float(miss.sum() / max(1e-6, want.sum())), contrast=contrast,
                tile=tile, gain=gain, outline=outline, inside=inside,
                swapped=swapped)


def _swapped(rest, off, A, contrast):
    """Nearly every pixel is what the picture must look like here, yet one
    place is clearly something else: the same drawing with one letter or digit
    changed ('Page 8' for 'Page 3'). What a JPEG, blur or a size change does
    touches all strokes at once. Like recognition_text.other_glyph, with the
    background known; only told on a plain background (a photo behind it is
    never known exactly)."""
    rest = np.abs(rest).mean(2)
    ink, clear = A > .3, A < .05
    if not ink.any() or not clear.any() or contrast < 50:
        return False        # (a page almost of the picture's color: its own lines look like ink)
    if (rest[ink] <= max(1.5, .06 * contrast)).mean() < .45 or np.percentile(rest[clear], 85) > max(3., .05 * contrast):
        return False
    strong = rest > .5 * contrast
    # Where the picture is clear, only more of its own color is another letter;
    # anything else there is the page (a line, a panel edge behind it).
    strong[clear] &= (off.mean(2)[clear] < .35 * contrast)
    strong = strong.astype(np.uint8)
    strong[A.shape[0]-5:], strong[:5], strong[:, :5], strong[:, A.shape[1]-5:] = 0, 0, 0, 0
    if not strong.any():
        return False
    # A letter is part of the drawing: what touches neither it nor its
    # neighbourhood is the page (a line or an icon behind the clear part).
    near = cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    count, parts, stats, _ = cv2.connectedComponentsWithStats(strong, connectivity=8)
    return any(stats[k, cv2.CC_STAT_AREA] >= 2 and near[parts == k].any() for k in range(1, count))


def _accepts(found, threshold):
    """The registered threshold (.9 by default) with the room soft edges and
    rescaling need; a picture that hardly shows must fit better."""
    if found is None or found['swapped'] or found['contrast'] < MIN_CONTRAST * .75 or found['tile'] < TILE_SCORE:
        return False
    if found['outline'] < OUTLINE and found['inside'] < .95:
        return False
    need = max(.6, threshold - .1)
    if found['contrast'] < 25:
        need = max(need, min(.97, threshold + .03))
    return found['score'] >= need


def _snap(full, model, x, y, w, h, reach):
    """The exact pixel near a peak: the fit map again, on a few pixels."""
    l, t = max(0, x - reach), max(0, y - reach)
    area = full[t:min(full.shape[0], y + h + reach), l:min(full.shape[1], x + w + reach)]
    if area.shape[0] < h or area.shape[1] < w:
        return x, y
    scores = fit_map(cv2.cvtColor(np.ascontiguousarray(area), cv2.COLOR_RGB2GRAY).astype(np.float32),
                     *variant(model, w, h))
    if scores is None:
        return x, y
    _, _, _, (dx, dy) = cv2.minMaxLoc(scores)
    return l + dx, t + dy


def _solid_places(view, own, a, limit=40):
    """Places whose colors are the picture's where it is (nearly) solid, best
    first: what a busy photo behind it cannot change. Every pixel counts by its
    opacity, so thin strokes take part; full size, three colors (slow)."""
    w = a ** 4
    total = float(w.sum())
    if total < MIN_SEEN:
        return []
    h, width = a.shape
    rest = 0.
    for k in range(3):
        channel = view[..., k].astype(np.float32)
        ink = w * own[..., k] / np.maximum(a, .05)
        rest = rest + cv2.matchTemplate(channel * channel, w, cv2.TM_CCORR) \
            - 2. * cv2.matchTemplate(channel, ink.astype(np.float32), cv2.TM_CCORR) \
            + float((ink * ink / np.maximum(w, 1e-9)).sum())
    rest /= 3. * total
    out = []
    for _ in range(limit):
        low, _, (px, py), _ = cv2.minMaxLoc(rest)
        if low > 45. * 45.:
            break
        rest[max(0, py-h//4):py+h//4+1, max(0, px-width//4):px+width//4+1] = np.inf
        out.append((px, py))
    return out


def search(full, model, regions, origin, scales, threshold, offset, *, point, check=None, color=True,
           quick=False, cache=None, refused=None):
    """[match] at every given size. full: RGB of the captured screen.
    refused: list that gets the boxes showing the same drawing with another
    letter (no other comparison may accept those places)."""
    check = check or (lambda: None)
    cache = {} if cache is None else cache
    found = []
    for n, region in enumerate(regions):
        rx, ry, rw, rh = region['rect']
        l, t = rx - origin[0], ry - origin[1]
        view = full[t:t+rh, l:l+rw]
        for scale in scales(region):
            w, h = max(4, round(model.width * scale)), max(4, round(model.height * scale))
            if w > view.shape[1] or h > view.shape[0] or min(w, h) < 8:
                continue
            own, a = variant(model, w, h)
            if a.sum() < MIN_SEEN:
                continue
            check()
            side = min(w, h)
            f = 1 if side < (24 if quick else 40) else 2 if side < 96 else 4
            key = ('matte', id(full), rx, ry, rw, rh, f)
            if key not in cache:
                small = view if f == 1 else cv2.resize(view, (view.shape[1] // f, view.shape[0] // f),
                                                       interpolation=cv2.INTER_AREA)
                small = np.ascontiguousarray(small)
                gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)
                cache[key] = full, small, gray, cv2.integral2(gray, sdepth=cv2.CV_64F, sqdepth=cv2.CV_64F)[:2]
            _, small, gray, sums = cache[key]
            small_own, small_a = variant(model, w // f, h // f)
            sx, sy = max(2, w // (4 * f)), max(2, h // (4 * f))
            places = []
            for scores, count in ((plain_map(gray, small_own, small_a, sums), 5 if quick else 15),
                                  (fit_map(gray, small_own, small_a), 2 if quick else 20)):
                if scores is None:
                    continue
                for rank in range(count):
                    _, value, _, (px, py) = cv2.minMaxLoc(scores)
                    if value < (.12 if rank > 3 else .05):
                        break
                    scores[max(0, py-sy):py+sy+1, max(0, px-sx):px+sx+1] = 0
                    if any(abs(px * f - qx) <= f and abs(py * f - qy) <= f for qx, qy in places):
                        continue
                    if f > 1 and rank > 1 and value < .6:
                        # A first look at the small size: most places of a
                        # busy screen show nothing of the picture at all.
                        # (Never for the best ones: thin strokes lying between
                        # two small pixels judge low there.)
                        look = judge(small, model, px, py, w // f, h // f, color, least=MIN_SEEN / (f * f))
                        if look is None or look['score'] < .35:
                            continue
                    places.append((px * f, py * f))
            exact = [_snap(full, model, l + px, t + py, w, h, max(3, f + 1)) for px, py in places]
            if not quick:
                check()
                exact += [(l + px, t + py) for px, py in _solid_places(view, own, a)]
            for x, y in exact:
                if any(m['at'] == (x, y, w, h) for m in found):
                    continue
                best = judge(full, model, x, y, w, h, color)
                if refused is not None and best is not None and best['swapped'] and best['score'] >= .6:
                    refused.append((x - l + rx, y - t + ry, w, h))
                if not _accepts(best, threshold):
                    continue
                box = (x - l + rx, y - t + ry, w, h)
                near = [m for m in found if abs(box[0] - m['box'][0]) < max(w, m['box'][2]) // 2
                        and abs(box[1] - m['box'][1]) < max(h, m['box'][3]) // 2]
                if any(m['score'] >= best['score'] for m in near):
                    continue
                found = [m for m in found if m not in near]
                found.append(dict(score=best['score'], box=box, at=(x, y, w, h), region=n, scale=scale, method='matte',
                                  point=point(box, offset), monitor=region.get('device')))
            if any(m['region'] == n and m['score'] > .97 for m in found):
                break                       # its exact size: no other size fits better
    for m in found:
        m.pop('at')
        m.pop('region')
    return found


def again(full, model, box, threshold, radius, color=True):
    """(score, box) of the picture near its last place, at its last size."""
    x, y, w, h = box
    a, b = _snap(full, model, x, y, w, h, radius)
    for p in dict.fromkeys(((a, b), (x, y))):
        best = judge(full, model, *p, w, h, color)
        if _accepts(best, threshold):
            return best['score'], (*p, w, h)
    return None


def nothing_there(full, model, box, color=True):
    """A masked match (kept pixels only) that the picture does not explain at
    all: a soft drawing half its size on empty page (2026-12-20: -.27; 120
    true ones under blur, JPEG, brightness, rotation, cover: .49 and more)."""
    found = judge(full, model, *box, color)
    return found is None or found['score'] < .2


def another_color(full, model, box):
    """The drawing is here, in another color: strokes are a small part of the
    box, so a check of the whole box's color misses it (a gray ring for a red
    one, 2026-12-19)."""
    x, y, w, h = box
    own, plain = judge(full, model, x, y, w, h, True), judge(full, model, x, y, w, h, False)
    if own is None or plain is None or own['score'] >= .6 or plain['score'] - own['score'] <= .2:
        return False
    # The strokes' own hue: JPEG and blur wash it out (true ones up to 45 off,
    # a gray ring for a red one 100).
    ink, alpha = variant(model, w, h)
    solid = alpha > .8
    if not solid.any():
        return False
    hues = [v - v.mean(axis=1, keepdims=True) for v in (ink[solid] / alpha[solid][:, None],
                                                        full[y:y+h, x:x+w][solid].astype(np.float32))]
    return float(np.abs(hues[0].mean(axis=0) - hues[1].mean(axis=0)).max()) > 60


def fits_better_registered(full, model, box, color=True):
    """The flattened copy matched here at another size, yet at its registered
    size the picture itself explains this place better, without being
    accepted: a drawing of that size that is another one ('0K' for 'OK'
    matched at 80 %). A picture really shown at another size does not. Only
    told for a clearly other size: a blurred or turned true one is found a few
    percent off."""
    x, y, w, h = box
    mw, mh = model.width, model.height
    if abs(w - mw) <= .15 * mw and abs(h - mh) <= .15 * mh:
        return False

    def best(bw, bh):
        bx, by = round(x + (w - bw) / 2), round(y + (h - bh) / 2)
        a, b = _snap(full, model, max(0, bx), max(0, by), bw, bh, 8 + abs(mw - w) // 2)
        found = judge(full, model, a, b, bw, bh, color)
        return found['score'] if found else 0.
    own = best(mw, mh)
    return own >= .5 and own > best(w, h)
