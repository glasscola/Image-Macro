"""Image combination conditions.

A combination step names several registered images, each with a required
state: 'on' (must be visible), 'off' (must be absent) or 'any' (ignored: not
searched and not counted). Its own actions run once when the condition holds.
The images are only judged here: cards that own those images keep their own
actions, and the group never runs them.

Judgement rules (all on ONE screen read, never pieced together from the last
results of different reads):
- an image is 'visible' when the search found it;
- it is 'absent' only when a finished search of its whole area accepted
  nothing (codes 'none', 'none_extra', 'none_pattern');
- everything else is 'hold' (undecided): an unfinished or timed-out search,
  a look-alike that was rejected or a rival, a capture error, a covered or
  minimised window, a stale screen. Several places showing a forbidden image
  is 'visible', never 'absent'.

match: 'all' rows, 'any' row, or at least 'min_count' rows ('count'). With t
rows true and h undecided of n: 'true' when t reaches the need, 'false' when
t + h cannot, 'hold' in between. A row may be a group {group: True, match,
min_count, conditions} one level deep; it counts as one row.

timing: 'now' (one read), 'hold' (true without a break for hold_seconds) or
'sequence' (the rows become true one after the other within `within` seconds).

Firing (ComboLatch): 'true' on CONFIRM distinct screen reads in a row arms a
fire; just before the inputs the whole group is judged again on a fresh read
and must still be 'true'. It fires once, then waits until the group has been
definitely 'false' before it may fire again. 'hold' never re-arms it.
"""
from dataclasses import dataclass, field
import math

STATES = ('on', 'off', 'any')
STATE_TEXT = {'on': '있음', 'off': '없음', 'any': '무시'}
OBSERVED_TEXT = {'visible': '있음', 'absent': '없음', 'hold': '판단 보류'}
MATCHES = {'all': '모두 만족하면', 'any': '하나라도 만족하면', 'count': 'N개 이상 만족하면'}
TIMINGS = {'now': '같은 순간', 'hold': '유지되면', 'sequence': '순서대로 나타나면'}
ABSENT_CODES = {'none', 'none_extra', 'none_pattern'}
CONFIRM = 2          # distinct screen reads in a row that must satisfy the group
MAX_CONDITIONS = 16
HOLD_RANGE = (.1, 3600.)
WITHIN_RANGE = (.1, 3600.)
READ_GAP = 2.        # a longer gap between two reads proves nothing about the time in between


def is_group(c):
    return isinstance(c, dict) and bool(c.get('group'))


def leaves(conditions):
    """Every image row, those of nested groups included."""
    for c in conditions or ():
        if is_group(c):
            yield from leaves(c.get('conditions'))
        elif isinstance(c, dict):
            yield c


def effective(conditions):
    """The rows that count ('any' rows do not)."""
    return [c for c in conditions if is_group(c) or c['state'] != 'any']


def need(conditions, match='all', min_count=1):
    n = len(effective(conditions))
    return n if match == 'all' else 1 if match == 'any' else min_count


def validate_conditions(conditions, images, match='all', min_count=1, *, nested=False):
    """Raises ValueError for a malformed list. conditions: [{image, state}]."""
    if not isinstance(conditions, list) or not 1 <= len(conditions) <= MAX_CONDITIONS:
        raise ValueError(f'조건 이미지는 1~{MAX_CONDITIONS}개예요.')
    seen = set()
    for c in conditions:
        if is_group(c):
            if nested:
                raise ValueError('조건 그룹 안에는 그룹을 넣을 수 없어요.')
            validate_conditions(c.get('conditions'), images, c.get('match', 'all'), c.get('min_count', 1), nested=True)
            continue
        if not isinstance(c, dict) or c.get('state') not in STATES:
            raise ValueError('조건 상태 오류')
        if not isinstance(c.get('image'), str) or c['image'] not in images:
            raise ValueError('조건 이미지 누락')
        if c['image'] in seen:
            raise ValueError('같은 이미지가 조건에 두 번 있어요.')
        seen.add(c['image'])
    count = len(effective(conditions))
    if not count:
        raise ValueError('있음 또는 없음 조건이 하나 이상 필요해요.')
    if match not in MATCHES:
        raise ValueError('조건 만족 방식 오류')
    if match == 'count' and (type(min_count) is not int or not 1 <= min_count <= count):
        raise ValueError(f'최소 개수는 1~{count}개예요.')


def _seconds(value, limits, text):
    if type(value) not in (int, float) or not math.isfinite(value) or not limits[0] <= value <= limits[1]:
        raise ValueError(text)


