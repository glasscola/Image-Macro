"""Watch board: many image cards watched at once, each with its own actions.

A tab marked as a board does not run its cards in order. Every enabled image
card is a target; whenever one becomes visible (stable hits) its actions run,
then it waits to be re-armed (disappear and reappear, or a time interval).

Parts and who owns what:
- the board loop (one thread) reads the screen at most once a cycle, numbers
  each changed screen (frame_id) and owns every Target's state;
- searches run on a worker pool shared by all board tabs (WORKERS threads in
  the whole program); a search takes the newest screen when it starts, so a
  queued search never looks at an old screen, and searches of one screen share
  its preparation (RGB, gray, reduced and direction maps, crops);
- actions run on up to ACTION_SLOTS threads, each card in its own context
  (CardRun); the loop goes on watching meanwhile. Every input passes
  Runner.send. With the real mouse one card's inputs go at a time (the input
  gate, shared with other tabs); with a mouse per card (v69, '수동') cards
  in different windows send at the same time (input_gate.WindowGates).
  Search threads never send input.
A result carries the screen and input count it was found on: it may act only
if no input was sent since its search started and its area did not change
after that screen. Before any action the target is confirmed on a fresh
capture with the same gate as every click.
"""
import copy, os, threading, time, weakref
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext

import cv2
import numpy as np

import core
import diagnostics
import gate
import key_node
import left_check
from automation_errors import (CaptureError, Halt, InputBlocked, InputTargetChanged, OutOfScope, PointerMoved,
                               SafetyStop, TargetUnavailable)
from change_detector import mean_color_of
from dirty_tiles import changed_tiles, TILE
from error_report import report
from win_input import Mouse


def _setting(name, default):
    try:
        return type(default)(os.environ.get(name, default))
    except ValueError:
        return default


