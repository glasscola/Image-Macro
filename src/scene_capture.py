"""Scene auto-capture (P1-01): a pure capture engine with a writer thread.

A capture rule is three conditions read on the same frame:
  markers   whether the marker images are on screen (the caller searches and
            passes markers_ok True / False / None = cannot tell, or a callable
            frame -> bool|None),
  areas     optional area change (area_change.AreaWatch group verdict),
  stable    the compared region (the save region, or the whole frame) has
            shown nothing new for `stable` seconds while markers and areas
            held (see _moved: slow growth counts, a blinking caret does not).
When all are met the frame passed in that very update() is saved (its pixels
are copied at once; the screen is never grabbed again here).

Rounds: one save per round. After a save (or a dropped save) the rule is not
armed until markers/areas have been definitely False (not None) for `rearm`
seconds without a break (same rule as area_change.REARM), or new_round().
Stability does not take part in re-arming, so a scene that stays on screen is
saved once.

Writing: a daemon worker thread with a bounded queue. A full queue drops the
new frame (counted in `dropped`); update() never blocks. Each file is written
to a temporary name and moved with os.replace. Existing files are never
overwritten: a free name gets a _2, _3 ... suffix.

Nothing here raises into the UI after construction: problems become a state
'unknown'/'waiting' with a short Korean reason, and writer problems go to
`errors`. Constructor arguments are checked (ValueError, Korean text).
"""
import collections
import math
import os
import queue
import re
import shutil
import threading
import time
import uuid

import cv2
import numpy as np
from PIL import Image

import area_change

FORMATS = {'png': ('PNG', '.png', {}),
           'jpg': ('JPEG', '.jpg', {'quality': 90}),
           'webp': ('WEBP', '.webp', {'quality': 90})}
STATES = ('waiting', 'settling', 'saved', 'done', 'unknown')
DEFAULT_PATTERN = '{name}_{date}_{time}_{n}'
STILL_DIFF = 2.0           # mean gray difference from which on it is another picture altogether
STILL_LEVEL = 8            # a pixel has changed when its gray differs by more than this ...
STILL_FEW = 4              # ... and so many changed pixels are still the same picture
STILL_SEEN = 16            # pictures kept: a caret, a blinking light or a turning wheel comes back to one of them
STILL_PIXELS = 500_000     # larger regions are compared on every k-th pixel
MIN_FREE = 200 * 1024 * 1024
READ_GAP = 2.0             # a longer gap between reads proves nothing about the time between
MAX_SECONDS = 3600.
MAX_STEM = 150
MAX_ERRORS = 50
EPS = 1e-9
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {f'COM{i}' for i in range(1, 10)} | {f'LPT{i}' for i in range(1, 10)}


def default_folder():
    """IMAGEMACRO_CAPTURE_DIR, else %LOCALAPPDATA%\\ImageMacro\\captures."""
    base = os.environ.get('IMAGEMACRO_CAPTURE_DIR')
    if base:
        return base
    base = os.environ.get('LOCALAPPDATA') or os.environ.get('APPDATA') or os.path.expanduser('~')
    return os.path.join(base, 'ImageMacro', 'captures')


def safe_stem(text):
    """A file name stem without characters Windows refuses."""
    s = _ILLEGAL.sub('_', str(text)).strip().rstrip('. ')
    if not s:
        s = 'capture'
    if s.split('.')[0].upper() in _RESERVED:
        s = '_' + s
    s = s[:MAX_STEM].rstrip('. ')
    return s or 'capture'


def render_name(pattern, name, n, wall):
    """Fill {name} {date} {time} {n} (4-digit counter) and sanitize."""
    lt = time.localtime(wall)
    text = (pattern.replace('{name}', str(name))
            .replace('{date}', time.strftime('%Y%m%d', lt))
            .replace('{time}', time.strftime('%H%M%S', lt))
            .replace('{n}', f'{int(n):04d}'))
    return safe_stem(text)


def webp_supported():
    try:
        from PIL import features
        return bool(features.check('webp'))
    except Exception:
        return False


