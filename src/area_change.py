"""Multi-area change detection (P1-04): a pure condition engine.

The user draws several named rectangles on the screen. Each area keeps a
baseline picture and is compared with the screen on every read. Nothing here
captures the screen or sends input: frames (H x W x 3 uint8 RGB arrays) come
in with the virtual-screen position of their top-left pixel and a monotonic
time, and per-area states plus one group verdict come out.

Area (JSON-safe dict, see normalize_area):
  id, name, rect [x, y, w, h] in virtual-screen pixels,
  kind   'any' anything changed | 'brighter' | 'darker' | 'color' (more of
         area['color']) | 'appear' (one solid new object) | 'motion' (changed
         since the previous read) | 'still' (no change between reads) |
         'back' (changed earlier and now looks like the baseline again),
  sense  'low' | 'normal' | 'high',  ignore [[x, y, w, h], ...] inside the area,
  hold   seconds the result must last before it counts,
  base   which picture is the baseline: 'start' (run start), 'step' (step
         entry), 'previous' (the previous read), 'after_input' (after the last
         input), 'chosen' (set explicitly),
  want   'changed' (must change) | 'unchanged' (must not change) | 'ignore'.

Measurement: the difference is measured on gray pixels. 'diff' is the mean
absolute difference, 'ratio' the share of 8x8 cells whose mean difference is
above the sensitivity threshold. Both skip ignored pixels. A change counts
only when enough of the area changed (ratio), so a mouse cursor or a blinking
caret does not count. Baselines are taken once and never replaced on every
read, so a slow fade is still seen.

States: 'changed' (the kind's condition holds, for at least `hold` seconds),
'unchanged', or 'unknown' (the area is not inside the frame, its baseline is
missing, or everything is ignored). Unknown is never taken as unchanged.

Group verdict (True / False / None = cannot tell yet):
  match  'all' | 'any' | 'atleast' N | 'exactly' N over the want='changed'
         areas; every want='unchanged' area must also be unchanged; 'ignore'
         areas are not counted.
  timing 'now'     all on the same read;
         'within'  each counted area changed at least once in the last
                   `within` seconds (one area changing twice counts once);
         'order'   the areas change one after the other in `order`, the
                   whole series inside `within` seconds;
         'quiet'   no counted area moved for `within` seconds;
         'settled' changed and then stable for `within` seconds.
Firing: update() returns fire=True only when the verdict turns True while
armed. After firing it re-arms only once the verdict has been False (not
None) for REARM seconds without a break. None never fires and never re-arms.
"""
import math

import cv2
import numpy as np

KINDS = ('any', 'brighter', 'darker', 'color', 'appear', 'motion', 'still', 'back')
KIND_NAMES = {'any': '무엇이든 바뀜', 'brighter': '밝아짐', 'darker': '어두워짐',
              'color': '지정한 색이 늘어남', 'appear': '새 물체가 나타남',
              'motion': '움직이는 중', 'still': '멈춰 있음', 'back': '원래대로 돌아옴'}
SENSES = {'low': (24, .25), 'normal': (14, .10), 'high': (8, .03)}   # (cell threshold, ratio needed)
SENSE_NAMES = {'low': '둔감', 'normal': '보통', 'high': '민감'}
BASES = ('start', 'step', 'previous', 'after_input', 'chosen')
BASE_NAMES = {'start': '실행 시작 화면', 'step': '이 단계 시작 화면', 'previous': '직전 화면',
              'after_input': '마지막 입력 직후 화면', 'chosen': '직접 고른 화면'}
WANTS = ('changed', 'unchanged', 'ignore')
WANT_NAMES = {'changed': '바뀌어야 함', 'unchanged': '바뀌면 안 됨', 'ignore': '상관없음'}
MATCHES = ('all', 'any', 'atleast', 'exactly')
MATCH_NAMES = {'all': '모두', 'any': '하나라도', 'atleast': '정한 수 이상', 'exactly': '정한 수만큼만'}
TIMINGS = ('now', 'within', 'order', 'quiet', 'settled')
TIMING_NAMES = {'now': '같은 순간', 'within': '정한 시간 안에', 'order': '순서대로',
                'quiet': '한동안 변화 없음', 'settled': '바뀐 뒤 멈춤'}

