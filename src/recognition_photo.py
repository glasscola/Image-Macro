"""Feature stage for photos and other detailed images (v67).

Template matching compares pixels at a size and angle: a photo shown at half
size, turned by a few degrees, or partly covered by another window is missed.
For detailed images (enough distinctive points) this stage matches SIFT
features and checks the geometry:

  1. features of the registered image (computed once per image, at 2x for
     small images; inside the mask when there is one)
  2. features of the screen, computed ONCE per screen read and shared by every
     target searched on it (method C: one extraction, many templates)
  3. ratio-tested matches -> RANSAC homography
  4. G, the position check (none of it optional): enough inliers (>= 12 and
     >= 30 % of the matches), a convex quadrilateral, scale .3 - 3.5, turned
     at most 30 degrees, opposite sides alike (no strong perspective), and
     the screen warped back onto the template must agree with it pixel by
     pixel on >= 60 % of the compared area (covered parts may disagree), with
     the same colors (Lab chroma)
  5. a second, separate place that passes the same checks -> hold (ambiguous)

Images without enough features (plain buttons, short labels, icons) never
come here: the existing pixel stages handle them.
"""
import math
import threading
import cv2
import numpy as np

from another_state import another_state
from other_sign import exchanged
from another_thing import MORE, drawn_agrees, drawn_inside, middle_differs, other_color, other_shape, stroke_more

MIN_FEATURES = 40       # template keypoints needed to use this stage
RATIO = .75
MIN_INLIERS = 12
MIN_INLIER_SHARE = .30
AGREE = .60
MAX_ANGLE = 30.
SCALES = (.3, 3.5)
SCREEN_FEATURES = 12000


def _detector(n=0):
    return cv2.SIFT_create(nfeatures=n)


def model_features(model):
    """(points (N,2) in template pixels, descriptors) or None when too few."""
    cached = model.__dict__.get('_photo_features', False)
    if cached is not False:
        return cached
    if model.flat or min(model.width, model.height) < 24:
        model.__dict__['_photo_features'] = None
        return None
    gray = model.gray
    f = 2. if max(gray.shape) < 160 else 1.
    big = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC) if f != 1 else gray
    mask = None
    if getattr(model, 'mask', None) is not None:
        mask = cv2.resize(model.mask, (big.shape[1], big.shape[0]), interpolation=cv2.INTER_NEAREST)
    kp, des = _detector(1500).detectAndCompute(big, mask)
    if des is None or len(kp) < MIN_FEATURES:
        out = None
    else:
        out = (np.float32([[k.pt[0]/f, k.pt[1]/f] for k in kp]), des)
    model.__dict__['_photo_features'] = out
    return out


def detailed(model):
    return model_features(model) is not None


TILE, TILE_MARGIN, TILE_FEATURES = 640, 48, 1500
KEPT_AREAS = 2          # the search areas (monitors) whose last tiles are kept
_kept, _kept_lock, _runs = [], threading.Lock(), [0]


def screen_features(gray, check=None, *, keep=True):
    """(points (N,2), descriptors) of a screen area: one extraction per screen
    read, shared by every target (the caller caches it per frame, and lets
    one thread in at a time).

    In tiles (12-24): the detector doubles its picture and keeps eleven layers
    of it, 1.86 GB at once for a 3840 x 2160 screen and 140 MB for one tile
    after another, with 99.5 % of the same points. A tile that shows what it
    showed the last time is not computed again (keep=False: nothing is kept)."""
    h, w = gray.shape
    if h*w <= TILE*TILE:                    # the look around a found place: once, as it is
        kp, des = _detector(SCREEN_FEATURES).detectAndCompute(gray, None)
        return (np.zeros((0, 2), np.float32), None) if des is None else (np.float32([k.pt for k in kp]), des)
    with _kept_lock:                        # (taken out: no other thread changes these tiles)
        run, (last, tiles) = _runs[0], _last_time(gray) if keep else (None, {})
    points, found, strength = [], [], []
    most = max(TILE_FEATURES, 2*SCREEN_FEATURES*TILE*TILE//(h*w))       # of a tile: twice its share
    for y in range(0, h, TILE):
        for x in range(0, w, TILE):
            if check:
                check()             # (stopped: these tiles are made again)
            left, top = max(0, x-TILE_MARGIN), max(0, y-TILE_MARGIN)
            part = np.s_[top:min(h, y+TILE+TILE_MARGIN), left:min(w, x+TILE+TILE_MARGIN)]
            if last is None or (y, x) not in tiles or not np.array_equal(last[part], gray[part]):
                tiles[y, x] = _tile_features(np.ascontiguousarray(gray[part]), x-left, y-top, most)
            p, d, s = tiles[y, x]
            points.append(p + np.float32([left, top])); found.append(d); strength.append(s)
    with _kept_lock:
        if keep and run == _runs[0]:                 # (a search that outlived its run keeps nothing: T119)
            _kept.append((gray, tiles))
            del _kept[:-KEPT_AREAS]
    points, found, strength = np.concatenate(points), np.concatenate(found), np.concatenate(strength)
    if len(points) == 0:
        return np.zeros((0, 2), np.float32), None
    if len(points) > SCREEN_FEATURES:
        best = np.argpartition(-strength, SCREEN_FEATURES)[:SCREEN_FEATURES]
        points, found = points[best], found[best]
    return points, found.astype(np.float32)


def _last_time(gray):
    """What was kept of this area: (screen, tiles). Two monitors of one size
    are told apart by what they show (T119: they threw each other's away)."""
    def alike(n):
        return float((_kept[n][0][::16, ::16] == gray[::16, ::16]).mean())
    mine = [n for n, (screen, _) in enumerate(_kept) if screen.shape == gray.shape]
    best = max(mine, key=alike, default=None)
    return (None, {}) if best is None or alike(best) < .2 else _kept.pop(best)


def _tile_features(part, x, y, most):
    """Of the TILE x TILE part from (x, y) on: points, descriptors (whole
    numbers up to 255), strengths."""
    kp, des = _detector(most).detectAndCompute(part, None)
    if des is None:
        return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.uint8), np.zeros(0, np.float32)
    at = np.float32([k.pt for k in kp])
    keep = (at >= (x, y)).all(axis=1) & (at < (x+TILE, y+TILE)).all(axis=1)
    return at[keep], des[keep].astype(np.uint8), np.float32([k.response for k in kp])[keep]


