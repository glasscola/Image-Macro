"""P1-08 run result summary.

Reads the events the Runner sends with emit(kind, value) and sums up one run
for the run-result panel. Pure Python, no Tk.

Events used (as emitted in core.py, imacro_flow.py, core_wait.py,
combo_watch.py, watch_board.py, parallel_run.py):
  active (id)                      a step started
  step_done (id)                   a step finished
  step_error ((id, message))       a step failed (its failure setting decides what follows)
  step_skipped (id)                a recorded step skipped its actions
  fail_pause (id)                  a failed step paused the run
  iteration ((id, i, total))       round i of a repeat group
  range_iteration ((id, i, total)) round i of a repeat range (keyed by its first step)
  image_iteration ((id, i))        round i of 'repeat while visible'
  workflow_iteration ((i, limit))  round i of the whole work order
  transition ((from, to))          a jump to another step
  waiting, combo, range_left       shown live; not counted here
  log (text)                       lines with '다시' are retries
  state ('완료'|'정지됨'|'오류')     how the run ended
  done (None)                      the run is over
  paused / resumed                 optional; paused time is left out of the elapsed time
  tab_event ((index, kind, value)) parallel tabs: the inner event is read too
"""
import time

STATES = ('완료', '정지됨', '오류')
ERROR_LIMIT = 20
INPUT_KINDS = ('record', 'point', 'drag', 'key', 'hold', 'text', 'scroll', 'click', 'image')


def kinds_of(steps):
    """id -> kind for Summary. An image that only leads to the steps in it sends
    nothing itself: counted too, one click was told as two inputs (12-26)."""
    return {s['id']: 'found' if s['kind'] == 'image' and s.get('image_action') != 'click' else s['kind'] for s in steps}


WHOLE = 'workflow'        # the key of the whole work order's rounds


