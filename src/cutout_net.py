"""The learned part of 배경 지우기: which pixels belong to the thing in the
dragged box. A small network of our own, trained only on pictures made from
grade A sources (docs/licenses/MODEL_HISTORY.md, research/cutout), run by the
OpenCV that is in the program anyway. Nothing leaves the PC."""
import cv2
import numpy as np

import small_nets

SIZE = 320                  # the longest side the network works at
GROW = 4.                   # a small picture is enlarged by at most this


def prepare(area, box, size=SIZE):
    """(6 x H x W floats, scale): the area with the dragged box in it, at the
    network's size, filled up to a multiple of 32."""
    h, w = area.shape[:2]
    k = min(GROW, size / max(h, w))
    nh, nw = max(1, round(h * k)), max(1, round(w * k))
    how = cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR
    small = cv2.resize(area, (nw, nh), interpolation=how)
    H, W = -(-nh // 32) * 32, -(-nw // 32) * 32
    out = np.zeros((6, H, W), np.float32)
    out[:3, :nh, :nw] = small.transpose(2, 0, 1) / 127.5 - 1.
    out[3] = -1.
    out[3, :nh, :nw] = 0.
    x, y, bw, bh = (round(v * k) for v in box)
    out[3, y:min(nh, y + bh), x:min(nw, x + bw)] = 1.
    out[4:, :nh, :nw] = unlike(small, (x, y, bw, bh))
    return out, k


def unlike(small, box):
    """(2 x h x w, 0..1) how far each pixel's colour is from every colour the
    background around the box has: as it is, and as the mean of a small patch
    (a pattern). A hole that shows the background is near 0 in both."""
    h, w = small.shape[:2]
    x, y, bw, bh = box
    around = np.ones((h, w), bool)
    around[y:y + bh, x:x + bw] = False
    if around.sum() < .04 * h * w:              # the box is all there is: its own rim
        around[:] = True
        around[y + 2:max(y + 2, y + bh - 2), x + 2:max(x + 2, x + bw - 2)] = False
    out = np.empty((2, h, w), np.float32)
    for n, look in enumerate((small, cv2.blur(small, (9, 9)))):
        key = look >> 3
        key = (key[..., 0].astype(np.int32) << 10) | (key[..., 1].astype(np.int32) << 5) | key[..., 2]
        many = np.bincount(key[around], minlength=32768)
        known = np.flatnonzero(many >= max(2, .0015 * around.sum()))
        if len(known) > 900:
            known = known[np.argsort(-many[known])[:900]]
        have, back = np.unique(key, return_inverse=True)
        split = lambda v: np.stack((v >> 10, (v >> 5) & 31, v & 31), 1).astype(np.float32)
        a, b = split(have), split(known)
        near = (a * a).sum(1)[:, None] + (b * b).sum(1)[None] - 2 * a @ b.T
        out[n] = np.minimum(1, np.sqrt(np.maximum(0, near.min(1))) / 12)[back].reshape(h, w) if len(known) else 1
    return out


def share(area, box):
    """How much each pixel of the box belongs to the thing (0..1 floats, the
    box's own size); None when the network cannot be used."""
    try:
        data, k = prepare(area, box)
        # Looked at twice, the second time in a mirror: single mistakes cancel out.
        got = small_nets.run('cutout.onnx', data[None])[0, 0]
        got = (got + small_nets.run('cutout.onnx', data[None, :, :, ::-1])[0, 0, :, ::-1]) / 2
    except (OSError, cv2.error):
        return None
    x, y, w, h = box
    # Read at the middle of every pixel of the box.
    mx = ((np.arange(w, dtype=np.float32) + x + .5) * k - .5)[None].repeat(h, 0)
    my = ((np.arange(h, dtype=np.float32) + y + .5) * k - .5)[:, None].repeat(w, 1)
    if k < 1:
        got = np.clip(got, -8, 8)
    belongs = cv2.remap(got, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return 1. / (1. + np.exp(-np.clip(belongs, -20, 20)))
