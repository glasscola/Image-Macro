"""Running image combination groups (F1) with the existing search.

Each group is judged on one screen read: every checked image is searched on
that same read (the frame's preparation is shared, see recognition
.shared_frames); a quick search that finds the image is enough for
'visible', and an image not found quickly gets the full search before it may
count as 'absent' (a quick miss is only 'not found quickly'). Each image keeps
its own record of its last empty search, so a screen that did not change
around it costs almost nothing (dirty tiles, as board cards do).
"""
import threading
import weakref

import combo
from automation_errors import CaptureError

KIND = 'combo'
PAUSED = .04          # more paused time than this between two reads: the run was paused
CONFIRM_LATE = 3      # looks after the time limit a group met right now gets to be confirmed
UNDECIDED_EXTRA = 5.  # s a timed-out group may still look when its last read was undecided
# 'absent' needs a finished search. On a busy screen (a photo wallpaper, many
# windows) the run's usual candidate budget can stop the full search before
# it ends, and the image then stays 'hold' for ever. One more pass with a
# larger budget finishes it; it checks more candidates with the same gates,
# so it can only add certainty, never a looser match. Measured on a cluttered
# 4480 x 1440 screen: budget 2 -> 'budget' hold, 16 -> 'none', both ~0.7 s.
ABSENCE_BUDGET = 16
# 12-22 (complex 20-node check): a stage with 20 busy panels still ended at
# budget 16 ('hold' for ever, the group timed out undecided and the run
# stopped). The condition step's own proof budget (core.PROOF_BUDGET) ends it:
# 'none' in 0.38 s on that screen. Same gates, only more candidates.
PROOF_BUDGET = 256


def _budget_limited(result):
    from gate import code_of
    return code_of(result) == 'budget'


def condition_step(group, image):
    """The search settings of one condition: the group's own (area, sizes,
    threshold, colour) with the condition's image."""
    s = dict(group, image=image, kind='condition', anchor=None, context=None, alternates=[], uia=None)
    s['id'] = f"{group['id']}:{image}"
    return s