def validate_step(s, images):
    """Everything a combination step may hold (its new fields included)."""
    validate_conditions(s.get('conditions'), images, s.get('match', 'all'), s.get('min_count', 1))
    timing = s.get('timing', 'now')
    if timing not in TIMINGS:
        raise ValueError('조건 시간 설정 오류')
    if timing == 'hold':
        _seconds(s.get('hold_seconds', 1.), HOLD_RANGE, '유지 시간은 0.1~3,600초예요.')
    if timing == 'sequence':
        _seconds(s.get('within', 10.), WITHIN_RANGE, '순서 제한 시간은 0.1~3,600초예요.')
        if any(is_group(c) for c in s['conditions']):
            raise ValueError('순서 조건에는 그룹을 넣을 수 없어요.')
        if len(effective(s['conditions'])) < 2:
            raise ValueError('순서 조건에는 이미지가 2개 이상 필요해요.')
        if s.get('match', 'all') != 'all':
            raise ValueError('순서 조건은 모두 차례로 만족해야 해요.')


def extended(s):
    """True when the step says something an older version would misread."""
    return (s.get('match', 'all') != 'all' or s.get('timing', 'now') != 'now'
            or any(is_group(c) for c in s.get('conditions') or ()))


def observe(result):
    """'visible', 'absent' or 'hold' for one search result (or None)."""
    if result is None:
        return 'hold'
    if result.get('found'):
        return 'visible'
    if result.get('status') != 'not_found':
        return 'hold'
    from gate import code_of
    return 'absent' if code_of(result) in ABSENT_CODES else 'hold'


def row_value(c, observed):
    """'true' / 'false' / 'hold' of one counted row."""
    if is_group(c):
        return judge(c['conditions'], observed, c.get('match', 'all'), c.get('min_count', 1))
    seen = observed.get(c['image'], 'hold')
    if seen == 'hold':
        return 'hold'
    return 'true' if seen == ('visible' if c['state'] == 'on' else 'absent') else 'false'


def judge(conditions, observed, match='all', min_count=1):
    """Verdict 'true' / 'false' / 'hold' from {image: observed}."""
    values = [row_value(c, observed) for c in effective(conditions)]
    if not values:
        return 'hold'
    wanted = len(values) if match == 'all' else 1 if match == 'any' else min_count
    yes, open_ = values.count('true'), values.count('hold')
    return 'true' if yes >= wanted else 'false' if yes + open_ < wanted else 'hold'


def evaluate(conditions, search, frame_id, match='all', min_count=1, at=None):
    """Judge every checked image on one screen read. search(image) -> result
    must search the screen read named frame_id (the caller shares that read);
    at: when that read was made. Returns dict(frame_id, observed {image:
    state}, results, verdict, rows, at)."""
    observed, results = {}, {}
    for c in leaves(conditions):
        if c['state'] == 'any' or c['image'] in observed:
            continue
        try:
            r = search(c['image'])
        except Exception as error:      # capture error, cancelled search...
            r = dict(found=False, status='capture_error', reason=str(error)[:120])
        results[c['image']] = r
        observed[c['image']] = observe(r)
    return dict(frame_id=frame_id, observed=observed, results=results, at=at,
                verdict=judge(conditions, observed, match, min_count),
                rows=[row_value(c, observed) for c in effective(conditions)])


@dataclass
class ComboLatch:
    """Decides when a group fires. Feed it one evaluation per distinct screen
    read (feed), ask ready(); before the inputs call confirm(fresh evaluation)
    which returns True at most once per 'true' period."""
    confirm_reads: int = CONFIRM
    streak: int = 0
    last_frame: object = None
    armed: bool = True
    fired: int = 0
    history: list = field(default_factory=list)

    def feed(self, evaluation):
        frame = evaluation['frame_id']
        if frame == self.last_frame:
            return               # the same read twice does not count twice
        self.last_frame = frame
        verdict = evaluation['verdict']
        self.history.append((frame, verdict))
        del self.history[:-20]
        if verdict == 'true':
            self.streak += 1
        else:
            self.streak = 0
            if verdict == 'false':
                self.armed = True      # definitely false: may fire again later

    def interrupt(self):
        """Paused or unreadable in between: the reads before no longer count."""
        self.streak = 0

    def ready(self):
        return self.armed and self.streak >= self.confirm_reads

    def confirm(self, evaluation):
        """Fresh read just before the inputs. True: fire now (once)."""
        if not self.ready():
            return False
        if evaluation['verdict'] != 'true':
            # Changed (or undecided) at the last moment: cancel this firing.
            self.streak = 0
            if evaluation['verdict'] == 'false':
                self.armed = True
            return False
        self.armed = False
        self.streak = 0
        self.fired += 1
        return True

    def refused(self):
        """The inputs were refused after confirm(): nothing was sent, so this
        'true' period has not been used up."""
        self.armed = True
        self.streak = 0
        self.fired -= 1


