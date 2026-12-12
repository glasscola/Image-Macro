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
