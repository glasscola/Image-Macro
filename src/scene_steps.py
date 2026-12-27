"""P1-04 / P1-01 steps: wait for changes in screen areas ('area') and save
a scene when it is ready ('snap').

'area' step: areas (area_change.normalize_area dicts), area_match 'all' /
'any' / 'atleast' / 'exactly' (area_count), area_timing 'now' / 'within' /
'order' / 'quiet' / 'settled' (area_within seconds). When the combination
holds its children run once; otherwise like an image step: timeout,
wait_forever, failure, otherwise.

'snap' step: snap = dict(name, fmt, folder, pattern, stable, region,
max_saves, markers=[image ids]) and optional areas as above. It waits until
every marker image is present, the areas changed (when any) and the screen
stood still, saves exactly that frame and goes on. A frame is read once per
round; nothing is pressed.
"""
import time

import area_change

AREA_POLL = .05
SNAP_FORMATS = ('png', 'jpg', 'webp')


def _frame(runner):
    """(frame, origin) of the whole desktop, read the way searches read it."""
    from combo_watch import _desktop
    frame = _desktop(runner)
    if runner.native_capture:
        from desktop import bounds
        x, y, _, _ = bounds()
        return frame, (x, y)
    return frame, (0, 0)


def _scope_check(runner, rects):
    """T09 F2: every area (and the saved region) must lie inside the run
    scope. Returns the scope rectangle (None without a run scope)."""
    limit = runner.scope_limit() if hasattr(runner, 'scope_limit') else None
    if limit is None:
        return None
    import run_scope
    from automation_errors import OutOfScope
    for x, y, w, h in rects:
        if not (run_scope.inside(limit, x, y) and run_scope.inside(limit, x + w - 1, y + h - 1)):
            raise OutOfScope('살펴볼 영역이 움직일 곳 밖이라 멈춤')
    return limit


def validate_area(s):
    areas = s.get('areas')
    if not isinstance(areas, list) or not 1 <= len(areas) <= 50:
        raise ValueError(s['name'] + ': 살펴볼 영역은 1~50개예요.')
    out = [area_change.normalize_area(a) for a in areas]
    if len({a['id'] for a in out}) != len(out):
        raise ValueError(s['name'] + ': 영역 이름이 겹쳐요.')
    if s.get('area_match', 'all') not in area_change.MATCHES:
        raise ValueError(s['name'] + ': 영역 조합 방법 오류')
    if s.get('area_timing', 'now') not in area_change.TIMINGS:
        raise ValueError(s['name'] + ': 영역 판정 시점 오류')
    within = s.get('area_within', 2.)
    if not isinstance(within, (int, float)) or not .1 <= within <= 3600:
        raise ValueError(s['name'] + ': 영역 판정 시간은 0.1~3600초예요.')
    count = s.get('area_count', 1)
    if type(count) is not int or not 1 <= count <= len(out):
        raise ValueError(s['name'] + ': 바뀔 영역 수 오류')


def validate_snap(s, images, ready):
    snap = s.get('snap')
    if not isinstance(snap, dict):
        raise ValueError(s['name'] + ': 화면 저장 설정 오류')
    if snap.get('fmt', 'png') not in SNAP_FORMATS:
        raise ValueError(s['name'] + ': 저장 형식은 png·jpg·webp예요.')
    for key, low, high in (('stable', 0, 60), ('max_saves', 0, 100000)):
        v = snap.get(key, 0)
        if not isinstance(v, (int, float)) or not low <= v <= high:
            raise ValueError(s['name'] + ': 화면 저장 설정 오류')
    if not isinstance(snap.get('name', ''), str) or len(snap.get('name', '')) > 60:
        raise ValueError(s['name'] + ': 저장 이름 오류')
    if not isinstance(snap.get('folder') or '', str) or not isinstance(snap.get('pattern') or '', str):
        raise ValueError(s['name'] + ': 저장 폴더 오류')
    markers = snap.get('markers', [])
    if not isinstance(markers, list) or len(markers) > 10:
        raise ValueError(s['name'] + ': 함께 보여야 할 이미지는 10개까지예요.')
    if ready and any(m not in images for m in markers):
        raise ValueError(s['name'] + ': 함께 보여야 할 이미지를 다시 고르세요.')
    region = snap.get('region')
    if region is not None and (not isinstance(region, list) or len(region) != 4
                               or not all(isinstance(v, int) for v in region) or region[2] < 4 or region[3] < 4):
        raise ValueError(s['name'] + ': 저장할 영역 오류')
    if s.get('areas'):
        validate_area(s)


def watch_rects(s):
    return [area_change.normalize_area(a) for a in (s.get('areas') or [])]