# Search threads for the whole program (all board tabs share them): half the
# logical processors, at most 6. Measured on a 32-thread PC (2026-12-18):
# 20 cards at once p95 1209/681/420/311/267 ms with 1/2/4/6/8 workers; 8 used
# more CPU for little gain. OpenCV's own thread count made no steady
# difference, so it is left as it is.
WORKERS = max(1, _setting('IMAGEMACRO_WORKERS', min(6, max(1, (os.cpu_count() or 4) // 2))))
# Searches waiting or running per board, per worker (x1/x2/x4 of the default
# are compared with IMAGEMACRO_QUEUE=2/4/8 in the load tests).
QUEUE_PER_WORKER = max(1, _setting('IMAGEMACRO_QUEUE', 2))
# Precise passes: 'dynamic' = whenever no quick search is waiting (at most half
# the workers); 'fixed' = the earlier ration of 2 a second, 2 s per target.
HEAVY_MODE = os.environ.get('IMAGEMACRO_HEAVY', 'dynamic')
HEAVY_GAP = .25        # shortest time between two precise passes of one target
FULL_RECHECK = 30.     # each card's whole area is searched again at least this often
CYCLE = .03            # shortest time between two screen reads
CYCLE_MAX = .12        # longest, while the pool is behind
REARMS = ('disappear', 'interval')
# A result may act only if its screen was read this recently (the click is
# still confirmed on a fresh capture of its place). 0.5 s until 2026-12-18:
# with 12 cards ready at once the last ones expired while waiting their turn
# and went back to the search queue (soak phase 4, found -> click p95 3 s).
RESULT_MAX_AGE = 1.
GIVE_WAY = .3       # s a found image waits for the look at one of a better priority
HEAT = .7              # weight of the past in each tile's change rate
VOLATILE = .5          # tiles changing at least this often are 'always changing'
VOLATILE_RATE = 12.    # searches per second, all cards together, for changes there only
QUICK_METHODS = ('exact_rgb', 'button', 'scaled_rgb')   # what a quick search finds as well
BOX_MARGIN = 2         # px around a result whose pixels must stay the same
# Batch detection of new images in the changed parts (change_detector.py);
# IMAGEMACRO_BATCH=0 turns it off (the cards' own searches only, as before).
BATCH = os.environ.get('IMAGEMACRO_BATCH', '1') != '0'
# 12-22 (complex 20-node check): cards whose actions may run at once. Their
# inputs still go one card at a time (the input gate, a card's actions as one
# bundle); a card that only waits (a delay, an image) lets another one act.
# Before, one input thread ran one card at a time: a card waiting 20 s for an
# image held all 19 others (5 of 64 appearances acted in 90 s).
ACTION_SLOTS = max(1, _setting('IMAGEMACRO_CARD_SLOTS', 8))
# v68 (P0): failures that stop the whole board whatever the tab's card
# policy: a stop, the run scope, the input device refused, the screen
# unreadable (safety cannot be confirmed), memory, and the engine's own
# safety stops (T10: input already sent, a loop of jumps or rows, the
# pointer taken by the user, the input target changed).
GLOBAL_FAILURES = (Halt, OutOfScope, InputBlocked, CaptureError, MemoryError, SafetyStop,
                   PointerMoved, InputTargetChanged, TargetUnavailable)
FAILURE_TRACE = 200          # failures kept per run (the oldest go)
BORDER_PROOF = .95           # a board match below this is searched again precisely before it acts
# 12-23 (P0-01/03, 20-node real input): where a card works.
PLACE_KEEP = .6              # s a card's places stay its own after it ends (the screen catches up)
WORK_MARGIN = 3              # a card's work area: its places widened by this many of their largest side
READ_GAP = .5                # s between two screen reads (a pause, a capture error): what changed meanwhile has no known time
RUN_GONE = 1.                # s an image must stay gone while its card runs to count as having left
HOVER_KEEP = .6              # s after its click a button may still be drawn as under the pointer
HOVER_LOOK = .3              # s until a button drawn like that is looked at again
DETECT_SHARE = max(0, _setting('IMAGEMACRO_DETECT_SHARE', 1))   # card searches let run during a detector job

_pool = None
_pool_lock = threading.Lock()


def search_pool():
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(WORKERS, thread_name_prefix='Image Macro search')
        return _pool


def board_targets(steps):
    """The rows watched as cards; a row a line leads to runs from that line
    only (T10: it was also its own card and could run twice)."""
    linked = core.linked_rows(steps)
    return [s for s in steps if s['enabled'] and s['kind'] == 'image' and s['id'] not in linked]


def board_combos(steps):
    return [s for s in steps if s['enabled'] and s['kind'] == 'combo']


COMBO_EVERY = .1     # shortest time between two judgements of the board's groups


class ComboCard:
    """An image combination group on the board (F1): judged on the board's
    own screen reads by one thread of its own, its actions run on the same
    input thread as the cards', one action at a time."""
    __slots__ = ('watch', 'step', 'running', 'armed', 'needs', 'queued')

    def __init__(self, watch):
        self.watch, self.step = watch, watch.group
        self.running = self.armed = self.needs = self.queued = False


class GaveWay(Exception):
    """A precise pass stopped because its target's area changed."""


class Frame:
    """One screen read, read-only for the searches."""
    __slots__ = ('image', 'seq', 'cache', 'at', 'origin', 'epoch')

    def __init__(self, image, seq, cache, at, origin, epoch):
        self.image, self.seq, self.cache, self.at, self.origin = image, seq, cache, at, origin
        self.epoch = epoch    # inputs sent before this screen was read


class Patch:
    """The pixels around one place of a screen (P0-03). A card waiting to
    re-arm kept the whole screen it acted on (5376x1440: 23 MB each, up to
    one per card): only the place and a margin are kept. Reads like the
    full RGB array for slices inside the kept part; .shape is the screen's,
    so a screen of another size still counts as changed."""
    __slots__ = ('pixels', 'left', 'top', 'shape')
    MARGIN = 12

    def __init__(self, full, box, origin):
        h, w = full.shape[:2]
        x, y = box[0] - origin[0], box[1] - origin[1]
        m = self.MARGIN
        self.left, self.top = max(0, x - m), max(0, y - m)
        right, bottom = min(w, x + box[2] + m), min(h, y + box[3] + m)
        self.pixels = np.array(full[self.top:max(self.top, bottom), self.left:max(self.left, right)])
        self.shape = full.shape

    def __getitem__(self, key):
        ys, xs = key[:2]
        ph, pw = self.pixels.shape[:2]
        if (ys.start < self.top or xs.start < self.left
                or ys.stop > self.top + ph or xs.stop > self.left + pw):
            raise IndexError('outside the kept place')
        return self.pixels[ys.start - self.top:ys.stop - self.top, xs.start - self.left:xs.stop - self.left]


def patch(full, box, origin):
    if full is None or box is None or origin is None or isinstance(full, Patch):
        return full
    return Patch(full, box, origin)


class Target:
    def __init__(self, step, order):
        self.step = step
        self.order = order
        self.hits = 0
        self.point = None
        self.result = None
        self.result_seq = -1      # screen the result was found on
        self.seen_seq = -1        # newest screen it was found on (kept after acting)
        self.result_epoch = -1    # input count when that search started
        self.armed = True
        self.running = False      # its actions are being run
        self.ran_at = -1e9
        self.heavy_at = -1e9
        self.heavy_seq = -1       # screen the last precise pass looked at
        self.seen_at = None
        self.seen_first = None    # v68: screen number it was first seen on (the order of rows)
        self.ready_first = None   # the appearance (seen_first) it was first ready to act with, and when
        self.ready_at = 0.
        self.ambiguous_told = False
        self.future = None
        self.future_heavy = False
        self.submitted_at = 0.
        self.checked_seq = -1     # newest screen searched
        self.checked_at = 0.
        self.changed_seq = 0      # newest screen on which its area changed
        self.shown = None
        self.needs = True         # search again even if its area did not change
        self.look_at = 0.         # when to look again although nothing changed (see only_hovered); 0: no such time
        self.changes = {}         # its own record of the last empty search (dirty tiles)
        self.hint_seq = -1        # screen on which its image seemed to appear (order only)
        self.full_at = time.monotonic()   # last search not limited to the changed part
        self.found_pixels = None  # the screen its result was found on (RGB array)
        self.box_changed_seq = -1 # newest screen on which the pixels at its result changed
        self.quick_found = False  # its last result came from a quick search
        self.box = None           # where it was last found (kept while it acts)
        self.volatile_seq = -1    # newest screen with a change only in always-changing tiles
        self.volatile_at = 0.     # when such a change last led to a search
        self.left_seq = -1        # newest screen on which its acted place changed
        self.moved_seq = -1       # the same, also while that change is still to be looked at
        self.acted_seq = -1       # screen number when its actions were handed over
        # Stabilisation P0-01 (2026-12-21): newest screen on which it was seen
        # still in its acted place. A change of that place is looked for
        # after it, not only after acting: once its place had changed for
        # another reason (a strip passing by) and it was seen still there,
        # its real disappearance was never flagged and went by unseen while
        # 50 cards waited their turn (100 s trace: 12 of 17 misses, no
        # search at all in the 1.1-1.5 s it was gone).
        self.still_seq = -1
        self.acted_box = None     # where it was when it acted, and the screen then
        self.acted_point = None
        self.absent_from = self.absent_to = None   # its last proven absence: first and last screen read
        self.absent_seq = -1      # and the number of that last screen
        self.back_since = None    # read time of the first screen it was found on after that
        self.acted_pixels = None
        self.acted_image = None
        self.gone_in_run = None   # (screen number, read time) it was first seen gone while its card ran (fix A)
        self.back_at = None       # read time of the first change of its place after that (earliest return)
        # A quick look saw it gone while its card ran, and none has ended since
        # the run did: that look comes first, no precise pass before it.
        self.quick_tells = False
        # The changes of its place since it acted: (screen number, its read
        # time, the earliest time it can have changed, see board_loop).
        self.place_changes = deque(maxlen=8)
        # The same for its whole search area: (screen number, earliest time).
        self.area_changes = deque(maxlen=64)

    def place_changed(self, seq):
        """The pixels where it acted are others on this screen."""
        self.moved_seq = seq
        if self.left_seq <= self.still_seq:
            self.left_seq = seq

    def seen_still(self, seq):
        """A look found it where it acted. What changed there after that screen
        is a new reason to look (12-25: a dot that faded away was looked at
        while still pale and called 'there'; that it left meanwhile was never
        looked at, and the next one went by)."""
        self.still_seq = seq
        if self.moved_seq > seq:
            self.left_seq = self.moved_seq

    def note_gone(self, looked, at):
        """Nowhere on this screen (its number, read time) while its card runs.
        Also when its place changed since the look that first missed it: that
        change was no return (it left in two steps; 12-24: never clicked)."""
        known = self.gone_in_run
        between = [] if known is None else [c for c in self.place_changes if known[0] < c[0] <= looked]
        if known is not None and not between:
            return
        # One change, nowhere before it and nowhere after it: gone all along
        # ('saving' -> 'done', T111). With more it can have been back between.
        once = len(between) == 1 and between[0][1] - between[0][2] < READ_GAP and self.place_changes[0][0] <= known[0]
        self.gone_in_run = (looked, known[1] if once else at)
        # Its place may have changed again before this look was handed over:
        # back since then at the earliest (T110 A: gone .5 s timed as 1.2 s,
        # clicked twice).
        self.back_at = self.back_since_look()

    def back_since_look(self):
        """The first change of its place after the screen it was seen gone on;
        None: none yet. With more changes than are kept, that screen's own
        time: the first may be forgotten, so no time gone is claimed."""
        screen, at = self.gone_in_run
        changes = self.place_changes
        if len(changes) == changes.maxlen and changes[0][0] > screen:
            return at
        return next((early for number, _, early in changes if number > screen), None)


def clicks_own(step):
    """The card clicks its own image (itself, or by a click step inside)."""
    return step.get('image_action') == 'click' or any(
        s['kind'] == 'click' and s.get('source') == step['id'] for s in core.walk(step.get('children') or ()))


def same_button(box, point, acted_box, acted_point, same_image):
    """The same click point; or, for two pictures of one button, each click
    point in the other's box. One picture with two click places (a toolbar)
    is two buttons."""
    if max(abs(a - b) for a, b in zip(point, acted_point)) < 8:
        return True
    inside = lambda p, b: b[0] <= p[0] < b[0] + b[2] and b[1] <= p[1] < b[1] + b[3]
    return not same_image and inside(point, acted_box) and inside(acted_point, box)


def inside_pairs(project, steps, share=.35):
    """(small image, large image) pairs of the cards where the small image
    lies inside the large one and covers a good part of it (a shorter label,
    not an icon on a whole toolbar)."""
    from image_advice import conflicts
    pairs = set()
    for c in conflicts(project, steps):
        if c['kind'] != 'inside':
            continue
        a, b = project['images'][c['a']], project['images'][c['b']]
        ma, mb = core.model_for(a), core.model_for(b)
        if ma.width * ma.height >= share * mb.width * mb.height:
            pairs.add((c['a'], c['b']))
    return pairs


STATES = ('idle', 'seen', 'confirmed', 'queued', 'running', 'cooldown')
STATE_TEXT = dict(idle='찾는 중', seen='발견 · 확인 중', confirmed='확인됨', queued='실행 차례 기다림',
                  running='실행 중', cooldown='다음에 다시 할 때를 기다림')


def state_of(target, action_target=None):
    """E08: where a card stands, from its fields (one source of truth):
    idle -> seen -> confirmed -> queued -> running -> cooldown -> idle."""
    if target.running:
        return 'running'
    if not target.armed:
        return 'cooldown'
    if target.result is None:
        return 'idle'
    if target.hits < target.step.get('stable', 1):
        return 'seen'
    # Confirmed while other cards' actions run (every action slot taken): it waits its turn.
    acting = action_target if isinstance(action_target, list) else [action_target] if action_target is not None else []
    return 'queued' if len(acting) >= ACTION_SLOTS and target not in acting else 'confirmed'


class BoardRunner(core.Runner):
    """A Runner whose workflow is the board loop (actions reuse Runner)."""
    board_detection = True     # its own watch (not a card's steps): see same_size

    # The change detector's state; execute_workflow sets them for a real run.
    detect_pool = None
    detect_future = None
    detect_tiles = None
    detect_ref = None
    volatile_now = None

    peers = ()                 # v69: the other tabs' boards (parallel_run)
    take_lock = nullcontext()  # and the lock they take a button under

    def execute_workflow(self):
        steps = board_targets(self.top_steps)
        groups = board_combos(self.top_steps)
        keys = key_node.nodes(self.top_steps)
        self.key_runs = {}         # step id -> future of a node that begins by keyboard
        self.key_pool = None
        if not steps and not groups and not keys:
            return
        self.targets = [Target(s, i) for i, s in enumerate(steps)]
        import combo_watch
        self.combos = [ComboCard(combo_watch.ComboWatch(self, s)) for s in groups]
        self.combo_pool = ThreadPoolExecutor(1, thread_name_prefix='Image Macro board combo') if groups else None
        self.combo_future = None
        self.combo_at = 0.
        self.combo_read = -1
        # Registered images are prepared in the background: watching starts
        # at once and the first searches find most of it ready.
        threading.Thread(target=self.prepare_images, args=(steps,), daemon=True,
                         name='Image Macro board prepare').start()
        self.seq = 0
        self.last_read = None
        self.latest = None
        self.board_dpi = 96
        if self.native_capture:
            try:
                from desktop import monitors
                self.board_dpi = max((m.get('dpi', 96) for m in monitors()), default=96)
            except Exception:
                pass
        self.board_capture = None
        self.last_pixels = None
        self.heat = None
        self.volatile_tokens, self.volatile_tokens_at = 0., time.monotonic()
        self.pool = search_pool()
        self.limit = QUEUE_PER_WORKER * WORKERS
        self.heavy_limit = max(1, WORKERS // 2)
        self.heavy_tokens = 1.
        self.tokens_at = time.monotonic()
        self.action_pool = ThreadPoolExecutor(ACTION_SLOTS, thread_name_prefix='Image Macro board input')
        if self.input_gate is None:
            from input_gate import InputGate, WindowGates
            self.card_gate = WindowGates() if self.manual else InputGate()
        self.contexts = {}           # card id -> CardRun (the card's own run state)
        # shared by every card's context (keyed by step id)
        self.__dict__.setdefault('combo_watches', {})
        self.__dict__.setdefault('scene_captures', {})
        self.detect_pool = ThreadPoolExecutor(1, thread_name_prefix='Image Macro board detect') if BATCH else None
        self.detect_future = None
        self.detect_tiles = None     # calm tiles changed since the detector's last look
        self.detect_out = deque()
        self.detect_ref = None       # pixels of each part as the detector last looked at it
        self.known_scales = []       # sizes images were found at on this screen, newest first
        self.actions = {}         # target or combo card -> future of its actions
        self.failures = deque(maxlen=FAILURE_TRACE)
        self.started_at = time.monotonic()
        self.wake = threading.Event()
        self.stats = dict(captures=0, capture_ms=0., searches=0, heavy=0, quick_ms=0., heavy_ms=0.,
                          wait_ms=0., wait_max_ms=0., newer_screen=0, stopped=0, gave_way=0, hints=0, full_rechecks=0, kept=0, revalidated=0, cycles=0, behind=0,
                          batch_jobs=0, batch_ms=0., batch_found=0, batch_left=0, batch_late=0)
        try:
            self.start_keys(keys)
            if steps or groups:
                self.board_loop()
            while not self.keys_ended():
                self.check(False)
                self.wake.wait(CYCLE_MAX)
                self.wake.clear()
        finally:
            for target in self.targets:
                if target.future is not None:
                    target.future.cancel()
            self.end_actions()
            if self.detect_pool is not None:
                self.detect_pool.shutdown(wait=False, cancel_futures=True)
            if self.combo_pool is not None:
                self.combo_pool.shutdown(wait=False, cancel_futures=True)
            if self.board_capture is not None:
                self.board_capture.close()

    def start_keys(self, keys):
        """The nodes that begin by keyboard: each on its own thread, in its own
        run state, from the start of the run (key_node)."""
        if not keys:
            return
        self.key_pool = ThreadPoolExecutor(len(keys), thread_name_prefix='Image Macro board keys')
        for step in keys:
            ctx = self.card_context(step['id'], KeyRun)
            ctx.row_rank = .5 * self.top_steps.index(step) / max(1, len(self.top_steps))
            future = self.key_runs[step['id']] = self.key_pool.submit(ctx.run_card, ctx.act_keys, step)
            future.add_done_callback(lambda _: self.wake.set())

    def keys_ended(self):
        """Takes the ended ones' outcomes: what stops every node is raised here."""
        for uid, future in [(u, f) for u, f in self.key_runs.items() if f.done()]:
            del self.key_runs[uid]
            future.result()
        future = None            # no cycle with its exception (see collect)
        return not self.key_runs

    def end_actions(self):
        """The run is ending: every card's actions are given 10 s in all,
        then their contexts let go (no input may follow the run)."""
        running = [f for f in (*self.actions.values(), *self.key_runs.values()) if not f.done()]
        if running:
            self.cancel.set()
            end = time.monotonic() + 10
            for f in running:
                try:
                    f.result(max(.01, end - time.monotonic()))
                except Exception:
                    pass
        f = running = None       # no cycle with an exception (see collect)
        self.action_pool.shutdown(wait=False, cancel_futures=True)
        if self.key_pool is not None:
            self.key_pool.shutdown(wait=False, cancel_futures=True)
        for ctx in self.contexts.values():
            if not getattr(ctx, 'busy', False):     # a running card closes its own (T92)
                ctx.close_card()
        self.contexts.clear()
        self.key_runs.clear()
        self.actions.clear()        # their callbacks refer to the board

    def drop_screens(self):
        """The board's part of Runner.drop_screens (12-22, T70): its newest
        frame, the detector's reference and each card's found and acted
        pixels. Kept while an action still runs (it was given 10 s to end)."""
        if any(not f.done() for f in (*getattr(self, 'actions', {}).values(), *getattr(self, 'key_runs', {}).values())):
            return                  # (review T73: nothing at all, its first-input check included)
        core.Runner.drop_screens(self)
        self.latest = self.last_pixels = None
        self.detect_ref = self.detect_tiles = None
        self.detect_future = self.combo_future = None
        if getattr(self, 'detect_out', None) is not None:
            self.detect_out.clear()
        for target in getattr(self, 'targets', ()):
            target.future = None
            target.found_pixels = target.acted_pixels = target.acted_image = None
            target.changes = {}
        for card in getattr(self, 'combos', ()):
            card.watch.changes = {}
            card.watch.last = None

    def prepare_images(self, steps):
        """Build each registered image's search data once before it is needed
        (cards sharing an image share it): outline and color samples, the
        sizes its card searches at (bounded cache of the model), and the
        label text read at three sizes for the text check."""
        from recognition import scale_candidates
        from recognition_text import stable_text
        dpi = 96
        if self.native_capture:
            try:
                from desktop import monitors
                dpi = max((m.get('dpi', 96) for m in monitors()), default=96)
            except Exception:
                pass
        done = set()
        for s in steps:
            if self.cancel.is_set():
                return
            model = self.templates.get(s['image'])
            if model is None:
                continue
            try:
                if s['image'] not in done:
                    model.silhouette
                    model.anchor_colors
                    mean_color_of(model)
                import recognition_large
                large = recognition_large.of(model) is not None       # (prepare_large; its full-size copies are not needed)
                for scale in () if large else scale_candidates(s['scales'], self.p['images'][s['image']].get('dpi'), dpi):
                    w, h = max(4, round(model.width * scale)), max(4, round(model.height * scale))
                    model.variant(w, h)
                if s['image'] not in done:
                    stable_text(model)
            except Exception:
                pass    # built again, and reported, by the search itself
            done.add(s['image'])
        try:
            self.conflict_pairs = inside_pairs(self.p, steps)
        except Exception:
            self.conflict_pairs = set()
        if self.detect_pool is not None:
            self.warm_detector(steps)

    def warm_detector(self, steps):
        """Run the detector once on a made-up screen holding the first card's
        image, so the first real image does not pay for loading and first
        calls (2026-12-19: 97 ms cold, 11 ms warm). Nothing is acted on."""
        try:
            from PIL import Image
            from change_detector import Card, detect
            import text_ocr
            text_ocr.available()
            for s in steps:
                model = self.templates.get(s['image'])
                if model is None or model.mask is not None or model.alpha is not None or model.strict:
                    continue
                w, h = model.width, model.height
                before = np.full((h * 3 + 40, w * 3 + 40, 3), 240, np.uint8)
                after = before.copy()
                after[h + 20:2 * h + 20, w + 20:2 * w + 20] = model.pixels
                tiles = changed_tiles(before, after)
                if tiles is None or not tiles.any():
                    return
                card = Card(-1, s['image'], model, s['threshold'], s['offset'], s.get('color_match', True),
                            (1.,), None)
                detect(Image.fromarray(after), after, before, tiles, (0, 0), [card], (), lambda: None, budget=1.)
                return
        except Exception:
            pass       # a warm-up only

    def states(self):
        """{card id: state} of every card (E08), for diagnostics and tests."""
        acting = list(getattr(self, 'actions', {}))
        return {t.step['id']: state_of(t, acting) for t in getattr(self, 'targets', [])}

    def taken(self, target):
        """Another card clicked this very button and it has not left since:
        one button is clicked by one card, the first to take it (the user's
        rule, 12-23). What counts is a click really sent (CardRun.took), not
        that the other card saw the image (review T107 #3)."""
        r = target.result or {}
        box, point = r.get('box'), r.get('point')
        if not box or not point or not clicks_own(target.step):
            return False
        now = time.monotonic()
        # v69: the boards of the other tabs too (one button, one node, in the
        # whole run); before, two tabs watching one button both clicked it.
        everyone = [(self, t) for t in self.targets]
        for peer in self.peers:
            try:
                everyone += [(peer, t) for t in peer.__dict__.get('targets', ())]
            except ReferenceError:
                pass                  # that tab's run is over
        for board, other in everyone:
            ctx = board.__dict__.get('contexts', {}).get(other.step['id'])
            took = getattr(ctx, 'took', None)
            if took is None and other.running and other.acted_point and clicks_own(other.step):
                took = (other.acted_box, other.acted_point, float('inf'))      # about to click it
            if other is target or took is None:
                continue
            acted_box, acted_point, at = took
            same_image = target.step['image'] == other.step['image']
            gone, seen_box = other.gone_in_run, other.box      # read once: its own tab clears them at any moment (T110)
            if other.step.get('rearm', 'disappear') == 'disappear':
                if other.armed:
                    continue          # it saw the image leave
            elif not same_image:
                continue
            # This card's own look saw its image gone after that click, for
            # long enough that a pressed look or a redraw is not a leaving.
            if target.absent_to is not None and target.absent_to > at \
                    and target.back_since - max(target.absent_from, at) >= RUN_GONE:
                continue
            if not same_image and at < now and (
                    seen_box is not None and not self.same_place(seen_box, acted_box)
                    or gone is not None and now - gone[1] >= RUN_GONE):
                continue              # its picture is gone or only elsewhere: this is the next button (T108 N3)
            if same_button(box, point, acted_box, acted_point, same_image):
                return True
        return False

    def inside_other(self, target):
        """§10: this card's image lies inside another card's larger image
        (e.g. '저장' in '저장하기') and that other image is seen at this very
        place: the two cannot be told apart here, so this card holds."""
        pairs = getattr(self, 'conflict_pairs', None)
        box = target.result.get('box') if target.result else None
        if not pairs or not box:
            return False
        x, y, w, h = box
        for other in self.targets:
            if other is target or (target.step['image'], other.step['image']) not in pairs \
                    or other.box is None:
                continue
            ox, oy, ow, oh = other.box
            ix = max(0, min(x + w, ox + ow) - max(x, ox))
            iy = max(0, min(y + h, oy + oh) - max(y, oy))
            if ix * iy >= .8 * w * h:
                return True
        return False

    # -- screen -------------------------------------------------------------
    def board_roi(self):
        """P0-01: with a run scope only that rectangle is read (a missing
        monitor or window stops the run, OutOfScope). None: every monitor."""
        if self.shared_capture is not None or not self.native_capture or self.p.get('run_scope') is None:
            return None
        return tuple(int(v) for v in self.scope_limit())

    def read_screen(self, roi=None):
        started = time.perf_counter()
        try:
            if self.shared_capture is not None:
                return self.shared_capture.read(None, self.capture)
            if self.native_capture:
                if self.board_capture is None:
                    from runtime_capture import RuntimeCapture
                    self.board_capture = RuntimeCapture()
                try:
                    frame = self.board_capture.read(roi, self.capture)
                    if roi is not None:
                        frame.info['scope_rect'] = roi
                    return frame
                except CaptureError:
                    raise
                except Exception as error:
                    raise CaptureError(str(error)) from error
            return self.capture(None)
        finally:
            self.stats['captures'] += 1
            self.stats['capture_ms'] += (time.perf_counter() - started) * 1000

    def changed_areas(self, old, new):
        """Tile map of what changed (None: compare everything)."""
        if old is None or old is new:
            self.last_pixels = None if old is None else self.last_pixels
            return None if old is None else False
        a = self.last_pixels if self.last_pixels is not None else np.asarray(old)
        b = np.asarray(new)
        self.last_pixels = b
        if a.shape != b.shape:
            return None
        if getattr(self, 'detect_pool', None) is not None and (
                self.detect_ref is None or self.detect_ref.shape != a.shape):
            # What the detector compares the first change with is the screen
            # before it. Until 2026-12-19 it took the changed screen itself:
            # no object was seen, and of 50 images appearing at once it found
            # one (p95 1.4 s with 20 of 50 shown).
            self.detect_ref = a.copy()
        return changed_tiles(a, b)

    def keep(self, target, pixels):
        """The screen a result was found on: whole for a card still to act
        (still_valid compares the changed parts), only its place for one
        waiting to re-arm (P0-03)."""
        if pixels is None or target.armed or target.box is None:
            return pixels
        return patch(pixels, target.box, getattr(getattr(self, 'latest', None), 'origin', None))

    def box_changed(self, result, tiles, origin, found=None, margin=None):
        """Did the pixels at (and 8 px around) a result change? With the
        screen the result was found on (found), a change in the tile grid
        near it is checked on the pixels themselves (box + BOX_MARGIN px):
        a tile is 32 px, and before 2026-12-18 an animation next to a button
        voided its result on every screen so it was never clicked."""
        if tiles is None or not result.get('box'):
            return True
        if tiles is False:
            return False
        x, y, w, h = result['box']
        ox, oy = origin
        l, t = max(0, (x - ox - 8) // TILE), max(0, (y - oy - 8) // TILE)
        r, b = (x - ox + w + 8) // TILE + 1, (y - oy + h + 8) // TILE + 1
        if not tiles[t:b, l:r].any():
            return False
        new = self.last_pixels
        if found is None or new is None or found.shape != new.shape:
            return True
        m = BOX_MARGIN if margin is None else margin
        l, t = max(0, x - ox - m), max(0, y - oy - m)
        r, b = min(new.shape[1], x - ox + w + m), min(new.shape[0], y - oy + h + m)
        if r <= l or b <= t:
            return True
        try:
            return not np.array_equal(found[t:b, l:r], new[t:b, l:r])
        except IndexError:
            return True

    def target_changed(self, target, tiles, origin, volatile=None):
        """True: its area changed. 'volatile': it changed only in tiles that
        change all the time (an animation, a video): searched at a shared,
        limited rate instead of on every screen (see schedule). False: no."""
        if tiles is None:
            return True
        if tiles is False:
            return False
        try:
            area = self.area(target.step)
        except CaptureError:
            return False
        if area is None:
            part = tiles
            calm = None if volatile is None else volatile
        else:
            x, y, w, h = area
            ox, oy = origin
            l, t = max(0, (x - ox) // TILE), max(0, (y - oy) // TILE)
            r, b = (x - ox + w) // TILE + 1, (y - oy + h) // TILE + 1
            part = tiles[t:b, l:r]
            calm = None if volatile is None else volatile[t:b, l:r]
        if not part.any():
            return False
        if calm is None or (part & ~calm).any():
            return True
        return 'volatile'

    def update_heat(self, tiles):
        """Each tile's recent change rate; returns the always-changing tiles
        (None before there is a history)."""
        if tiles is None or tiles is False:
            if self.heat is not None and tiles is False:
                self.heat *= HEAT
            return None
        if self.heat is None or self.heat.shape != tiles.shape:
            self.heat = tiles.astype(np.float32)
            return None
        self.heat = self.heat * HEAT + tiles * (1 - HEAT)
        return self.heat >= VOLATILE

    def hint(self, tiles, pixels):
        """Compare each waiting card's image, at its registered size, with
        the changed part of the screen (gray, correlation). Cards that seem
        to be there are searched first. Nothing is decided here."""
        if tiles is None or tiles is False or pixels is None or tiles.mean() > .35:
            return
        count, _, boxes, _ = cv2.connectedComponentsWithStats(tiles.astype(np.uint8), connectivity=8)
        if count <= 1 or count > 17:
            return
        height, width = pixels.shape[:2]
        crops = []
        for x, y, w, h, _ in boxes[1:count]:
            left, top = x * TILE, y * TILE
            crops.append((left, top, min(width, (x + w) * TILE), min(height, (y + h) * TILE)))
        candidates = [t for t in self.targets if not t.running and t.armed and t.result is None
                      and (m := self.templates.get(t.step['image'])) is not None and m.mask is None and m.alpha is None]
        for left, top, right, bottom in crops:
            scores, grays = [], {}
            for target in candidates:
                gray = self.templates[target.step['image']].gray
                th, tw = gray.shape
                # room for the image around the change
                l, t = max(0, left - tw), max(0, top - th)
                r, b = min(width, right + tw), min(height, bottom + th)
                if r - l < tw or b - t < th:
                    continue
                key = (l, t, r, b)
                if key not in grays:
                    grays[key] = cv2.cvtColor(np.ascontiguousarray(pixels[t:b, l:r]), cv2.COLOR_RGB2GRAY)
                scores.append((float(cv2.matchTemplate(grays[key], gray, cv2.TM_CCOEFF_NORMED).max()), target))
            if not scores:
                continue
            best = max(score for score, _ in scores)
            # only the best-looking cards of this change (look-alike buttons
            # of the same style score high too)
            for score, target in scores:
                if score >= max(.9, best - .02):
                    target.hint_seq = self.seq
                    self.stats['hints'] += 1

    # -- batch detection (change_detector.py) --------------------------------
    def detect_cards(self):
        from change_detector import Card
        from recognition import scale_candidates
        cards = []
        for index, t in enumerate(self.targets):
            if not t.armed or t.running or t.result is not None:
                continue
            step = t.step
            if step.get('anchor') or step.get('context'):
                continue
            model = self.templates.get(step['image'])
            if model is None or model.mask is not None or model.alpha is not None or model.strict or getattr(model, 'expected_text', ''):
                continue
            try:
                area = self.area(step)
            except CaptureError:
                continue
            scales = tuple(scale_candidates(step['scales'], self.p['images'][step['image']].get('dpi'),
                                            self.board_dpi))
            cards.append(Card(index, step['image'], model, step['threshold'], step['offset'],
                              step.get('color_match', True), scales, area))
        return cards

    def detect_job(self, frame, pixels, before, tiles, cards, known):
        from change_detector import detect

        def check():
            if self.cancel.is_set() or self.paused.is_set():
                raise core.Halt()
        from recognition import shared_frames
        started = time.perf_counter()
        with shared_frames(frame.cache):       # the screen's gray / reduced maps, shared with the searches
            results, left, info = detect(frame.image, pixels, before, tiles, frame.origin, cards, known, check,
                                         deliver=lambda key, r: self.deliver(key, r, frame, pixels))
        for k, v in info.items():
            if k not in ('ms', 'done'):
                self.stats['batch_' + k] = self.stats.get('batch_' + k, 0) + v
        self.detect_done = info.get('done', [])
        return results, left, frame, pixels, (time.perf_counter() - started) * 1000

    def take_batch(self, key, r, frame, pixels, now):
        """One image the detector found (already judged as by a card search)."""
        target = self.targets[key]
        # Not over a card search of a newer screen that found nothing.
        if not target.armed or target.running or target.result is not None:
            self.stats['batch_had'] = self.stats.get('batch_had', 0) + 1
            return
        if target.checked_seq > frame.seq:
            self.stats['batch_stale'] = self.stats.get('batch_stale', 0) + 1
            return
        # The size it was found at is remembered as after a card search:
        # the quick search then tries it and can show the card left
        # (soak 2026-12-19: 4 of 16 misses, cards clicked at 1.25 x).
        if r.get('method') is None:
            self.remember_scale(r.get('image') or target.step['image'], r)
        self.update(target, r, now, frame.seq, frame.epoch)
        target.quick_found = self.quick_covers(target.step, r)
        target.found_pixels = self.keep(target, pixels)
        if target.result is not None:
            target.result['read_at'] = frame.at
        self.stats['batch_found'] += 1
        scale = r.get('scale') or 1.
        if abs(scale - 1) >= .03:
            self.known_scales = [scale] + [s for s in self.known_scales if abs(s - scale) >= .03][:3]

    def deliver(self, key, r, frame, pixels):
        """On the detector thread: hand a result over while the job still
        checks others (at its end the first ones came after the cards' own
        searches, 2026-12-19)."""
        self.detect_out.append((key, r, frame, pixels))
        self.wake.set()

    def detect_tick(self, now):
        """Take the detector's results (found images, judged as by a card
        search) and hand it the newest screen with every calm change since
        its last look. One job at a time; screens read meanwhile are merged."""
        if self.detect_pool is None:
            return
        while self.detect_out:
            self.take_batch(*self.detect_out.popleft(), now)
        future = self.detect_future
        if future is not None:
            if not future.done():
                return
            self.detect_future = None
            while self.detect_out:          # (accepted between the two looks)
                self.take_batch(*self.detect_out.popleft(), now)
            try:
                results, left, frame, pixels, ms = future.result()
            except core.Halt:
                results, left, frame, pixels, ms = [], None, None, None, 0.
            except Exception as error:
                self.emit('log', f'노드 매크로 · 일괄 검색 오류 · {report("노드 매크로 일괄 검색", error)}')
                results, left, frame, pixels, ms = [], None, None, None, 0.
            future = None        # no cycle with its exception (see collect)
            self.stats['batch_jobs'] += 1
            self.stats['batch_ms'] += ms
            ref = self.detect_ref
            if pixels is not None and ref is not None and ref.shape == pixels.shape:
                # The parts looked at are now the state later changes are compared with.
                for l, t, r, b in getattr(self, 'detect_done', ()):
                    ref[t:b, l:r] = pixels[t:b, l:r]
            if left is not None and left.any():
                self.stats['batch_left'] += 1
                if self.detect_tiles is None or self.detect_tiles.shape != left.shape:
                    self.detect_tiles = left
                else:
                    self.detect_tiles |= left
        tiles = self.detect_tiles
        latest = self.latest
        if latest is not None and self.last_pixels is not None and (
                self.detect_ref is None or self.detect_ref.shape != self.last_pixels.shape):
            # The state each part was in when last looked at (objects are what
            # differs from it); updated per part after each look.
            self.detect_ref = self.last_pixels.copy()
        volatile = getattr(self, 'volatile_now', None)
        if tiles is not None and volatile is not None and volatile.shape == tiles.shape:
            # Parts handed back by a job, or changed before their tiles were
            # known to change all the time: always-changing tiles stay with
            # the cards' own rate-limited searches (schedule).
            tiles &= ~volatile
        if tiles is None or latest is None or not tiles.any():
            return
        cards = self.detect_cards()
        self.detect_tiles = None
        if not cards:
            return
        shared = latest.cache.get(('rgb', id(latest.image)))
        pixels = shared[1] if shared is not None else np.asarray(latest.image)
        self.detect_future = self.detect_pool.submit(self.detect_job, latest, pixels, self.detect_ref, tiles,
                                                     cards, tuple(self.known_scales))
        self.detect_future.add_done_callback(lambda _: self.wake.set())

    # -- searching ----------------------------------------------------------
    def wants_search(self, target):
        if target.future is not None:
            return False
        if self.awaits_disappearance(target) and target.acted_box is not None \
                and target.left_seq <= target.still_seq:
            # Waiting to re-arm and the pixels where it acted are unchanged:
            # no result can re-arm it (see update), so it is not searched
            # until that place changes. Before 2026-12-19 every change
            # anywhere searched all such cards again (soak phase 4: a third of
            # all searches found a clicked image still in its place, and the
            # queue had no room to see others leave: 177 misses).
            return False
        if self.awaits_disappearance(target) and target.acted_box is not None \
                and target.left_seq > target.checked_seq:
            # The place where it acted changed and no look has been taken
            # since: that alone is a reason, also when the change counts as
            # 'busy' (volatile, rate limited) - stabilisation B1 2026-12-21:
            # 8 cards were gone 1.1 s, unseen, and came back elsewhere.
            return True
        return target.needs or target.changed_seq > target.checked_seq or self.expired(target) or 0 < target.look_at <= time.monotonic()

    def expired(self, target):
        """Found and armed, but its result is too old to act on (ready())
        while the screen did not change there: without a new search it would
        wait for ever (2026-12-21, 50 photos shown at once: 24 found cards
        were never clicked). It is searched again; the old result never acts."""
        r = target.result
        if time.monotonic() - getattr(target, 'failed_at', float('-inf')) < RESULT_MAX_AGE:
            return False
        return (r is not None and target.armed and not target.running and target.result_seq != self.seq
                and time.monotonic() - r.get('read_at', time.monotonic()) > RESULT_MAX_AGE)

    def schedule(self, now):
        """Submit searches up to the queue limit: oldest look first (a card
        of better priority counts as 50 ms older per step), so every target
        gets its turn even while the screen keeps changing."""
        self.volatile_tokens = min(VOLATILE_RATE, self.volatile_tokens + (now - self.volatile_tokens_at) * VOLATILE_RATE)
        self.volatile_tokens_at = now
        if self.volatile_tokens >= 1:
            due = sorted((t for t in self.targets if t.volatile_seq > max(t.checked_seq, t.changed_seq)
                          and not self.wants_search(t)), key=lambda t: t.volatile_at)
            for target in due[:int(self.volatile_tokens)]:
                target.changed_seq = target.volatile_seq
                target.volatile_at = now
                self.volatile_tokens -= 1
        outstanding = sum(t.future is not None for t in self.targets)
        limit = self.limit
        if self.detect_future is not None and not self.detect_future.done():
            # The detector looks at every waiting card in the newest changes at
            # once: while it runs, card searches (mostly Python, holding the
            # interpreter lock) are held to one so it is not starved
            # (2026-12-19: 6 search threads made a 60 ms job take 270 ms).
            # Beside the precise pass: that one took the share each time and no
            # quick look ran for 1.4 s (12-24, two monitors).
            limit = min(limit, DETECT_SHARE + sum(t.future is not None and t.future_heavy for t in self.targets))
        waiting = [t for t in self.targets if self.wants_search(t)]
        # Cards whose image seems to have appeared in the changed part go
        # first (hint: order only, the search itself decides).
        # A card already found and waiting to act (its result went stale
        # while others acted) is closest to a click: it is looked at first
        # (soak phase 4: found, then expired in the queue, never clicked).
        # So is a card that acted and whose place just changed: its
        # disappearance must be seen before it comes back (soak fix3: 80
        # misses where no search ran in the 1 s it was gone).
        waiting.sort(key=lambda t: (not ((t.armed and t.result is not None) or
                                         (self.awaits_disappearance(t) and (
                                             t.left_seq > t.checked_seq or t.quick_tells and not t.running))),
                                    t.hint_seq <= t.checked_seq,
                                    t.checked_at + (t.step.get('priority', 5) - 5) * .05))
        for target in waiting[:max(0, limit - outstanding)]:
            self.submit(target, False, now)
        if len(waiting) > limit - outstanding:
            self.stats['behind'] += 1
            # Behind: quick searches first, but one precise pass always runs
            # (a resized or redrawn image is found only by it; before
            # 2026-12-18 a busy board starved it for 7 s and more).
            if any(t.future is not None and t.future_heavy for t in self.targets):
                return
            heavy = self.heavy_due(now, reserved=True)
            if heavy is not None:
                self.submit(heavy, True, now)
            return
        if limit < self.limit and sum(t.future is not None and t.future_heavy for t in self.targets) >= 2:
            return                        # a detector job runs: no third one beside it (T113)
        heavy = self.heavy_due(now)
        if heavy is not None:
            self.submit(heavy, True, now)

    def heavy_due(self, now, reserved=False):
        """A target for the precise pass, or None. Only armed targets not in
        sight, on a screen they have not had a precise look at: a still
        screen costs nothing. reserved: the one pass kept even when the
        quick queue is full."""
        if sum(t.future is not None and t.future_heavy for t in self.targets) >= self.heavy_limit:
            return None
        if not reserved and sum(t.future is not None for t in self.targets) >= self.limit:
            return None
        gap = core.HEAVY_EVERY if HEAVY_MODE == 'fixed' else HEAVY_GAP
        # A card waiting to re-arm on disappearance needs the precise pass too:
        # a quick search only says 'not found quickly', and without a full
        # not_found it would never re-arm (E08). Longest wait first.
        idle = [t for t in self.targets if t.future is None and t.result is None
                and (t.armed or self.proof_due(t))
                and t.heavy_seq != self.seq and now - t.heavy_at >= gap]
        if HEAVY_MODE == 'fixed':
            self.heavy_tokens = min(2., self.heavy_tokens + (now - self.tokens_at) * 2.)
            self.tokens_at = now
            if self.heavy_tokens < 1:
                return None
        if not idle:
            return None
        if HEAVY_MODE == 'fixed':
            self.heavy_tokens -= 1
        # A card that acted and whose place changed since its last precise
        # look goes first: only this pass can show a resized image left (soak
        # fix6: 89 misses, the pass came 3 s after the image had gone).
        target = min(idle, key=lambda t: (not (self.awaits_disappearance(t) and t.left_seq > t.still_seq
                                               and t.left_seq > t.heavy_seq), t.heavy_at))
        target.heavy_at = now
        target.heavy_seq = self.seq
        return target

    def quick_covers(self, step, r):
        """Would a quick search find this result again? Plain pixel matches,
        and template matches at a size the quick search tries (the sizes of
        the card, or the remembered size, F01)."""
        method = r.get('method')
        model = getattr(self, 'templates', {}).get(r.get('image') or step['image'])
        if model is not None and model.alpha is not None:
            # A quick search compares it in its own way only (recognition_matte,
            # no remembered size), and looks behind photos before it counts as
            # gone (search_job: 'proof').
            return method == 'matte' and any(abs((r.get('scale') or 1) - s) < .03
                                             for s in step.get('scales') or [1.])
        if method in QUICK_METHODS:
            return True
        if method is not None:
            return False
        scale = r.get('scale') or 1
        sizes = list(step.get('scales') or [1.])
        try:
            remembered = self.preferred_scale(r.get('image') or step['image'])
        except Exception:
            remembered = None
        if remembered:
            sizes.append(remembered)
        return any(abs(scale - s) < .03 for s in sizes)

    def proof_due(self, target):
        """A card waiting to re-arm needs a precise pass only when it can
        prove something: its acted place changed (unchanged pixels never
        re-arm it, see update), and a quick look since then could not show
        it left (a card a quick search finds is proven gone by that search).
        Before 2026-12-19 every waiting card took precise passes on every
        new screen; on a busy screen they gave way again and again and held
        the card's search slot, so no quick look ran while the image was
        gone (soak phase 4: 180 of 180 misses, card never re-armed)."""
        if not self.awaits_disappearance(target):
            return False
        if target.acted_box is not None and target.left_seq <= target.still_seq:
            return False       # (a card with no known place re-arms on any 'gone', as in update)
        if target.quick_tells:
            return False       # (12-24: such a pass held its slot 1.9 s and the button was back meanwhile)
        return not target.quick_found or target.checked_seq >= target.left_seq

    @staticmethod
    def awaits_disappearance(target):
        # Also while its card runs (fix A, v69): an image that left during a
        # long run and came back as it ended was never seen gone after it
        # (a2-sim8-300: N04 back 0.19 s, N08 0.53 s after the run, missed
        # 25 s each). While running, a 'gone' only notes the time (update).
        return (not target.armed
                and target.step.get('rearm', 'disappear') == 'disappear')

    def full_recheck(self, now):
        """Against a miss the changed-part search could make (or a change it
        could not see), one waiting card at a time forgets its record of
        the last empty search and is searched over its whole area again."""
        due = [t for t in self.targets if t.future is None and t.armed and t.result is None
               and now - t.full_at >= FULL_RECHECK]
        if due:
            target = min(due, key=lambda t: t.full_at)
            target.changes.clear()
            target.full_at = now
            target.needs = True
            self.stats['full_rechecks'] += 1

    def submit(self, target, heavy, now):
        target.needs, target.look_at = False, 0.
        target.future_heavy = heavy
        target.submitted_at = now
        # A card that already acted and waits to disappear is first looked for
        # where it was (the click gate's local check); cards still to act
        # always get the full search with its look-alike check.
        last = target.result if not target.armed and target.result is not None \
            and target.result.get('method') != 'uia' else None
        # A card still to act keeps its result over a changed screen only if
        # its own pixels did not change and the changed parts hold no other
        # candidate (see still_valid); otherwise it is searched in full.
        held = (dict(target.result), target.found_pixels) if target.armed and target.result is not None \
            and target.result.get('method') != 'uia' else None
        target.future = self.pool.submit(self.search_job, target.step, heavy, now, self.seq,
                                         target.changes, last, target, held)

    def near_look(self, step, frame, last):
        from recognition import recheck
        x, y, w, h = last['box']
        ox, oy = frame.origin
        margin = 8
        left, top = max(0, x - ox - margin), max(0, y - oy - margin)
        right = min(frame.image.width, x - ox + w + margin)
        bottom = min(frame.image.height, y - oy + h + margin)
        if right - left < w or bottom - top < h:
            return None
        model = self.templates.get(last.get('image') or step['image']) or self.templates[step['image']]
        local = dict(last, box=(x - ox - left, y - oy - top, w, h))
        r = recheck(frame.image.crop((left, top, right, bottom)), model, local, step['threshold'],
                    step['offset'], color=step.get('color_match', True))
        if not r['found']:
            return None
        px, py = r['point'][0] + left + ox, r['point'][1] + top + oy
        dx, dy = px - last['point'][0], py - last['point'][1]
        return dict(last, found=True, status='found', point=(px, py), box=(x + dx, y + dy, w, h), reused=True)

    @staticmethod
    def same_place(box, acted):
        """The same corner, or the same middle (found at another size)."""
        return (max(abs(a - b) for a, b in zip(box[:2], acted[:2])) <= 8
                or max(abs(box[i] + box[i + 2] / 2 - acted[i] - acted[i + 2] / 2) for i in (0, 1)) <= 8)

    def label_gone(self, frame, target):
        """A label clicked at a size the quick search does not look for (a
        redrawn 125 % button read by the detector): has it left the screen?
        True only when the very pixels that were clicked are nowhere on the
        newest screen AND the acted place shows something else: another shape,
        or text that reads clearly as another label. A button that only
        changed color, whose text cannot be read or that moved is not gone.
        None: cannot tell (other methods, no label); the precise pass decides.
        Before 2026-12-19 only that pass could re-arm such a card and it ends
        at its candidate limit on a screen full of buttons (19 of 23 passes):
        11 of 16 soak phase 3 misses."""
        from recognition_label import read, same_label, template_label
        from recognition_text import clearly_another, template_text
        box, old, name = target.acted_box, target.acted_pixels, target.acted_image
        shared = frame.cache.get(('rgb', id(frame.image)))
        new = shared[1] if shared is not None else np.asarray(frame.image)
        model = self.templates.get(name)
        if model is None or frame.seq < target.left_seq or model.strict or getattr(model, 'expected_text', '') \
                or not template_text(model):
            return None
        seen = left_check.clicked(old, new, box, frame.origin)
        if seen is None:
            return None
        crop, place, at = seen
        # First what the place reads: the same label (smaller while pressed,
        # recolored) is still there; a part of it (a tooltip over the rest)
        # or nothing readable on a like shape proves nothing.
        patch = new[at]
        expected = template_label(model, *box[2:]) or template_text(model)
        letters = expected.replace(' ', '')
        reads = [r.replace(' ', '') for r in (read(patch, size) for size in (36, 48)) if r]
        if any(same_label(r, expected) or r in letters or letters in r for r in reads):
            return False
        if left_check.alike(place, crop) >= .5:
            if not reads:
                return False
            if len(reads) < 2 and set(reads[0]) & set(letters):
                return False          # one reading only: no letter in common, or it proves nothing
        if left_check.shrunk(place, crop) >= .67 and not clearly_another(old[at], patch):
            return False              # the clicked shape, a little smaller (pressed): misread, not gone (T114)
        # Nothing to read there: any piece of it left counts (T113), not only a half.
        return not left_check.part_left(place, crop, at, .96, not reads) and not left_check.anywhere(new, crop, .96)

    def picture_gone(self, frame, target):
        """For a precise pass that found nothing but ended at its candidate
        limit, as every one does on a screen full of shapes (12-24: a button
        whose text cannot be read never re-armed); see left_check. Not for a
        transparent or masked picture: its rectangle holds the old background too."""
        model = self.templates.get(target.acted_image)
        if model is None or model.alpha is not None or model.mask is not None or model.strict or target.left_seq <= target.still_seq \
                or frame.seq < target.left_seq:
            return False
        shared = frame.cache.get(('rgb', id(frame.image)))
        new = shared[1] if shared is not None else np.asarray(frame.image)
        return left_check.picture_gone(target.acted_pixels, new, target.acted_box, frame.origin)

    def only_hovered(self, target, at):
        """The clicked button in another colour because the pointer is on it, or was
        until just now: it has not left. (12-27: a button that changes its colour under
        the pointer counted as gone after its own click and as back when the pointer
        went away, and was clicked four times a second.) A lamp that changes its colour
        by itself does leave: the pointer is not on it."""
        if target.armed or target.acted_box is None:
            return False
        ended = getattr(getattr(self, 'contexts', {}).get(target.step['id']), 'ended_at', None)
        if ended is None or at >= ended + HOVER_KEEP:
            x, y, w, h = target.acted_box
            p = Mouse().position
            if p is None or not (x <= p[0] < x + w and y <= p[1] < y + h):
                return False
        frame = getattr(self, 'latest', None)
        if frame is None:
            return False
        shared = frame.cache.get(('rgb', id(frame.image)))
        seen = left_check.clicked(target.acted_pixels, shared[1] if shared is not None else np.asarray(frame.image), target.acted_box, frame.origin)
        return seen is not None and left_check.recolored(seen[1], seen[0], seen[2])

    def still_valid(self, step, frame, held, checkpoint):
        """The held result on the newest screen, or None for a full search.
        Valid when the pixels at and around it are unchanged and a search of
        the changed parts (grown by the largest size the image can take)
        finds no candidate other than itself."""
        from dirty_tiles import changed_rects, empty, margin_for
        result, old = held
        shared = frame.cache.get(('rgb', id(frame.image)))
        new = shared[1] if shared is not None else None
        if old is None or new is None or old.shape != new.shape or not result.get('box') \
                or isinstance(old, Patch):         # only its place was kept (armed again unclicked): no proof for the rest
            return None
        ox, oy = frame.origin
        x, y, w, h = result['box']
        l, t = max(0, x - ox - 8), max(0, y - oy - 8)
        r, b = min(new.shape[1], x - ox + w + 8), min(new.shape[0], y - oy + h + 8)
        if r - l < w or b - t < h or not np.array_equal(old[t:b, l:r], new[t:b, l:r]):
            return None
        model = self.templates.get(result.get('image') or step['image']) or self.templates[step['image']]
        margin = margin_for(model, step['scales'], self.p['images'][step['image']].get('dpi'),
                            [dict(dpi=self.board_dpi)])
        rects = changed_rects(old, new, margin)
        if rects is None or len(rects) > 3:
            return None
        saved = getattr(self.probe_cache, 'dirty', None)
        self.probe_cache.dirty = {}        # these part searches leave no record
        try:
            for rl, rt, rw, rh in rects:
                rect = [rl + ox, rt + oy, rw, rh]
                crop = frame.image.crop((rl, rt, rl + rw, rt + rh))
                near = dict(step, roi=rect, window_scope=False, roi_rel=None, monitor=None)
                other = self.probe_one(near, None, exact_frame=(crop, rect), quick=True, heavy=False,
                                       budget=1, checkpoint=checkpoint, diagnostic=False)
                if other.get('found'):
                    if max(abs(a - c) for a, c in zip(other['point'], result['point'])) > 8:
                        return None        # another candidate: decide on the whole area
                elif other.get('status') != 'not_found' and not empty(other):
                    return None            # a hold or an unfinished part search
        finally:
            self.probe_cache.dirty = saved
        self.stats['kept'] += 1
        return dict(result, found=True, status='found', reused=True)

    def search_job(self, *args):
        """On a search thread: search_newest, and keep no screen on the thread."""
        try:
            return self.search_newest(*args)
        finally:
            self.drop_looks()

    def search_newest(self, step, heavy, submitted, submitted_seq, changes=None, last=None, target=None,
                   held=None):
        """Search the newest screen for one target."""
        if self.cancel.is_set():
            raise core.Halt()
        frame = self.latest

        def checkpoint():
            if self.cancel.is_set() or self.paused.is_set():
                raise core.Halt()
            # A precise pass gives way when its target's area changed: the
            # quick look at the new screen comes first, the pass comes later.
            # Not a pass that proves a card left (waiting to re-arm): 'not
            # anywhere' on a screen read after it acted is proof even if a
            # newer screen exists, and giving way on every change of a busy
            # screen meant it never finished (2026-12-19).
            # A pass of a screen from before it acted proves nothing any more
            # and kept its slot (12-24: 2.1 s, its button was gone unseen).
            if heavy and target is not None and (target.changed_seq > frame.seq if target.armed
                                                 else frame.seq <= target.acted_seq):
                raise GaveWay()
        from recognition import shared_frames
        # The result belongs to the screen, so it carries the input count of
        # that screen's read, not of this moment.
        epoch = frame.epoch
        started = time.perf_counter()
        wait_ms = (time.monotonic() - submitted) * 1000
        shared = frame.cache.get(('rgb', id(frame.image)))
        if shared is not None:
            self.probe_cache.dirty_pixels = shared   # no per-thread copy of the screen
        if changes is not None:
            # The target's own record of its last empty search: only the part
            # of the screen changed since then is searched (see dirty_tiles),
            # whichever thread runs it, and no screen copies pile up per thread.
            self.probe_cache.dirty = changes
        r = None
        if held is not None and not heavy:
            r = self.still_valid(step, frame, held, checkpoint)
        if r is None and last is not None and not heavy:
            r = self.near_look(step, frame, last)
        if r is None and not heavy and target is not None and self.awaits_disappearance(target) \
                and not target.quick_found and target.left_seq > target.still_seq:
            gone = self.label_gone(frame, target)
            if gone:
                from recognition import _result
                r = _result('not_found', '일치하는 이미지 없음')
            if gone is not None:
                key = 'label_gone' if gone else 'label_stays'
                self.stats[key] = self.stats.get(key, 0) + 1
        if r is None:
            with shared_frames(frame.cache):
                r = self.probe(step, shared_frame=frame.image, diagnostic=False, quick=not heavy,
                               heavy=heavy, budget=2 if heavy else 1, checkpoint=checkpoint)
        if (target is not None and not heavy and target.quick_found and not r.get('found')
                and (r.get('code') == 'quick_done' or r.get('status') == 'not_found')
                and self.awaits_disappearance(target) and target.left_seq > target.still_seq
                and any(getattr(self.templates.get(i), 'alpha', None) is not None
                        for i in (step['image'], *step.get('alternates', ())))):
            # A picture with transparency may still be there with a photo
            # behind it now, which the quick comparison misses: one thorough
            # look before it may count as gone.
            with shared_frames(frame.cache):
                r = self.probe(step, shared_frame=frame.image, diagnostic=False, quick='proof',
                               heavy=False, budget=1, checkpoint=checkpoint)
        if target is not None and not r.get('found') and target.acted_box is not None and self.awaits_disappearance(target):
            r = self.left_or_there(r, frame, target, heavy)
        run_ms = (time.perf_counter() - started) * 1000
        diagnostics.count('board_heavy' if heavy else 'board_quick')
        pixels = shared[1] if shared is not None else None
        if pixels is None and r.get('found') and r.get('box'):
            # The first screen has no array yet (12-27: the first click kept no
            # pixels, so nothing could tell later what its button had looked like).
            from recognition import shared_pixels
            with shared_frames(frame.cache):
                pixels = shared_pixels(frame.image)
        return r, frame.seq, epoch, wait_ms, run_ms, frame.seq != submitted_seq, pixels, frame.at

    def left_or_there(self, r, frame, target, heavy):
        """What an empty search says of a clicked image that is to leave first."""
        refused = gate.refused_places(r)
        if any(self.same_place(b, target.acted_box) for b in refused):
            # Refused as another label right where it acted (a badge or caret
            # on it): still there, not gone, unless the
            # place clearly reads as another label (review T08, A1).
            return r if self.label_gone(frame, target) is True else dict(r, status='incomplete', code='refused_here')
        if r.get('code') == 'other_word':
            # Another word somewhere else is on the screen: a condition waits
            # for better proof, the clicked place itself was judged above.
            return dict(r, status='not_found')
        if heavy and r.get('code') == 'budget' and not r.get('box') and not refused \
                and self.label_gone(frame, target) is not False and self.picture_gone(frame, target):
            from recognition import _result
            self.stats['picture_gone'] = self.stats.get('picture_gone', 0) + 1
            return _result('not_found', '일치하는 이미지 없음')
        return r

    def collect(self, now):
        for target in self.targets:
            future = target.future
            if future is None or not future.done():
                continue
            target.future = None
            try:
                r, seq, epoch, wait_ms, run_ms, newer, pixels, read_at = future.result()
            except core.Halt:
                self.stats['stopped'] += 1
                target.needs = True
                continue
            except GaveWay:
                self.stats['gave_way'] += 1
                target.heavy_seq = -1        # its precise pass is still owed
                target.needs = True
                continue
            except CaptureError:
                target.hits = 0
                target.needs = True
                target.quick_tells = False    # (its window is closed: others go first again)
                continue
            except Exception as error:
                if future.cancelled():
                    target.needs = True
                    continue
                self.emit('log', f'{target.step["name"]} · 검색 오류 · {report("노드 매크로 검색", error)}')
                target.hits = 0
                target.failed_at = time.monotonic()   # T09 F6: no repeat of the same search every cycle
                continue
            stats = self.stats
            stats['searches'] += 1
            stats['heavy'] += target.future_heavy
            stats['heavy_ms' if target.future_heavy else 'quick_ms'] += run_ms
            stats['wait_ms'] += wait_ms
            stats['wait_max_ms'] = max(stats['wait_max_ms'], wait_ms)
            stats['newer_screen'] += newer
            target.checked_seq = max(target.checked_seq, seq)
            target.checked_at = now
            if not target.future_heavy:
                self.quick_looked(target)
            if not r.get('found') and target.seen_seq > seq:
                # It was found (by the detector) on a newer screen than this
                # search's: a search started before it appeared proves
                # nothing, also after it acted and its result was cleared
                # (2026-12-19: such a late 'nowhere' re-armed clicked cards
                # once their place changed, and they were clicked twice).
                self.stats['batch_late'] += 1
                target.needs = True
                continue
            self.update(target, r, now, seq, epoch, read_at)
            target.found_pixels = self.keep(target, pixels if r.get('found') else None)
            if (r.get('found') and r.get('box') and target.acted_box is not None
                    and self.awaits_disappearance(target) and seq > target.still_seq
                    and self.same_place(tuple(r['box']), target.acted_box)):
                # Seen still where it acted on this screen: a later change of
                # that place is a new reason to look (P0-01), compared with
                # how it looks now.
                target.seen_still(seq)
                if pixels is not None:
                    target.acted_pixels = patch(pixels, target.acted_box,
                                                getattr(getattr(self, 'latest', None), 'origin', None))
            if target.result is not None:
                target.result['read_at'] = read_at
        # A search that ended with an exception (gave way, stopped): the
        # exception's traceback holds this frame, and this name would hold its
        # future and so the exception. Left as a cycle, the search's screen and
        # its preparations (up to 27 images) stayed until a full collection.
        future = None

    @staticmethod
    def quick_looked(target):
        """A quick look ended: after the run the precise pass may follow it."""
        if not target.running:
            target.quick_tells = False

    def back_after_run(self, target, now, seq, read_at, box=None):
        """Fix A (v69): found again after it was seen gone while its card ran.
        A new appearance only when it stayed gone RUN_GONE s by the screen
        read times (review T105 A1: not by when a late search was collected),
        from the screen it was seen gone on to the first change of its place
        after it, counted from its own card's last input when that came
        later (T105 A2: Play -> Pause -> Play by the card's own click comes
        back right after that click, not a new appearance). A find on a
        screen read before it was seen gone proves nothing (T105 A1 b)."""
        if target.gone_in_run is None or target.armed:
            return
        gone_seq, gone_at = target.gone_in_run
        if seq is not None and seq <= gone_seq:
            return
        # Gone since the last change of its place up to that screen: the place
        # has looked the same from there to the look that found it nowhere.
        # Counted from that look, a busy board's late one made 1.17 s gone
        # .99 s and the button was never clicked (12-24, N03). Not when it was
        # seen after that change: it had moved, and left later (T110 B).
        since = [change for change in target.place_changes if change[0] <= gone_seq]
        back = target.back_at if target.back_at is not None else (now if read_at is None else read_at)
        if box and target.acted_box and not self.same_place(tuple(box), target.acted_box):
            # Back at another place, whose changes nobody noted: at the
            # earliest when its search area first changed after the last
            # screen it was proven absent on (forgotten: that screen itself).
            areas = target.area_changes
            back = next((when for number, when in areas if number > target.absent_seq), target.absent_to)
            if len(areas) == areas.maxlen and areas[0][0] > target.absent_seq:
                back = target.absent_to
        elif since and target.seen_seq < since[-1][0]:
            gone_at = min(gone_at, since[-1][1])
        ctx = getattr(self, 'contexts', {}).get(target.step['id'])
        own, ended = getattr(ctx, 'input_at', None), getattr(ctx, 'ended_at', None)
        if ended is not None and back >= ended:
            # New after the card had ended (N04, N15, 12-23 night: .30 and
            # .12 s after its last key or click elsewhere): only its own click
            # at this very place may have brought it back, on a slow window
            # (Play -> Pause -> Play, T107 #8).
            took = getattr(ctx, 'took', None)
            own = took[2] if took else None
        if back - max(gone_at, own if own is not None else gone_at) >= RUN_GONE:
            target.armed = True
        target.gone_in_run = target.back_at = None

    def update(self, target, r, now, seq=None, epoch=None, read_at=None):
        step = target.step
        at = now if read_at is None else read_at
        if r['found']:
            if target.back_since is None:
                target.back_since = at
            self.back_after_run(target, now, seq, read_at, r.get('box'))
            near = target.point is not None and max(abs(a - b) for a, b in zip(r['point'], target.point)) < 8
            target.hits = target.hits + 1 if near else 1
            target.point = r['point']
            target.box = tuple(r['box']) if r.get('box') else None
            try:
                area = self.area(step)
            except CaptureError:
                area = None
            # A look at the last place keeps how the card was first found.
            # A precise pass that found it by plain pixel comparison (at the
            # registered or a remembered size) found what a quick search
            # also finds: a finished quick search that then finds it nowhere
            # shows it left (soak 2026-12-18: such cards never re-armed).
            if not r.get('reused'):
                target.quick_found = not target.future_heavy or self.quick_covers(step, r)
            target.result = dict(r, target=step['id'], frame_id=self.seq if seq is None else seq,
                                 epoch=self.epoch if epoch is None else epoch, found_at=now,
                                 scope=list(area) if area else 'screen')
            target.result_seq = target.result['frame_id']
            target.seen_seq = max(target.seen_seq, target.result_seq)
            target.result_epoch = target.result['epoch']
            if target.seen_at is None:
                target.seen_at = now
                target.seen_first = target.result_seq
            # A card that must be seen several times in a row is looked at
            # again until it acts; otherwise only a change of its area needs a
            # new look (the same pixels give the same result).
            target.needs = target.armed and target.hits < step['stable']
        else:
            target.hits = 0
            target.point = target.result = target.seen_at = target.box = target.seen_first = None
            if r.get('status') == 'ambiguous' and not target.ambiguous_told:
                # v68 P0: identical places and nothing to tell them apart: no
                # click, no key after it; said once, with what helps.
                target.ambiguous_told = True
                self.emit('log', f'{step["name"]} · {core.AMBIGUOUS_TEXT}')
            # Gone: a full search found nothing, or the card was found by a
            # quick search and a whole quick pass at the same sizes now
            # finds nothing anywhere (moved elsewhere it would be found).
            gone = r.get('status') == 'not_found' or (
                target.quick_found and not target.future_heavy and r.get('code') == 'quick_done')
            if gone and self.only_hovered(target, at):
                gone, target.look_at = False, now + HOVER_LOOK
            if gone:
                if target.back_since is not None or target.absent_from is None:
                    target.absent_from, target.back_since = at, None
                target.absent_to = at
                target.absent_seq = self.seq if seq is None else seq
            # Never re-armed while the pixels where it acted are still the
            # same: an image cannot have left a place that did not change
            # (a quick miss on unchanged pixels is a search limit, not a
            # disappearance: soak 2026-12-18 clicked such buttons twice).
            # Nor by a look at a screen read before that place changed.
            left = target.acted_box is None or (target.left_seq > target.still_seq
                                                and (seq is None or seq >= target.left_seq))
            if self.awaits_disappearance(target) and gone and left:
                # A screen read while it ran, its look handed over after the
                # end, is judged as then: a blink is no leaving (T113).
                ended = getattr(getattr(self, 'contexts', {}).get(step['id']), 'ended_at', None)
                # Not when that screen, unchanged, was read again since: it is gone now too.
                if target.running or ended is not None and at < ended and not (
                        seq == self.seq and (getattr(self, 'last_read', None) or 0.) >= ended):
                    target.note_gone(self.seq if seq is None else seq, at)
                    target.quick_tells = not target.future_heavy
                else:
                    target.armed = True
        self.tell(target)

    def tell(self, target, again=False):
        """The card shows only whether it is watching or waiting to re-arm."""
        shown = 'board' if target.armed else 'board_rearm'
        if again or shown != target.shown:
            target.shown = shown
            self.emit('waiting', (target.step['id'], 0, shown, ''))

    def ready(self):
        """Visible targets ready to act, best first: priority (1 first), then
        the one that appeared earliest. A result found before the last input,
        or on a screen older than the last change of its area, may not act:
        it is searched again first. The place is what counts: a change
        elsewhere does not void it (it was alone on the whole screen when
        found), but a result older than RESULT_MAX_AGE does, so a look-alike
        appearing elsewhere since has little time to go unseen."""
        now = time.monotonic()
        ready = [t for t in self.targets if t.armed and t.result is not None
                 and t.hits >= t.step['stable'] and t.result_epoch == self.epoch
                 and t.result_seq >= t.box_changed_seq
                 and (t.result_seq == self.seq   # nothing changed since: current
                      or now - t.result.get('read_at', now) <= RESULT_MAX_AGE)]
        held = [t for t in ready if self.inside_other(t)]
        for t in held:
            diagnostics.refuse(t.step['id'], 'inside_other')
        ready = [t for t in ready if t not in held]
        # v68 (P0): rows seen on the same screen go top first. The screen
        # number, not the time the search thread finished: a search that
        # happened to end later never puts a lower row first.
        return sorted(ready, key=lambda t: (t.step.get('priority', 5),
                                            t.seen_first if t.seen_first is not None else t.result_seq, t.order))

    def gives_way(self, target, now):
        """Two images came up on one screen and the look for the one with the
        better priority ends a little later: the other waits for it, GIVE_WAY
        at most (12-26: the lower one acted first now and then)."""
        if target.ready_first != target.seen_first:
            target.ready_first, target.ready_at = target.seen_first, now
        if now - target.ready_at >= GIVE_WAY:
            return False
        mine = target.step.get('priority', 5)
        return any(t.step.get('priority', 5) < mine and t.armed and t.result is None and t.checked_seq < target.result_seq
                   for t in self.targets)

    # -- acting ---------------------------------------------------------------
    def dispatch(self, now):
        """Hand ready cards to the action threads while a slot is free; each
        card runs in its own context (CardRun), its inputs as one bundle."""
        for card in getattr(self, 'combos', ()):
            if len(self.actions) >= ACTION_SLOTS:
                return
            if card.queued and card not in self.actions:
                card.running = True        # first: the combo thread never sees neither (T92)
                card.queued = False
                ctx = self.card_context(card.step['id'])
                ctx.lane = None            # (v69: the window of its first click)
                future = self.action_pool.submit(ctx.run_card, ctx.act_combo, card)
                future.add_done_callback(lambda _: self.wake.set())
                self.actions[card] = future
        for target in self.ready():
            if len(self.actions) >= ACTION_SLOTS:
                return
            if target in self.actions or self.gives_way(target, now):
                continue
            ctx = self.card_context(target.step['id'])
            with self.take_lock:      # v69: two tabs never take one button at the same moment
                if self.taken(target) or (clicks_own(target.step) and not ctx.take_start(target.box)):
                    diagnostics.refuse(target.step['id'], 'taken')
                    continue          # another card works on it: stays armed
                target.acted_box, target.acted_point = target.box, target.result.get('point')
                ctx.took = None       # before its thread starts: the click of its last run (T109 #1)
                target.armed = False
                target.running = True
            target.ran_at = now
            target.acted_seq, target.left_seq, target.moved_seq = self.seq, -1, -1
            target.still_seq = self.seq
            target.gone_in_run = target.back_at = None
            target.quick_tells = False
            target.place_changes.clear()
            target.acted_pixels = patch(target.found_pixels, target.box,
                                        getattr(getattr(self, 'latest', None), 'origin', None))
            target.acted_image = target.result.get('image') or target.step['image']
            found = dict(target.result)
            target.hits = 0
            target.result = None
            ctx.lane = None           # v69: the window its image is in now, not its last run's
            ctx.enter_window_at(found.get('point'))
            self.hand_over(ctx, target)
            future = self.action_pool.submit(ctx.run_card, ctx.act, target.step, found)
            # The loop wakes as soon as the input is done (the next ready card
            # waited up to a whole cycle, 120 ms when busy, before).
            future.add_done_callback(lambda _: self.wake.set())
            self.actions[target] = future

    def hand_over(self, ctx, target):
        """v68 (P0): the card's place at the input gate is reserved now: by its
        own priority, then the upper row first. (By the row alone, a node of
        lower priority in an upper row clicked first when the other one's
        thread was 40 ms late on a busy computer, 12-26.)"""
        mine = target.step.get('priority', 5), target.order
        before = sum((t.step.get('priority', 5), t.order) < mine for t in self.targets)
        ctx.row_rank = .5 * before / max(1, len(self.targets) + len(getattr(self, 'combos', ())))
        gate = ctx.gate()
        if gate is not None and hasattr(gate, 'reserve'):
            gate.reserve(ctx, ctx.gate_priority())

    def card_context(self, key, kind=None):
        ctx = self.contexts.get(key)
        if ctx is None:
            ctx = (kind or CardRun).of(self)
            if self.manual:           # v69: this node's own mouse, with its row's number
                rows = self.p.get('steps', ())
                ctx.input = ctx.new_input(str(next((i + 1 for i, s in enumerate(rows) if s['id'] == key), '')))
            self.contexts[key] = ctx
        return ctx

    def combo_tick(self, now):
        """Judge the board's groups on the newest screen read, on their own
        thread; a group that held on enough distinct reads is queued for the
        input thread (it confirms on a fresh read there)."""
        if not getattr(self, 'combos', None):
            return
        future = self.combo_future
        if future is not None:
            if not future.done():
                return
            self.combo_future = None
            try:
                ready = future.result()            # raises what the judging raised
            finally:
                future = None                      # no cycle with its exception (see collect)
            for card in ready:
                if not card.running:
                    card.queued = True
        latest = self.latest
        read = self.stats['captures']
        if latest is None or read == self.combo_read or now - self.combo_at < COMBO_EVERY:
            return
        self.combo_at, self.combo_read = now, read
        self.combo_future = self.combo_pool.submit(self.judge_combos, latest, read, now)
        self.combo_future.add_done_callback(lambda _: self.wake.set())

    def judge_combos(self, frame, read, at=None):
        """On the combo thread. A new capture with the same pixels is still a
        distinct read (the group must hold on several reads, not screens)."""
        ready = []
        for card in self.combos:
            if card.running or card.queued:
                continue
            ev = card.watch.evaluate(frame.image, read, at)
            self.emit('combo', (card.step['id'], ev['observed'], ev['verdict']))
            if card.watch.feed(ev):
                ready.append(card)
        return ready

    def act_combo(self, card):
        """On the input thread: judge the whole group once more on a fresh
        read, then its actions once."""
        import combo_watch
        self.start_places(None)        # T103: never the places of its last activation
        self.combo_fresh = getattr(self, 'combo_fresh', 0) - 1     # never a board read number
        ok, _ = card.watch.confirm_fresh(lambda: combo_watch._desktop(self), self.combo_fresh)
        if not ok:
            diagnostics.refuse(card.step['id'], 'regate_fail')
            return True       # judged again from new reads; the latch decides
        self.emit('log', f'{card.step["name"]} · 노드 매크로 · 조건 충족')

        def still():
            self.combo_fresh -= 1
            return card.watch.still_holds(card.watch.evaluate(combo_watch._desktop(self), self.combo_fresh))
        if not combo_watch.act_on(self, card.step, still):
            card.watch.refused()
        return True

    def time_given(self):
        """After a delay step only a pause asks for the check again."""
        if self.first_input is not None:
            self.first_input = self.first_input[:4] + (None, None)

    def retry_image_click(self, image):
        """Board actions never wait for their image inside the input thread
        (that would hold every other card's input): if it left before the
        click, the click is dropped and the board looks for it again."""
        return False

    def locate_click(self, source, result, action, retry):
        """As Runner.locate_click without waiting: an image that left before
        its click ends only this card's turn (ImageLeft), never the run; one
        further on in the card is looked for again (left_at_click)."""
        try:
            return core.Runner.locate_click(self, source, result, action, False)
        except core.OutOfScope:
            raise                       # T09 F10: out of scope stops the run, never 'image left'
        except RuntimeError:
            raise self.left_at_click(source) from None

    def act(self, step, found):
        """Runs on the input thread: confirm on a fresh capture, then the
        card's actions. Returns False when the confirmation refused."""
        self.start_places(found.get('box'))      # this activation's work area starts at its image
        self.own_step, self.trigger = step['id'], (found.get('box'), found.get('point'))
        if not self.proved(step, found):
            diagnostics.refuse(step['id'], 'border_proof')
            self.drop_places()
            return False
        try:
            point = self.confirm_target(step, found)
        except CaptureError:
            point = None
        if point is None:
            diagnostics.refuse(step['id'], 'regate_fail')
            self.drop_places()
            return False
        x, y, w, h = found['box']
        px, py = found['point']
        confirmed = dict(found, point=point, box=(x + point[0] - px, y + point[1] - py, w, h))
        # 12-23 (P0-04): the batch detector's finds go through the same size
        # rule as a search's: a sure one teaches the picture's size on this
        # screen, a weak one at another size is a look-alike (N01's decoy at
        # 80 %, 0.91, taken while the real trigger was not shown; no size was
        # ever known for a trigger found by the detector only).
        if 'monitor' not in confirmed:
            confirmed['monitor'] = self.size_place(step, confirmed['box'])
        if not self.same_size(step, found.get('image') or step['image'], confirmed).get('found'):
            diagnostics.refuse(step['id'], 'size_rival')
            self.drop_places()
            return False
        self.claim(confirmed['box'])
        self.emit('log', f'{step["name"]} · 노드 매크로 · 발견')
        self.carried = (step['id'], confirmed)
        sent = self.sent_inputs      # this card's own inputs (other cards' run meanwhile)
        self.guard_first(step['id'], lambda: self.confirm_target(step, confirmed) is not None)
        try:
            self.execute([step])
        except core.FailGoto:
            # T09 F4: a card has no list to jump in; stop with a clear reason.
            raise RuntimeError(f'{step["name"]} · 노드 안에서는 실패 때 다른 단계로 갈 수 없어요') from None
        finally:
            self.first_input = None
            self.carried = None
            self.position = None
        if self.sent_inputs == sent:
            # Nothing was sent (the image left at the click): not acted, the
            # card stays armed and is looked for again.
            diagnostics.refuse(step['id'], 'left_before_click')
            return False
        return True

    def proved(self, step, found):
        """v68 (P0, N01 '0K' for 'OK'): a match just at the threshold (a quick
        search's 0.90) is searched for once more, precisely, on a new screen
        before it acts; it acts only when that finds it at the same place (a
        look-alike is then refused by its size, see Runner.same_size)."""
        score = found.get('score')
        if score is None or float(score) >= BORDER_PROOF:       # T10: a score of 0 is checked too
            return True
        try:
            again = self.probe(step, diagnostic=False)
        except CaptureError:
            return False
        if not again.get('found') or not again.get('point'):
            self.emit('log', f'{step["name"]} · 다시 보니 아니어서 누르지 않음')
            return False
        return max(abs(a - b) for a, b in zip(again['point'], found['point'])) <= 8

    def finish_action(self):
        """On the loop thread: take the finished actions' outcomes. Errors of
        the actions end the run as before."""
        for target, future in [(t, f) for t, f in self.actions.items() if f.done()]:
            del self.actions[target]
            target.running = False
            # The next ready card needs a screen read after this input before it
            # may act (epoch): read it at once instead of after the cycle wait
            # (12 cards ready together waited up to 120 ms each, and their
            # results expired meanwhile).
            self.read_now = True
            try:
                acted = future.result()      # raises what the actions raised
            except BaseException as error:
                if not self.skip_card_run(target, error):
                    raise
                acted = True                 # failed this time: waits to be seen anew, never at once again
            if isinstance(target, ComboCard):
                continue
            if not acted:
                target.armed = True
            # Its steps wrote over what it does, and while the place it pressed stays the same no look
            # comes that would say it (wants_search): '실행 중' stood there while it waited (12-27).
            self.tell(target, again=True)
            target.needs = True
            # Other results are not reset: a result from before the inputs may act
            # only after revalidate() (screen unchanged) or a new search.
        future = None            # no cycle with its exception (see collect)

    def skip_card_run(self, target, error):
        """v68 (P0): a card's failure ends only this run of its row when the
        tab says so (card_failure 'skip_run', the default of new watch
        boards); what depended on it was not sent (the card's run stopped
        there). A stop, a pause, the run scope, the input device and the
        safety checks still stop everything. True when skipped."""
        if self.p.get('card_failure') != 'skip_run' or not isinstance(error, Exception) \
                or isinstance(error, GLOBAL_FAILURES):
            reason = 'global' if isinstance(error, GLOBAL_FAILURES) else 'policy_stop'
            self.trace_failure(target, error, reason)
            return False
        self.trace_failure(target, error, 'skip_run')
        return True

    def trace_failure(self, target, error, policy):
        """A bounded record (FAILURE_TRACE entries) of where a card failed."""
        step = target.step
        ctx = self.contexts.get(step['id'])
        # The row number the editor shows (T10: a card's order counts only the
        # cards that are on; a combination group has none).
        row = next((i + 1 for i, s in enumerate(self.p.get('steps', ())) if s is step), None)
        ran_at = getattr(target, 'ran_at', 0.)
        entry = dict(at=round(time.monotonic() - getattr(self, 'started_at', 0.), 2), row=row,
                     card=step['id'], name=step.get('name', ''), step=getattr(ctx, 'failed_step', None),
                     policy=policy, error=type(error).__name__, reason=str(error)[:160],
                     waited=round(time.monotonic() - ran_at, 2) if ran_at > 0 else None,
                     state=getattr(target, 'shown', None), global_stop=policy != 'skip_run')
        self.failures.append(entry)
        self.emit('log', f'{step.get("name", "")} · 줄 {row or "-"} · '
                         f'{"이번 작업만 건너뜀" if policy == "skip_run" else "전체 정지"} · {entry["reason"]}')

    def revalidate(self):
        """After an input, a result found on an earlier screen counts again
        once a screen read after the input shows the pixels at its place
        unchanged (box_changed_seq is updated for every new screen before
        this runs). Changes elsewhere are bounded by RESULT_MAX_AGE in
        ready(); the click itself is confirmed on a fresh capture."""
        latest = self.latest
        if latest is None or latest.epoch != self.epoch:
            return
        for target in self.targets:
            if target.result is not None and target.result_epoch != latest.epoch \
                    and target.box_changed_seq <= target.result_seq:
                target.result_epoch = latest.epoch
                target.result['epoch'] = latest.epoch
                self.stats['revalidated'] += 1

    def board_loop(self):
        previous = None
        origin = (0, 0)
        interval = CYCLE
        while True:
            started = time.monotonic()
            self.check(False)
            epoch = self.epoch     # read before the capture: inputs after it are not on it
            try:
                roi = self.board_roi()
                frame = self.read_screen(roi) if roi is not None else self.read_screen()
                if roi is not None:
                    if roi[:2] != origin:
                        previous = None          # the window moved: compare everything
                    origin = roi[:2]
                elif self.native_capture:
                    from desktop import bounds
                    origin = bounds()[:2]
            except CaptureError as error:
                first = self.targets[0].step if self.targets else self.combos[0].step
                self.report_wait(first['id'], 0, 'capture_error', str(error))
                self.sleep(.1)
                continue
            tiles = self.changed_areas(previous, frame)
            # After a pause or a capture error a change can be as old as the
            # screen before it: gone .4 s, back in a 2 s pause, was timed as
            # gone 2 s and clicked twice (12-24).
            read, before, self.last_read = time.monotonic(), self.last_read, time.monotonic()
            early = before if before is not None and read - before > READ_GAP else read
            # A new screen number only when something on it changed: searches
            # of an identical screen stay valid and its preparation is kept.
            if tiles is None or (tiles is not False and tiles.any()):
                self.seq += 1
                cache = {}
                if self.last_pixels is not None and frame.mode == 'RGB':
                    # the RGB array the change check just made, for every search
                    cache[('rgb', id(frame))] = (frame, self.last_pixels)
                self.latest = Frame(frame, self.seq, cache, time.monotonic(), origin, epoch)
                volatile = self.update_heat(tiles)
                for target in self.targets:
                    changed = self.target_changed(target, tiles, origin, volatile)
                    if changed == 'volatile':
                        target.volatile_seq = self.seq
                    elif changed:
                        target.changed_seq = self.seq
                    if changed:
                        target.area_changes.append((self.seq, early))
                    if (target.acted_box is not None and not target.armed
                            and self.box_changed(dict(box=target.acted_box), tiles, origin)):
                        target.place_changes.append((self.seq, self.latest.at, early))
                        if (target.gone_in_run is not None and target.back_at is None
                                and self.seq > target.gone_in_run[0]):
                            target.back_at = early      # the earliest it can have come back
                    if target.result is not None and self.box_changed(target.result, tiles, origin,
                                                                      target.found_pixels):
                        target.box_changed_seq = self.seq
                    if target.acted_box is not None and not target.armed and self.box_changed(dict(box=target.acted_box), tiles, origin,
                                                                      target.acted_pixels, margin=0):
                        # Only the pixels of the image itself (margin 0): a
                        # background changing around a clicked image that stays
                        # is not a reason to look for it (20-card check
                        # 2026-12-21: every background change sent all clicked
                        # cards to the front of the queue).
                        # It acted and the pixels where it was changed: looked
                        # at first, so a disappearance is seen before it is back.
                        target.place_changed(self.seq)
                self.volatile_now = volatile
                calm = tiles if volatile is None or tiles is None else tiles & ~volatile
                if self.detect_pool is None:
                    self.hint(calm, self.last_pixels)
                elif calm is None or self.detect_tiles is None or self.detect_tiles.shape != calm.shape:
                    self.detect_tiles = None if calm is None else calm.copy()
                else:
                    self.detect_tiles |= calm
            else:
                self.update_heat(False)
                frame = previous    # same pixels: keep the object its caches know
                if self.latest is not None and self.latest.epoch != epoch:
                    # Inputs were sent and the screen read after them has the
                    # very same pixels: same screen number, newer input count.
                    old = self.latest
                    self.latest = Frame(old.image, old.seq, old.cache, time.monotonic(), old.origin, epoch)
                    old = None       # (kept, it held that screen and its maps until the next one)
            previous = frame
            now = time.monotonic()
            self.collect(now)
            self.detect_tick(now)
            self.finish_action()
            self.keys_ended()
            self.revalidate()
            for target in self.targets:
                if not target.armed and not target.running and target.step.get('rearm') == 'interval' \
                        and now - target.ran_at >= target.step.get('rearm_seconds', 5.):
                    target.armed = True
                    target.needs = True
            self.full_recheck(now)
            self.schedule(now)
            self.combo_tick(now)
            self.dispatch(time.monotonic())
            self.stats['cycles'] += 1
            diagnostics.count('board_cycles')
            # Behind: more searches wanted than the queue holds, read less often.
            behind = sum(self.wants_search(t) for t in self.targets) > 0
            interval = min(CYCLE_MAX, interval * 1.5) if behind else max(CYCLE, interval / 1.5)
            if behind:
                diagnostics.count('board_behind')
            if getattr(self, 'read_now', False) and not self.actions:
                self.read_now = False
                self.sleep(min(.005, interval))
                continue
            left = interval - (time.monotonic() - started)
            if left > 0:
                self.check(False)
                self.wake.wait(left)
            self.wake.clear()


def _shared(name):
    """A count every card's context keeps on the board (inputs sent, the
    pause clock): a card's own copy would miss the others'."""
    return property(lambda self: getattr(self.board, name),
                    lambda self, value: setattr(self.board, name, value))


class CardRun(BoardRunner):
    may_yield = True
    board_detection = False    # a card's own steps search like an ordered run
    """12-22 (complex 20-node check): one card's actions in their own run
    state, so several cards can run at once (ACTION_SLOTS). Everything else
    (the stop and pause events, the input, the images, the input gate) is the
    board's. The board holds its contexts; a context refers back weakly."""

    SHARED = ('epoch', 'paused_time', 'pause_began', 'pause_waiters', 'speed')
    epoch = _shared('epoch')
    paused_time = _shared('paused_time')
    pause_began = _shared('pause_began')
    pause_waiters = _shared('pause_waiters')
    speed = _shared('speed')

    @classmethod
    def of(cls, board):
        if not hasattr(board, 'input') and board.output is None:
            board.input = board.new_input('')   # the real one, for every card (held keys known to all)
        ctx = copy.copy(board)
        ctx.__class__ = cls
        for name in cls.SHARED:
            ctx.__dict__.pop(name, None)
        # The board loop's state, never a card's: screens above all (a card
        # would keep a whole-screen array for the run, T92 P1-5).
        for name in ('contexts', 'actions', 'targets', 'combos', 'action_pool', 'pool',
                     'detect_pool', 'combo_pool', 'board_capture', 'latest', 'last_pixels',
                     'detect_ref', 'detect_tiles', 'detect_out', 'heat', 'volatile_now',
                     'detect_future', 'combo_future', 'recovery_pool', 'key_runs', 'key_pool'):
            ctx.__dict__.pop(name, None)
        board.__dict__.setdefault('places', {})
        board.__dict__.setdefault('starts', {})
        board.__dict__.setdefault('clicked', {})
        board.__dict__.setdefault('places_lock', threading.Lock())
        board.__dict__.setdefault('waits', {})         # who waits for whose place (each_waits)
        # 12-24: a node's numbers are its own; one of the same name in another
        # node is another number. They last as long as the run.
        ctx.values, ctx.values_lock = {}, threading.Lock()
        ctx.board = weakref.proxy(board)
        ctx.fresh()
        return ctx

    def fresh(self):
        self.carried = None
        self.first_input = None
        self.position = None
        self.repeat = None
        self.repeat_count = 0
        self.pending_jump = None
        self.atomic = 0
        self.in_action = False
        self.gesture_held = set()
        self.pressed = []
        self.press_owner = None
        self.watches = []
        self.last_watch = 0
        self.held_keys = set()
        self.sent_inputs = 0
        self.step_sent = False
        self.fail_tries = {}
        self.fail_jumps = 0
        self.fail_jump_at = float('-inf')
        self.visible_repeat_depth = 0
        self.proof_first = set()
        self.last_wait_event = None
        self.recovery_thread = None
        self.recovery_rest = 0.
        self.results = {}
        self.yielded = self.yield_ok = self.disturbed = False
        self.lane, self.lane_depth = None, 0
        self.frames = []
        self.last_frame = None
        self.route_frame = None
        self.runtime_capture = None
        self.recovery_pool = None      # its own, shut at close_card
        self.ui_finder = None
        self.took = self.own_step = self.trigger = self.ended_at = self.input_at = None

    # The board loop's own reads, never a card's.
    @property
    def latest(self):
        return getattr(self.board, 'latest', None)

    def run_card(self, act, *args):
        self.busy = True
        self.ended_at = self.took = self.own_step = self.trigger = None
        self.failed_step = self.failed_error = None
        # 12-23 (P0-06, N08): a group inside a card starts each activation
        # unfired. The context is reused per card, and its latch from the last
        # activation fired only again after a 'false' read in between: a card
        # whose group stayed true across two appearances never acted (the
        # board's rearm already proved the card's image left in between).
        self.__dict__.pop('combo_watches', None)
        self.__dict__.pop('front_due', None)
        # v69 (repeat): nor what its steps found and retried last time.
        self.results.clear()
        self.fail_tries.clear()
        self.fail_jumps, self.pending_jump = 0, None
        try:
            return act(*args)
        finally:
            self.ended_at = time.monotonic()
            self.busy = False
            self.release_places()
            gate = self.gate()
            if gate is not None and hasattr(gate, 'release'):
                gate.release(self)         # a reservation never used
            self.close_card()
            self.yielded = self.yield_ok = self.disturbed = False
            self.frames = []
            self.last_frame = None
            self.drop_looks()

    # -- where this card works (12-23, P0-01/P0-03) ---------------------------
    # A card's places are the boxes it found its image at and clicked during
    # this activation. While it runs, and PLACE_KEEP s after, another card's
    # step never takes a match there: two cards with the same input field
    # (N06 and N18) took each other's, and the text went where the other
    # card had just worked. The places widened also make the card's work
    # area: a match of a card's own step far from it that is both unsure and
    # at another size is held (the red timer of another node read as this
    # card's red mark, 0.943 at 126 %; scored pictures alone cannot separate
    # them, docs/v69-20261223.md).

    def start_places(self, box):
        with self.board.places_lock:
            self.start_box(box)

    def start_box(self, box):
        """(under places_lock) The image the activation starts at: its work
        area, and kept from other cards' inner steps. Whether another card
        may click it is decided by who clicks it (BoardRunner.taken)."""
        box = tuple(int(v) for v in box) if box else None
        self.board.places[id(self)] = [[box] if box else [], None]
        self.board.starts[id(self)] = box
        self.board.clicked[id(self)] = []       # where steps inside it click

    def claim(self, box):
        if not box:
            return
        with self.board.places_lock:
            entry = self.board.places.setdefault(id(self), [[], None])
            entry[0].append(tuple(int(v) for v in box))
            entry[1] = None

    def drop_places(self):
        """An activation refused before it acted holds no place (T103)."""
        with self.board.places_lock:
            self.board.places.pop(id(self), None)

    def release_places(self):
        with self.board.places_lock:
            entry = self.board.places.get(id(self))
            if entry is not None:
                entry[1] = time.monotonic() + PLACE_KEEP

    def place_sets(self):
        now = time.monotonic()
        own, others = [], []
        with self.board.places_lock:
            for key, (boxes, until) in list(self.board.places.items()):
                if until is not None and until < now:
                    del self.board.places[key]
                elif key == id(self):
                    own.extend(boxes)
                else:
                    others.extend(boxes)
        return own, others

    @staticmethod
    def near(boxes, cx, cy):
        side = max(max(b[2], b[3]) for b in boxes) * WORK_MARGIN
        left = min(b[0] for b in boxes) - side
        top = min(b[1] for b in boxes) - side
        right = max(b[0] + b[2] for b in boxes) + side
        bottom = max(b[1] + b[3] for b in boxes) + side
        return left <= cx < right and top <= cy < bottom

    def probe(self, s, image=None, **options):
        return self.check_place(s, image, super().probe(s, image, **options))

    def check_place(self, s, image, r):
        if not r.get('found'):
            # v69 (fix 2): a look-alike refused far from this card's work place
            # is marked, so a condition may prove the picture absent around it.
            if r.get('code') == 'rival' and r.get('box') and self.all_far(r):
                r = dict(r, far=True)
            return r
        if not r.get('box') or r.get('method') == 'uia':
            return r
        own, others = self.place_sets()
        x, y, w, h = r['box']
        cx, cy = x + w / 2, y + h / 2
        held = None
        # T103: the size it was found at for sure on this screen, else 100 %
        known = self.__dict__.get('image_sizes', {}).get((image or s.get('image'), r.get('monitor'))) or 1
        # A far, unsure match at another size is not this card's picture, even
        # on another card's place (v69 fix 1: N04's 'warning?' on N15's timer
        # was held as undecided and stopped N04): it is judged first.
        if (own and float(r.get('score') or 0) < core.SIZE_PROOF
                and abs((r.get('scale') or 1) / known - 1) > core.SIZE_DRIFT and not self.near(own, cx, cy)):
            held = ('작업 위치에서 먼 다른 크기의 닮은꼴', 'far_rival', 'not_found')
        elif any(bx - 4 <= cx < bx + bw + 4 and by - 4 <= cy < by + bh + 4 for bx, by, bw, bh in others):
            # Undecided, never 'not there' (T103): a wait goes on waiting and a
            # 'repeat while shown' or a condition never reads it as gone.
            held = ('다른 작업이 쓰는 자리', 'busy_place', 'ambiguous')
        if held is None:
            return r
        diagnostics.refuse(s['id'], held[1])
        # Once per place, again after 5 s (12-24: 20 lines a second for 10 s).
        told = s['id'], held[1], tuple(r['box'])
        last = self.__dict__.setdefault('place_told', {})
        if time.monotonic() - last.get(told, float('-inf')) >= 5:
            if len(last) >= 64:
                last.clear()
            last[told] = time.monotonic()
            self.emit('log', f'{s["name"]} · {held[0]}이라 누르지 않음 · {held[1]} 상자 {tuple(r["box"])} '
                             f'점수 {float(r.get("score") or 0):.3f} 크기 {float(r.get("scale") or 1):.2f} 기억 크기 {known:.2f}')
        held_r = dict(r, found=False, status=held[2], reason=held[0], code='rival',
                      refused_boxes=list(r.get('refused_boxes') or ()) + [tuple(r['box'])])
        held_r['far'] = held[1] == 'far_rival' and self.all_far(held_r)
        return held_r

    def send_input(self, kind, *args, **options):
        # fix A (T105 A2): when this card last sent something
        self.input_at, before = time.monotonic(), self.sent_inputs
        try:
            return super().send_input(kind, *args, **options)
        finally:
            self.input_at = time.monotonic()
            if kind in ('click', 'configured_click') and self.sent_inputs != before:
                self.note_click(args[:2])

    def note_click(self, point):
        """A click sent on the card's own image: that button is taken."""
        box, own = getattr(self, 'trigger', None) or (None, None)
        if box and own and (max(abs(a - b) for a, b in zip(point, own)) < 8 or (
                box[0] <= point[0] < box[0] + box[2] and box[1] <= point[1] < box[1] + box[3])):
            self.took = (tuple(box), tuple(own), self.input_at)

    def near_own(self, box):
        """v69 fix B: a box inside this card's work area (its places widened)."""
        own, _ = self.place_sets()
        x, y, w, h = box
        return bool(own) and self.near(own, x + w / 2, y + h / 2)

    def all_far(self, r):
        """T104 #2: every box a 'not there' proof would cover is far from
        this card's work place (one near box: no proof)."""
        own, _ = self.place_sets()
        boxes = list(r.get('refused_boxes') or ()) or [r['box']]
        return bool(own) and all(not self.near(own, x + w / 2, y + h / 2) for x, y, w, h in boxes)

    def take_start(self, box):
        """The card's own image as its first place, unless a step inside
        another card works on that very spot (each middle in the other's box:
        a button inside a larger picture is another thing). The image another
        card merely started at does not count (T108 N2, N3)."""
        x, y, w, h = box
        now = time.monotonic()
        inside = lambda cx, cy, b: b[0] <= cx < b[0] + b[2] and b[1] <= cy < b[1] + b[3]
        with self.board.places_lock:
            for key, (boxes, until) in self.board.places.items():
                start = self.board.starts.get(key)
                if any(self.same_place(b, start) for b in self.board.clicked.get(key, ()) if start):
                    start = None          # an inner step clicked there too (T109 #2)
                if key != id(self) and (until is None or until >= now) and any(
                        not (start and self.same_place(b, start)) and inside(x + w / 2, y + h / 2, b) and inside(b[0] + b[2] / 2, b[1] + b[3] / 2, box)
                        for b in boxes):
                    return False
            self.start_box(box)
        return True

    def take_free(self, box):
        """The place for a click inside the card, in one go; False: busy."""
        x, y, w, h = box
        cx, cy = x + w / 2, y + h / 2
        now = time.monotonic()
        with self.board.places_lock:
            if any(self.same_place(box, b) for b in self.board.clicked.get(id(self), ())):
                return True           # its own since it clicked there
            for key, (boxes, until) in self.board.places.items():
                if key != id(self) and (until is None or until >= now) and any(
                        bx - 4 <= cx < bx + bw + 4 and by - 4 <= cy < by + bh + 4 for bx, by, bw, bh in boxes):
                    return False
            entry = self.board.places.setdefault(id(self), [[], None])
            entry[1], box = None, tuple(int(v) for v in box)
            entry[0].append(box)
            self.board.clicked.setdefault(id(self), []).append(box)
        return True

    def take_place(self, source, result):
        """Before a click of a step inside the card (both cards may have found
        the button before either took it): the place is taken, or waited for
        within the step's time and looked for again. The input turn is given
        up meanwhile: the card that has the place may need it to finish (T107
        #1: every input of the board stopped)."""
        if self.take_free(result['box']):
            return result
        diagnostics.refuse(source['id'], 'taken')
        self.emit('log', f'{source["name"]} · 다른 작업이 쓰는 자리라 기다림')
        endless = source.get('wait_forever') or core.repeat_waits_for_image(source, self.continuous)
        waits = self.board.waits
        began, paused, kept = time.monotonic(), self.paused_time, self.yield_ok
        self.yield_ok = True         # what follows is a click that is confirmed again
        try:
            while True:
                self.sleep(.05)
                if self.each_waits(waits, result['box']):
                    raise RuntimeError('두 작업이 서로의 자리를 기다려 이번 작업을 끝내요.')
                if self.take_free(result['box']):
                    result = self.wait_image(source)
                    if not result.get('found') or not result.get('box'):
                        raise RuntimeError(core.public_failure(result.get('status')))
                    if self.take_free(result['box']):
                        self.results[source['id']] = (source, result)
                        return result
                if not endless and time.monotonic() - began - (self.paused_time - paused) >= source['timeout']:
                    raise RuntimeError(core.public_failure('ambiguous'))
        finally:
            self.yield_ok = kept
            with self.board.places_lock:
                waits.pop(id(self), None)

    def each_waits(self, waits, box):
        """T131: node 1 clicked X and waits for Y, node 2 clicked Y and waits for X: neither ever went on. The one that
        sees it gives up, and the other gets its place."""
        x, y = box[0] + box[2] / 2, box[1] + box[3] / 2
        with self.board.places_lock:
            waits[id(self)], seen = (x, y), set()
            while True:
                holder = next((key for key, (boxes, until) in self.board.places.items() if until is None and key not in seen
                               and any(bx - 4 <= x < bx + bw + 4 and by - 4 <= y < by + bh + 4 for bx, by, bw, bh in boxes)
                               and (key != id(self) or seen)), None)
                if holder == id(self):
                    del waits[id(self)]
                    return True
                if holder is None or holder not in waits:
                    return False
                seen.add(holder)
                x, y = waits[holder]

    def before_click(self, source, result):
        """The place (the card's own image was taken when the board handed it
        over), then the input turn if it was given up: only then is the point
        confirmed. Confirmed first, the wait for the turn let other cards
        change the screen under it (T108 N1, P0)."""
        if result.get('box') and source['id'] != self.own_step:
            result = self.take_place(source, result)
        self.enter_window_at(result.get('point'))     # v69: another window than before: its line first
        if self.yielded:
            self.take_back(self.gate())
        return result

    def click_detected_image(self, source, result, action, retry=False):
        result = self.before_click(source, result)
        return super().click_detected_image(source, result, action, retry)

    def locate_click(self, source, result, action, retry):
        result = self.before_click(source, result)
        point, result = super().locate_click(source, result, action, retry)
        self.claim(result.get('box'))
        return point, result

    def close_card(self):
        if self.manual:
            self.input.release()       # a press never sent is dropped
        pool, self.recovery_pool = getattr(self, 'recovery_pool', None), None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        capture, self.runtime_capture = getattr(self, 'runtime_capture', None), None
        if capture is not None:
            try:
                capture.close()
            except Exception:
                pass


class KeyRun(key_node.KeyNode, CardRun):
    """The run state of a node that begins by keyboard."""


def make_runner(view, emit, capture=None, output=None, **options):
    """Board tabs get the board loop, other tabs the ordered Runner."""
    kind = BoardRunner if view.get('board') else core.Runner
    return kind(view, emit, capture, output, **options)
