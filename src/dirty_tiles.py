"""Search only the parts of the screen that changed.

A waiting step usually looks at the same screen again and again; only a clock
or a blinking caret changes. When the previous search of the whole area found
nothing, the unchanged tiles cannot contain the target now either, so the next
search covers only the changed tiles, grown by the largest size the target can
take. Anything other than "nothing here" from that partial search is checked
again on the whole area, so a hit is always confirmed the usual way.
"""
import cv2
import numpy as np

TILE = 32
# Results that mean "the target is in none of the searched pixels".
EMPTY_REASONS = {'일치하는 이미지 없음', '빠른 검색 완료 · 새 화면 확인 중',
                 '기본 후보 확인 · 정밀 검색 대기', '정밀 검색 일부 완료 · 마지막 확인 대기',
                 '추가 후보 없음', '원본 크기 검색 완료 · 다른 크기 계속 확인 중'}


def empty(result):
    return (not result.get('found') and result.get('status') in ('not_found', 'incomplete')
            and result.get('reason') in EMPTY_REASONS)


def changed_tiles(old, new, tile=TILE):
    """Boolean tile map of where two equal-sized RGB arrays differ."""
    h, w = new.shape[:2]
    th, tw = -(-h // tile), -(-w // tile)
    a = old.reshape(h, -1)
    b = new.reshape(h, -1)
    rows = np.zeros((th, w * new.shape[2]), bool)
    full = (h // tile) * tile
    if full:
        rows[:h // tile] = (a[:full] != b[:full]).reshape(h // tile, tile, -1).any(axis=1)
    if full < h:
        rows[h // tile] = (a[full:] != b[full:]).any(axis=0)
    cols = rows.reshape(th, w, -1).any(axis=2)
    tiles = np.zeros((th, tw), bool)
    fw = (w // tile) * tile
    if fw:
        tiles[:, :w // tile] = cols[:, :fw].reshape(th, w // tile, tile).any(axis=2)
    if fw < w:
        tiles[:, w // tile] = cols[:, fw:].any(axis=1)
    return tiles


def changed_rects(old, new, margin, *, tile=TILE, limit=.35, parts=8):
    """Rectangles (x, y, w, h) in array coordinates to search again.

    [] when nothing changed, None when too much changed to be worth it."""
    if old is None or old.shape != new.shape:
        return None
    tiles = changed_tiles(old, new, tile)
    if not tiles.any():
        return []
    h, w = new.shape[:2]
    grow = -(-int(margin) // tile)
    mask = tiles.astype(np.uint8)
    if grow:
        mask = cv2.dilate(mask, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
    if mask.mean() > limit:
        return None
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    rects = []
    for x, y, cw, ch, _ in stats[1:count]:
        left, top = x * tile, y * tile
        rects.append((left, top, min(w, (x + cw) * tile) - left, min(h, (y + ch) * tile) - top))
    if len(rects) > parts:
        left = min(r[0] for r in rects); top = min(r[1] for r in rects)
        right = max(r[0] + r[2] for r in rects); bottom = max(r[1] + r[3] for r in rects)
        if (right - left) * (bottom - top) > limit * w * h:
            return None
        rects = [(left, top, right - left, bottom - top)]
    return rects


def regions_for(rects, regions, origin, minimum=4):
    """Monitor regions cut down to the changed rectangles (desktop
    coordinates): one bounding rectangle per monitor, so a cut search never
    has more regions than the full one and runs the same stages."""
    ox, oy = origin
    cut = []
    for region in regions:
        rx, ry, rw, rh = region['rect']
        box = None
        for x, y, w, h in rects:
            x, y = x + ox, y + oy
            left, top = max(x, rx), max(y, ry)
            right, bottom = min(x + w, rx + rw), min(y + h, ry + rh)
            if right - left >= minimum and bottom - top >= minimum:
                box = ((left, top, right, bottom) if box is None else
                       (min(box[0], left), min(box[1], top), max(box[2], right), max(box[3], bottom)))
        if box is not None:
            cut.append(dict(region, rect=(box[0], box[1], box[2] - box[0], box[3] - box[1])))
    return cut


def margin_for(model, scales, source_dpi, regions):
    """Largest on-screen size the target can take, plus room for the stages
    that look a little around a candidate."""
    ratio = max((r.get('dpi', 96) for r in regions), default=96) / (source_dpi or 96)
    # The adaptive stages try up to 2.5 times the expected size.
    biggest = max(max(scales, default=1), 2.6) * max(ratio, 1)
    return int(max(model.width, model.height) * biggest) + 16
