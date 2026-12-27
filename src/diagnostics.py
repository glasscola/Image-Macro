"""Developer diagnostics: off unless the app starts with --diag (or IMAGEMACRO_DIAG=1).

Nothing here is shown in the release interface. When on, it keeps a short
summary per target in memory (counts, time percentiles, methods, failure and
refusal codes) and writes it, at most every FLUSH_EVERY seconds and when a run
ends, to %LOCALAPPDATA%\\ImageMacro\\diag\\. Only summaries are written: no
screen pixels, window titles or step names (targets are named by a short id).
Files are outside the repository and never part of a build.
"""
import json, os, threading, time
from collections import Counter, deque
from pathlib import Path

ENABLED = os.environ.get('IMAGEMACRO_DIAG') == '1'
DRY_RUN = False
FLUSH_EVERY = 10.0
KEEP_RUNS = 3
MAX_FILE = 20 * 1024 * 1024
SAMPLES = 512

# Recognition reasons -> codes (developer view only).
REASON_CODES = {
    '모양은 같지만 색이 다름': 'color',
    '글자 안쪽 모양이 다름': 'glyph',
    '글자가 다름': 'text',
    '후보 검사 한도 도달': 'budget',
    '화면 전체가 같은 색이라 위치를 구분할 수 없음': 'flat_screen',
    '경쟁 후보': 'rival',
}
STATUS_CODES = {'ambiguous': 'rival', 'insufficient': 'flat_screen', 'incomplete': 'pending',
                'capture_error': 'capture', 'not_found': 'no_candidate'}
REFUSALS = ('stale_frame', 'moved', 'regate_fail', 'elevated', 'editor_cover', 'uia_gate', 'epoch',
            'inside_other', 'taken')

_lock = threading.Lock()
_targets = {}
_counters = Counter()
_started = time.time()
_flushed = 0.
_run_file = None


def enable(*, dry_run=False):
    global ENABLED, DRY_RUN
    ENABLED = True
    DRY_RUN = bool(dry_run)
    start_resources()


# -- CPU, memory and threads, once a second (developer mode only) ---------------
_resources = deque(maxlen=3600)          # (seconds since start, cpu cores, MB, threads)
_sampler = None


