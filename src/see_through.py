"""Whether the background goes on behind the inside of a hollow shape (12-25).

A plate with a pattern of its own (a label with waves on it) varies as a
background seen through glass does. The difference is at its rim: behind glass
what lies outside goes on inside."""
import cv2
import numpy as np

NEAR, THICK = 6, 40       # so far from an edge colours are taken; the thickest frame looked across
GOES_ON, SEEN = .5, .2    # the background must be alike that far apart to tell; less alike than SEEN inside: it stops


def _alike(a, b, at):
    """Correlation along the rim, without what is only a slope over the whole shape."""
    x = np.c_[np.ones(len(at)), at / 100, (at / 100) ** 2]
    a, b = (v - x @ np.linalg.lstsq(x, v, rcond=None)[0] for v in (a, b))
    return float((a * b).sum() / np.sqrt(max(1e-6, float((a * a).sum() * (b * b).sum()))))


def stops(seen, hole, keep):
    """True when the background surely ends at the frame around this hole.
    seen: RGB of the screen there; hole, keep: bool, of the same size."""
    solid = (hole | keep).astype(np.uint8)
    labels = cv2.connectedComponents(solid)[1]
    shape, _ = cv2.findContours((labels == labels[hole][0]).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    shape = max(shape, key=len)
    solid = cv2.drawContours(np.zeros_like(solid), [shape], -1, 1, -1)
    rim = shape[:, 0].astype(np.float32)
    if len(rim) < 40:
        return False
    rim = rim[::max(1, len(rim) // 240)]
    deep = cv2.distanceTransform(np.pad(solid, 1), cv2.DIST_L2, 5)[1:-1, 1:-1] - cv2.distanceTransform(1 - solid, cv2.DIST_L2, 5)
    deep = cv2.GaussianBlur(deep, (0, 0), 2)
    x, y = rim.astype(int).T
    inward = np.stack([cv2.Sobel(deep, cv2.CV_32F, 1, 0)[y, x], cv2.Sobel(deep, cv2.CV_32F, 0, 1)[y, x]], axis=1)
    inward /= np.maximum(1e-3, np.linalg.norm(inward, axis=1))[:, None]
    h, w = hole.shape

    def places(steps):
        q = np.rint(rim + inward * steps[:, None]).astype(int)
        inside = ((q >= 2) & (q < (w - 2, h - 2))).all(axis=1)
        q = np.clip(q, 0, (w - 1, h - 1))
        return (q[:, 1], q[:, 0]), inside
    thick = np.full(len(rim), -1.)
    for k in range(1, THICK):
        q, ok = places(np.full(len(rim), float(k)))
        thick[(thick < 0) & ok & hole[q]] = k
    (a, in_a), (b, in_b), (c, in_c) = places(thick + NEAR), places(np.full(len(rim), -float(NEAR))), places(-(thick + 3 * NEAR))
    solid = solid > 0
    pairs = (thick > 0) & in_a & in_b & hole[a] & ~solid[b]
    beyond = pairs & in_c & ~solid[c]
    if min(pairs.sum(), beyond.sum()) < 30:
        return False
    soft = cv2.blur(np.ascontiguousarray(seen), (5, 5)).astype(np.float32)
    a, b, c = soft[a], soft[b], soft[c]
    return _alike(c[beyond], b[beyond], rim[beyond]) >= GOES_ON and _alike(a[pairs], b[pairs], rim[pairs]) < SEEN
