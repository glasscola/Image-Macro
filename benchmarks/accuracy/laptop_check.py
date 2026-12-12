"""Real-screen check on the machine it runs on (built as an exe for the test laptop).

    laptop_check.exe <versions_dir> <out_dir> [samples]

<versions_dir> holds one folder per version (v59, v60, dev, ...) with the app's
src/*.py. The tool captures this desktop once, cuts samples from it and asks
each version to find them:
  same     - the sample as cut (same DPI)
  scaled   - the sample resized by 0.8 / 1.25 (registered on another DPI)
  covered  - the sample's place painted over with its border color (no target)
A found point counts as correct when it lands on the sample's place or on a
pixel-identical copy elsewhere. Nothing is clicked. Writes results.json and
summary.txt; screen pixels are kept only on this machine.
"""
import ctypes, importlib, inspect, json, os, statistics, sys, time
LIGHT = os.environ.get('LIGHT') == '1'

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
import numpy as np
from PIL import Image


def _bundle():
    """Never called: lists modules the versions' src imports so the exe build includes them."""
    import ctypes.wintypes, base64, uuid, contextvars, queue, concurrent.futures, asyncio, functools  # noqa
    import collections, copy, typing, pathlib, threading, contextlib, io, math, re, weakref, difflib  # noqa
    from PIL import ImageDraw, ImageFont, ImageGrab, ImageOps, ImageFilter, ImageChops  # noqa
    import cv2  # noqa


def load(src):
    for name in [m for m in list(sys.modules) if m.split('.')[0] in MODULES]:
        del sys.modules[name]
    sys.path.insert(0, src)
    try:
        return importlib.import_module('recognition'), importlib.import_module('recognition_features')
    finally:
        sys.path.remove(src)


MODULES = {'recognition', 'recognition_features', 'recognition_search', 'recognition_verify',
           'recognition_pose', 'recognition_outline', 'recognition_silhouette', 'recognition_multiscale',
           'recognition_text', 'text_ocr'}


def samples(frame, count, rng):
    a = np.asarray(frame)
    gray = a.mean(axis=2)
    picks, tries = [], 0
    sizes = [(120, 40), (90, 32), (160, 48), (40, 40), (28, 28), (200, 60), (64, 64)]
    while len(picks) < count and tries < count * 400:
        tries += 1
        w, h = sizes[len(picks) % len(sizes)]
        s = 2 if frame.width > 2600 else 1
        w, h = w * s, h * s
        x, y = rng.integers(0, frame.width - w), rng.integers(0, frame.height - h)
        block = gray[y:y+h, x:x+w]
        if block.std() < 25 or any(abs(x-px) < pw and abs(y-py) < ph for px, py, pw, ph in picks):
            continue
        picks.append((int(x), int(y), w, h))
    return picks


def copies(a, box):
    """Places pixel-identical to the sample (all count as correct)."""
    import cv2
    x, y, w, h = box
    t = a[y:y+h, x:x+w]
    r = cv2.matchTemplate(a, t, cv2.TM_SQDIFF_NORMED)
    ys, xs = np.where(r <= 1e-4)
    # FFT-based scores are approximate: confirm each copy pixel by pixel.
    return [(int(px), int(py), w, h) for px, py in zip(xs, ys)
            if np.array_equal(a[py:py+h, px:px+w], t)] or [box]


