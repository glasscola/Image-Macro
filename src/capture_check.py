"""Check a newly captured image against the screen it was taken from.

Runs the same search the macro uses, on the capture-time screen with the
selected area painted over. Anything it still finds is a place the macro could
click by mistake later.
"""
import numpy as np
from PIL import Image
import gate
from recognition import DEFAULT_SCALES, Model, search_regions


def _cover(frame, rect, origin, template):
    x, y, w, h = rect
    left, top = x-origin[0], y-origin[1]
    pixels = np.asarray(template.convert('RGB'))
    border = np.concatenate((pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]))
    fill = tuple(int(v) for v in np.median(border, axis=0))
    covered = frame.copy()
    covered.paste(Image.new('RGB', (w, h), fill), (left, top))
    return covered


def _within(regions, rect):
    """Regions clipped to a rectangle (all in desktop coordinates)."""
    rx, ry, rw, rh = rect
    out = []
    for region in regions:
        x, y, w, h = region['rect']
        left, top = max(x, rx), max(y, ry)
        right, bottom = min(x+w, rx+rw), min(y+h, ry+rh)
        if right-left >= 4 and bottom-top >= 4:
            out.append(dict(region, rect=(left, top, right-left, bottom-top)))
    return out


def check_capture(frame, origin, regions, selection, template, *, window_rect=None, color=True,
                  mask=None, strict=False):
    """Return dict(plain, elsewhere, in_window, itself).

    plain: the image has almost no pattern to tell positions apart.
    elsewhere: a similar place exists anywhere on the screen.
    in_window: a similar place exists inside window_rect (None if not given).
    itself: the search (with the mask and strict option) finds the selection
    itself on the capture-time screen.
    """
    model = Model(template, mask=mask, strict=strict)
    gray = model.gray
    plain = model.flat or float(gray.std()) < 4
    covered = _cover(frame, selection, origin, template)
    dpi = next((r['dpi'] for r in regions if _within([r], selection)), 96)

    def similar(where):
        if not where:
            return False
        result = search_regions(covered, model, where, origin, DEFAULT_SCALES, dpi, .9, (.5, .5),
                                budget=4, quick=False, fast=True, color=color)
        return result['status'] in ('found', 'ambiguous') or gate.text_held(result)

    elsewhere = similar(regions)
    in_window = None
    if window_rect is not None:
        in_window = similar(_within(regions, window_rect)) if elsewhere else False
    x, y, w, h = selection
    near = _within(regions, (x-max(8, w//2), y-max(8, h//2), w+2*max(8, w//2), h+2*max(8, h//2)))
    itself = False
    if near:
        found = search_regions(frame, model, near, origin, DEFAULT_SCALES, dpi, .9, (.5, .5),
                               budget=4, quick=False, fast=True, color=color)
        if found['found']:
            fx, fy = found['box'][:2]
            itself = abs(fx-x) <= 3 and abs(fy-y) <= 3
    return dict(plain=plain, elsewhere=elsewhere, in_window=in_window, itself=itself)


def advice(result, window_name=''):
    """Short guidance for the confirmation dialog; no internal reasons."""
    if result['plain']:
        return '무늬가 거의 없는 이미지예요. 글자나 테두리가 함께 들어가도록 더 넓게 선택하세요.'
    if result.get('itself') is False:
        return ('지금 화면에서 이 이미지를 다시 찾지 못했어요. 지운 부분을 줄이거나 '
                '‘크기와 색이 똑같을 때만’을 끄거나 다시 선택하세요.')
    if not result['elsewhere']:
        return '이 화면에서 한 곳만 찾았어요.'
    if result['in_window'] is False and window_name:
        return (f'다른 창에 비슷한 곳이 있어요. ‘{window_name}’ 창 안에서만 찾도록 '
                '아래 항목을 켜 두었어요.')
    return ('이 화면에 비슷한 곳이 더 있어요. 추가한 뒤 바로 옆의 글자나 아이콘을 '
            '기준점으로 선택하면 그 옆의 이미지만 찾아요.')