class ComboWatch:
    """One group in a run. Not thread-safe by itself: evaluate() runs on one
    thread at a time (the caller keeps at most one evaluation per group)."""

    def __init__(self, runner, group):
        # Weak (12-22, T70): the runner keeps its watches, and a watch that
        # held its runner made a cycle that kept a finished run's screens
        # until Python's full collection.
        self._runner = weakref.ref(runner)
        self.group = group
        self.conditions = group['conditions']
        self.match = (group.get('match', 'all'), group.get('min_count', 1))
        self.timing = group.get('timing', 'now')
        reads = group.get('confirm_reads', combo.CONFIRM)
        self.latch = combo.ComboLatch(confirm_reads=reads)
        self.hold = combo.HoldTimer(group.get('hold_seconds', 1.)) if self.timing == 'hold' else None
        self.sequence = combo.SequenceTracker(len(combo.effective(self.conditions)), group.get('within', 10.), reads) \
            if self.timing == 'sequence' else None
        self.paused_at = getattr(runner, 'paused_time', 0)
        self.place = self.window_now()       # its window before the first screen is read
        self.changes = {}            # image -> its dirty-tile record
        self.budgets = {}            # image -> the budget its last full search ended with
        self.last = None             # last evaluation (for the editor / diagnostics)
        self.sent = 0                # the run's inputs up to the end of its own actions
        self.lock = threading.Lock()

    @property
    def runner(self):
        runner = self._runner()
        if runner is None:
            from automation_errors import Halt
            raise Halt()           # its run is gone: nothing is searched for it
        return runner

    def window_now(self):
        """Where the window this condition looks in is, or None: it is gone, or
        it could be another one. (Only a condition's own range, search_scope.)"""
        g = self.group
        if not (g.get('scope_auto') and g.get('window_scope') and g.get('window')):
            return None
        from desktop import bounds
        from window_scope import clip, sure
        found = sure(g['window'])
        return clip(found[1], bounds()) if found else None

    def looking(self):
        """The group with the area of this one look, the same for all its pictures.
        12-27: only its window, when that stood at the same place before the
        screen was read and after; otherwise everywhere, as without a window.
        ('없음' must never come from a window that closed, moved or is another.)"""
        g = self.group
        if not (g.get('scope_auto') and g.get('window_scope') and g.get('window')):
            return g
        before, self.place = self.place, self.window_now()
        steady = self.place is not None and self.place == before
        return dict(g, window=None, window_scope=False, scope_auto=False, roi=list(self.place) if steady else None, roi_rel=None, monitor=None)

    def search_on(self, frame_image, quick_first=True):
        runner, group = self.runner, self.looking()

        def search(image):
            s = condition_step(group, image)
            runner.probe_cache.dirty = self.changes.setdefault(image, {})
            if quick_first:
                r = runner.probe(s, shared_frame=frame_image, diagnostic=False, quick=True, heavy=False, budget=1)
                if r.get('found') or r.get('status') == 'ambiguous':
                    return r
            # 'absent' needs a finished full search of the whole area.
            # It starts with the budget that decided last time (12-24).
            for budget in (2, ABSENCE_BUDGET, PROOF_BUDGET):
                if budget < self.budgets.get(image, 0):
                    continue
                r = runner.probe(s, shared_frame=frame_image, diagnostic=False, quick=False, heavy=True,
                                 budget=budget)
                if not (r.get('status') == 'incomplete' and _budget_limited(r)):
                    break
            self.budgets[image] = budget
            return r
        return search

    def evaluate(self, frame_image, frame_id, at=None):
        """at: when this screen was read (now, when it was just read)."""
        import time
        from recognition import shared_frames
        from frame_hub import HUB
        at = time.monotonic() if at is None else at
        with shared_frames(HUB.cache(frame_image)):
            ev = combo.evaluate(self.conditions, self.search_on(frame_image), frame_id, *self.match, at=at)
        with self.lock:
            self.last = ev
        return ev

    def interrupt(self):
        """The screen could not be read, or the run was paused or left this
        step: what was seen before proves nothing about the time in between."""
        self.latch.interrupt()
        for tracker in (self.hold, self.sequence):
            if tracker is not None:
                tracker.interrupt()

    def check_pause(self):
        paused = getattr(self.runner, 'paused_time', 0)
        if paused - self.paused_at > PAUSED:
            self.interrupt()
        self.paused_at = paused

    def feed(self, evaluation):
        self.check_pause()
        if self.sequence is not None:
            self.sequence.feed(evaluation['rows'], evaluation['at'])
            return self.sequence.done()
        self.latch.feed(evaluation)
        if self.hold is not None:
            self.hold.feed(evaluation['verdict'], evaluation['at'])
            return self.latch.ready() and self.hold.done()
        return self.latch.ready()

    def outcome(self):
        """'false' only when the group was definitely not met; 'hold' when
        that could not be decided (its 'otherwise' steps must not run)."""
        if self.last is None:
            return 'hold'
        if self.sequence is not None:
            at = min(self.sequence.next, len(self.last['rows']) - 1)
            return 'hold' if self.last['rows'][at] == 'hold' else 'false'
        if self.hold is not None and self.last['verdict'] == 'true':
            return 'false'          # it held, but not long enough
        return 'hold' if self.last['verdict'] == 'true' else self.last['verdict']

    def still_holds(self, evaluation):
        """Whether the group may still act on this fresh read. In a sequence
        the earlier rows may be gone by now: only the last one must remain."""
        if self.sequence is not None:
            return evaluation['rows'][-1] == 'true'
        return evaluation['verdict'] == 'true'

    def refused(self):
        """Confirmed, but nothing was sent after all."""
        if self.sequence is None:
            self.latch.refused()

    def confirm_fresh(self, read_screen, frame_id):
        """Just before the inputs: judge the whole group on a fresh read."""
        try:
            image = read_screen()
        except CaptureError:
            self.interrupt()
            return False, None
        ev = self.evaluate(image, frame_id)
        before = self.paused_at
        self.check_pause()
        if self.paused_at - before > PAUSED:
            return False, ev
        if self.sequence is not None:
            if self.still_holds(ev):
                self.sequence.restart()
                return True, ev
            if ev['rows'][-1] == 'false':
                self.sequence.restart()
            return False, ev
        ok = self.latch.confirm(ev)
        if self.hold is not None:
            self.hold.interrupt()
        return ok, ev