def main():
    versions_dir, out = sys.argv[1], sys.argv[2]
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    os.makedirs(out, exist_ok=True)
    rng = np.random.default_rng(7)
    newest = 'dev' if os.path.isdir(os.path.join(versions_dir, 'dev')) else sorted(os.listdir(versions_dir))[-1]
    sys.path.insert(0, os.path.join(versions_dir, newest, 'src'))
    import desktop
    frame = desktop.capture()
    ox, oy = desktop.bounds()[:2]
    displays = desktop.monitors()
    regions = [dict(rect=tuple(m['rect']), dpi=m['dpi'], device=m['device']) for m in displays]
    sys.path.pop(0)
    frame.save(os.path.join(out, 'screen.png'))
    a = np.asarray(frame)
    boxes = samples(frame, count, rng)
    cases = []
    for box in boxes:
        x, y, w, h = box
        crop = frame.crop((x, y, x+w, y+h))
        truth = copies(a, box)
        dpi = next((m['dpi'] for m in displays if m['rect'][0] <= x+ox < m['rect'][0]+m['rect'][2]
                    and m['rect'][1] <= y+oy < m['rect'][1]+m['rect'][3]), 96)
        cases.append(dict(kind='same', box=box, truth=truth, template=crop, frame=frame, dpi=dpi))
        for s in (.8, 1.25):
            t = crop.resize((round(w*s), round(h*s)), Image.Resampling.LANCZOS)
            cases.append(dict(kind=f'scaled{s}', box=box, truth=truth, template=t, frame=frame, dpi=dpi*s))
        border = np.median(np.concatenate([a[y, x:x+w], a[y+h-1, x:x+w], a[y:y+h, x], a[y:y+h, x+w-1]]), axis=0)
        covered = a.copy()
        covered[y:y+h, x:x+w] = border.astype(np.uint8)
        others = [b for b in truth if b[:2] != (x, y)]
        cases.append(dict(kind='covered', box=box, truth=others, template=crop,
                          frame=Image.fromarray(covered), dpi=dpi))
    results, lines = {}, []
    for version in sorted(os.listdir(versions_dir)):
        src = os.path.join(versions_dir, version, 'src')
        if not os.path.isdir(src):
            continue
        recognition, features = load(src)
        tally, times = {}, {}
        rows = []
        for c in cases:
            model = features.Model(c['template'])
            started = time.perf_counter()
            r = None
            for quick in (True, False):
                t0 = time.perf_counter()
                extra = {}
                if not quick and LIGHT and 'heavy' in inspect.signature(recognition.search_regions).parameters:
                    extra['heavy'] = False  # v61+: what the polling loop runs between heavy passes
                r = recognition.search_regions(c['frame'], model, regions, (ox, oy), (.8, .9, 1., 1.1, 1.2),
                                               c['dpi'], .9, (.5, .5), budget=8, quick=quick, fast=True, **extra)
                times.setdefault((c['kind'] != 'covered', quick), []).append((time.perf_counter()-t0)*1000)
                if r['status'] in ('found', 'ambiguous'):
                    break
            total = (time.perf_counter()-started)*1000
            if r['found']:
                px, py = r['point'][0]-ox, r['point'][1]-oy
                hit = any(bx <= px < bx+bw and by <= py < by+bh for bx, by, bw, bh in c['truth'])
                outcome = 'OK' if hit else ('FP' if c['kind'] == 'covered' else 'WRONG')
            elif r['status'] == 'ambiguous':
                outcome = 'OK' if len(c['truth']) > 1 else 'HOLD'
            else:
                outcome = 'OK' if c['kind'] == 'covered' and not c['truth'] else 'MISS'
            tally.setdefault(c['kind'], {}).setdefault(outcome, 0)
            tally[c['kind']][outcome] += 1
            rows.append(dict(kind=c['kind'], box=c['box'], status=r['status'], outcome=outcome, ms=round(total, 1)))
        med = {f"{'target' if k[0] else 'no-target'}/{'quick' if k[1] else 'full'}": round(statistics.median(v), 1)
               for k, v in times.items()}
        ok = sum(t.get('OK', 0) for t in tally.values())
        results[version] = dict(tally=tally, median_ms=med, rows=rows)
        lines.append(f"{version}: correct {ok}/{len(cases)} ({ok/len(cases):.1%}) | "
                     f"WRONG {sum(t.get('WRONG',0) for t in tally.values())} | FP {sum(t.get('FP',0) for t in tally.values())} | "
                     + ' | '.join(f"{k} {v.get('OK',0)}/{sum(v.values())}" for k, v in sorted(tally.items())))
        lines.append('   ms: ' + ', '.join(f'{k} {v}' for k, v in sorted(med.items())))
    lines.insert(0, f"screen {frame.size} monitors {[(m['rect'], m['dpi']) for m in displays]} cases {len(cases)}")
    json.dump(results, open(os.path.join(out, 'results.json'), 'w'), indent=1)
    open(os.path.join(out, 'summary.txt'), 'w', encoding='utf-8').write('\n'.join(lines))
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