def duration(seconds):
    """'12초', '1분 12초', '1시간 2분 3초'; under ten seconds one decimal."""
    seconds = max(0., float(seconds or 0))
    if seconds < 10:
        text = f'{seconds:.1f}'.rstrip('0').rstrip('.')
        return f'{text}초'
    whole = int(round(seconds))
    h, rest = divmod(whole, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f'{h}시간 {m}분 {s}초'
    if m:
        return f'{m}분 {s}초'
    return f'{s}초'


def is_retry(line):
    """A log line telling that something is tried again ('다시 찾기 1/3',
    '실패해서 다시 1/2', '다시 찾아요'), not one saying it is not."""
    line = str(line)
    return '다시' in line and '다시 하지 않' not in line


class Summary:
    """steps: id -> name (or id -> (number, name)). numbers: optional
    id -> shown number ('3' or 3). kinds: optional id -> step kind, to count
    the steps that sent input."""

    def __init__(self, steps, clock=time.monotonic, numbers=None, kinds=None):
        self.names = {}
        self.numbers = dict(numbers or {})
        for uid, value in (steps or {}).items():
            if isinstance(value, (tuple, list)) and len(value) == 2:
                self.numbers.setdefault(uid, value[0])
                self.names[uid] = str(value[1])
            else:
                self.names[uid] = str(value)
        self.kinds = dict(kinds or {})
        self.clock = clock
        self.started = clock()
        self.ended = None
        self.paused_at = None
        self.paused_total = 0.
        self.saw_pause = False
        self.state = None
        self.steps_done = 0
        self.inputs = 0
        self.errors = []          # (step id, message), first ERROR_LIMIT
        self.error_count = 0
        self.skipped = 0
        self.retries = 0
        self.fail_pauses = 0
        self.jumps = 0
        self.rounds = {}          # loop id -> highest round seen
        self.last_step = None
        self.last_done = None
        self.last_log = None
        self.fatal = None         # the message of an error that ended the run outside any step

    # -- events --
    def start(self):
        """Restart the clock (when the Summary was made before the run began)."""
        self.started = self.clock()

    def feed(self, kind, value=None):
        if self.ended is not None and kind not in ('done',):
            return
        if kind == 'tab_event':
            try:
                _, inner, inner_value = value
            except (TypeError, ValueError):
                return
            if inner not in ('state', 'done'):    # each tab's end is not the run's end
                self.feed(inner, inner_value)
            return
        if kind == 'active':
            self.last_step = value
        elif kind == 'step_done':
            self.steps_done += 1
            self.last_done = value
            if self.kinds.get(value) in INPUT_KINDS:
                self.inputs += 1
        elif kind == 'step_error':
            try:
                uid, message = value
            except (TypeError, ValueError):
                uid, message = None, value
            self.error_count += 1
            if len(self.errors) < ERROR_LIMIT:
                self.errors.append((uid, str(message)))
        elif kind == 'step_skipped':
            self.skipped += 1
        elif kind == 'fail_pause':
            self.fail_pauses += 1
        elif kind in ('iteration', 'range_iteration', 'image_iteration'):
            try:
                uid, i = value[0], int(value[1])
            except (TypeError, ValueError, IndexError):
                return
            self.rounds[uid] = max(self.rounds.get(uid, 0), i)
        elif kind == 'workflow_iteration':
            try:
                i = int(value[0])
            except (TypeError, ValueError, IndexError):
                return
            self.rounds[WHOLE] = max(self.rounds.get(WHOLE, 0), i)
        elif kind == 'transition':
            self.jumps += 1
        elif kind == 'log':
            self.last_log = str(value)
            if is_retry(value):
                self.retries += 1
        elif kind == 'paused':
            self.saw_pause = True
            if self.paused_at is None:
                self.paused_at = self.clock()
        elif kind == 'resumed':
            self.saw_pause = True
            if self.paused_at is not None:
                self.paused_total += self.clock() - self.paused_at
                self.paused_at = None
        elif kind == 'state':
            if value in STATES:
                self.state = value
                if value == '오류' and not self.errors and self.last_log:
                    self.fatal = self.last_log
        elif kind == 'done':
            if self.ended is None:
                self.ended = self.clock()
                if self.paused_at is not None:
                    self.paused_total += self.ended - self.paused_at
                    self.paused_at = None
                if self.state is None:
                    self.state = '정지됨'

    # -- reading --
    def name(self, uid):
        if uid is None:
            return '실행'
        return self.names.get(uid, str(uid))

    def title(self, uid):
        number = self.numbers.get(uid)
        return f'{number}. {self.name(uid)}' if number not in (None, '') else self.name(uid)

    def elapsed(self, paused_seconds=None):
        """Seconds of the run. Paused time is left out when 'paused'/'resumed'
        events came, or when paused_seconds is given (Runner.paused_time)."""
        end = self.ended if self.ended is not None else self.clock()
        total = end - self.started
        if paused_seconds is not None:
            total -= float(paused_seconds)
        elif self.saw_pause:
            open_pause = (end - self.paused_at) if self.paused_at is not None else 0.
            total -= self.paused_total + open_pause
        return max(0., total)

    def result(self, paused_seconds=None):
        return dict(
            state=self.state or '실행 중',
            elapsed=self.elapsed(paused_seconds),
            steps_done=self.steps_done,
            errors=[(self.title(uid), message) for uid, message in self.errors],
            error_count=self.error_count,
            skipped=self.skipped,
            retries=self.retries,
            fail_pauses=self.fail_pauses,
            jumps=self.jumps,
            rounds={(k if k == WHOLE else self.name(k)): v for k, v in self.rounds.items()},
            rounds_by_id=dict(self.rounds),
            last_step=self.name(self.last_step) if self.last_step is not None else None,
            last_done=self.name(self.last_done) if self.last_done is not None else None,
            inputs=self.inputs if self.kinds else None,
            fatal=self.fatal,
        )

    def text(self, paused_seconds=None):
        r = self.result(paused_seconds)
        lines = [f"{r['state']} · {duration(r['elapsed'])} · 단계 {r['steps_done']}번 실행 · 오류 {r['error_count']}"]
        extra = []
        if r['skipped']:
            extra.append(f"건너뜀 {r['skipped']}")
        if r['retries']:
            extra.append(f"다시 시도 {r['retries']}")
        if r['inputs']:
            extra.append(f"입력 {r['inputs']}번")
        whole = self.rounds.get(WHOLE, 0)
        if whole > 1:
            extra.append(f'전체 {whole}회 반복')
        loops = [(uid, n) for uid, n in self.rounds.items() if uid != WHOLE]
        for uid, n in loops[:3]:
            extra.append(f'{self.name(uid)} {n}회')
        if len(loops) > 3:
            extra.append(f'반복 {len(loops) - 3}곳 더')
        if extra:
            lines.append(' · '.join(extra))
        if r['state'] in ('정지됨', '오류') and r['last_step']:
            lines.append(f"마지막 단계: {self.title(self.last_step)}")
        for title, message in r['errors']:
            lines.append(f'{title} — {message}')
        if r['error_count'] > len(r['errors']):
            lines.append(f"오류 {r['error_count'] - len(r['errors'])}건 더")
        if r['fatal']:
            lines.append(f"실행 — {r['fatal']}")
        return '\n'.join(lines)
