"""P0-01: where a project may look and send input (its run scope).

project['run_scope'] is None (no limit, as before 2026-12-21) or one of
  {'kind': 'monitor', 'monitor': '\\\\.\\DISPLAY1'}
  {'kind': 'window',  'window': {'title':…, 'cls':…, 'exe':…}}
  {'kind': 'rect',    'roi': [x, y, w, h]}
A step's own search scope can only narrow it (the intersection is searched).
Every input's final point (each click, the start, every middle point and the
end of a drag, each recorded point, the pointer under a scroll) must lie
inside; keys need the foreground window inside it. When the monitor or the
window is gone, or nothing of the step's scope is left inside the limit,
nothing is widened to the whole screen and nothing is moved onto the edge:
the run stops with OutOfScope and says why. The user's own mouse is never
confined.
"""
from automation_errors import OutOfScope

KINDS = ('monitor', 'window', 'rect')


def validate(scope):
    if scope is None:
        return
    if not isinstance(scope, dict) or scope.get('kind') not in KINDS:
        raise ValueError('움직일 곳 설정 오류')
    if scope['kind'] == 'monitor' and (not isinstance(scope.get('monitor'), str) or not scope['monitor']
                                       or len(scope['monitor']) > 64):
        raise ValueError('움직일 곳 모니터 오류')
    if scope['kind'] == 'window':
        window = scope.get('window')
        if not isinstance(window, dict) or not all(isinstance(window.get(k, ''), str) for k in ('title', 'cls', 'exe')):
            raise ValueError('움직일 곳 창 오류')
    if scope['kind'] == 'rect':
        roi = scope.get('roi')
        if (not isinstance(roi, list) or len(roi) != 4 or not all(isinstance(v, int) for v in roi)
                or roi[2] < 8 or roi[3] < 8 or max(abs(v) for v in roi) > 100000):
            raise ValueError('움직일 곳 영역 오류')


def label(scope):
    from search_scope import monitor_name
    if scope is None:
        return '제한 없음'
    if scope['kind'] == 'monitor':
        return monitor_name(scope['monitor']) + ' 안'
    if scope['kind'] == 'window':
        return '고른 창 안'
    return '그린 곳 안'


def allowed(scope, displays, find_rect):
    """The rectangle the run may use now, or None without a limit.
    Raises OutOfScope when the monitor or the window is gone."""
    if scope is None:
        return None
    if scope['kind'] == 'rect':
        return tuple(scope['roi'])
    if scope['kind'] == 'monitor':
        m = next((m for m in displays if m['device'] == scope['monitor']), None)
        if m is None:
            from search_scope import monitor_name
            raise OutOfScope(f'{monitor_name(scope["monitor"])}이 없어 멈춤 · 움직일 곳을 다시 고르세요')
        return tuple(m['rect'])
    rect = find_rect(scope['window']) if find_rect is not None else None
    if rect is None:
        raise OutOfScope('움직일 곳의 창이 없거나 최소화되어 멈춤')
    return tuple(rect)


def inside(rect, x, y):
    if rect is None:
        return True
    a, b, c, d = rect
    return a <= x < a + c and b <= y < b + d


def narrow(search, limit):
    """The search rectangle inside the limit (None = every monitor)."""
    if limit is None:
        return search
    if search is None:
        return tuple(limit)
    x = max(search[0], limit[0])
    y = max(search[1], limit[1])
    r = min(search[0] + search[2], limit[0] + limit[2])
    b = min(search[1] + search[3], limit[1] + limit[3])
    if r - x < 2 or b - y < 2:
        raise OutOfScope('찾을 범위가 움직일 곳 밖에 있어 멈춤')
    return (x, y, r - x, b - y)


def points_of(kind, args, pointer=None):
    """Every screen point an input will touch, before it is sent."""
    if kind in ('click', 'configured_click'):
        return [(args[0], args[1])]
    if kind == 'drag':
        x, y, x2, y2 = args[:4]
        return [(round(x + (x2 - x) * i / 60), round(y + (y2 - y) * i / 60)) for i in range(61)]
    if kind == 'scroll':
        return [pointer] if pointer is not None else []
    if kind == 'event':
        e = args[0]
        if 'x' in e and 'y' in e and not e.get('anchor'):
            return [(e['x'], e['y'])]
        if e.get('type') == 'scroll' and pointer is not None:
            return [pointer]
    return []


def check_points(limit, points, what='입력'):
    for x, y in points:
        if not inside(limit, x, y):
            raise OutOfScope(f'{what} 위치가 움직일 곳 밖이라 멈춤 · ({x}, {y})')


def foreground_center():
    """Centre of the foreground window (physical pixels), or None."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.windll.user32
    hwnd = user.GetForegroundWindow()
    if not hwnd:
        return None
    r = wintypes.RECT()
    if not user.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return ((r.left + r.right) // 2, (r.top + r.bottom) // 2)


KEY_KINDS = ('key', 'hold', 'text')


def is_key(kind, args):
    return kind in KEY_KINDS or (kind == 'event' and args and args[0].get('type') == 'key')