CELL = 8             # cell size in pixels
MIN_SIDE = 4         # smallest area side
BRIGHT_STEP = 8.     # gray levels for 'brighter' / 'darker'
COLOR_NEAR = 40.     # RGB distance that still counts as the chosen colour
MAX_HOLD = 3600.
MAX_WITHIN = 3600.
REARM = .3           # seconds of a definite False before firing again
READ_GAP = 2.        # a longer gap between reads proves nothing about the time in between
EPS = 1e-9


# ---------------------------------------------------------------- validation

def _whole(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating)):
        raise ValueError(f'{what} 값은 정수여야 해요')
    if not math.isfinite(float(v)) or float(v) != int(v):
        raise ValueError(f'{what} 값은 정수여야 해요')
    return int(v)


def _number(v, what, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating)):
        raise ValueError(f'{what} 값은 숫자여야 해요')
    v = float(v)
    if not math.isfinite(v) or v < low or v > high:
        raise ValueError(f'{what} 값은 {low:g}~{high:g}초여야 해요')
    return v


def _rect(v, what, min_side):
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        raise ValueError(f'{what}은 [x, y, 너비, 높이] 4개 값이어야 해요')
    x, y, w, h = (_whole(n, what) for n in v)
    if w < min_side or h < min_side:
        raise ValueError(f'{what}의 너비와 높이는 {min_side} 이상이어야 해요')
    return [x, y, w, h]


def _choice(d, key, options, default, what):
    v = d.get(key, default)
    if v is None:
        v = default
    if v not in options:
        raise ValueError(f'알 수 없는 {what}: {v}')
    return v


def normalize_area(d):
    """A clean copy of one area with defaults filled in; ValueError if bad."""
    if not isinstance(d, dict):
        raise ValueError('영역 정보가 올바르지 않아요')
    aid = d.get('id')
    if not isinstance(aid, str) or not aid.strip():
        raise ValueError('영역 id가 비어 있어요')
    name = d.get('name') or aid
    if not isinstance(name, str):
        raise ValueError('영역 이름은 글자여야 해요')
    out = {'id': aid, 'name': name, 'rect': _rect(d.get('rect'), '영역', MIN_SIDE)}
    out['kind'] = _choice(d, 'kind', KINDS, 'any', '변화 종류')
    out['sense'] = _choice(d, 'sense', SENSES, 'normal', '민감도')
    ignore = d.get('ignore') or []
    if not isinstance(ignore, (list, tuple)):
        raise ValueError('제외 영역은 목록이어야 해요')
    out['ignore'] = [_rect(r, '제외 영역', 1) for r in ignore]
    hold = d.get('hold', 0)
    out['hold'] = _number(0 if hold is None else hold, '유지 시간', 0., MAX_HOLD)
    out['base'] = _choice(d, 'base', BASES, 'step', '기준 화면')
    out['want'] = _choice(d, 'want', WANTS, 'changed', '요구 상태')
    if out['kind'] == 'color':
        c = d.get('color')
        if not isinstance(c, (list, tuple)) or len(c) != 3:
            raise ValueError('색 변화에는 [R, G, B] 색이 필요해요')
        c = [_whole(v, '색') for v in c]
        if any(v < 0 or v > 255 for v in c):
            raise ValueError('색 값은 0~255여야 해요')
        out['color'] = c
    return out


# --------------------------------------------------------------- measurement

def _gray(a):
    a = a[..., :3].astype(np.float32)
    return a[..., 0] * .299 + a[..., 1] * .587 + a[..., 2] * .114


def _mask(h, w, ignore):
    m = np.ones((h, w), bool)
    for x, y, iw, ih in ignore:
        x0, y0, x1, y1 = max(0, x), max(0, y), min(w, x + iw), min(h, y + ih)
        if x1 > x0 and y1 > y0:
            m[y0:y1, x0:x1] = False
    return m