def _memory_mb():
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + \
                [(n, ctypes.c_size_t) for n in ('PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                                               'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                                               'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]
        info = Counters()
        info.cb = ctypes.sizeof(info)
        current = ctypes.windll.kernel32.GetCurrentProcess
        current.restype = wintypes.HANDLE
        ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(current()), ctypes.byref(info), info.cb)
        return info.WorkingSetSize / 2**20
    except Exception:
        return None


def sample_resources(last=None):
    """One sample; last = (process_time, monotonic) of the previous one."""
    cpu, wall = time.process_time(), time.monotonic()
    cores = None if last is None else (cpu - last[0]) / max(1e-6, wall - last[1])
    with _lock:
        _resources.append((round(time.time() - _started, 1), None if cores is None else round(cores, 2),
                           None if (m := _memory_mb()) is None else round(m, 1), threading.active_count()))
    return cpu, wall


def start_resources(every=1.0):
    global _sampler
    if _sampler is not None and _sampler.is_alive():
        return

    def loop():
        last = sample_resources()
        while ENABLED:
            time.sleep(every)
            last = sample_resources(last)
    _sampler = threading.Thread(target=loop, daemon=True, name='Image Macro diagnostics resources')
    _sampler.start()


def _resource_summary():
    rows = list(_resources)
    cpu = [r[1] for r in rows if r[1] is not None]
    mem = [r[2] for r in rows if r[2] is not None]
    if not rows:
        return None
    return dict(samples=len(rows), cpu=_stats(cpu), mem_start=mem[0] if mem else None,
                mem_end=mem[-1] if mem else None, mem_max=max(mem) if mem else None,
                threads_max=max(r[3] for r in rows), last_minute=rows[-60:])


def folder():
    base = os.environ.get('LOCALAPPDATA') or str(Path.home())
    path = Path(base) / 'ImageMacro' / 'diag'
    path.mkdir(parents=True, exist_ok=True)
    return path


def code_of(result):
    """Failure code of a recognition result ('' when found)."""
    if result.get('found'):
        return ''
    if result.get('code'):
        import gate
        code = gate.code_of(result)
        return {'none': 'no_candidate', 'none_extra': 'no_candidate', 'none_pattern': 'no_candidate',
                'quick_done': 'pending', 'heavy_pending': 'pending'}.get(code, code)
    reason = result.get('reason') or ''
    for text, code in REASON_CODES.items():
        if text in reason:
            return code
    return STATUS_CODES.get(result.get('status'), 'no_candidate')


def _target(tid):
    t = _targets.get(tid)
    if t is None:
        t = _targets[tid] = dict(searches=0, found=0, ms=deque(maxlen=SAMPLES), age=deque(maxlen=SAMPLES),
                                 best=deque(maxlen=SAMPLES), second=deque(maxlen=SAMPLES),
                                 methods=Counter(), codes=Counter(), refusals=Counter(), clicks=0)
    return t


def search(tid, ms, result, *, age_ms=None):
    """One finished search of a target."""
    if not ENABLED:
        return
    with _lock:
        t = _target(str(tid)[:8])
        t['searches'] += 1
        t['ms'].append(float(ms))
        if age_ms is not None:
            t['age'].append(float(age_ms))
        if result.get('found'):
            t['found'] += 1
            t['methods'][result.get('method') or 'pixel'] += 1
            t['best'].append(float(result.get('score') or 0))
            t['second'].append(float(result.get('second') or 0))
        else:
            t['codes'][code_of(result)] += 1
    _maybe_flush()


def refuse(tid, code):
    """A click (or other input) that was not sent, and why."""
    if not ENABLED:
        return
    with _lock:
        _target(str(tid)[:8])['refusals'][code] += 1
    _maybe_flush()


def clicked(tid):
    if not ENABLED:
        return
    with _lock:
        _target(str(tid)[:8])['clicks'] += 1


def count(name, amount=1):
    """Engine-wide counters (dropped jobs, cancelled searches, cycles...)."""
    if not ENABLED:
        return
    with _lock:
        _counters[name] += amount


def _stats(values):
    if not values:
        return None
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, int(round(.95 * (len(ordered) - 1))))]
    return dict(n=len(ordered), mean=round(sum(ordered) / len(ordered), 2), p95=round(p95, 2),
                max=round(ordered[-1], 2))


def summary():
    resources = _resource_summary()
    with _lock:
        return dict(
            started=time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(_started)),
            seconds=round(time.time() - _started, 1), dry_run=DRY_RUN,
            counters=dict(_counters), resources=resources,
            targets={tid: dict(searches=t['searches'], found=t['found'], clicks=t['clicks'],
                               ms=_stats(t['ms']), frame_age_ms=_stats(t['age']),
                               best=_stats(t['best']), second=_stats(t['second']),
                               methods=dict(t['methods']), fail_codes=dict(t['codes']),
                               refusals=dict(t['refusals']))
                     for tid, t in _targets.items()})


def _maybe_flush():
    if time.monotonic() - _flushed >= FLUSH_EVERY:
        flush()


def flush():
    """Write the summary of this run (one file per run, last KEEP_RUNS kept)."""
    global _flushed, _run_file
    if not ENABLED:
        return None
    _flushed = time.monotonic()
    try:
        base = folder()
        if _run_file is None:
            _run_file = base / time.strftime('run-%Y%m%d-%H%M%S.json', time.localtime(_started))
            runs = sorted(base.glob('run-*.json'))
            for old in runs[:max(0, len(runs) - (KEEP_RUNS - 1))]:
                old.unlink(missing_ok=True)
        text = json.dumps(summary(), ensure_ascii=False, indent=1)
        if len(text.encode('utf-8')) > MAX_FILE:
            text = text[:MAX_FILE]
        temp = _run_file.with_suffix('.tmp')
        temp.write_text(text, encoding='utf-8')
        temp.replace(_run_file)
        return _run_file
    except OSError:
        return None


def reset():
    """Start a new summary (tests)."""
    global _targets, _counters, _started, _run_file, _flushed
    with _lock:
        _targets, _counters = {}, Counter()
        _resources.clear()
        _started, _run_file, _flushed = time.time(), None, 0.
