"""Batch recognition test (v67 §8): every registered image is searched on one
or more screens and the outcome is listed. Nothing is clicked or typed: only
the search runs, on the same path a run uses.

Scopes:  tab       the images of the current tab
         all       the images of every tab
         selected  the selected steps
         retry     only the images missed or held in the last test
Screens: the desktop read once, a saved screen image, or a folder of them.
"""
import csv
import os
import statistics
import time

import core
import gate
from macro_tabs import tab_count, tab_name, tab_project, tab_steps

SCOPES = ('tab', 'all', 'selected', 'retry')
SCREEN_FILES = ('.png', '.jpg', '.jpeg', '.bmp', '.webp')
STATUS_TEXT = {'found': '찾음', 'ambiguous': '보류 · 비슷한 곳 여러 개', 'not_found': '못 찾음',
               'incomplete': '못 찾음', 'insufficient': '보류 · 판단 근거 부족', 'error': '확인 불가'}
METHOD_TEXT = {None: '기본 비교', 'exact_rgb': '정확 일치', 'scaled_rgb': '크기 변경 일치',
               'tiny_rgb': '작은 이미지 일치', 'pose': '모양 비교', 'silhouette': '윤곽 비교',
               'glyph': '글자 모양 비교', 'outline': '외곽선 비교', 'text': '글자 읽기',
               'feature': '특징점 비교', 'masked': '배경 제외 비교', 'matte': '투명 그림 비교', 'strict': '크기와 색이 똑같음',
               'learned': '찾은 모양', 'uia': '창 컨트롤', 'small': '작은 크기 탐색',
               'wide': '넓은 크기 탐색'}


class Cancelled(Exception):
    pass


def targets(project, scope, active_tab=0, selected=(), retry=()):
    """[(tab index, step)] of the image steps in the scope, in editor order."""
    selected, retry = set(selected), set(retry)
    out = []
    for index in range(tab_count(project)):
        if scope == 'tab' and index != active_tab:
            continue
        for s in core.walk(tab_steps(project, index)):
            if not s.get('image') or s['image'] not in project['images']:
                continue
            if scope == 'selected' and s['id'] not in selected:
                continue
            if scope == 'retry' and s['id'] not in retry:
                continue
            out.append((index, s))
    return out


def screen_files(folder):
    return sorted(os.path.join(folder, n) for n in os.listdir(folder)
                  if n.lower().endswith(SCREEN_FILES))


def outcome_of(result):
    if result.get('found'):
        return 'found'
    if result.get('status') in ('ambiguous', 'insufficient') or gate.text_held(result):
        return 'held'
    return 'missed'


def run(project, chosen, screens, *, progress=None, cancel=None, developer=False):
    """Search each chosen (tab, step) on each screen.

    screens: [(name, PIL image, kind)], kind 'desktop' (the screen read now:
    the step's area and monitors apply) or 'file' (a saved image: searched
    whole). progress(done, total) is called after each search; cancel() true
    stops between searches. Returns the result rows."""
    import diagnostics
    runners = {}
    rows = []
    total = len(chosen) * len(screens)
    done = 0

    def halt():
        if cancel and cancel():
            raise core.Halt()
    for screen_name, image, kind in screens:
        for index, s in chosen:
            if cancel and cancel():
                raise Cancelled()
            runner = runners.get(index)
            if runner is None:
                runner = runners[index] = core.Runner(tab_project(project, index), lambda *_: None,
                                                      output=lambda *_: None, validated=True)
            settings = dict(core.step(s['kind']), **s)
            started = time.perf_counter()
            try:
                if kind == 'desktop':
                    r = runner.probe(settings, shared_frame=image, budget=8, diagnostic=False,
                                     checkpoint=halt)
                else:
                    rect = [0, 0, image.width, image.height]
                    r = runner.probe_one(settings, exact_frame=(image, rect), budget=8,
                                         diagnostic=False, checkpoint=halt)
                    for other in ([] if r['found'] or r.get('status') == 'ambiguous'
                                  else s.get('alternates') or []):
                        if other in runner.templates:
                            alt = runner.probe_one(settings, other, exact_frame=(image, rect), budget=8,
                                                   diagnostic=False, checkpoint=halt)
                            if alt['found'] or alt.get('status') == 'ambiguous':
                                r = dict(alt, image=other)
                                break
                            if gate.text_held(alt) and not gate.text_held(r):
                                r = dict(alt, image=other)
            except core.Halt:
                raise Cancelled()
            except Exception as error:
                r = dict(found=False, status='error', reason=str(error)[:200], code='capture')
            ms = (time.perf_counter() - started) * 1000
            status = r.get('status', 'not_found')
            rows.append(dict(
                tab=index, tab_name=tab_name(project, index), step=s['id'], name=s.get('name') or s['image'],
                image=s['image'], screen=screen_name, outcome=outcome_of(r),
                result='보류 · 글자 확인 필요' if gate.text_held(r) else STATUS_TEXT.get(status, '못 찾음'),
                count=1 if r.get('found') else (2 if status == 'ambiguous' else 0),
                point=tuple(r['point']) if r.get('found') and r.get('point') else None,
                box=tuple(r['box']) if r.get('box') and status in ('found', 'ambiguous') else None,
                scale=round(r.get('scale') or 1, 2) if r.get('found') else None,
                ms=round(ms), method=METHOD_TEXT.get(r.get('method'), r.get('method') or '')
                if r.get('found') else '',
                # Reasons are for developers only (no codes in the normal UI).
                reason=(diagnostics.code_of(r) + ' · ' + str(r.get('reason', ''))) if developer else ''))
            done += 1
            if progress:
                progress(done, total)
    return rows


def summary(rows):
    found = [r for r in rows if r['outcome'] == 'found']
    times = sorted(r['ms'] for r in rows)
    p95 = times[min(len(times) - 1, round(.95 * (len(times) - 1)))] if times else None
    return dict(total=len(rows), found=len(found),
                missed=sum(r['outcome'] == 'missed' for r in rows),
                held=sum(r['outcome'] == 'held' for r in rows),
                mean_ms=round(statistics.mean(times)) if times else None, p95_ms=p95,
                total_ms=sum(times))


def retry_ids(rows):
    return {r['step'] for r in rows if r['outcome'] != 'found'}


COLUMNS = (('screen', '화면'), ('tab_name', '탭'), ('name', '이름'), ('result', '결과'),
           ('count', '찾은 개수'), ('point', '위치'), ('scale', '배율'), ('ms', '시간(ms)'),
           ('method', '방법'))


def save_csv(rows, path, developer=False):
    columns = COLUMNS + ((('reason', '사유'),) if developer else ())
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow([label for _, label in columns])
        for r in rows:
            writer.writerow(['' if r.get(key) is None else
                             (f'{r[key][0]}, {r[key][1]}' if key == 'point' else r[key])
                             for key, _ in columns])


def annotate(screen, rows, origin=(0, 0)):
    """The screen with a numbered box at each result: green found, orange held."""
    from PIL import ImageDraw
    im = screen.convert('RGB').copy()
    d = ImageDraw.Draw(im)
    width = max(2, im.width // 600)
    for n, r in enumerate(rows, 1):
        if not r.get('box'):
            continue
        x, y, w, h = r['box']
        x, y = x - origin[0], y - origin[1]
        color = '#16a34a' if r['outcome'] == 'found' else '#f59e0b'
        d.rectangle((x - 3, y - 3, x + w + 3, y + h + 3), outline=color, width=width)
        d.rectangle((x - 3, y - 22, x + 26, y - 3), fill=color)
        d.text((x + 1, y - 21), str(n), fill='white')
    return im