def _cells(values, mask):
    """Per 8x8 cell: sum of values over kept pixels and the kept pixel count."""
    h, w = mask.shape
    ch, cw = -(-h // CELL), -(-w // CELL)
    v = np.zeros((ch * CELL, cw * CELL), np.float32)
    m = np.zeros((ch * CELL, cw * CELL), np.float32)
    v[:h, :w] = np.where(mask, values, 0)
    m[:h, :w] = mask
    return (v.reshape(ch, CELL, cw, CELL).sum(axis=(1, 3)),
            m.reshape(ch, CELL, cw, CELL).sum(axis=(1, 3)))


def measure(base_crop, now_crop, area):
    """Compare two same-sized crops of one area.

    Returns valid (False when every pixel is ignored), diff, ratio,
    brightness (now minus base), blob (largest connected changed-cell group
    as a share of the cells; kind 'appear' only), color_gain (kind 'color'
    only), moved (ratio reached the need), same (looks like the base again)
    and changed: the kind's condition on this single comparison ('still'
    means not moved; 'back' means same, the tracker adds 'was changed
    before')."""
    b, n = np.asarray(base_crop), np.asarray(now_crop)
    if b.ndim != 3 or n.ndim != 3 or b.shape[:2] != n.shape[:2]:
        raise ValueError('비교할 두 그림의 크기가 달라요')
    thr, need = SENSES[area.get('sense', 'normal')]
    kind = area.get('kind', 'any')
    h, w = n.shape[:2]
    mask = _mask(h, w, area.get('ignore') or [])
    kept = int(mask.sum())
    out = dict(valid=kept > 0, diff=0., ratio=0., brightness=0., blob=0., color_gain=0.,
               threshold=thr, need=need, moved=False, same=False, changed=False)
    if not kept:
        return out
    gb, gn = _gray(b), _gray(n)
    d = np.abs(gn - gb)
    out['diff'] = float(d[mask].mean())
    out['brightness'] = float(gn[mask].mean() - gb[mask].mean())
    sums, counts = _cells(d, mask)
    valid = counts > 0
    hot = valid & (sums > thr * counts)
    cells = int(valid.sum())
    out['ratio'] = float(hot.sum()) / cells
    moved = out['ratio'] >= need
    out['moved'] = moved
    out['same'] = not moved and out['diff'] < thr / 2
    if kind == 'appear' and hot.any():
        _, _, stats, _ = cv2.connectedComponentsWithStats(hot.astype(np.uint8), connectivity=8)
        out['blob'] = float(stats[1:, cv2.CC_STAT_AREA].max()) / cells
    if kind == 'color':
        c = np.asarray(area['color'], np.float32)

        def share(a):
            dist2 = ((a[..., :3].astype(np.float32) - c) ** 2).sum(axis=-1)
            return float(((dist2 <= COLOR_NEAR ** 2) & mask).sum()) / kept
        out['color_gain'] = share(n) - share(b)
    if kind in ('any', 'motion'):
        out['changed'] = moved
    elif kind == 'brighter':
        out['changed'] = moved and out['brightness'] >= BRIGHT_STEP
    elif kind == 'darker':
        out['changed'] = moved and out['brightness'] <= -BRIGHT_STEP
    elif kind == 'color':
        out['changed'] = out['color_gain'] >= need
    elif kind == 'appear':
        out['changed'] = moved and out['blob'] >= need
    elif kind == 'still':
        out['changed'] = not moved
    elif kind == 'back':
        out['changed'] = out['same']
    return out


def _frame(frame):
    a = np.asarray(frame)
    if a.ndim != 3 or a.shape[2] not in (3, 4):
        raise ValueError('화면 그림 형식이 올바르지 않아요')
    return a[..., :3] if a.shape[2] == 4 else a


def _crop(frame, origin, rect):
    """The area's pixels, or None when the area is not fully inside the frame."""
    ox, oy = origin
    x, y, w, h = rect
    fx, fy = x - int(ox), y - int(oy)
    fh, fw = frame.shape[:2]
    if fx < 0 or fy < 0 or fx + w > fw or fy + h > fh:
        return None
    return frame[fy:fy + h, fx:fx + w]


def _and(values):
    if any(v is False for v in values):
        return False
    if any(v is None for v in values):
        return None
    return True


def _match(values, match, count):
    """Three-valued match over the want='changed' areas."""
    sat = sum(v is True for v in values)
    unk = sum(v is None for v in values)
    if not values:
        return True
    if match == 'all':
        return _and(values)
    if match == 'any':
        return True if sat else (None if unk else False)
    if match == 'atleast':
        return True if sat >= count else (False if sat + unk < count else None)
    # exactly
    if sat > count or sat + unk < count:
        return False
    return (sat == count) if not unk else None


# ------------------------------------------------------------------- tracker

class AreaWatch:
    """Tracks several areas over successive reads and decides one verdict."""

    def __init__(self, areas, match='all', count=None, timing='now', within=2.0, order=None):
        self.areas = [normalize_area(a) for a in (areas or [])]
        if not self.areas:
            raise ValueError('영역이 하나도 없어요')
        ids = [a['id'] for a in self.areas]
        if len(set(ids)) != len(ids):
            raise ValueError('같은 id의 영역이 있어요')
        if match not in MATCHES:
            raise ValueError(f'알 수 없는 조합 방식: {match}')
        wanted = [a for a in self.areas if a['want'] == 'changed']
        if match in ('atleast', 'exactly'):
            count = _whole(count, '개수')
            low = 1 if match == 'atleast' else 0
            if count < low or count > len(wanted):
                raise ValueError(f'개수는 {low}~{len(wanted)} 사이여야 해요')
        if timing not in TIMINGS:
            raise ValueError(f'알 수 없는 시점 방식: {timing}')
        within = float(_number(within, '시간 범위', 0., MAX_WITHIN))
        if within <= 0:
            raise ValueError('시간 범위는 0초보다 커야 해요')
        if timing == 'order':
            order = list(order) if order else [a['id'] for a in wanted]
            by_id = {a['id']: a for a in self.areas}
            if not order or len(set(order)) != len(order):
                raise ValueError('순서 목록이 비었거나 겹쳐요')
            for aid in order:
                if aid not in by_id or by_id[aid]['want'] == 'ignore':
                    raise ValueError(f'순서에 쓸 수 없는 영역: {aid}')
        self.match, self.count, self.timing, self.within = match, count, timing, within
        self.order = order
        self.base = {}
        self.reset()

    # ---- state

    def reset(self, t=None):
        """Forget everything except the baselines (e.g. at a step entry)."""
        self.prev, self.since, self.last_read = {}, {}, {}
        self.last_changed, self.changed_from, self.unchanged_frame = {}, {}, {}
        self.last_move, self.first_seen, self.departed = {}, {}, {}
        self.frame_no = 0
        self.armed, self.false_since, self.verdict = True, None, None
        self.used = False
        self._seq_restart(False)

    def _seq_restart(self, used=True):
        self.seq_next, self.seq_mark, self.seq_start = 0, None, None
        self.used = used

    def set_base(self, frame, origin, which, t=None, ids=None):
        """Take the baseline for the areas whose base is `which`. 'previous'
        areas need none. An area outside the frame loses its old baseline.
        Returns the number of baselines taken."""
        if which not in BASES or which == 'previous':
            raise ValueError(f'기준 화면으로 쓸 수 없는 값: {which}')
        frame = _frame(frame)
        taken = 0
        for a in self.areas:
            if a['base'] != which or (ids is not None and a['id'] not in ids):
                continue
            crop = _crop(frame, origin, a['rect'])
            if crop is None:
                self.base.pop(a['id'], None)
            else:
                self.base[a['id']] = crop.copy()
                taken += 1
            self.departed[a['id']] = False
            self.since.pop(a['id'], None)
        return taken

    def _lost(self, aid, keep_prev=False):
        self.since.pop(aid, None)
        self.changed_from.pop(aid, None)
        if not keep_prev:
            self.prev.pop(aid, None)
            self.first_seen.pop(aid, None)
            self.last_read.pop(aid, None)

    # ---- one read

    def update(self, frame, origin, t):
        frame = _frame(frame)
        t = float(t)
        self.frame_no += 1
        states, visible = {}, set()
        need_motion = self.timing in ('quiet', 'settled')
        for a in self.areas:
            aid = a['id']
            crop = _crop(frame, origin, a['rect'])
            if crop is None:
                self._lost(aid)
                states[aid] = 'unknown'
                continue
            last = self.last_read.get(aid)
            if last is not None and (t - last > READ_GAP or t < last):
                self.since.pop(aid, None)          # a long gap proves nothing
            self.last_read[aid] = t
            visible.add(aid)
            self.first_seen.setdefault(aid, t)
            prev = self.prev.get(aid)
            if need_motion and prev is not None and measure(prev, crop, dict(a, kind='any'))['moved']:
                self.last_move[aid] = t
            ref = prev if a['kind'] in ('motion', 'still') or a['base'] == 'previous' else self.base.get(aid)
            self.prev[aid] = crop.copy()
            m = None if ref is None else measure(ref, crop, a)
            if m is None or not m['valid']:
                self._lost(aid, keep_prev=True)
                states[aid] = 'unknown'
                continue
            if a['kind'] == 'back':
                hit = bool(self.departed.get(aid)) and m['same']
                self.departed[aid] = bool(self.departed.get(aid)) or m['moved']
            else:
                hit = m['changed']
            if not hit:
                self.since.pop(aid, None)
                held = False
            elif a['want'] == 'unchanged':
                held = True                        # any change breaks 'must not change'
            else:
                start = self.since.setdefault(aid, t)
                held = t - start >= a['hold'] - EPS
            state = 'changed' if held else 'unchanged'
            if held:
                self.last_changed[aid] = t
                self.changed_from.setdefault(aid, (self.frame_no, t))
            else:
                self.unchanged_frame[aid] = self.frame_no
                self.changed_from.pop(aid, None)
            states[aid] = state
        verdict, reason = self._judge(states, visible, t)
        fire = False
        if verdict is True:
            self.false_since = None
            if self.armed:
                fire, self.armed = True, False
        elif verdict is False:
            if self.false_since is None:
                self.false_since = t
            if not self.armed and t - self.false_since >= REARM - EPS:
                self.armed = True
        else:
            self.false_since = None                # unknown never re-arms
        if fire and self.timing == 'order':
            self._seq_restart(True)
        self.verdict = verdict
        counted = [a['id'] for a in self.areas if a['want'] != 'ignore']
        changed_n = sum(states[i] == 'changed' for i in counted)
        return dict(states=states, verdict=verdict, reason=reason,
                    counts=(changed_n, len(counted)), fire=fire)

    def fire(self, result):
        """True when this read should run the actions (edge, once per True)."""
        return bool(result.get('fire'))

    # ---- verdict

    def _recent(self, aid, t):
        last = self.last_changed.get(aid)
        return last is not None and t - last <= self.within + EPS

    def _judge(self, states, visible, t):
        counted = [a for a in self.areas if a['want'] != 'ignore']
        if self.timing == 'quiet':
            missing = [a['name'] for a in counted if a['id'] not in visible]
            if missing:
                return None, '확인할 수 없는 영역: ' + ', '.join(missing)
            calm = all(t - max(self.last_move.get(a['id'], -math.inf), self.first_seen[a['id']])
                       >= self.within - EPS for a in counted)
            return calm, (f'{self.within:g}초 동안 변화 없음' if calm else '아직 변화가 멈춘 시간이 짧음')
        hits, rules = [], []
        for a in counted:
            aid, st = a['id'], states[a['id']]
            if a['want'] == 'unchanged':
                if self.timing == 'within' and self._recent(aid, t):
                    rules.append(False)
                else:
                    rules.append(None if st == 'unknown' else st == 'unchanged')
                continue
            if self.timing == 'within':
                hits.append(True if self._recent(aid, t) else (None if st == 'unknown' else False))
            elif self.timing == 'settled':
                if st == 'unknown':
                    hits.append(None)
                elif st == 'changed':
                    calm_from = max(self.last_move.get(aid, -math.inf), self.changed_from[aid][1])
                    hits.append(t - calm_from >= self.within - EPS)
                else:
                    hits.append(False)
            else:
                hits.append(None if st == 'unknown' else st == 'changed')
        group = self._sequence(states, t) if self.timing == 'order' else _match(hits, self.match, self.count)
        verdict = _and([group] + rules)
        changed_n = sum(states[a['id']] == 'changed' for a in counted)
        if verdict is None:
            names = [a['name'] for a in counted if states[a['id']] == 'unknown']
            return None, '확인할 수 없는 영역: ' + (', '.join(names) or '없음')
        if verdict:
            return True, f'조건 충족 (바뀐 영역 {changed_n}/{len(counted)})'
        broken = [a['name'] for a, ok in zip([a for a in counted if a['want'] == 'unchanged'], rules)
                  if ok is False]
        if broken:
            return False, '바뀌면 안 되는 영역이 바뀜: ' + ', '.join(broken)
        return False, f'아직 조건 미충족 (바뀐 영역 {changed_n}/{len(counted)})'

    def _sequence(self, states, t):
        order = self.order
        if states[order[0]] == 'unchanged':
            self.used = False
        if 0 < self.seq_next < len(order) and t - self.seq_start > self.within + EPS:
            self._seq_restart(True)
            return False
        while self.seq_next < len(order):
            k = self.seq_next
            aid = order[k]
            st = states[aid]
            if st == 'unknown':
                return None
            if st != 'changed':
                return False
            if k == 0:
                if self.used:
                    return False
            else:
                seen = self.unchanged_frame.get(aid)
                if seen is None or seen < self.seq_mark:
                    return False
            first, when = self.changed_from[aid]
            if k == 0:
                self.seq_start = when
            elif when - self.seq_start > self.within + EPS:
                self._seq_restart(True)
                return False
            self.seq_mark = first
            self.seq_next += 1
        return True