def wait_combo(runner, s):
    """Ordered runs: wait until the group holds (CONFIRM distinct reads,
    then a fresh confirmation), run its actions once. Times out like an
    image step unless it waits forever. The latch lives for the whole run,
    so a group that starts a repeated workflow fires again only after it was
    definitely false in between; one reached again after other steps' inputs
    is judged again (reached_again)."""
    import time
    watch = watch_of(runner, s)
    runner.settle_after_input()
    started, paused = time.monotonic(), runner.paused_time
    waited = lambda: time.monotonic() - started - (runner.paused_time - paused)
    look = lambda: _desktop(runner) if runner.native_capture else runner.capture(runner.area(s))
    looks = dict(began=-1., late=0)     # when the last look began; looks begun after the limit

    def out_of_time():
        """Timed out: True ends the wait. 'otherwise' runs only when the group
        was definitely not met; an undecided screen gets a little longer."""
        late = waited() - s['timeout']
        if forever or late < 0:
            return False
        if watch.hold is not None and watch.hold.since is not None and not watch.hold.done():
            return False            # it is met right now: let the asked time pass (or be broken)
        if looks['began'] < s['timeout']:
            return False            # judged on a screen from before the limit: one look at the screen now
        if watch.last is not None and watch.last['verdict'] == 'true' and watch.sequence is None \
                and watch.hold is None and looks['late'] <= CONFIRM_LATE:
            return False            # met on the newest screen: let it be confirmed
        decided = watch.outcome() == 'false'
        if not decided and late < min(UNDECIDED_EXTRA, s['timeout']):
            return False
        if decided and s['otherwise']:
            runner.execute(s['otherwise'])
            return True
        if s['failure'] == 'skip':
            return True
        raise TimeoutError('이미지 조건이 시간 안에 맞지 않았어요.' if decided else
                           '이미지 조건을 시간 안에 확인하지 못했어요.')
    frame_id = 0
    # In a repeated workflow ('계속 반복') a group waits like an image step
    # does there (core.repeat_waits_for_image): until it holds, not 10 s
    # then an error (2026-12-19 user check: the second firing was lost).
    forever = s.get('wait_forever', False) or repeat_waits(s, runner)
    while True:
        runner.check()
        runner.boundary()        # T09 F1: as an image wait does (core_wait)
        read_at = time.monotonic()
        looks['began'] = waited()
        looks['late'] += looks['began'] >= s['timeout']
        try:
            image = look()
        except CaptureError as error:
            watch.interrupt()
            watch.last = None
            runner.report_wait(s['id'], int(waited()), 'capture_error', str(error))
            if out_of_time():
                return False
            runner.sleep(.1)
            continue
        frame_id += 1
        ev = watch.evaluate(image, frame_id, read_at)
        # All of them there says nothing yet about the order they came in (12-27).
        runner.emit('combo', (s['id'], ev['observed'], 'order' if watch.sequence is not None and ev['verdict'] == 'true' else ev['verdict']))
        log_unmet(runner, s, ev, 1000 * (read_at - started))
        if watch.feed(ev):
            frame_id += 1
            ok, fresh = watch.confirm_fresh(look, frame_id)
            if ok:
                runner.emit('log', f'{s["name"]} · 조건 충족 · 동작 실행')
                try:
                    acted = act_on(runner, s, lambda: watch.still_holds(watch.evaluate(look(), object())))
                finally:
                    watch.sent = runner.sent_inputs
                if acted:
                    return True
                watch.refused()
                runner.emit('log', f'{s["name"]} · 입력 전에 조건이 바뀌어 다시 확인해요')
        if out_of_time():
            return False
        runner.sleep(.05)


def watch_of(runner, s):
    """The step's watch, one for the whole run."""
    watches = runner.__dict__.setdefault('combo_watches', {})
    watch = watches.get(s['id'])
    if watch is None:
        watch = watches[s['id']] = ComboWatch(runner, s)
    else:
        watch.interrupt()           # time passed since this step last looked
        if reached_again(runner, s, watch):
            watch.latch.armed = True
            if watch.sequence is not None:
                watch.sequence.used = False
    return watch


def reached_again(runner, s, watch):
    """12-24 (long flows): other steps have sent inputs since this group's own
    actions, so this is its turn in the order again and it is judged afresh,
    as an image step is. It stayed 'used up' while its picture stayed, and the
    second round failed though the group held. The group a round (of the
    workflow or a repeat group) starts with, nothing sent before it, is its
    trigger: that one still acts once until it was definitely false. Not one
    with 'otherwise' (a fork) or one that would only fail."""
    if runner.sent_inputs == watch.sent:
        return False
    if runner.sent_inputs != getattr(runner, 'round_sent', 0):
        return True
    return not (s.get('wait_forever') or repeat_waits(s, runner)
                or s.get('failure') == 'skip' and not s.get('otherwise'))


def log_unmet(runner, s, ev, read_ms):
    """v69 diagnosis: a definite 'not met' read (it lets 'otherwise' run)."""
    if ev['verdict'] != 'false':
        return
    seen = '; '.join(f"{k} {ev['observed'].get(k)} {float(r.get('score') or 0):.3f} {tuple(r['box']) if r.get('box') else None} {r.get('code') or ''}"
                     for k, r in ev['results'].items())
    runner.emit('log', f"{s['name']} · 조합 판정 false · 읽기 {read_ms:.0f}ms · {seen}")


def act_on(runner, s, still):
    """Run the group's actions. False: the condition no longer held when the
    first input was due (after a pause or another tab's input): nothing sent."""
    from automation_errors import ImageLeft
    runner.guard_first(s['id'], still)
    try:
        # One card's actions keep the input turn among tabs (12-22, P0).
        with runner.input_bundle():
            runner.execute(s['children'])
    except ImageLeft as error:
        if error.image_id != s['id']:
            raise
        return False
    finally:
        runner.first_input = None
    return True


def repeat_waits(s, runner):
    return (s.get('failure', 'stop') == 'stop' and not s.get('otherwise')
            and bool(getattr(runner, 'continuous', False)))


def _desktop(runner):
    """The whole desktop read the way the runner reads it for searches."""
    if runner.shared_capture is not None:
        return runner.shared_capture.read(None, runner.capture)
    return runner.capture(None)
