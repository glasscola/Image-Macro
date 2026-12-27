"""Where a step looks for its image.

One of four choices, stored on the step:
  all      every monitor (roi None, no monitor)
  monitor  one monitor, kept by its device name ('\\\\.\\DISPLAY2'); its number
           is shown to the user. A missing monitor is waited for (never every monitor).
  window   the remembered window (window_scope True). It is waited for when it is
           gone; a condition (scope_auto True) then looks everywhere instead: a
           closed pop-up is 'not there', not something to wait for (12-27).
  rect     a boundary the user drew (roi). When the step knows its window,
           roi_rel keeps the boundary relative to that window so it follows
           the window when it moves; without the window the absolute roi is used.
No boundary is ever drawn on the screen while running.
"""
import re

SEARCH_KINDS = ('image', 'wait', 'find', 'condition', 'combo')


def monitor_number(device):
    digits = re.findall(r'\d+', device or '')
    return int(digits[-1]) if digits else 0


def monitor_name(device):
    number = monitor_number(device)
    return f'모니터 {number}' if number else '모니터'


def ordered(displays):
    return sorted(displays, key=lambda m: (monitor_number(m['device']) or 99, m['rect'][0], m['rect'][1]))


def monitor_at(displays, x, y):
    for m in displays:
        a, b, c, d = m['rect']
        if a <= x < a+c and b <= y < b+d:
            return m
    return None


def mode(s):
    if s.get('window_scope') and s.get('window'):
        return 'window'
    if s.get('roi') is not None:
        return 'rect'
    if s.get('monitor'):
        return 'monitor'
    return 'all'


def label(s):
    kind = mode(s)
    if kind == 'monitor':
        return monitor_name(s['monitor'])
    if kind == 'window':
        return '창 안'
    if kind == 'rect':
        return '그린 곳'
    return '전체 화면'


def apply(s, kind, *, monitor=None, roi=None, window_rect=None):
    """Change the step's scope. Returns the changed fields."""
    values = dict(roi=None, roi_rel=None, monitor=None, scope_auto=False, window_scope=False)
    if kind == 'monitor':
        values.update(monitor=monitor)
    elif kind == 'window':
        inside = bool(s.get('window'))
        values.update(window_scope=inside, scope_auto=inside and s.get('kind') == 'combo')
    elif kind == 'rect':
        x, y, w, h = roi
        values.update(roi=[int(x), int(y), int(w), int(h)], scope_explicit=True)
        if window_rect is not None:
            wx, wy, ww, wh = window_rect
            if wx <= x+w/2 < wx+ww and wy <= y+h/2 < wy+wh:
                values['roi_rel'] = [int(x-wx), int(y-wy), int(w), int(h)]
    s.update(values)
    return values


def resolve(s, desktop_rect, displays, find_rect=None):
    """(rectangle or None for every monitor, note or None).

    find_rect(spec) returns the window's current unclipped rectangle."""
    from window_scope import clip
    if s.get('roi') is not None:
        rel = s.get('roi_rel')
        if rel and s.get('window') and find_rect is not None:
            base = find_rect(s['window'])
            if base is not None:
                rect = clip((base[0]+rel[0], base[1]+rel[1], rel[2], rel[3]), desktop_rect)
                if rect is not None:
                    return rect, None
        return tuple(s['roi']), None
    device = s.get('monitor')
    if device:
        m = next((m for m in displays if m['device'] == device), None)
        if m is None:
            # P0-01 (2026-12-21): not widened to every monitor any more.
            return MISSING, f'{monitor_name(device)} 없음 · 모니터를 다시 연결하거나 범위를 다시 고르세요'
        return tuple(m['rect']), None
    return None, None


MISSING = 'missing'     # resolve(): the step's monitor is not connected


def contains(rect, box):
    """Is the centre of box inside rect (None = everywhere)?"""
    if rect is None or not box:
        return True
    x, y, w, h = rect
    bx, by, bw, bh = box
    cx, cy = bx+bw/2, by+bh/2
    return x <= cx < x+w and y <= cy < y+h
