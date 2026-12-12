"""Registering an anchor: find the target nearest to a selected landmark.

The screen the user selected the landmark on (app.last_selection) is searched
in growing rectangles centred on the landmark, so the closest copy of a
repeated button wins. Runtime search (core.Runner.probe_near_anchor) then
looks only around landmark + offset.
"""
from recognition import DEFAULT_SCALES, search_regions
from recognition_features import Model


def locate_near(selection, target, source_dpi, step, growth=(3, 6, 12, 24)):
    """Desktop point of the target closest to the selected landmark, or None."""
    frame, (ox, oy) = selection['frame'], selection['origin']
    ax, ay, aw, ah = selection['rect']
    cx, cy = ax + aw / 2, ay + ah / 2
    display = next((d for d in selection['displays']
                    if d['rect'][0] <= cx < d['rect'][0] + d['rect'][2]
                    and d['rect'][1] <= cy < d['rect'][1] + d['rect'][3]), None)
    dpi = display['dpi'] if display else 96
    model = Model(target)
    size = max(model.width, model.height, aw, ah)
    band_h = max(ah, model.height) * 1.6 + 8
    band_w = max(aw, model.width) * 1.6 + 8
    shapes = []
    for k in growth:
        span = size * k
        # Same row first, then same column, then around: lists and tables
        # repeat a button per row, so a square would reach the next row.
        shapes += [(span, band_h), (band_w, span), (span, span)]
    for width, height in shapes:
        left, top = max(ox, round(cx - width / 2)), max(oy, round(cy - height / 2))
        right, bottom = min(ox + frame.width, round(cx + width / 2)), min(oy + frame.height, round(cy + height / 2))
        if right - left < model.width // 2 or bottom - top < model.height // 2:
            continue
        crop = frame.crop((left - ox, top - oy, right - ox, bottom - oy))
        region = [dict(rect=(left, top, right - left, bottom - top), dpi=dpi, device='기준점')]
        result = None
        for quick in (True, False):
            result = search_regions(crop, model, region, (left, top), step.get('scales', DEFAULT_SCALES),
                                    source_dpi, step.get('threshold', .9), step.get('offset', (.5, .5)),
                                    budget=8, quick=quick, fast=True, color=step.get('color_match', True))
            if result['status'] in ('found', 'ambiguous'):
                break
        if result['found']:
            x, y, w, h = result['box']
            return x + w / 2, y + h / 2
        if result['status'] == 'ambiguous':
            return None
    return None


def auto_landmark(selection, target, source_dpi, step, limit=400):
    """Pick, without asking, a landmark next to the selected target that tells
    it apart from its look-alikes: the strip just left of it (a row's name),
    then right, above and below. A strip counts only when it is unique on the
    capture screen and leads back to exactly the selected target.
    Returns (image, rect, point) or None."""
    import numpy as np
    frame, (ox, oy) = selection['frame'], selection['origin']
    x, y, w, h = selection['rect']
    gap = 4
    side_w, side_h = min(limit, max(4 * w, 240)), h + 8
    over_h = min(limit, max(h, 28))
    shapes = [(x - gap - side_w, y - 4, side_w, side_h), (x + w + gap, y - 4, side_w, side_h),
              (x - 8, y - gap - over_h, w + 16, over_h), (x - 8, y + h + gap, w + 16, over_h)]
    regions = [dict(rect=tuple(d['rect']), dpi=d['dpi'], device=d['device']) for d in selection['displays']]
    cx, cy = x + w / 2, y + h / 2
    for lx, ly, lw, lh in shapes:
        left, top = max(ox, lx), max(oy, ly)
        right, bottom = min(ox + frame.width, lx + lw), min(oy + frame.height, ly + lh)
        if right - left < 16 or bottom - top < 10:
            continue
        rect = (left, top, right - left, bottom - top)
        crop = frame.crop((left - ox, top - oy, right - ox, bottom - oy))
        if float(np.asarray(crop.convert('L'), np.float32).std()) < 8:
            continue
        found = search_regions(frame, Model(crop), regions, (ox, oy), (1.,), None, .95, (.5, .5),
                               budget=2, quick=True, fast=True)
        if not found['found'] or abs(found['box'][0] - left) > 2 or abs(found['box'][1] - top) > 2:
            continue
        point = locate_near(dict(selection, rect=rect), target, source_dpi, step, growth=(3, 6))
        if point and abs(point[0] - cx) <= 3 and abs(point[1] - cy) <= 3:
            return crop, rect, point
    return None
