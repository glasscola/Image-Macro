"""Mouse path cards (next update, F4).

A recorded mouse path is a 'record' step whose events are only 'move'
events. What is moved without a click, key or wheel turn is one path (12-24:
before, a pause of 0.5 s or a glance over this program's own window cut it):
- a pause stays in the path as its next point's delay; only MAX_PATH_POINTS
  ends a card (the events list is stored as is);
- merge(), split() and the preview work on the stored events and never
  change a coordinate, an order or a delay: only the preview is simplified;
- a path never absorbs a click, a wheel turn, a key or a drag: those keep
  their own cards and order.
"""
import math
import re

MAX_PATH_POINTS = 20000
SPEED_RANGE = (.1, 10.)
NAME = '마우스 경로'
TIMED = re.compile(NAME + r' · \d+\.\d\d초')


def is_path(step):
    events = step.get('events') or []
    return step.get('kind') == 'record' and bool(events) and all(e.get('type') == 'move' for e in events)


def points(step):
    return [(e['x'], e['y']) for e in step['events'] if e.get('type') == 'move']


def duration(events):
    return sum(e.get('delay', 0) for e in events[1:])


def summary(step):
    """dict(start, end, points, seconds, direction text) of a path card."""
    pts = points(step)
    if not pts:
        return None
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    if abs(dx) < 3 and abs(dy) < 3:
        direction = '제자리로 돌아옴' if len(pts) > 2 else '이동 없음'
    else:
        angle = math.degrees(math.atan2(-dy, dx)) % 360
        names = ['오른쪽', '오른쪽 위', '위', '왼쪽 위', '왼쪽', '왼쪽 아래', '아래', '오른쪽 아래']
        direction = names[int((angle + 22.5) // 45) % 8] + ' 방향'
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    return dict(start=pts[0], end=pts[-1], points=len(pts), seconds=round(duration(step['events']), 2),
                direction=direction, length=round(length))


def simplify(pts, limit=120):
    """At most `limit` points for drawing (every n-th point, ends kept)."""
    if len(pts) <= limit:
        return list(pts)
    step = (len(pts) - 1) / (limit - 1)
    return [pts[round(i * step)] for i in range(limit)]


def preview(step, size=(96, 64), pad=6):
    """A small picture of the path: line, green start dot, red end dot and an
    arrowhead. Shape kept (same scale on both axes). PIL image or None."""
    from PIL import Image, ImageDraw
    pts = points(step)
    if len(pts) < 1:
        return None
    w, h = size
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    left, top = min(xs), min(ys)
    span = max(max(xs) - left, max(ys) - top, 1)
    k = min((w - 2 * pad) / span, (h - 2 * pad) / span)
    ox = (w - (max(xs) - left) * k) / 2
    oy = (h - (max(ys) - top) * k) / 2
    drawn = [(ox + (x - left) * k, oy + (y - top) * k) for x, y in simplify(pts)]
    im = Image.new('RGB', size, (248, 250, 253))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w - 1, h - 1), outline=(214, 220, 230))
    if len(drawn) > 1:
        d.line(drawn, fill=(36, 78, 208), width=2, joint='curve')
        (ax, ay), (bx, by) = drawn[-2], drawn[-1]
        angle = math.atan2(by - ay, bx - ax)
        for turn in (2.6, -2.6):
            d.line([(bx, by), (bx + 7 * math.cos(angle + turn), by + 7 * math.sin(angle + turn))],
                   fill=(36, 78, 208), width=2)
    sx, sy = drawn[0]
    ex, ey = drawn[-1]
    d.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), fill=(22, 150, 80))
    d.ellipse((ex - 3, ey - 3, ex + 3, ey + 3), fill=(200, 40, 50))
    return im


def mergeable(steps):
    return len(steps) >= 2 and all(is_path(s) for s in steps)


def merge(steps):
    """One path card from consecutive path cards: events concatenated in
    order, every delay kept (the first event of the next card keeps the
    pause that separated the cards)."""
    if not mergeable(steps):
        raise ValueError('마우스 이동 단계만 2개 이상 합칠 수 있어요.')
    events = []
    speed = speed_of(steps[0])
    for n, s in enumerate(steps):
        part = [dict(e) for e in s['events']]
        if n:
            # The merged card plays at the first card's speed: the times of
            # the next cards are stored so that they last as long as before,
            # and the wait in front of a card becomes its first event's delay.
            factor = speed / speed_of(s)
            for e in part:
                e['delay'] = e.get('delay', 0) * factor
            part[0]['delay'] += s.get('before', 0) * speed
        events.extend(part)
    if len(events) > MAX_PATH_POINTS:
        raise ValueError(f'경로 점이 너무 많아요 (최대 {MAX_PATH_POINTS:,}개).')
    merged = dict(steps[0], events=events)
    merged['name'] = NAME
    merged['path_parts'] = sum(s.get('path_parts', 1) for s in steps)
    return merged


def shown_name(name):
    """A path's own name without its time, which stands beside it in the list
    (names made before 12-24 had it; a name the user gave is never touched)."""
    return NAME if TIMED.fullmatch(name) else name


def split(step, index):
    """Two path cards: events[:index] and events[index:]."""
    if not is_path(step):
        raise ValueError('마우스 이동 단계만 나눌 수 있어요.')
    events = step['events']
    if not 1 <= index < len(events):
        raise ValueError('나눌 위치는 경로의 처음과 끝 사이여야 해요.')
    a = dict(step, events=[dict(e) for e in events[:index]])
    b = dict(step, events=[dict(e) for e in events[index:]], before=0)   # the wait in front stays with the first
    a['name'] = b['name'] = NAME
    a.pop('path_parts', None)
    b.pop('path_parts', None)
    return a, b


def nearest_index(step, fraction):
    """Event index at a fraction (0-1) of the path's time."""
    events = step['events']
    total = duration(events)
    if total <= 0:
        return max(1, min(len(events) - 1, round(fraction * len(events))))
    goal, elapsed = fraction * total, 0.
    for i, e in enumerate(events[1:], 1):
        elapsed += e.get('delay', 0)
        if elapsed >= goal:
            return max(1, min(len(events) - 1, i))
    return len(events) - 1


def speed_of(step):
    v = step.get('speed', 1.)
    return v if isinstance(v, (int, float)) and SPEED_RANGE[0] <= v <= SPEED_RANGE[1] else 1.