def area_watch(s):
    return area_change.AreaWatch(s['areas'], s.get('area_match', 'all'),
                                 s.get('area_count') if s.get('area_match', 'all') in ('atleast', 'exactly') else None,
                                 s.get('area_timing', 'now'), s.get('area_within', 2.))


def _waited(runner, started, paused):
    return time.monotonic() - started - (runner.paused_time - paused)


def wait_area(runner, s):
    """Runs the children once when the areas change as asked."""
    watch = area_watch(s)
    _scope_check(runner, [tuple(a['rect']) for a in watch_rects(s)])
    started, paused = time.monotonic(), runner.paused_time
    frame, origin = _frame(runner)
    t0 = time.monotonic()
    for which in ('start', 'step'):
        watch.set_base(frame, origin, which, t0)
    last = None
    while True:
        runner.check()
        runner.boundary()        # T09 F1: a repeat's time limit or 'during' condition ends the wait
        frame, origin = _frame(runner)
        r = watch.update(frame, origin, time.monotonic())
        if r['reason'] != last:
            last = r['reason']
            runner.emit('combo', (s['id'], r['counts'], {True: 'true', None: 'hold'}.get(r['verdict'], 'false')))
        if r['fire']:
            runner.emit('log', f'{s["name"]} · 영역 변화 확인 · {r["reason"]}')
            runner.execute(s['children'])
            return
        if not s.get('wait_forever') and _waited(runner, started, paused) >= s['timeout']:
            if s['otherwise'] and r['verdict'] is False:
                runner.execute(s['otherwise'])
                return
            if s['failure'] == 'skip':
                return
            raise TimeoutError('영역 변화가 시간 안에 맞지 않았어요.' if r['verdict'] is False else
                               '영역 변화를 시간 안에 확인하지 못했어요.')
        runner.sleep(AREA_POLL)


def snap(runner, s):
    """Saves one scene: markers present, areas changed, screen still."""
    import scene_capture
    cfg = s['snap']
    import diagnostics
    if cfg.get('preview') or diagnostics.DRY_RUN:
        # T09 F3: a preview or dry run draws inputs only and writes no file.
        runner.emit('log', f'{s["name"]} · 미리보기라 화면을 저장하지 않음')
        return
    rects = [tuple(a['rect']) for a in watch_rects(s)] + ([tuple(cfg['region'])] if cfg.get('region') else [])
    limit = _scope_check(runner, rects)
    region = tuple(cfg['region']) if cfg.get('region') else (tuple(int(v) for v in limit) if limit else None)
    kept = runner.__dict__.setdefault('scene_captures', {})
    cap = kept.get(s['id'])
    if cap is None:
        cap = kept[s['id']] = scene_capture.SceneCapture(
            cfg.get('name') or s['name'], folder=cfg.get('folder') or None, fmt=cfg.get('fmt', 'png'),
            pattern=cfg.get('pattern') or scene_capture.DEFAULT_PATTERN, stable=cfg.get('stable', .5),
            region=region, max_saves=int(cfg.get('max_saves', 0)),
            areas=s.get('areas') or None, match=s.get('area_match', 'all'),
            count=s.get('area_count') if s.get('area_match') in ('atleast', 'exactly') else None)
    else:
        cap.new_round()
    markers = cfg.get('markers', [])

    def present(_frame_now):
        seen = True
        for image in markers:
            r = runner.probe(s, image)
            if r['found']:
                continue
            if r.get('status') in ('not_found', 'absent') or not r.get('status'):
                return False
            seen = None
        return seen
    started, paused = time.monotonic(), runner.paused_time
    last = None
    while True:
        runner.check()
        runner.boundary()
        frame, origin = _frame(runner)
        r = cap.update(frame, origin, time.monotonic(), markers_ok=present if markers else True)
        if r['state'] != last:
            last = r['state']
            runner.emit('waiting', (s['id'], int(_waited(runner, started, paused)), 'snap', r['reason']))
        if r['state'] == 'saved':
            runner.emit('log', f'{s["name"]} · 화면 저장 · {r["path"]}')
            runner.emit('snap_saved', (s['id'], r['path']))
            return
        if r['state'] == 'done':
            runner.emit('log', f'{s["name"]} · 저장 수 한도에 닿아 건너뜀')
            return
        if not s.get('wait_forever') and _waited(runner, started, paused) >= s['timeout']:
            if s['failure'] == 'skip':
                return
            raise TimeoutError('저장할 화면이 시간 안에 준비되지 않았어요 · ' + r['reason'])
        runner.sleep(AREA_POLL)


def close(runner, timeout=5.):
    """Writes what is still queued (end of the run)."""
    for cap in getattr(runner, 'scene_captures', {}).values():
        cap.close(timeout)
