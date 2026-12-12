"""v62 checks on the machine it runs on (built as an exe for the test laptop).

    laptop_v62.exe <src_dir> <out_dir>

<src_dir> is the app's src folder. Nothing is clicked. Three parts:
  scope    - waiting search on the whole screen vs. a drawn boundary
             (a quarter of the screen) and a 800x600 (logical) boundary;
             a target pasted inside each must still be found.
  changed  - a waiting screen where only a clock-sized patch changes:
             whole-area search every time (v61) vs. changed-area search (v62);
             then samples cut from this screen appear (their place was
             painted over before): both ways must give the same outcome.
  controls - Notepad, Calculator, Paint and an Explorer window are opened;
             every visible, named, clickable control is registered as a
             target (described at its centre) and looked up again: found at
             the same place / not usable / wrong place, and the time taken.
Writes results.json and summary.txt; screen pixels stay on this machine.
"""
import ctypes, json, os, statistics, subprocess, sys, threading, time
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _bundle():
    """Never called: modules the app's src imports, so the exe build includes them."""
    import ctypes.wintypes, base64, uuid, contextvars, queue, concurrent.futures, asyncio, functools  # noqa
    import collections, copy, typing, pathlib, threading, contextlib, io, math, re, weakref, difflib  # noqa
    from PIL import ImageDraw, ImageFont, ImageGrab, ImageOps, ImageFilter, ImageChops  # noqa
    import cv2  # noqa
    import comtypes, comtypes.client  # noqa
    from comtypes.gen import UIAutomationClient  # noqa


def target_button(scale):
    w, h = round(110 * scale), round(36 * scale)
    image = Image.new('RGB', (w, h), (23, 140, 96))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, w - 1, h - 1), outline=(10, 60, 40), width=max(1, round(2 * scale)))
    font = ImageFont.truetype('malgunbd.ttf', round(15 * scale))
    draw.text((round(12 * scale), round(7 * scale)), 'Reward 77', fill=(255, 240, 120), font=font)
    return image


def median_ms(fn, runs):
    times = []
    for _ in range(runs):
        t = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(times), 1)