def _seconds(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f'{what} 값은 숫자여야 해요')
    v = float(v)
    if not math.isfinite(v) or v < 0 or v > MAX_SECONDS:
        raise ValueError(f'{what} 값은 0~{MAX_SECONDS:g}초여야 해요')
    return v


def _count(v, what, low):
    if isinstance(v, bool) or not isinstance(v, int) or v < low:
        raise ValueError(f'{what} 값은 {low} 이상의 정수여야 해요')
    return v


def _array(frame):
    """H x W x 3 uint8 view of a PIL image or numpy frame (alpha dropped)."""
    if isinstance(frame, Image.Image):
        if frame.mode not in ('RGB', 'RGBA'):
            frame = frame.convert('RGB')
    a = np.asarray(frame)
    if a.ndim != 3 or a.shape[2] not in (3, 4) or a.dtype != np.uint8:
        raise ValueError('화면 그림 형식이 올바르지 않아요')
    return a[..., :3]


def _crop(a, origin, region):
    """The region's pixels (region in the same coordinates as the areas:
    frame pixel = region - origin), or None when not fully inside."""
    if region is None:
        return a
    x, y, w, h = region
    fx, fy = x - int(origin[0]), y - int(origin[1])
    fh, fw = a.shape[:2]
    if fx < 0 or fy < 0 or fx + w > fw or fy + h > fh:
        return None
    return a[fy:fy + h, fx:fx + w]


def _gray_small(a):
    step = max(1, int(math.sqrt(a.shape[0] * a.shape[1] / STILL_PIXELS)))
    return np.rint(area_change._gray(a[::step, ::step])).astype(np.uint8)


def _and(values):
    if any(v is False for v in values):
        return False
    if any(v is None for v in values):
        return None
    return True