def forget_screens():
    """At the end of a run: nothing of the screens is kept."""
    with _kept_lock:
        _runs[0] += 1
        _kept.clear()


_MATCHER = None


def _matcher():
    global _MATCHER
    if _MATCHER is None:
        _MATCHER = cv2.BFMatcher(cv2.NORM_L2)
    return _MATCHER


def _lab_chroma(rgb):
    return cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2LAB).astype(np.float32)[..., 1:]


def _same_page(a, b, valid, shift, agree, scale):
    """What is drawn is there and the middle is no other. At the size on screen when the file is larger: how blank a part
    is depends on it (a title over a moving page was a page at 772 px and none at the 515 it is shown at, 12-26)."""
    if scale < .9:
        size = max(8, round(b.shape[1] * scale)), max(8, round(b.shape[0] * scale))
        a, b = (cv2.resize(v, size, interpolation=cv2.INTER_AREA) for v in (a, b))
        valid = cv2.resize(np.uint8(valid), size, interpolation=cv2.INTER_NEAREST) > 0
        agree = (np.abs(a - b - shift) < 24) & valid
    return drawn_agrees(a, b, valid, agree) and not middle_differs(valid, agree, b)


def check_geometry(H, inliers, matches, model, pixels, *, color=True):
    """G: the position check. Returns (ok, quad)."""
    w, h = model.width, model.height
    if H is None or inliers < MIN_INLIERS or inliers < MIN_INLIER_SHARE*matches:
        return False, None
    quad = cv2.perspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2), H).reshape(4, 2)
    if not np.all(np.isfinite(quad)) or not cv2.isContourConvex(quad.astype(np.float32).reshape(-1, 1, 2)):
        return False, quad
    scale = math.sqrt(max(cv2.contourArea(quad), 0) / (w*h))
    if not SCALES[0] <= scale <= SCALES[1]:
        return False, quad
    if abs(math.degrees(math.atan2(H[1, 0], H[0, 0]))) > MAX_ANGLE:
        return False, quad
    sides = [float(np.linalg.norm(quad[i]-quad[(i+1) % 4])) for i in range(4)]
    if min(sides[0], sides[2]) < .8*max(sides[0], sides[2]) or min(sides[1], sides[3]) < .8*max(sides[1], sides[3]):
        return False, quad
    try:
        back = cv2.warpPerspective(pixels, np.linalg.inv(H), (w, h), flags=cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
        inside = cv2.warpPerspective(np.full(pixels.shape[:2], 255, np.uint8), np.linalg.inv(H), (w, h)) > 0
    except np.linalg.LinAlgError:
        return False, quad
    valid = inside if getattr(model, 'mask', None) is None else inside & (model.mask > 127)
    if valid.sum() < .5*w*h*(1 if getattr(model, 'mask', None) is None else (model.mask > 127).mean()):
        return False, quad
    a = cv2.GaussianBlur(cv2.cvtColor(back, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 1.)
    b = cv2.GaussianBlur(model.gray.astype(np.float32), (0, 0), 1.)
    shift = float(np.median((a-b)[valid]))           # global brightness may differ
    agree = (np.abs(a-b-shift) < 24) & valid
    if agree.sum() < AGREE*valid.sum() or not _same_page(a, b, valid, shift, agree, scale):
        return False, quad
    if getattr(model, 'mask', None) is not None and (
            other_shape(back, model.pixels, model.mask) or not drawn_inside(a, b, valid) or
            stroke_more(back, model.pixels, valid) >= MORE):
        return False, quad
    if another_state(back, model.pixels, None if getattr(model, 'mask', None) is None else np.uint8(valid)):
        return False, quad
    if exchanged(back, model.pixels, None if getattr(model, 'mask', None) is None else valid, itself=abs(scale-1) <= .02):
        return False, quad
    if color:
        ca, cb = _lab_chroma(back)[agree], _lab_chroma(model.pixels)[agree]
        if len(ca) >= 16 and float(np.abs(ca.mean(0)-cb.mean(0)).max()) > 11 and float(np.abs(ca-cb).mean()) > 11:
            return False, quad
        if other_color(back, model.pixels, getattr(model, 'mask', None)):
            return False, quad
    return True, quad


DOUBTED = 3             # so many places that look like the picture are asked; more of them: the precise search


def locate_at(pixels, boxes, model, offset, *, color=True, check=None):
    """locate, only around these boxes (12-25): the picture's place is known,
    but its pixels are not all the same (a waiting window whose dots go round,
    there for .4 s; the whole screen takes 1 s). The same checks and limits."""
    if not boxes or len(boxes) > DOUBTED or not detailed(model):
        return 'not_found', None, 0
    found, refused = [], model.__dict__.setdefault('_doubted', {})
    for x, y, w, h in boxes:
        edge = max(16, min(w, h) // 8)
        left, top = max(0, x-edge), max(0, y-edge)
        area = np.ascontiguousarray(pixels[top:y+h+edge, left:x+w+edge])
        last = refused.get((left, top))
        if last is not None and np.array_equal(last, area):
            continue                        # as it was when it was refused
        screen = screen_features(cv2.cvtColor(area, cv2.COLOR_RGB2GRAY), check, keep=False)
        status, best, second = locate(area, screen, model, offset, color=color)
        if status == 'not_found':
            if len(refused) >= DOUBTED:
                refused.clear()
            refused[left, top] = area.copy()
            continue
        a, b, c, d = best['box']
        found.append(dict(best, box=(a+left, b+top, c, d), point=(best['point'][0]+left, best['point'][1]+top)))
        if status == 'ambiguous':
            return status, found[-1], second
    if len(found) > 1:
        return 'ambiguous', found[0], found[1]['inliers']
    return ('found', found[0], 0) if found else ('not_found', None, 0)


def locate(pixels, screen, model, offset, *, color=True):
    """Search one screen area. pixels: RGB of the area; screen: its
    (points, descriptors). Returns (status, result dict or None, second)."""
    feats = model_features(model)
    pts, des = screen
    if feats is None or des is None or len(pts) < MIN_INLIERS:
        return 'not_found', None, 0
    tpts, tdes = feats
    pairs = _matcher().knnMatch(tdes, des, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < RATIO*p[1].distance]
    if len(good) < MIN_INLIERS:
        return 'not_found', None, 0
    src = np.float32([tpts[g.queryIdx] for g in good])
    dst = np.float32([pts[g.trainIdx] for g in good])
    found = []
    remaining = np.arange(len(good))
    for _ in range(2):                    # the best place, then a possible second one
        if len(remaining) < MIN_INLIERS:
            break
        H, inl = cv2.findHomography(src[remaining], dst[remaining], cv2.RANSAC, 4.0, maxIters=2000, confidence=.995)
        if H is None:
            break
        inl = inl.ravel().astype(bool)
        ok, quad = check_geometry(H, int(inl.sum()), len(remaining), model, pixels, color=color)
        if ok:
            found.append((int(inl.sum()), H, quad))
        remaining = remaining[~inl]
        if not ok and not found:
            break
    if not found:
        return 'not_found', None, 0
    inliers, H, quad = found[0]
    x0, y0 = np.floor(quad.min(0)).astype(int)
    x1, y1 = np.ceil(quad.max(0)).astype(int)
    px, py = cv2.perspectiveTransform(np.float32([[[model.width*offset[0], model.height*offset[1]]]]), H)[0, 0]
    scale = math.sqrt(max(cv2.contourArea(quad), 1)/(model.width*model.height))
    result = dict(score=min(1., .9 + inliers/1000), box=(int(x0), int(y0), int(x1-x0), int(y1-y0)),
                  point=(int(round(px)), int(round(py))), scale=round(scale, 4), method='feature',
                  angle=round(math.degrees(math.atan2(H[1, 0], H[0, 0])), 1), inliers=inliers)
    if len(found) > 1:
        other = found[1][2].mean(0)
        if np.linalg.norm(other - quad.mean(0)) > .5*min(x1-x0, y1-y0):
            return 'ambiguous', result, found[1][0]
    return 'found', result, 0
