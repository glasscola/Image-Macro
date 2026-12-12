"""v63 checks on the machine it runs on (built as an exe for the test laptop).

    laptop_v63.exe <src_dir> <app_exe> <out_dir> [sections]

<src_dir> is the app's src folder, <app_exe> the built "Image Macro.exe".
Sections (default: all):
  tests     - every unit test of src, run here
  app       - the real app: a second start only brings the first forward; a project
              with an "on open" schedule runs by itself; closing with the
              tray option hides the window and a second start shows it
  hotkey    - F9 starts and F10 stops a run (the editor's own listener)
  hang      - a frozen window: control lookups give up quickly
  memory    - remembered screens stay under the cap at this screen size
  saver     - CPU used while waiting on a still screen, saver off / on
  appear    - time from a target appearing (after 8 s of still screen) to
              being found, saver off / on
  web       - buttons and links of a local page in Edge (look-alike rows)
  admin     - a Notepad started as administrator (task IM_elevated_notepad)
  display   - the resolution changes while a step waits (restored after)
  dirty     - cost of our own changed-area comparison at this screen size
Writes results_v63.json and summary_v63.txt. Isolated settings and logs: the
app runs with IMAGEMACRO_SETTINGS_DIR and LOCALAPPDATA in <out_dir>.
"""
import ctypes, json, os, statistics, subprocess, sys, tempfile, threading, time
from ctypes import wintypes as win
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
import numpy as np
from PIL import Image, ImageDraw, ImageFont

user32 = ctypes.windll.user32


def _bundle():
    """Never called: modules the app's src and tests import, so the exe build includes them."""
    import ctypes.wintypes, base64, uuid, contextvars, queue, concurrent.futures, asyncio, functools  # noqa
    import collections, copy, typing, pathlib, threading, contextlib, io, math, re, weakref, difflib  # noqa
    import unittest, unittest.mock, tempfile, logging, logging.handlers, shutil, datetime  # noqa
    import tkinter, tkinter.ttk, tkinter.filedialog, tkinter.messagebox, tkinter.simpledialog  # noqa
    import urllib.request, webbrowser, json, statistics  # noqa
    from PIL import ImageDraw, ImageFont, ImageGrab, ImageOps, ImageFilter, ImageChops, ImageTk  # noqa
    import cv2  # noqa
    import comtypes, comtypes.client  # noqa
    from comtypes.gen import UIAutomationClient  # noqa
    import pynput, pynput.keyboard, pynput.mouse  # noqa
    import pystray  # noqa


def target_button(scale, text='Reward 77'):
    w, h = round(110 * scale), round(36 * scale)
    image = Image.new('RGB', (w, h), (23, 140, 96))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, w - 1, h - 1), outline=(10, 60, 40), width=max(1, round(2 * scale)))
    font = ImageFont.truetype('malgunbd.ttf', round(15 * scale))
    draw.text((round(12 * scale), round(7 * scale)), text, fill=(255, 240, 120), font=font)
    return image


def show_window(path, x, y, delay, seconds, title='V63Target'):
    """--show mode: a borderless window with the picture at x,y after delay."""
    import tkinter as tk
    from PIL import ImageTk
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes('-topmost', True)
    picture = Image.open(path)
    root.geometry(f'{picture.width}x{picture.height}+{x}+{y}')
    root.title(title)
    photo = ImageTk.PhotoImage(picture)
    label = tk.Label(root, image=photo, bd=0)
    root.withdraw()
    root.after(int(delay * 1000), lambda: (root.deiconify(), label.pack()))
    root.after(int((delay + seconds) * 1000), root.destroy)
    root.mainloop()


def hang_window():
    import tkinter as tk
    root = tk.Tk()
    root.title('HungTarget')
    tk.Button(root, text='Hello').pack()
    root.update()
    time.sleep(25)


def processes(name):
    out = subprocess.run(['tasklist', '/fi', f'imagename eq {name}', '/fo', 'csv', '/nh'],
                         capture_output=True, text=True, encoding='mbcs', errors='replace').stdout
    return [line for line in out.splitlines() if line.lower().startswith(f'"{name.lower()}"')]