class SceneCapture:
    """One capture rule. Feed frames with update(); close() when finished."""

    def __init__(self, name, folder=None, fmt='png', pattern=DEFAULT_PATTERN, stable=.5, rearm=.3,
                 region=None, queue_limit=8, max_saves=0, areas=None, match='all', count=None,
                 clock=time.monotonic, wall=time.time, min_free=MIN_FREE):
        self.name = str(name).strip() if name is not None else ''
        self.name = self.name or 'capture'
        self.folder = str(folder) if folder else default_folder()
        fmt = str(fmt).lower().lstrip('.')
        fmt = 'jpg' if fmt == 'jpeg' else fmt
        if fmt not in FORMATS:
            raise ValueError(f'알 수 없는 저장 형식: {fmt}')
        if fmt == 'webp' and not webp_supported():
            raise ValueError('이 환경은 webp 저장을 지원하지 않아요')
        self.fmt = fmt
        if not isinstance(pattern, str) or not pattern.strip():
            pattern = DEFAULT_PATTERN
        self.pattern = pattern
        self.stable = _seconds(stable, '안정 시간')
        self.rearm = _seconds(rearm, '다시 준비 시간')
        self.region = None if region is None else area_change._rect(region, '저장 영역', 1)
        self.queue_limit = _count(queue_limit, '대기열 크기', 1)
        self.max_saves = _count(max_saves, '최대 저장 수', 0)
        self.min_free = min_free
        self.watch = area_change.AreaWatch(areas, match=match, count=count) if areas else None
        self.clock, self.wall = clock, wall
        self._lock = threading.Lock()
        self._q = queue.Queue(maxsize=self.queue_limit)
        self._thread = None
        self._pending = set()      # normcased paths reserved but not yet written
        self._saved = self._dropped = self._taken = 0
        self._errors = []
        self._last_path = None
        self._closed = False
        self._based = False
        self._seen = collections.deque(maxlen=STILL_SEEN)      # grays of the compared region, newest first
        self._prev_t = None
        self.armed, self.false_since, self.settle_since = True, None, None

    # ------------------------------------------------------------ properties
    @property
    def saved(self):
        """Files written successfully."""
        with self._lock:
            return self._saved

    @property
    def dropped(self):
        """Saves refused because the queue was full."""
        with self._lock:
            return self._dropped

    @property
    def errors(self):
        """Short Korean problem texts (newest last, at most MAX_ERRORS)."""
        with self._lock:
            return list(self._errors)

    @property
    def last_path(self):
        """Path of the last file actually written, or None."""
        with self._lock:
            return self._last_path

    def _error(self, text):
        with self._lock:
            if not self._errors or self._errors[-1] != text:
                self._errors.append(text)
                del self._errors[:-MAX_ERRORS]

    # ------------------------------------------------------------- rounds
    def new_round(self):
        """Arm again at once (the next met condition saves again)."""
        self.armed, self.false_since, self.settle_since = True, None, None

    def set_base(self, frame, origin=(0, 0), which='step', t=None):
        """Take area baselines explicitly (see AreaWatch.set_base)."""
        if self.watch is None:
            return 0
        self._based = True
        return self.watch.set_base(_array(frame), origin, which, t)

    # ------------------------------------------------------------- one read
    def _result(self, state, reason, path=None, condition=None):
        return dict(state=state, reason=reason, path=path, condition=condition)

    def update(self, frame, origin=(0, 0), t=None, markers_ok=True):
        """Judge one read; queue a save of exactly this frame when met."""
        if self._closed:
            return self._result('done', '저장이 끝났어요(닫힘)')
        if self.max_saves and self._taken >= self.max_saves:
            return self._result('done', f'최대 저장 수({self.max_saves}장)에 도달했어요')
        t = float(self.clock() if t is None else t)
        try:
            a = _array(frame)
        except ValueError as e:
            self._forget(t)
            return self._result('unknown', str(e))
        # a long gap or a clock going back proves nothing about the time between
        if self._prev_t is not None and (t - self._prev_t > READ_GAP or t < self._prev_t):
            self.settle_since = self.false_since = None
            self._seen.clear()
        self._prev_t = t
        part = _crop(a, origin, self.region)
        if part is None:
            self._forget(t)
            return self._result('unknown', '저장 영역이 화면 밖에 있어요')
        still = not self._moved(_gray_small(part))

        if callable(markers_ok):
            try:
                markers_ok = markers_ok(frame)
            except Exception:
                markers_ok = None
        markers = None if markers_ok is None else bool(markers_ok)
        area_v, area_reason = True, ''
        if self.watch is not None:
            try:
                if not self._based:
                    for which in ('start', 'step'):
                        self.watch.set_base(a, origin, which, t)
                    self._based = True
                r = self.watch.update(a, origin, t)
                area_v, area_reason = r['verdict'], r['reason']
            except Exception:
                area_v, area_reason = None, '영역 변화를 확인할 수 없어요'
        cond = _and([markers, area_v])

        if not self.armed:
            if cond is False:
                if self.false_since is None:
                    self.false_since = t
                if t - self.false_since >= self.rearm - EPS:
                    self.armed, self.false_since = True, None
                    return self._result('waiting', '다시 준비됨 - 조건을 기다리는 중', condition=cond)
                return self._result('waiting', '이미 저장함 - 조건이 풀리면 다시 준비', condition=cond)
            self.false_since = None             # unknown never re-arms, True keeps waiting
            if cond is None:
                return self._result('unknown', '이미 저장함 - 지금 상태를 확인할 수 없음', condition=cond)
            return self._result('waiting', '이미 저장함 - 같은 장면이 계속 보임', condition=cond)

        if cond is not True:
            self.settle_since = None
            if cond is None:
                why = '함께 보여야 할 이미지를 확인할 수 없음' if markers is None else (area_reason or '영역을 확인할 수 없음')
                return self._result('unknown', why, condition=cond)
            why = '함께 보여야 할 이미지가 보이지 않음' if markers is False else (area_reason or '영역 변화 조건 미충족')
            return self._result('waiting', why, condition=cond)
        if self.stable > 0:
            if not still:
                self.settle_since = None
                return self._result('settling', '화면이 아직 움직이는 중', condition=cond)
            if self.settle_since is None:
                self.settle_since = t
            left = self.stable - (t - self.settle_since)
            if left > EPS:
                return self._result('settling', f'화면 안정 대기 중 ({left:.1f}초 남음)', condition=cond)
        return self._save(part, cond)

    def _forget(self, t):
        """The read told nothing: no stability, no re-arm progress."""
        self._seen.clear()
        self.settle_since = self.false_since = None

    def _moved(self, gray):
        """Whether this read shows something new. It is compared with the pictures kept, not with the read before it:
        a bar that grows by a few pixels each time differs little from the last read, yet is never one seen before."""
        if self._seen and self._seen[0].shape != gray.shape:
            self._seen.clear()
        for i, old in enumerate(self._seen):
            d = cv2.absdiff(gray, old)
            if i == 0 and float(d.mean()) >= STILL_DIFF:
                self._seen.clear()
                break
            if np.count_nonzero(d > STILL_LEVEL) <= STILL_FEW:
                return False
        self._seen.appendleft(gray)
        return True

    # ------------------------------------------------------------- saving
    def _save(self, part, cond):
        try:
            os.makedirs(self.folder, exist_ok=True)
            free = shutil.disk_usage(self.folder).free
        except OSError:
            why = '저장 폴더를 만들거나 확인할 수 없어요'
            self._error(why)
            return self._result('waiting', why, condition=cond)
        if free < self.min_free:
            why = f'디스크 여유 공간이 {self.min_free // (1024 * 1024)}MB 미만이라 저장하지 않아요'
            self._error(why)
            return self._result('waiting', why, condition=cond)
        data = np.array(part, dtype=np.uint8, copy=True)      # exactly this frame's pixels
        stem = render_name(self.pattern, self.name, self._taken + 1, self.wall())
        with self._lock:
            path = self._free_path(stem)
            self._pending.add(os.path.normcase(path))
        self.armed, self.false_since, self.settle_since = False, None, None
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name='scene-capture', daemon=True)
            self._thread.start()
        try:
            self._q.put_nowait((path, stem, data))
        except queue.Full:
            with self._lock:
                self._pending.discard(os.path.normcase(path))
                self._dropped += 1
            return self._result('waiting', '저장 대기열이 가득 차 이 장면을 버렸어요', condition=cond)
        self._taken += 1
        return self._result('saved', '조건 충족 - 저장 대기열에 넣음', path=path, condition=cond)

    def _free_path(self, stem):
        """A path in the folder that neither exists nor is reserved (lock held)."""
        ext = FORMATS[self.fmt][1]
        k = 1
        while True:
            name = stem + ext if k == 1 else f'{stem}_{k}{ext}'
            p = os.path.join(self.folder, name)
            if os.path.normcase(p) not in self._pending and not os.path.exists(p):
                return p
            k += 1

    def _run(self):
        while True:
            item = self._q.get()
            try:
                if item is None:
                    return
                self._store(*item)
            finally:
                self._q.task_done()

    def _store(self, path, stem, data):
        final = path
        try:
            with self._lock:
                if os.path.exists(final):              # someone else took the name meanwhile
                    final = self._free_path(stem)
                    self._pending.add(os.path.normcase(final))
            self._write_file(final, data)
            with self._lock:
                self._saved += 1
                self._last_path = final
        except Exception as e:
            self._error(f'저장 실패: {os.path.basename(final)} ({type(e).__name__})')
        finally:
            with self._lock:
                self._pending.discard(os.path.normcase(path))
                self._pending.discard(os.path.normcase(final))

    def _write_file(self, path, data):
        """Encode to a temporary file, then move it into place."""
        fmt_name, _, opts = FORMATS[self.fmt]
        tmp = f'{path}.{uuid.uuid4().hex[:8]}.tmp'
        try:
            Image.fromarray(np.ascontiguousarray(data)).save(tmp, format=fmt_name, **opts)
            if os.path.exists(path):
                raise FileExistsError(path)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    def close(self, timeout=5.0):
        """Stop taking frames and write what is queued. True when flushed."""
        self._closed = True
        th = self._thread
        if th is None:
            return True
        if not th.is_alive():
            return True
        end = time.monotonic() + max(0., float(timeout))
        try:
            self._q.put(None, timeout=max(0.001, end - time.monotonic()))
        except queue.Full:
            return False
        th.join(max(0., end - time.monotonic()))
        return not th.is_alive()