class HoldTimer:
    """How long the group has been 'true' without a break. Only time between
    reads that were both true and close together counts."""

    def __init__(self, seconds):
        self.seconds = seconds
        self.interrupt()

    def interrupt(self):
        self.since = self.last = None

    def feed(self, verdict, at):
        if verdict != 'true':
            self.interrupt()
            return
        if self.last is None or at - self.last > READ_GAP or at < self.last:
            self.since = at
        self.last = at

    def done(self):
        return self.since is not None and self.last - self.since >= self.seconds


class SequenceTracker:
    """Rows that become true one after the other.

    Row k counts when it was definitely false on a read at or after the moment
    row k-1 became true, and then true on `confirm` reads in a row. Two rows
    that become true on the same read have no known order: the later one must
    go away and come again. The first row may already be true at the start, but
    after a firing or a time-out the same showing is never used again."""

    def __init__(self, count, within, confirm=CONFIRM):
        self.count, self.within, self.confirm = count, within, confirm
        self.used = False             # the first row's present showing was already used
        self.interrupt()

    def interrupt(self):
        """Paused, unreadable or restarted: nothing seen before counts."""
        self.next = 0
        self.started = self.ended = None
        self.mark = None              # read number at which the last row became true
        self.false_at = [None] * self.count
        self.true_from = [None] * self.count
        self.hits = [0] * self.count
        self.reads = 0
        self.last_at = None

    def restart(self):
        """After a time-out or a firing: the first row must be gone first."""
        self.interrupt()
        self.used = True

    def feed(self, rows, at):
        if self.last_at is not None and (at - self.last_at > READ_GAP or at < self.last_at):
            self.interrupt()
        self.last_at = at
        self.reads += 1
        if rows[0] == 'false':
            self.used = False
        for k, value in enumerate(rows):
            if value == 'false':
                self.false_at[k] = self.reads
                self.true_from[k], self.hits[k] = None, 0
            elif value == 'true':
                if self.true_from[k] is None:
                    self.true_from[k] = (self.reads, at)
                self.hits[k] += 1
            else:
                self.hits[k] = 0
        if self.next and self.next < self.count and at - self.started > self.within:
            self.restart()
            return
        while self.next < self.count:
            k = self.next
            if rows[k] != 'true' or self.hits[k] < self.confirm:
                return
            if k == 0:
                if self.used:
                    return
            elif self.false_at[k] is None or self.false_at[k] < self.mark:
                return
            first, when = self.true_from[k]
            if k == 0:
                self.started = when
            elif when - self.started > self.within:
                self.restart()
                return
            self.mark, self.ended = first, when
            self.next += 1

    def done(self):
        return self.next >= self.count


def describe(conditions, observed=None):
    """Rows for the editor: (image, required text, observed text, ok)."""
    rows = []
    for c in leaves(conditions):
        seen = None if observed is None else observed.get(c['image'])
        want = {'on': 'visible', 'off': 'absent'}.get(c['state'])
        ok = None if want is None or seen is None else seen == want
        rows.append((c['image'], STATE_TEXT[c['state']],
                     '검사 안 함' if c['state'] == 'any' else OBSERVED_TEXT.get(seen, '-'), ok))
    return rows


def sentence(s, names):
    """'1, 3, 5가 보이고 2, 4가 없을 때' in plain words (names: image -> name)."""
    def part(conditions, match, min_count):
        on = [names(c['image']) for c in conditions if not is_group(c) and c['state'] == 'on']
        off = [names(c['image']) for c in conditions if not is_group(c) and c['state'] == 'off']
        out = []
        if on:
            out.append(', '.join(on) + ' 있음')
        if off:
            out.append(', '.join(off) + ' 없음')
        out += ['(' + part(c['conditions'], c.get('match', 'all'), c.get('min_count', 1)) + ')'
                for c in conditions if is_group(c)]
        if match == 'any':
            return ' 또는 '.join(out) + (' 중 하나라도' if len(effective(conditions)) > 1 else '')
        if match == 'count':
            return ' · '.join(out) + f' 중 {min_count}개 이상'
        return ' · '.join(out)
    conditions = s.get('conditions') or []
    timing = s.get('timing', 'now')
    if timing == 'sequence':
        return ' → '.join(f"{names(c['image'])} {STATE_TEXT[c['state']]}" for c in effective(conditions)) \
            + f" · {s.get('within', 10.):g}초 안에"
    text = part(conditions, s.get('match', 'all'), s.get('min_count', 1))
    if timing == 'hold':
        text += f" · {s.get('hold_seconds', 1.):g}초 유지"
    return text