def app_windows():
    found = []
    proc = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)

    def visit(hwnd, _):
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        kind = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, kind, 64)
        if title.value.startswith('Image Macro') and kind.value == 'TkTopLevel':
            found.append((hwnd, bool(user32.IsWindowVisible(hwnd)), bool(user32.IsIconic(hwnd))))
        return True
    user32.EnumWindows(proc(visit), 0)
    return found


def press_key(vk):
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(.05)
    user32.keybd_event(vk, 0, 2, 0)


def wait_for(fn, seconds, step=.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(step)
    return fn()


def kill_app(exe_name):
    subprocess.run(['taskkill', '/f', '/im', exe_name], capture_output=True)
    time.sleep(1.0)


def section_tests(src, lines):
    import unittest
    names = sorted(f[:-3] for f in os.listdir(src) if f.startswith('test_') and f.endswith('.py'))
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(stream=open(os.devnull, 'w'), verbosity=0).run(suite)
    failed = [str(t[0]) for t in result.failures + result.errors]
    lines.append(f'tests: ran {result.testsRun} | failed {len(failed)} {failed}')
    return dict(ran=result.testsRun, failed=failed)


def section_app(src, app_exe, out, lines):
    import core
    exe_name = os.path.basename(app_exe)
    home = os.path.join(out, 'apphome')
    os.makedirs(home, exist_ok=True)
    env = dict(os.environ, IMAGEMACRO_SETTINGS_DIR=home, LOCALAPPDATA=home)
    settings_file = os.path.join(home, 'settings.json')
    runs = os.path.join(home, 'ImageMacro', 'logs', 'runs')
    result = {}
    kill_app(exe_name)

    def write_settings(**values):
        data = dict(update_check=False)
        data.update(values)
        json.dump(data, open(settings_file, 'w', encoding='utf-8'))

    def project(path, schedules=()):
        p = core.project()
        a, b, d = core.step('value_set'), core.step('value_set'), core.step('delay')
        b['amount'] = 41
        d['seconds'] = .3
        p['steps'] = [a, b, d]
        if schedules:
            p['schedules'] = list(schedules)
        core.save(p, path)

    def records():
        return sorted(os.listdir(runs)) if os.path.isdir(runs) else []

    # 1. two starts
    write_settings()
    plain = os.path.join(home, 'plain.imacro.json')
    project(plain)
    subprocess.Popen([app_exe, plain], env=env)
    shown = wait_for(lambda: [w for w in app_windows() if w[1]], 25)
    started = time.monotonic()
    second = subprocess.Popen([app_exe], env=env)
    try:
        second.wait(15)
        second_exit = round(time.monotonic() - started, 2)
    except subprocess.TimeoutExpired:
        second_exit = None
    time.sleep(1)
    result['two_starts'] = dict(first_window=bool(shown), second_exited_s=second_exit,
                                processes=len(processes(exe_name)), windows=len(app_windows()))
    lines.append(f"app: second start exits {second_exit} s | processes {result['two_starts']['processes']} | "
                 f"windows {result['two_starts']['windows']}")

    kill_app(exe_name)

    # 3. schedule "on open"
    scheduled = os.path.join(home, 'scheduled.imacro.json')
    project(scheduled, [dict(kind='open', enabled=True)])
    before = records()
    t = time.monotonic()
    subprocess.Popen([app_exe, scheduled], env=env)
    new = wait_for(lambda: [r for r in records() if r not in before], 30)
    result['schedule_open'] = dict(ran=bool(new), seconds=round(time.monotonic() - t, 2) if new else None)
    lines.append(f"app: schedule on open -> ran {bool(new)} ({result['schedule_open']['seconds']} s after start)")
    kill_app(exe_name)

    # 4. tray: close hides, second start shows
    write_settings(tray_on_close=True)
    subprocess.Popen([app_exe, plain], env=env)
    shown = wait_for(lambda: [w for w in app_windows() if w[1]], 25)
    hidden = alive = restored = False
    if shown:
        time.sleep(1.5)
        user32.PostMessageW(shown[0][0], 0x0010, 0, 0)  # WM_CLOSE
        hidden = bool(wait_for(lambda: not any(w[1] for w in app_windows()), 8))
        alive = bool(processes(exe_name))
        subprocess.Popen([app_exe], env=env).wait(15)
        restored = bool(wait_for(lambda: any(w[1] for w in app_windows()), 8))
    errors = os.path.join(home, 'ImageMacro', 'logs', 'error.log')
    error_text = open(errors, encoding='utf-8').read() if os.path.exists(errors) else ''
    result['tray'] = dict(hidden_on_close=hidden, still_running=alive, shown_by_second_start=restored,
                          tray_error='알림 영역' in error_text)
    lines.append(f"app: tray close -> hidden {hidden} | running {alive} | second start shows {restored} | "
                 f"tray errors {'알림 영역' in error_text}")
    kill_app(exe_name)
    result['error_log_lines'] = len(error_text.splitlines())
    return result


def section_hang(lines):
    import ui_target, window_scope
    p = subprocess.Popen([sys.executable, '--hang'] if getattr(sys, 'frozen', False)
                         else [sys.executable, __file__, '--hang'])
    time.sleep(3)
    hwnd = next((h for h, _ in window_scope._windows() if 'HungTarget' in window_scope.describe(h)['title']), None)
    finder = ui_target.Finder()
    spec = dict(type=50000, name='Hello', aid='', frac=[0, 0, 1, 1])
    times = []
    for _ in range(4):
        t = time.perf_counter()
        finder.find('s', spec, hwnd)
        times.append(round((time.perf_counter() - t) * 1000))
        time.sleep(.5)
    t = time.perf_counter()
    ui_target.describe(100, 100, (90, 90, 20, 20), hwnd)
    describe_ms = round((time.perf_counter() - t) * 1000)
    p.kill()
    lines.append(f'hang: lookups {times} ms | describe {describe_ms} ms (window found {bool(hwnd)})')
    return dict(window=bool(hwnd), lookups_ms=times, describe_ms=describe_ms)


def section_memory(lines):
    import core, desktop
    from recognition_features import Model
    frame = desktop.capture()
    holder = core.Runner(core.project(), lambda *a: None, output=lambda *a: None)
    model = Model(target_button(desktop.monitors()[0]['dpi'] / 96))
    regions = [dict(rect=(0, 0, frame.width, frame.height), dpi=96, device='m')]
    s = dict(id='m', scales=[1.], threshold=.9, offset=[.5, .5])
    arr = np.asarray(frame)
    for index in range(12):
        changed = arr.copy()
        changed[:8, :8] = index * 20
        holder.search_changed(Image.fromarray(changed), model, regions, (0, 0), s, 96, f'k{index}', None,
                              dict(budget=1, quick=True, fast=True, color=True, heavy=False))
    store = holder.probe_cache.dirty
    total = sum({id(v[0]): v[0].nbytes for v in store.values()}.values())
    one = arr.nbytes
    lines.append(f'memory: one screen {one / 1e6:.1f} MB | 12 areas searched -> kept {len(store)} = '
                 f'{total / 1e6:.1f} MB (cap {core.DIRTY_BYTES / 1e6:.0f} MB)')
    return dict(screen_mb=round(one / 1e6, 1), kept=len(store), kept_mb=round(total / 1e6, 1),
                cap_mb=round(core.DIRTY_BYTES / 1e6))


def wait_runner(project, seconds, configure=None):
    """Run one waiting step (absent picture) for a while; CPU seconds used."""
    import core
    runner = core.Runner(core.validate(project), lambda *a: None, output=lambda *a: None)
    if configure:
        configure(runner)
    thread = threading.Thread(target=runner.run, daemon=True)
    cpu = time.process_time()
    thread.start()
    time.sleep(seconds)
    used = time.process_time() - cpu
    runner.cancel.set()
    thread.join(5)
    return used


def section_saver(lines):
    import core, desktop
    dpi = desktop.monitors()[0]['dpi']
    p = core.project()
    p['images']['t'] = dict(name='t', data=core.encode_image(target_button(dpi / 96, 'Absent 12')), dpi=dpi)
    st = core.step('wait')
    st.update(image='t', wait_forever=True)
    p['steps'] = [st]
    result = {}
    for mode in (False, True):
        core.SAVER = mode
        used = wait_runner(json.loads(json.dumps(p)), 20)
        result['on' if mode else 'off'] = round(used / 20 * 100, 1)
    core.SAVER = True
    lines.append(f"saver: CPU while waiting on a still screen (% of one core) off {result['off']} | on {result['on']}")
    return result


def section_appear(lines, out):
    import core, desktop
    from PIL import ImageFilter
    ox, oy, W, H = desktop.bounds()
    dpi = desktop.monitors()[0]['dpi']
    scale = dpi / 96
    variants = {'plain': target_button(scale),
                'blurred': target_button(scale).filter(ImageFilter.GaussianBlur(2)),
                'other font': None}
    other = Image.new('RGB', variants['plain'].size, (23, 140, 96))
    d = ImageDraw.Draw(other)
    d.rectangle((0, 0, other.width - 1, other.height - 1), outline=(10, 60, 40), width=max(1, round(2 * scale)))
    d.text((round(10 * scale), round(8 * scale)), 'Reward 77', fill=(255, 240, 120),
           font=ImageFont.truetype('arial.ttf', round(15 * scale)))
    variants['other font'] = other
    result = {}
    for name, picture in variants.items():
        path = os.path.join(out, f'appear_{name.replace(" ", "_")}.png')
        picture.save(path)
        for mode in (False, True):
            core.SAVER = mode
            times = []
            for trial in range(3):
                p = core.project()
                p['images']['t'] = dict(name='t', data=core.encode_image(target_button(scale)), dpi=dpi)
                st = core.step('wait')
                st.update(image='t', wait_forever=True)
                p['steps'] = [st]
                runner = core.Runner(core.validate(p), lambda *a: None, output=lambda *a: None)
                x, y = ox + W // 3 + trial * 40, oy + H // 3
                args = ['--show', path, str(x), str(y), '8', '12']
                shower = subprocess.Popen([sys.executable, *args] if getattr(sys, 'frozen', False)
                                          else [sys.executable, __file__, *args])
                started = time.monotonic()
                done = threading.Event()
                thread = threading.Thread(target=lambda: (runner.run(), done.set()), daemon=True)
                thread.start()
                done.wait(20)
                took = time.monotonic() - started - 8
                runner.cancel.set()
                thread.join(3)
                shower.kill()
                found = runner.results.get(st['id'])
                times.append(round(took * 1000) if found and found[1]['found'] else None)
                time.sleep(1)
            result[f'{name} {"on" if mode else "off"}'] = times
        lines.append(f"appear {name}: found after (ms) off {result[name + ' off']} | on {result[name + ' on']}")
    core.SAVER = True
    return result


def section_hotkey(lines, out):
    """F9 / F10 through the editor's own hotkey listener. Windows-injected keys
    are ignored by design (a macro's keystrokes must not trigger them), so the
    listener is handed a physical-key event."""
    import core, app
    from pynput.keyboard import Key
    home = tempfile.mkdtemp(prefix='v63hk')
    os.environ['IMAGEMACRO_SETTINGS_DIR'] = home
    os.environ['LOCALAPPDATA'] = home
    json.dump(dict(update_check=False), open(os.path.join(home, 'settings.json'), 'w'))
    p = core.project()
    a, b, d = core.step('value_set'), core.step('value_set'), core.step('delay')
    b['amount'] = 41
    d['seconds'] = 30
    p['steps'] = [a, b, d]
    path = os.path.join(home, 'hk.imacro.json')
    core.save(p, path)
    w = app.App(path)
    seen = {}

    def press(key):
        w.hotkeys._on_press(key, False)
        w.hotkeys._on_release(key, False)

    def start():
        seen['t0'] = time.monotonic()
        press(Key.f9)
        w.after(1500, check_running)

    def check_running():
        seen['running'] = w.runner is not None
        seen['stop_t'] = time.monotonic()
        press(Key.f10)
        w.after(2500, finish)

    def finish():
        seen['stopped'] = w.runner is None
        seen['status'] = w.run_status
        w.quit()
    w.after(2000, start)
    w.after(20000, w.quit)
    w.mainloop()
    runs = os.path.join(home, 'ImageMacro', 'logs', 'runs')
    files = sorted(os.listdir(runs)) if os.path.isdir(runs) else []
    text = open(os.path.join(runs, files[-1]), encoding='utf-8').read() if files else ''
    w.dirty = False
    w.quitting = True
    try:
        w.close()
    except Exception:
        pass
    result = dict(running_after_f9=seen.get('running'), stopped_after_f10=seen.get('stopped'),
                  status=seen.get('status'), record=bool(files), values='횟수 = 42' in text)
    lines.append(f"hotkey: F9 -> running {result['running_after_f9']} | F10 -> stopped {result['stopped_after_f10']} "
                 f"({result['status']}) | run record {result['record']} | '횟수 = 42' {result['values']}")
    return result


PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><title>V63 Page</title>
<body style="font:16px sans-serif;margin:30px">
<h3>목록</h3>
<table>
<tr><td>사과</td><td><button>수정</button></td><td><button>삭제</button></td></tr>
<tr><td>배</td><td><button>수정</button></td><td><button>삭제</button></td></tr>
<tr><td>포도</td><td><button>수정</button></td><td><button>삭제</button></td></tr>
</table>
<p><button>저장하기</button> <button>취소</button> <a href="#a">도움말 보기</a> <a href="#b">설정 열기</a></p>
</body></html>"""


def section_web(lines, out):
    import ui_target, window_scope
    page = os.path.join(out, 'v63_page.html')
    open(page, 'w', encoding='utf-8').write(PAGE)
    edge = next((p for p in (r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                             r'C:\Program Files\Microsoft\Edge\Application\msedge.exe') if os.path.exists(p)), None)
    if not edge:
        lines.append('web: Edge not found')
        return dict(error='no edge')
    profile = tempfile.mkdtemp(prefix='v63edge')
    proc = subprocess.Popen([edge, f'--user-data-dir={profile}', '--no-first-run', '--new-window',
                             '--force-renderer-accessibility', 'file:///' + page.replace('\\', '/')])
    hwnd = wait_for(lambda: next((h for h, _ in window_scope._windows()
                                  if 'V63 Page' in window_scope.describe(h)['title']), None), 30)
    result = dict(window=bool(hwnd))
    if not hwnd:
        lines.append('web: page window not found')
        proc.kill()
        return result
    user32.ShowWindow(hwnd, 3)
    user32.SetForegroundWindow(hwnd)
    time.sleep(3)
    uia, U = ui_target._api()
    page_root = ui_target._root(hwnd, dict(web=True))
    condition = uia.CreateOrCondition(uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, 50000),
                                      uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, 50005))
    found = page_root.FindAll(U.TreeScope_Descendants, condition)
    rows = []
    for i in range(found.Length):
        element = found.GetElement(i)
        x, y, w, h = ui_target._rect(element)
        if w < 6 or h < 6 or element.CurrentIsOffscreen:
            continue
        box = (x + 2, y + 2, w - 4, h - 4)

        def idle():
            end = time.monotonic() + 5
            while ui_target._busy.is_set() and time.monotonic() < end:
                time.sleep(.02)
        idle()
        spec = ui_target.describe(x + w / 2, y + h / 2, box, hwnd)
        entry = dict(name=element.CurrentName, registered=bool(spec), web=bool(spec and spec.get('web')),
                     look_alike=bool(spec and 'index' in spec))
        if spec:
            for label, use in (('page', spec), ('whole browser', {k: v for k, v in spec.items() if k != 'web'})):
                finder = ui_target.Finder()
                times, got = [], None
                for attempt in range(3):          # first lookup, then the kept element
                    idle()
                    t = time.perf_counter()
                    got = finder.find('s', use, hwnd)
                    times.append(round((time.perf_counter() - t) * 1000, 1))
                entry.setdefault('ms', {})[label] = times
                if label == 'page':
                    entry['same_place'] = bool(got and max(abs(p - q) for p, q in zip(got, box)) <= 2)
                    entry['box'], entry['got'] = list(box), list(got) if got else None
        rows.append(entry)
    proc.kill()
    subprocess.run(['taskkill', '/f', '/im', 'msedge.exe', '/fi', 'windowtitle eq V63*'], capture_output=True)
    result['controls'] = rows
    registered = [r for r in rows if r['registered']]
    same = sum(r.get('same_place', False) for r in registered)
    look = sum(r['look_alike'] for r in registered)
    def med(label, i):
        values = [r['ms'][label][i] for r in registered]
        return round(statistics.median(values), 1) if values else None
    lines.append(f"web: buttons/links {len(rows)} | usable {len(registered)} (look-alike rows {look}) | "
                 f"found same place {same} | page lookup first {med('page', 0)} ms, again {med('page', 2)} ms | "
                 f"whole browser first {med('whole browser', 0)} ms, again {med('whole browser', 2)} ms")
    return result


def section_admin(lines):
    import core, elevation, window_scope
    from automation_errors import ElevatedWindow
    before = {h for h, _ in window_scope._windows()}
    run = subprocess.run(['schtasks', '/run', '/tn', 'IM_elevated_notepad'], capture_output=True)
    hwnd = wait_for(lambda: next((h for h, _ in window_scope._windows()
                                  if h not in before and window_scope.describe(h)['exe'] == 'notepad.exe'), None), 20)
    result = dict(task_started=run.returncode == 0, window=bool(hwnd))
    if hwnd:
        time.sleep(1.5)
        rect = win.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        x, y, w, h = rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        result['elevated_seen'] = elevation.higher(hwnd)
        runner = core.Runner(core.project(), lambda *a: None)

        class NoInput:
            def __getattr__(self, name):
                raise AssertionError('input would have been sent')
        runner.input = NoInput()
        user32.SetForegroundWindow(hwnd)
        time.sleep(.5)
        cx, cy = x + w // 2, y + h // 2
        under = user32.GetAncestor(user32.WindowFromPoint(win.POINT(cx, cy)), 2)
        result['point_on_window'] = under == hwnd
        try:
            runner.send_input('click', cx, cy)
            result['click_stopped'] = False
        except ElevatedWindow:
            result['click_stopped'] = True
        except Exception as error:
            result['click_stopped'] = repr(error)
    normal = subprocess.Popen(['notepad.exe'])
    plain = wait_for(lambda: next((h for h, _ in window_scope._windows()
                                   if h != hwnd and h not in before and window_scope.describe(h)['exe'] == 'notepad.exe'), None), 15)
    result['normal_seen_as_higher'] = elevation.higher(plain) if plain else None
    t = time.perf_counter()
    for _ in range(200):
        elevation._cache.clear()
        elevation.higher_at(200, 200)
    result['check_ms'] = round((time.perf_counter() - t) / 200 * 1000, 3)
    subprocess.run(['schtasks', '/end', '/tn', 'IM_elevated_notepad'], capture_output=True)
    if plain:
        user32.PostMessageW(plain, 0x0010, 0, 0)
    normal.kill()
    lines.append(f"admin: elevated Notepad seen as higher {result.get('elevated_seen')} | click stopped "
                 f"{result.get('click_stopped')} | normal Notepad higher {result['normal_seen_as_higher']} | "
                 f"check {result['check_ms']} ms (uncached)")
    return result


class DEVMODE(ctypes.Structure):
    _fields_ = [('dmDeviceName', win.WCHAR * 32), ('dmSpecVersion', win.WORD), ('dmDriverVersion', win.WORD),
                ('dmSize', win.WORD), ('dmDriverExtra', win.WORD), ('dmFields', win.DWORD),
                ('dmPositionX', ctypes.c_long), ('dmPositionY', ctypes.c_long),
                ('dmDisplayOrientation', win.DWORD), ('dmDisplayFixedOutput', win.DWORD),
                ('dmColor', ctypes.c_short), ('dmDuplex', ctypes.c_short), ('dmYResolution', ctypes.c_short),
                ('dmTTOption', ctypes.c_short), ('dmCollate', ctypes.c_short), ('dmFormName', win.WCHAR * 32),
                ('dmLogPixels', win.WORD), ('dmBitsPerPel', win.DWORD), ('dmPelsWidth', win.DWORD),
                ('dmPelsHeight', win.DWORD), ('dmDisplayFlags', win.DWORD), ('dmDisplayFrequency', win.DWORD),
                ('dmICMMethod', win.DWORD), ('dmICMIntent', win.DWORD), ('dmMediaType', win.DWORD),
                ('dmDitherType', win.DWORD), ('dmReserved1', win.DWORD), ('dmReserved2', win.DWORD),
                ('dmPanningWidth', win.DWORD), ('dmPanningHeight', win.DWORD)]


def section_display(lines, out):
    import core, desktop
    current = DEVMODE()
    current.dmSize = ctypes.sizeof(DEVMODE)
    user32.EnumDisplaySettingsW(None, -1, ctypes.byref(current))
    width, height = current.dmPelsWidth, current.dmPelsHeight
    choice, index = None, 0
    mode = DEVMODE()
    mode.dmSize = ctypes.sizeof(DEVMODE)
    while user32.EnumDisplaySettingsW(None, index, ctypes.byref(mode)):
        index += 1
        if (mode.dmPelsWidth < width and mode.dmPelsWidth >= 1280 and mode.dmBitsPerPel == current.dmBitsPerPel
                and abs(mode.dmPelsWidth / mode.dmPelsHeight - width / height) < .02):
            if choice is None or mode.dmPelsWidth > choice[0]:
                choice = (mode.dmPelsWidth, mode.dmPelsHeight, mode.dmDisplayFrequency)
    result = dict(before=[width, height], to=list(choice[:2]) if choice else None)
    if not choice:
        lines.append('display: no other resolution with the same shape')
        return result
    dpi = desktop.monitors()[0]['dpi']
    scale = dpi / 96
    picture = target_button(scale)
    path = os.path.join(out, 'display_target.png')
    picture.save(path)
    p = core.project()
    p['images']['t'] = dict(name='t', data=core.encode_image(picture), dpi=dpi)
    st = core.step('wait')
    st.update(image='t', wait_forever=True)
    p['steps'] = [st]
    logs = []
    runner = core.Runner(core.validate(p), lambda kind, value: logs.append((kind, value)), output=lambda *a: None)
    # The picture appears 6 s after start; the resolution changes at 2 s.
    args = ['--show', path, '300', '300', '6', '14']
    shower = subprocess.Popen([sys.executable, *args] if getattr(sys, 'frozen', False)
                              else [sys.executable, __file__, *args])
    done = threading.Event()
    thread = threading.Thread(target=lambda: (runner.run(), done.set()), daemon=True)
    started = time.monotonic()
    thread.start()
    changed = None
    try:
        time.sleep(2)
        target = DEVMODE()
        target.dmSize = ctypes.sizeof(DEVMODE)
        target.dmPelsWidth, target.dmPelsHeight = choice[0], choice[1]
        target.dmFields = 0x80000 | 0x100000  # width | height
        changed = user32.ChangeDisplaySettingsExW(None, ctypes.byref(target), None, 0, None)
        done.wait(16)
        took = round(time.monotonic() - started - 6, 2) if done.is_set() else None
    finally:
        restored = user32.ChangeDisplaySettingsExW(None, None, None, 0, None)
    runner.cancel.set()
    thread.join(3)
    shower.kill()
    found = runner.results.get(st['id'])
    after = DEVMODE()
    after.dmSize = ctypes.sizeof(DEVMODE)
    user32.EnumDisplaySettingsW(None, -1, ctypes.byref(after))
    errors = [v for k, v in logs if k in ('log', 'step_error') and ('오류' in str(v) or '중단' in str(v))]
    result.update(change_code=changed, restore_code=restored, found=bool(found and found[1]['found']),
                  found_after_s=took, restored_to=[after.dmPelsWidth, after.dmPelsHeight], notes=errors[:5])
    lines.append(f"display: {width}x{height} -> {choice[0]}x{choice[1]} while waiting (code {changed}) | "
                 f"target found {result['found']} {took} s after it appeared | restored to "
                 f"{after.dmPelsWidth}x{after.dmPelsHeight} | notes {len(errors)}")
    return result


def section_dirty(lines):
    import desktop
    from dirty_tiles import changed_rects
    frame = np.asarray(desktop.capture())
    other = frame.copy()
    other[100:140, 200:300] = 0

    def median(fn):
        times = []
        for _ in range(15):
            t = time.perf_counter()
            fn()
            times.append((time.perf_counter() - t) * 1000)
        return round(statistics.median(times), 2)
    same_ms = median(lambda: changed_rects(frame, frame.copy(), 20))
    copy_ms = median(lambda: frame.copy())
    changed_ms = median(lambda: changed_rects(frame, other, 20))
    lines.append(f'dirty: our comparison {frame.shape[1]}x{frame.shape[0]} unchanged {same_ms - copy_ms:.2f} ms | '
                 f'small change {changed_ms:.2f} ms')
    return dict(unchanged_ms=round(same_ms - copy_ms, 2), small_change_ms=changed_ms)


def main():
    if sys.argv[1] == '--show':
        show_window(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), float(sys.argv[5]), float(sys.argv[6]))
        return
    if sys.argv[1] == '--pyfile':
        # Run a check script with this tool's bundled Python: laptop_v63.exe --pyfile x.py args...
        import runpy
        sys.argv = sys.argv[2:]
        runpy.run_path(sys.argv[0], run_name='__main__')
        return
    if sys.argv[1] == '--hang':
        hang_window()
        return
    # Keep this tool's console in the bottom-right corner, small and not
    # minimized (a minimized console slows the process), so it covers no
    # window under test.
    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        ox_, oy_, W_, H_ = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        user32.SetWindowPos(console, 1, ox_ + W_ - 700, oy_ + H_ - 330, 680, 260, 0x0010)  # bottom, no activate
    src, app_exe, out = sys.argv[1], sys.argv[2], sys.argv[3]
    chosen = set(sys.argv[4].split(',')) if len(sys.argv) > 4 else None
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, src)
    os.chdir(src)
    report, lines = {}, []
    sections = [('tests', lambda: section_tests(src, lines)),
                ('app', lambda: section_app(src, app_exe, out, lines)),
                ('hotkey', lambda: section_hotkey(lines, out)),
                ('hang', lambda: section_hang(lines)),
                ('memory', lambda: section_memory(lines)),
                ('saver', lambda: section_saver(lines)),
                ('appear', lambda: section_appear(lines, out)),
                ('web', lambda: section_web(lines, out)),
                ('admin', lambda: section_admin(lines)),
                ('display', lambda: section_display(lines, out)),
                ('dirty', lambda: section_dirty(lines))]
    for name, fn in sections:
        if chosen and name not in chosen:
            continue
        try:
            report[name] = fn()
        except Exception as error:
            import traceback
            report[name] = dict(error=traceback.format_exc())
            lines.append(f'{name}: error {error!r}')
        json.dump(report, open(os.path.join(out, 'results_v63.json'), 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        open(os.path.join(out, 'summary_v63.txt'), 'w', encoding='utf-8').write('\n'.join(lines))
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