def main():
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, src)
    import core, desktop, dirty_tiles, ui_target
    from recognition import search_regions
    from recognition_features import Model
    report, lines = {}, []
    frame = desktop.capture()
    ox, oy, W, H = desktop.bounds()
    displays = desktop.monitors()
    regions = [dict(rect=tuple(m['rect']), dpi=m['dpi'], device=m['device']) for m in displays]
    dpi = displays[0]['dpi']
    scale = dpi / 96
    lines.append(f'screen {frame.size} dpi {dpi}')
    model = Model(target_button(scale))
    scales = (.8, .9, 1., 1.1, 1.2)

    def search(fr, regs, quick, heavy=False):
        return search_regions(fr, model, regs, (ox, oy), scales, dpi, .9, (.5, .5),
                              budget=1, quick=quick, fast=True, heavy=heavy)

    # --- scope -----------------------------------------------------------
    scope = {}
    quarter = (ox, oy, W // 2, H // 2)
    small = (ox + 100, oy + 100, round(800 * scale), round(600 * scale))
    for name, rect in (('whole screen', None), ('quarter', quarter), ('800x600', small)):
        if rect is None:
            fr, regs = frame, regions
        else:
            x, y, w, h = rect
            fr = frame.crop((x - ox, y - oy, x - ox + w, y - oy + h))
            regs = [dict(rect=rect, dpi=dpi, device='scope')]
        origin = (ox, oy) if rect is None else rect[:2]

        def run(quick, fr=fr, regs=regs, origin=origin):
            return search_regions(fr, model, regs, origin, scales, dpi, .9, (.5, .5),
                                  budget=1, quick=quick, fast=True, heavy=False)
        quick_ms = median_ms(lambda: run(True), 5)
        light_ms = median_ms(lambda: run(False), 3)
        shown = fr.copy()
        px, py = shown.width // 2, shown.height // 2
        shown.paste(target_button(scale), (px, py))
        hit = None
        for quick in (True, False):
            hit = search_regions(shown, model, regs, origin, scales, dpi, .9, (.5, .5),
                                 budget=1, quick=quick, fast=True, heavy=False)
            if hit['found']:
                break
        good = bool(hit['found'] and abs(hit['point'][0] - origin[0] - px - model.width / 2) <= 4)
        scope[name] = dict(quick_ms=quick_ms, light_ms=light_ms, target_found=good,
                           pixels=fr.width * fr.height)
        lines.append(f'scope {name:12} quick {quick_ms} ms | light {light_ms} ms | target found {good}')
    report['scope'] = scope

    # --- changed area ----------------------------------------------------
    changed = {}
    rng = np.random.default_rng(3)
    step = dict(scales=list(scales), threshold=.9, offset=[.5, .5])

    def holder():
        h = type('Holder', (), {})()
        h.probe_cache = threading.local()
        return h
    clock = (W - round(160 * scale), H - round(40 * scale), round(70 * scale), round(18 * scale))
    for mode in ('v61 whole area', 'v62 changed area'):
        core.DIRTY_TILES = mode.startswith('v62')
        for quick in (True, False):
            h = holder()
            opts = dict(budget=1, quick=quick, fast=True, color=True, heavy=False)
            core.Runner.search_changed(h, frame, model, regions, (ox, oy), step, dpi, 'k', None, opts)
            times = []
            for i in range(8):
                fr = frame.copy()
                x, y, w, hh = clock
                ImageDraw.Draw(fr).rectangle((x, y, x + w, y + hh), fill=tuple(int(v) for v in rng.integers(0, 255, 3)))
                t = time.perf_counter()
                core.Runner.search_changed(h, fr, model, regions, (ox, oy), step, dpi, 'k', None, opts)
                times.append((time.perf_counter() - t) * 1000)
            ms = round(statistics.median(times), 1)
            changed[f'{mode} {"quick" if quick else "light"}'] = ms
            lines.append(f'waiting, clock changes | {mode:16} | {"quick" if quick else "light"} {ms} ms')
            still = []
            for i in range(5):
                fr = frame.copy()  # a new capture of an unchanged screen
                t = time.perf_counter()
                core.Runner.search_changed(h, fr, model, regions, (ox, oy), step, dpi, 'k', None, opts)
                still.append((time.perf_counter() - t) * 1000)
            ms = round(statistics.median(still), 1)
            changed[f'{mode} {"quick" if quick else "light"} unchanged'] = ms
            lines.append(f'waiting, nothing changes | {mode:16} | {"quick" if quick else "light"} {ms} ms')
    # Equivalence on samples cut from this screen.
    a = np.asarray(frame)
    gray = a.mean(axis=2)
    boxes = []
    sizes = [(120, 40), (90, 32), (160, 48), (40, 40), (200, 60), (64, 64)]
    while len(boxes) < 18:
        w, hh = sizes[len(boxes) % len(sizes)]
        w, hh = round(w * scale / 2) * 2, round(hh * scale / 2) * 2
        x, y = int(rng.integers(0, W - w)), int(rng.integers(0, H - hh))
        if gray[y:y + hh, x:x + w].std() >= 25:
            boxes.append((x, y, w, hh))
    same = differ = 0
    outcomes = []
    for x, y, w, hh in boxes:
        sample = Model(frame.crop((x, y, x + w, y + hh)))
        border = np.median(np.concatenate([a[y, x:x + w], a[y + hh - 1, x:x + w]]), axis=0)
        before = a.copy()
        before[y:y + hh, x:x + w] = border.astype(np.uint8)
        before = Image.fromarray(before)
        result = {}
        for mode in (False, True):
            core.DIRTY_TILES = mode
            h = holder()
            final = None
            for quick in (True, False):
                opts = dict(budget=1, quick=quick, fast=True, color=True, heavy=True)
                core.Runner.search_changed(h, before, sample, regions, (ox, oy), step, dpi, ('k', quick), None, opts)
                final = core.Runner.search_changed(h, frame, sample, regions, (ox, oy), step, dpi, ('k', quick), None, opts)
                if final['status'] in ('found', 'ambiguous'):
                    break
            result[mode] = (final['status'], tuple(final['point']) if final['point'] else None)
        outcomes.append(dict(box=[x, y, w, hh], v61=result[False], v62=result[True]))
        if result[False] == result[True]:
            same += 1
        else:
            differ += 1
    changed['samples same outcome'] = same
    changed['samples different outcome'] = differ
    changed['samples'] = outcomes
    lines.append(f'target appears: same outcome as whole-area search {same}/{same + differ}')
    report['changed'] = changed

    # --- controls ----------------------------------------------------------
    import window_scope
    controls = {}
    launch = {'메모장': (['notepad.exe'], 'notepad.exe'),
              '계산기': (['calc.exe'], 'calculatorapp.exe'),
              '그림판': (['mspaint.exe'], 'mspaint.exe'),
              '파일 탐색기': (['explorer.exe', os.path.expanduser('~')], 'explorer.exe')}
    uia, U = ui_target._api()
    clickable = list(ui_target.CLICKABLE)
    for app, (command, exe) in launch.items():
        before = {h for h, _ in window_scope._windows()}
        try:
            subprocess.Popen(command)
        except OSError as error:
            controls[app] = dict(error=str(error))
            continue
        hwnd = None
        for _ in range(40):
            time.sleep(.25)
            for h, rect in window_scope._windows():
                spec = window_scope.describe(h)
                if h not in before and (spec['exe'] == exe or (exe == 'calculatorapp.exe' and '계산기' in spec['title'])):
                    hwnd = h
                    break
            if hwnd:
                break
        if not hwnd:
            controls[app] = dict(error='window not found')
            continue
        time.sleep(1.5)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        time.sleep(.5)
        root = uia.ElementFromHandle(hwnd)
        condition = uia.CreateFalseCondition()
        for kind in clickable:
            condition = uia.CreateOrCondition(condition, uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, kind))
        found = root.FindAll(U.TreeScope_Descendants, condition)
        tally = dict(total=0, registered=0, found_same=0, wrong=0, lost=0)
        first, cached = [], []
        for i in range(min(found.Length, 60)):
            element = found.GetElement(i)
            try:
                x, y, w, hh = ui_target._rect(element)
                if w < 6 or hh < 6 or element.CurrentIsOffscreen:
                    continue
            except Exception:
                continue
            tally['total'] += 1
            box = (x + 2, y + 2, w - 4, hh - 4)
            spec = ui_target.describe(x + w / 2, y + hh / 2, box, hwnd)
            if not spec:
                continue
            tally['registered'] += 1
            finder = ui_target.Finder()
            t = time.perf_counter()
            got = finder.find('s', spec, hwnd)
            first.append((time.perf_counter() - t) * 1000)
            t = time.perf_counter()
            finder.find('s', spec, hwnd)
            cached.append((time.perf_counter() - t) * 1000)
            if got is None:
                tally['lost'] += 1
            elif max(abs(p - q) for p, q in zip(got, box)) <= 2:
                tally['found_same'] += 1
            else:
                tally['wrong'] += 1
        tally['first_ms'] = round(statistics.median(first), 1) if first else None
        tally['cached_ms'] = round(statistics.median(cached), 1) if cached else None
        controls[app] = tally
        lines.append(f"controls {app}: visible {tally['total']} | usable {tally['registered']} | "
                     f"found same place {tally['found_same']} | wrong {tally['wrong']} | lost {tally['lost']} | "
                     f"first {tally['first_ms']} ms | after {tally['cached_ms']} ms")
        try:
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        except Exception:
            pass
    report['controls'] = controls

    # --- end to end: a project step found through the real runner ----------
    e2e = {}
    try:
        before = {h for h, _ in window_scope._windows()}
        subprocess.Popen(['notepad.exe'])
        hwnd = None
        for _ in range(40):
            time.sleep(.25)
            hwnd = next((h for h, _ in window_scope._windows()
                         if h not in before and window_scope.describe(h)['exe'] == 'notepad.exe'), None)
            if hwnd:
                break
        time.sleep(1.5)
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)
        user32.SetWindowPos(hwnd, 0, ox + 200, oy + 150, round(900 * scale), round(600 * scale), 0x0040)
        user32.SetForegroundWindow(hwnd)
        time.sleep(.8)
        root = uia.ElementFromHandle(hwnd)
        buttons = root.FindAll(U.TreeScope_Descendants, uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, 50011))
        element = buttons.GetElement(0)
        x, y, w, hh = ui_target._rect(element)
        box = (x + 2, y + 2, w - 4, hh - 4)
        spec = ui_target.describe(x + w / 2, y + hh / 2, box, hwnd)
        shot = desktop.capture(box)
        p = core.project()
        p['images']['t'] = dict(name='t', data=core.encode_image(shot), dpi=dpi)
        st = core.step('image')
        st.update(image='t', window=window_scope.describe(hwnd), uia=spec)
        p['steps'] = [st]
        runner = core.Runner(core.validate(p), lambda *a: None, output=lambda *a: None)
        step_ = runner.p['steps'][0]

        def probe():
            t = time.perf_counter()
            r = runner.probe(step_)
            return r, round((time.perf_counter() - t) * 1000, 1)
        r1, t1 = probe()
        user32.SetWindowPos(hwnd, 0, ox + 200 + round(150 * scale), oy + 150 + round(90 * scale), 0, 0, 0x0001 | 0x0040)
        time.sleep(.8)
        r2, t2 = probe()
        expected = ui_target._rect(element)
        moved_ok = bool(r2['found'] and abs(r2['box'][0] - expected[0] - 2) <= 2 and abs(r2['box'][1] - expected[1] - 2) <= 2)
        user32.ShowWindow(hwnd, 6)  # minimize: nothing to click
        time.sleep(.8)
        r3, t3 = probe()
        e2e = dict(registered=bool(spec), name=spec and spec.get('name'), first=r1.get('method'), first_ms=t1,
                   moved_found=moved_ok, moved_method=r2.get('method'), moved_ms=t2,
                   minimized_found=bool(r3['found']), minimized_ms=t3)
        lines.append(f"runner: control '{e2e['name']}' registered {e2e['registered']} | found by {r1.get('method')} {t1} ms | "
                     f"window moved -> found at new place {moved_ok} ({r2.get('method')}, {t2} ms) | "
                     f"minimized -> found {e2e['minimized_found']} ({t3} ms)")
        user32.PostMessageW(hwnd, 0x0010, 0, 0)
    except Exception as error:
        e2e = dict(error=repr(error))
        lines.append(f'runner: error {error!r}')
    report['runner'] = e2e
    json.dump(report, open(os.path.join(out, 'results_v62.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(os.path.join(out, 'summary_v62.txt'), 'w', encoding='utf-8').write('\n'.join(lines))
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
