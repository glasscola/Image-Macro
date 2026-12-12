"""Stability checks (Obsidian "코드 안정화 체크리스트") on the test laptop.

Runs through the laptop tool's bundled Python:
    laptop_v63.exe --pyfile laptop_stability.py <section> <out.json> args...

Sections
  startup <exe> <home> <reps>     01/02/04/11  start time, RAM peak and 60 s later, idle CPU,
                                               files touched while idle (real exe)
  repeat  <src> <home> <n>        01/03/04/06/11  n runs of the same project in one editor:
                                               RAM at 1/10/30/50/n and 30/60 s after, CPU after,
                                               threads/timers, records, temp files
  ui      <src> <home>            05/06/07/08/12  dialogs opened 10x, double requests, cancel then
                                               run again, responsiveness under load, retry after errors
  admin   <src>                   12           elevated window blocks, works again once it is gone
  kill    <exe> <src> <home>      09           close / force-kill during a run, restart at once
  savecrash <src> <home> <n>      10/11        a saving process killed n times; failing save
  savechild <src> <path>                       (helper: saves forever)
  makeold <src> <path>                         (helper: project with every step kind, old version)
  compat  <src> <home> <old1.json> ...  13     projects written by older versions open and run
"""
import ctypes, json, os, random, re, subprocess, sys, tempfile, threading, time
from ctypes import wintypes as win
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.GetCurrentProcess.restype = ctypes.c_void_p
TOOL = sys.executable  # laptop_v63.exe (has --show)


class PMC(ctypes.Structure):
    _fields_ = [('cb', win.DWORD), ('PageFaultCount', win.DWORD), ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t), ('a', ctypes.c_size_t), ('b', ctypes.c_size_t),
                ('c', ctypes.c_size_t), ('d', ctypes.c_size_t), ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t), ('PrivateUsage', ctypes.c_size_t)]


def memory(handle=None):
    """(working set MB, private MB, peak working set MB)"""
    c = PMC()
    c.cb = ctypes.sizeof(c)
    h = ctypes.c_void_p(handle if handle is not None else kernel32.GetCurrentProcess())
    if not kernel32.K32GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
        return None
    return (round(c.WorkingSetSize / 2**20, 1), round(c.PrivateUsage / 2**20, 1),
            round(c.PeakWorkingSetSize / 2**20, 1))


def cpu_seconds(handle):
    a, b, k, u = (win.FILETIME() for _ in range(4))
    kernel32.GetProcessTimes(ctypes.c_void_p(handle), ctypes.byref(a), ctypes.byref(b), ctypes.byref(k), ctypes.byref(u))
    f = lambda t: (t.dwHighDateTime << 32 | t.dwLowDateTime) / 1e7
    return f(k) + f(u)


class ENTRY(ctypes.Structure):
    _fields_ = [('dwSize', win.DWORD), ('cntUsage', win.DWORD), ('th32ProcessID', win.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', win.DWORD), ('cntThreads', win.DWORD),
                ('th32ParentProcessID', win.DWORD), ('pcPriClassBase', ctypes.c_long), ('dwFlags', win.DWORD),
                ('szExeFile', ctypes.c_wchar * 260)]


def process_list():
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = kernel32.CreateToolhelp32Snapshot(2, 0)
    e = ENTRY()
    e.dwSize = ctypes.sizeof(e)
    found = []
    ok = kernel32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(e))
    while ok:
        found.append((e.th32ProcessID, e.th32ParentProcessID, e.szExeFile))
        ok = kernel32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(e))
    kernel32.CloseHandle(ctypes.c_void_p(snap))
    return found


def children(pid):
    return [name for p, parent, name in process_list() if parent == pid]


def by_name(name):
    return [p for p, _, n in process_list() if n.lower() == name.lower()]


def family(pid):
    """pid and every process started under it (a one-file exe runs the program in a child)."""
    procs = process_list()
    found, grow = {pid}, True
    while grow:
        grow = False
        for p, parent, _ in procs:
            if parent in found and p not in found:
                found.add(p)
                grow = True
    return found


def family_memory(pid):
    total = [0, 0, 0]
    for p in family(pid):
        h = kernel32.OpenProcess(0x0400 | 0x0010, False, p)
        if h:
            m = memory(h)
            kernel32.CloseHandle(ctypes.c_void_p(h))
            if m:
                total = [a + b for a, b in zip(total, m)]
    return tuple(round(v, 1) for v in total)


def family_cpu(pid):
    total = 0.
    for p in family(pid):
        h = kernel32.OpenProcess(0x0400, False, p)
        if h:
            total += cpu_seconds(h)
            kernel32.CloseHandle(ctypes.c_void_p(h))
    return total


def mei_dirs():
    t = tempfile.gettempdir()
    return sorted(d for d in os.listdir(t) if d.startswith('_MEI'))


def windows_of(pid=None, title='Image Macro'):
    found = []
    pids = family(pid) if pid is not None else None
    proc = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)

    def visit(hwnd, _):
        text = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, text, 256)
        kind = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, kind, 64)
        owner = win.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if text.value.startswith(title) and kind.value == 'TkTopLevel' and (pids is None or owner.value in pids):
            found.append((hwnd, bool(user32.IsWindowVisible(hwnd)), bool(user32.IsIconic(hwnd))))
        return True
    user32.EnumWindows(proc(visit), 0)
    return found


def wait_for(fn, seconds, step=.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(step)
    return fn()


def kill_all(exe_name):
    subprocess.run(['taskkill', '/f', '/im', exe_name], capture_output=True)
    wait_for(lambda: not by_name(exe_name), 10, .2)


def tree_files(folder):
    out = {}
    for root, _, files in os.walk(folder):
        for f in files:
            p = os.path.join(root, f)
            try:
                st = os.stat(p)
                out[p] = (st.st_mtime, st.st_size)
            except OSError:
                pass
    return out


def temp_count():
    t = tempfile.gettempdir()
    try:
        return len(os.listdir(t))
    except OSError:
        return None


def isolate(home):
    os.makedirs(home, exist_ok=True)
    os.environ['IMAGEMACRO_SETTINGS_DIR'] = home
    os.environ['LOCALAPPDATA'] = home
    json.dump(dict(update_check=False), open(os.path.join(home, 'settings.json'), 'w'))


def use_src(src):
    sys.path.insert(0, src)
    os.chdir(src)


def target_png(home, text='Stable 42'):
    from PIL import Image, ImageDraw, ImageFont
    import desktop
    scale = desktop.monitors()[0]['dpi'] / 96
    w, h = round(110 * scale), round(36 * scale)
    image = Image.new('RGB', (w, h), (23, 140, 96))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, w - 1, h - 1), outline=(10, 60, 40), width=max(1, round(2 * scale)))
    draw.text((round(12 * scale), round(7 * scale)), text, fill=(255, 240, 120),
              font=ImageFont.truetype('malgunbd.ttf', round(15 * scale)))
    path = os.path.join(home, f'target_{text.replace(" ", "_")}.png')
    image.save(path)
    return image, path, desktop.monitors()[0]['dpi']


def show(path, x, y, seconds, delay=0):
    return subprocess.Popen([TOOL, '--show', path, str(x), str(y), str(delay), str(seconds)])


# ----- 01/02/04/11: the real program starting and sitting idle --------------------------------
def section_startup(exe, home, reps):
    exe_name = os.path.basename(exe)
    rows = []
    for rep in range(int(reps)):
        kill_all(exe_name)
        h_dir = os.path.join(home, f'start{rep}')
        os.makedirs(h_dir, exist_ok=True)
        env = dict(os.environ, IMAGEMACRO_SETTINGS_DIR=h_dir, LOCALAPPDATA=h_dir)
        temp_before = temp_count()
        t0 = time.monotonic()
        p = subprocess.Popen([exe], env=env)
        mei_before = mei_dirs()
        peak = 0
        ready = None
        while time.monotonic() - t0 < 60:
            m = family_memory(p.pid)
            if m:
                peak = max(peak, m[0])
            if [w for w in windows_of(p.pid) if w[1]]:
                ready = time.monotonic() - t0
                break
            time.sleep(.05)
        start_peak = max(peak, family_memory(p.pid)[2]) if ready else None
        at_ready = family_memory(p.pid)
        time.sleep(30)
        files_30 = tree_files(h_dir)
        cpu_30 = family_cpu(p.pid)
        mem_30 = family_memory(p.pid)
        time.sleep(30)
        cpu_60 = family_cpu(p.pid)
        mem_60 = family_memory(p.pid)
        procs = len(family(p.pid))
        files_60 = tree_files(h_dir)
        touched = sorted(os.path.relpath(k, h_dir) for k in files_60 if files_30.get(k) != files_60[k])
        rows.append(dict(ready_s=round(ready, 2) if ready else None, peak_ws_mb=start_peak,
                         at_ready=at_ready, at_30s=mem_30, at_60s=mem_60,
                         idle_cpu_pct=round((cpu_60 - cpu_30) / 30 * 100, 2),
                         files_written_while_idle=touched, processes=procs,
                         temp_new=(temp_count() or 0) - (temp_before or 0)))
        hw = windows_of(p.pid)
        if hw:  # end it the normal way so a one-file exe can remove its temporary folder
            user32.PostMessageW(hw[0][0], 0x0010, 0, 0)
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            kill_all(exe_name)
        time.sleep(1)
        rows[-1]['temp_folders_left'] = [d for d in mei_dirs() if d not in mei_before]
    return dict(exe=exe, runs=rows)


# ----- 03/04/06/11: the same project run many times --------------------------------------------
def make_wait_project(core, image, dpi, extra=()):
    p = core.project()
    p['images']['t'] = dict(name='t', data=core.encode_image(image), dpi=dpi)
    w = core.step('wait')
    w.update(image='t', timeout=10.)
    d = core.step('delay')
    d['seconds'] = .05
    p['steps'] = [w, d] + list(extra)
    return p


def section_repeat(src, home, n, trace=''):
    n = int(n)
    import tracemalloc
    isolate(home)
    use_src(src)
    import core, app
    image, png, dpi = target_png(home)
    shower = show(png, 260, 260, 36000)
    time.sleep(1.5)
    path = os.path.join(home, 'repeat.imacro.json')
    core.save(make_wait_project(core, image, dpi), path)
    temp_before, home_before = temp_count(), len(tree_files(home))
    w = app.App(path)
    state = dict(started=0, done=0, durations=[], statuses={}, marks={}, t=None)
    warm = 3
    total = warm + n

    def after_info():
        try:
            return len(w.tk.splitlist(w.tk.call('after', 'info')))
        except Exception:
            return None

    def tick():
        if w.runner is None:
            if state['t'] is not None:
                state['durations'].append(time.perf_counter() - state['t'])
                state['statuses'][w.run_status] = state['statuses'].get(w.run_status, 0) + 1
                state['done'] += 1
                k = state['done'] - warm
                if k == 0:
                    state['baseline'] = dict(mem=memory(), threads=threading.active_count(), timers=after_info())
                    if trace:
                        tracemalloc.start(8)
                if trace and k == 50:
                    state['snap50'] = tracemalloc.take_snapshot()
                    state['py50'] = tracemalloc.get_traced_memory()[0]
                if trace and k == n:
                    state['snapN'] = tracemalloc.take_snapshot()
                    state['pyN'] = tracemalloc.get_traced_memory()[0]
                if k in (1, 10, 30, 50, n) or (trace and k % 50 == 0):
                    state['marks'][k] = memory()
                state['t'] = None
            if state['done'] >= total:
                state['finished_at'] = time.monotonic()
                state['cpu0'] = time.process_time()
                w.after(30000, lambda: state.__setitem__('after30', memory()) or
                        state.__setitem__('cpu30', time.process_time()))
                w.after(60000, finish)
                return
            state['t'] = time.perf_counter()
            w.run()
        w.after(20, tick)

    def finish():
        state['after60'] = memory()
        state['cpu60'] = time.process_time()
        state['end'] = dict(threads=threading.active_count(), timers=after_info())
        w.quit()
    w.after(1500, tick)
    w.after(int((60 + n * 6 + 120) * 1000), w.quit)
    w.mainloop()
    shower.kill()
    runs = os.path.join(home, 'ImageMacro', 'logs', 'runs')
    records = len(os.listdir(runs)) if os.path.isdir(runs) else 0
    errors = os.path.join(home, 'ImageMacro', 'logs', 'error.log')
    durations = state['durations'][warm:]
    srt = sorted(durations)
    result = dict(src=src, runs=len(durations), statuses=state['statuses'], baseline=state.get('baseline'),
                  marks=state['marks'], after30=state.get('after30'), after60=state.get('after60'),
                  cpu_after_pct=round((state['cpu60'] - state['cpu30']) / 30 * 100, 2) if 'cpu60' in state else None,
                  end=state.get('end'), run_median_s=round(srt[len(srt) // 2], 3) if srt else None,
                  run_p95_s=round(srt[int(len(srt) * .95) - 1], 3) if srt else None,
                  run_first10_s=round(sum(durations[:10]) / 10, 3) if len(durations) >= 10 else None,
                  run_last10_s=round(sum(durations[-10:]) / 10, 3) if len(durations) >= 10 else None,
                  records=records, error_log_bytes=os.path.getsize(errors) if os.path.exists(errors) else 0,
                  temp_new=(temp_count() or 0) - (temp_before or 0),
                  home_files_new=len(tree_files(home)) - home_before)
    if trace and 'snapN' in state:
        diff = state['snapN'].compare_to(state['snap50'], 'traceback')
        result['python_heap_50_to_n_mb'] = round((state['pyN'] - state['py50']) / 2**20, 2)
        result['grew_most'] = [dict(kb=round(d.size_diff / 1024, 1), count=d.count_diff,
                                    where=[f'{os.path.basename(f.filename)}:{f.lineno}' for f in d.traceback][-4:])
                               for d in diff[:8]]
    try:
        w.dirty = False
        w.quitting = True
        w.close()
    except Exception:
        pass
    return result


# ----- 05/06/07/08/12 inside one editor -------------------------------------------------------------
def section_ui(src, home):
    isolate(home)
    use_src(src)
    import core, app, app_extras
    import tkinter.messagebox as mb
    from pynput.keyboard import Key
    messages = []
    mb.showerror = lambda title, text, **k: messages.append(('error', title, text))
    mb.showinfo = lambda title, text, **k: messages.append(('info', title, text))
    mb.showwarning = lambda title, text, **k: messages.append(('warning', title, text))
    answers = {'yes': True}
    mb.askyesno = lambda title, text, **k: messages.append(('ask', title, text)) or answers['yes']
    image, png, dpi = target_png(home)
    runs_dir = os.path.join(home, 'ImageMacro', 'logs', 'runs')

    def records():
        return sorted(os.listdir(runs_dir)) if os.path.isdir(runs_dir) else []

    def value_project(amount=1, delay=0.):
        p = core.project()
        a = core.step('value_set')
        a['amount'] = amount
        p['steps'] = [a]
        if delay:
            d = core.step('delay')
            d['seconds'] = delay
            p['steps'].append(d)
        return p

    path = os.path.join(home, 'ui.imacro.json')
    core.save(value_project(1, .4), path)
    w = app.App(path)
    events = []
    original_event = w.event

    def counting(kind, value):
        events.append(kind)
        return original_event(kind, value)
    w.event = counting
    listeners = []
    original_start = w.start_hotkeys

    def tracking():
        original_start()
        listeners.append(w.hotkeys)
    w.start_hotkeys = tracking
    result = {}

    def press(key):
        w.hotkeys._on_press(key, False)
        w.hotkeys._on_release(key, False)

    def until(cond, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not cond():
            yield .05

    def after_info():
        return len(w.tk.splitlist(w.tk.call('after', 'info')))

    def toplevels(title):
        return [c for c in w.winfo_children() if c.winfo_class() == 'Toplevel' and c.title() == title]

    def find_button(widget, text):
        for c in widget.winfo_children():
            if c.winfo_class() == 'Button' and c.cget('text') == text:
                return c
            found = find_button(c, text)
            if found:
                return found

    def load(p):
        w.project, w.path = core.validate(p, ready=False), None
        w.reset()

    def script():
        yield 1.5
        # ---- 05: open/close the same windows 10 times, then one F9 -------------
        base = dict(threads=threading.active_count(), timers=after_info())
        for _ in range(10):
            w.settings_dialog()
            yield .15
            find_button(toplevels('설정')[-1], '저장').invoke()
            yield .15
            w.schedule_dialog()
            yield .15
            for t in toplevels('예약 실행'):
                t.destroy()
            w.show_log()
            yield .1
            for t in toplevels('실행 기록'):
                t.destroy()
            yield .1
        yield 1.0
        alive_old = sum(1 for l in listeners[:-1] if l.is_alive())
        before = len(records())
        starts = events.count('run_started')
        press(Key.f9)
        yield .3
        yield from until(lambda: w.runner is None, 10)
        yield .5
        result['05_dialogs_10x'] = dict(
            threads_before=base['threads'], threads_after=threading.active_count(),
            timers_before=base['timers'], timers_after=after_info(),
            old_hotkey_listeners_alive=alive_old, listeners_made=len(listeners),
            open_dialogs_left=len(toplevels('설정') + toplevels('예약 실행') + toplevels('실행 기록')),
            runs_from_one_f9=events.count('run_started') - starts, records_from_one_f9=len(records()) - before)
        # ---- 06: requests repeated -------------------------------------------------
        before, starts = len(records()), events.count('run_started')
        for _ in range(5):
            press(Key.f9)
        yield .3
        for _ in range(5):
            press(Key.f9)
        yield from until(lambda: w.runner is None, 10)
        yield .5
        repeat_runs = events.count('run_started') - starts
        repeat_records = len(records()) - before
        # two short runs inside one second: each must keep its own record
        load(value_project(1))
        before = len(records())
        w.run()
        yield from until(lambda: w.runner is None, 5)
        w.run()
        yield from until(lambda: w.runner is None, 5)
        yield .3
        same_second_records = len(records()) - before
        # save pressed 10 times
        w.path = __import__('pathlib').Path(path)
        w.dirty = True
        for _ in range(10):
            w.save()
        folder = os.path.dirname(path)
        name = os.path.basename(path)
        siblings = [f for f in os.listdir(folder) if f.startswith(name)]
        try:
            core.load(path)
            loads = True
        except Exception:
            loads = False
        result['06_repeated'] = dict(f9_10x_runs=repeat_runs, f9_10x_records=repeat_records,
                                     two_runs_records=same_second_records, save_10x_loads=loads,
                                     files=sorted(siblings))
        # ---- 07: stop A and start B at once ----------------------------------------
        load(value_project(5, 3.))
        events_before = len(events)
        press(Key.f9)
        yield 1.0
        a_runner = w.runner
        press(Key.f10)
        press(Key.f9)  # B asked for while A is still ending
        yield .05
        b_started_at_once = w.runner is not None and w.runner is not a_runner
        yield from until(lambda: w.runner is None, 6)
        a_status = w.run_status
        a_record = records()[-1]
        load(value_project(7, .3))
        press(Key.f9)
        yield .2
        b_runner = w.runner
        yield from until(lambda: w.runner is None, 6)
        yield .3
        b_record = records()[-1]
        text = open(os.path.join(runs_dir, b_record), encoding='utf-8').read()
        a_text = open(os.path.join(runs_dir, a_record), encoding='utf-8').read()
        result['07_cancel_rerun'] = dict(
            a_status=a_status, b_started_while_a_ending=b_started_at_once,
            b_status=w.run_status, b_ran=b_runner is not None and b_runner is not a_runner,
            b_value_ok='횟수 = 7' in text, a_record_stopped='정지됨' in a_text.splitlines()[0],
            b_record_done='완료' in text.splitlines()[0], separate_records=a_record != b_record,
            a_thread_left=sum(1 for t in threading.enumerate() if t.daemon and t.is_alive()))
        # ---- 08: busy search, many requests, stay responsive and cancel -----------
        saver = core.SAVER
        core.SAVER = False
        p = core.project()
        absent, _, _ = target_png(home, 'Absent 99')
        p['images']['t'] = dict(name='t', data=core.encode_image(absent), dpi=dpi)
        st = core.step('wait')
        st.update(image='t', wait_forever=True)
        p['steps'] = [st]
        load(p)
        w.run()
        yield 2.0
        gaps = []
        last = [time.perf_counter()]

        def beat():
            now = time.perf_counter()
            gaps.append(now - last[0])
            last[0] = now
            if len(gaps) < 400:
                w.after(20, beat)
        w.after(20, beat)
        t_end = time.monotonic() + 8
        sent = 0
        while time.monotonic() < t_end:
            for _ in range(10):
                w.queue.put(('run_request', None))
                sent += 1
            yield .05
        runner = w.runner
        t = time.perf_counter()
        press(Key.f10)
        yield from until(lambda: w.runner is None, 10)
        cancel_s = time.perf_counter() - t
        starts = events.count('run_started')
        yield 3.0
        core.SAVER = saver
        g = sorted(gaps)
        result['08_busy'] = dict(requests_sent=sent, ui_gap_median_ms=round(g[len(g) // 2] * 1000, 1),
                                 ui_gap_max_ms=round(g[-1] * 1000, 1),
                                 ui_gap_p99_ms=round(g[int(len(g) * .99) - 1] * 1000, 1),
                                 was_running=runner is not None, cancel_s=round(cancel_s, 2),
                                 queue_left=w.queue.qsize(), extra_runs_after_stop=events.count('run_started') - starts,
                                 runner_after=w.runner is not None)
        # ---- 12: failures, then the same thing works without a restart -----------
        out = {}
        bad = os.path.join(home, 'bad.imacro.json')
        open(bad, 'w', encoding='utf-8').write('{ not json')
        messages.clear()
        w.read(__import__('pathlib').Path(bad))
        out['bad_file_message'] = [m[2] for m in messages]
        out['bad_file_kept_project'] = w.path != __import__('pathlib').Path(bad)
        w.read(__import__('pathlib').Path(path))
        out['good_file_after'] = str(w.path) == path
        # damaged file that has a backup
        broken = os.path.join(home, 'broken.imacro.json')
        core.save(value_project(3), broken)
        core.save(value_project(4), broken)
        open(broken, 'w', encoding='utf-8').write('{"steps": [')
        messages.clear()
        w.read(__import__('pathlib').Path(broken))
        out['damaged_offers_backup'] = any(m[0] == 'ask' for m in messages)
        out['damaged_opened_backup'] = w.project['steps'][0].get('amount') == 3 if w.project['steps'] else False
        # image never appears -> error; picture shown -> same project works
        p = make_wait_project(core, image, dpi)
        p['steps'][0]['timeout'] = 2.
        load(p)
        w.run()
        yield from until(lambda: w.runner is None, 15)
        out['missing_status'] = w.run_status
        out['missing_message'] = w.last_error
        out['missing_message_has_code'] = bool(re.search(r'Error|Exception|0x[0-9a-fA-F]|Traceback|errno', w.last_error or ''))
        shower = show(png, 300, 300, 30)
        yield 1.5
        w.run()
        yield from until(lambda: w.runner is None, 15)
        out['retry_status'] = w.run_status
        shower.kill()
        # failing save, then saving works again
        real_save = core.save
        core.save = lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, 'Access is denied'))
        w.path = __import__('pathlib').Path(path)
        w.dirty = True
        messages.clear()
        out['failed_save_returned'] = w.save()
        out['failed_save_message'] = [m[2] for m in messages]
        out['dirty_kept'] = w.dirty
        core.save = real_save
        out['save_after_fix'] = w.save()
        # update check without a connection, then with one
        real = app_extras.RELEASES
        app_extras.RELEASES = 'https://127.0.0.1:9/none'
        messages.clear()
        w.check_update_later(force=True)
        yield from until(lambda: messages, 15)
        out['offline_update_message'] = [m[2] for m in messages]
        app_extras.RELEASES = real
        messages.clear()
        answers['yes'] = False
        w.check_update_later(force=True)
        yield from until(lambda: messages, 15)
        out['online_update_message'] = [m[2] for m in messages]
        result['12_retry'] = out

    gen = script()

    def drive():
        try:
            delay = next(gen)
        except StopIteration:
            w.quit()
            return
        except Exception:
            import traceback
            result['error'] = traceback.format_exc()
            w.quit()
            return
        w.after(int(delay * 1000), drive)
    w.after(500, drive)
    w.after(240000, w.quit)
    w.mainloop()
    try:
        w.dirty = False
        w.quitting = True
        w.close()
    except Exception:
        pass
    return result


# ----- 12: elevated window, then the same click works once it is gone --------------------------
def section_admin(src):
    use_src(src)
    import core, elevation, window_scope
    from automation_errors import ElevatedWindow
    subprocess.run(['schtasks', '/Create', '/TN', 'IM_elevated_notepad', '/TR', 'notepad.exe', '/SC', 'ONCE',
                    '/ST', '23:59', '/RL', 'HIGHEST', '/IT', '/RU', os.environ['USERNAME'], '/F'],
                   capture_output=True)
    before = {h for h, _ in window_scope._windows()}
    subprocess.run(['schtasks', '/Run', '/TN', 'IM_elevated_notepad'], capture_output=True)
    hwnd = wait_for(lambda: next((h for h, _ in window_scope._windows() if h not in before and
                                  window_scope.describe(h)['exe'] == 'notepad.exe'), None), 20, .2)
    result = dict(window=bool(hwnd))
    sent = []

    class Record:
        def __getattr__(self, name):
            return lambda *a, **k: sent.append(name)
    if hwnd:
        time.sleep(1.5)
        rect = win.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        cx, cy = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
        user32.SetForegroundWindow(hwnd)
        time.sleep(.5)
        runner = core.Runner(core.project(), lambda *a: None)
        runner.input = Record()
        try:
            runner.send_input('click', cx, cy)
            result['blocked'] = False
        except ElevatedWindow as e:
            from error_report import public_message
            result['blocked'] = True
            result['message'] = public_message(e)
        subprocess.run(['schtasks', '/End', '/TN', 'IM_elevated_notepad'], capture_output=True)
        wait_for(lambda: not user32.IsWindow(hwnd), 10, .2)
        normal = subprocess.Popen(['notepad.exe'])
        plain = wait_for(lambda: next((h for h, _ in window_scope._windows() if h not in before and h != hwnd and
                                       window_scope.describe(h)['exe'] == 'notepad.exe'), None), 15, .2)
        if plain:
            user32.MoveWindow(plain, rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top, True)
            user32.SetForegroundWindow(plain)
            time.sleep(1.0)
        elevation._cache.clear()
        sent.clear()
        try:
            runner.guard_elevated('click', (cx, cy))  # the check send_input makes before any input
            result['retry_allowed'] = True
        except Exception as e:
            result['retry_allowed'] = repr(e)
        result['plain_window_there'] = bool(plain)
        normal.kill()
    subprocess.run(['schtasks', '/End', '/TN', 'IM_elevated_notepad'], capture_output=True)
    subprocess.run(['schtasks', '/Delete', '/TN', 'IM_elevated_notepad', '/F'], capture_output=True)
    return result


# ----- 09: closing or killing during a run, then starting again at once -----------------------
def section_kill(exe, src, home):
    use_src(src)
    import core
    exe_name = os.path.basename(exe)
    kill_all(exe_name)
    h_dir = os.path.join(home, 'killhome')
    os.makedirs(h_dir, exist_ok=True)
    json.dump(dict(update_check=False), open(os.path.join(h_dir, 'settings.json'), 'w'))
    env = dict(os.environ, IMAGEMACRO_SETTINGS_DIR=h_dir, LOCALAPPDATA=h_dir)
    path = os.path.join(h_dir, 'long.imacro.json')
    p = core.project()
    d = core.step('delay')
    d['seconds'] = 60
    p['steps'] = [d]
    if hasattr(core, 'validate_schedules'):
        p['schedules'] = [dict(kind='open', enabled=True)]
    core.save(p, path)
    result = {}

    def running(pid):
        return wait_for(lambda: [w for w in windows_of(pid) if w[2]], 20, .1)  # a run minimizes the editor

    for how in ('close', 'kill'):
        mei_before = mei_dirs()
        app = subprocess.Popen([exe, path], env=env)
        started = bool(running(app.pid))
        hw = windows_of(app.pid)
        t = time.monotonic()
        if how == 'close' and hw:
            user32.PostMessageW(hw[0][0], 0x0010, 0, 0)
            try:
                app.wait(15)
            except subprocess.TimeoutExpired:
                pass
        else:
            subprocess.run(['taskkill', '/f', '/im', exe_name], capture_output=True)  # every process, as Task Manager
            app.wait(10)
        left = wait_for(lambda: not by_name(exe_name), 10, .1) and [] or by_name(exe_name)
        gone_s = round(time.monotonic() - t, 2) if not left else None
        time.sleep(.5)
        temp_left = [d for d in mei_dirs() if d not in mei_before]
        # file free right away
        try:
            with open(path, 'r+b'):
                pass
            core.save(core.load(path), path)
            file_free = True
        except OSError as e:
            file_free = repr(e)
        t = time.monotonic()
        again = subprocess.Popen([exe, path], env=env)
        shown = wait_for(lambda: windows_of(again.pid), 25, .1)
        restart_s = round(time.monotonic() - t, 2) if shown else None
        reran = bool(running(again.pid))
        procs = len(by_name(exe_name))
        kids = children(again.pid)
        t_clear = time.monotonic()
        cleared = wait_for(lambda: not [d for d in temp_left if os.path.exists(os.path.join(tempfile.gettempdir(), d))],
                           100, .5) if temp_left else True
        cleared_s = round(time.monotonic() - t_clear, 1) if cleared else None
        hw = windows_of(again.pid)
        if hw:
            user32.PostMessageW(hw[0][0], 0x0010, 0, 0)
        if not wait_for(lambda: not by_name(exe_name), 15, .1):
            kill_all(exe_name)
        result[how] = dict(run_was_going=started, exited_s=gone_s, processes_left=len(left), file_free=file_free,
                           temp_folders_left=temp_left, temp_cleared_after_restart_s=cleared_s,
                           restart_window_s=restart_s, restart_runs_again=reran, processes_after_restart=procs,
                           child_processes=kids)
    errors = os.path.join(h_dir, 'ImageMacro', 'logs', 'error.log')
    result['error_log'] = open(errors, encoding='utf-8').read()[-600:] if os.path.exists(errors) else ''
    result['files_left'] = sorted(os.path.relpath(k, h_dir) for k in tree_files(h_dir))
    kill_all(exe_name)
    return result


# ----- 10: a save cut off by a killed process; a failing save -------------------------------
def big_project(core, counter):
    import numpy as np
    from PIL import Image
    p = core.project()
    rng = np.random.default_rng(counter)
    for i in range(4):
        im = Image.fromarray(rng.integers(0, 255, (700, 700, 3), dtype=np.uint8))
        p['images'][f'i{i}'] = dict(name=f'i{i}', data=core.encode_image(im), dpi=96)
    a = core.step('text')
    a['text'] = str(counter)
    p['steps'] = [a]
    return p


def section_savechild(src, path):
    use_src(src)
    import core
    projects = [big_project(core, c) for c in range(3)]
    counter = 0
    while True:
        p = projects[counter % 3]
        p['steps'][0]['text'] = str(counter)
        core.save(p, path)
        counter += 1


def section_savecrash(src, home, n):
    use_src(src)
    import core
    os.makedirs(home, exist_ok=True)
    path = os.path.join(home, 'crash.imacro.json')
    for f in os.listdir(home):
        if f.startswith('crash.imacro.json'):
            os.remove(os.path.join(home, f))
    core.save(big_project(core, 99), path)
    size = os.path.getsize(path)
    ok = opened_backup = failed = 0
    tmp_seen = 0
    for i in range(int(n)):
        child = subprocess.Popen([TOOL, '--pyfile', os.path.abspath(__file__), 'savechild', 'x', src, path])
        time.sleep(random.uniform(2.5, 5.0))
        child.kill()  # TerminateProcess: no clean-up
        child.wait(10)
        try:
            core.load(path)
            ok += 1
        except Exception:
            good = False
            for b in getattr(core, 'backups', lambda _: [])(path):
                try:
                    core.load(b)
                    good = True
                    break
                except Exception:
                    pass
            opened_backup += good
            failed += not good
        if os.path.exists(path + '.tmp'):
            tmp_seen += 1
    files = sorted(f for f in os.listdir(home) if f.startswith('crash.imacro.json'))
    # A save that fails half way (no room / no right to replace): the old file stays whole.
    from pathlib import Path
    original = Path.replace
    core.save(big_project(core, 1), path)

    def refuse(self, target):
        raise PermissionError(13, 'denied')
    Path.replace = refuse
    try:
        core.save(big_project(core, 2), path)
        raised = False
    except OSError:
        raised = True
    Path.replace = original
    still = core.load(path)['steps'][0]['text']
    return dict(file_mb=round(size / 2**20, 1), kills=int(n), opened=ok, opened_from_backup=opened_backup,
                failed=failed, tmp_left_after_kill=tmp_seen, files=files, failing_save_raised=raised,
                old_content_kept=still == '1')


# ----- 13: projects written by older versions -----------------------------------------------
def section_makeold(src, path):
    use_src(src)
    import core
    from PIL import Image
    p = core.project()
    p['images']['t'] = dict(name='t', data=core.encode_image(Image.new('RGB', (40, 20), (200, 30, 30))), dpi=96)
    steps = []
    for kind in core.KINDS:
        s = core.step(kind)
        if kind in ('image', 'wait', 'find', 'condition'):
            s['image'] = 't'
        steps.append(s)
    p['steps'] = steps
    try:
        core.validate(p, ready=False)
    except Exception:
        p['steps'] = [s for s in steps if s['kind'] in ('delay', 'key', 'text', 'click', 'wait')]
    core.save(p, path)
    print(json.dumps(dict(kinds=[s['kind'] for s in p['steps']])))


def section_compat(src, home, *olds):
    isolate(home)
    use_src(src)
    import core
    out = {}
    for old in olds:
        name = os.path.basename(old)
        try:
            raw = json.load(open(old, encoding='utf-8'))
            p = core.load(old)
            kinds_before = [s['kind'] for s in raw['steps']]
            kinds_after = [s['kind'] for s in p['steps']]
            copy = os.path.join(home, 'resaved_' + name)
            core.save(p, copy)
            again = core.load(copy)
            out[name] = dict(opened=True, steps=len(kinds_after), same_kinds=kinds_before == kinds_after,
                             resave_reopens=len(again['steps']) == len(kinds_after))
        except Exception as e:
            out[name] = dict(opened=False, error=repr(e)[:300])
    return out


# ----- 06/07/08/12 with steps every version has (v59 has no F9, settings or schedules) ------
def section_common(src, home):
    isolate(home)
    use_src(src)
    import core, app
    import tkinter.messagebox as mb
    from pathlib import Path
    messages = []
    mb.showerror = lambda title, text, **k: messages.append(('error', title, text))
    mb.showinfo = lambda title, text, **k: messages.append(('info', title, text))
    mb.showwarning = lambda title, text, **k: messages.append(('warning', title, text))
    mb.askyesno = lambda title, text, **k: messages.append(('ask', title, text)) or True
    image, png, dpi = target_png(home)

    def delay_project(seconds):
        p = core.project()
        d = core.step('delay')
        d['seconds'] = seconds
        p['steps'] = [d]
        return p
    path = os.path.join(home, 'common.imacro.json')
    core.save(delay_project(.4), path)
    w = app.App(path)
    events = []
    original_event = w.event

    def counting(kind, value):
        events.append(kind)
        return original_event(kind, value)
    w.event = counting
    result = {}

    def until(cond, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not cond():
            yield .05

    def load(p):
        w.project, w.path = core.validate(p, ready=False), None
        w.reset()

    def script():
        yield 1.5
        # 06: run pressed 10 times, save pressed 10 times
        runners = set()
        for _ in range(10):
            w.run()
            runners.add(id(w.runner))
        yield from until(lambda: w.runner is None, 10)
        yield .3
        w.path = Path(path)
        w.dirty = True
        for _ in range(10):
            w.save()
        try:
            core.load(path)
            loads = True
        except Exception:
            loads = False
        folder, name = os.path.dirname(path), os.path.basename(path)
        result['06_repeated'] = dict(run_10x_runs=len(runners), save_10x_loads=loads,
                                     files=sorted(f for f in os.listdir(folder) if f.startswith(name)))
        # 07: stop A and press run at once, then run B
        load(delay_project(3.))
        w.run()
        yield 1.0
        a = w.runner
        w.queue.put(('stop', 'F10'))
        yield .05
        w.run()
        refused = w.runner is a
        yield from until(lambda: w.runner is None, 6)
        a_status = w.run_status
        load(delay_project(.3))
        w.run()
        b = w.runner
        yield from until(lambda: w.runner is None, 6)
        result['07_cancel_rerun'] = dict(a_status=a_status, b_refused_while_a_ending=refused,
                                         b_ran=b is not None and b is not a, b_status=w.run_status)
        # 08: busy full-screen search, many run presses, stay responsive, stop
        if hasattr(core, 'SAVER'):
            core.SAVER = False
        p = core.project()
        absent, _, _ = target_png(home, 'Absent 99')
        p['images']['t'] = dict(name='t', data=core.encode_image(absent), dpi=dpi)
        st = core.step('wait')
        st['image'] = 't'
        st['timeout'] = 3600.
        p['steps'] = [st]
        load(p)
        w.run()
        yield 2.0
        gaps, last = [], [time.perf_counter()]

        def beat():
            now = time.perf_counter()
            gaps.append(now - last[0])
            last[0] = now
            if len(gaps) < 400:
                w.after(20, beat)
        w.after(20, beat)
        end = time.monotonic() + 8
        sent = 0
        while time.monotonic() < end:
            for _ in range(10):
                w.run()
                sent += 1
            yield .05
        running = w.runner is not None
        t = time.perf_counter()
        w.queue.put(('stop', 'F10'))
        yield from until(lambda: w.runner is None, 10)
        cancel = time.perf_counter() - t
        starts = events.count('run_started')
        yield 3.0
        g = sorted(gaps)
        result['08_busy'] = dict(presses=sent, was_running=running, ui_gap_median_ms=round(g[len(g) // 2] * 1000, 1),
                                 ui_gap_p99_ms=round(g[int(len(g) * .99) - 1] * 1000, 1),
                                 ui_gap_max_ms=round(g[-1] * 1000, 1), cancel_s=round(cancel, 2),
                                 extra_runs_after_stop=events.count('run_started') - starts)
        # 12: failures, then the same thing again without a restart
        out = {}
        bad = os.path.join(home, 'bad.imacro.json')
        open(bad, 'w', encoding='utf-8').write('{ not json')
        messages.clear()
        w.read(Path(bad))
        out['bad_file_message'] = [m[2] for m in messages]
        w.read(Path(path))
        out['good_file_after'] = str(w.path) == path
        broken = os.path.join(home, 'broken.imacro.json')
        core.save(delay_project(1.5), broken)
        core.save(delay_project(2.5), broken)
        open(broken, 'w', encoding='utf-8').write('{"steps": [')
        messages.clear()
        w.read(Path(broken))
        out['damaged_recovered'] = str(w.path) == broken
        p = core.project()
        p['images']['t'] = dict(name='t', data=core.encode_image(image), dpi=dpi)
        st = core.step('wait')
        st['image'] = 't'
        st['timeout'] = 2.
        p['steps'] = [st]
        load(p)
        w.run()
        yield from until(lambda: w.runner is None, 15)
        out['missing_status'] = w.run_status
        out['missing_message'] = getattr(w, 'last_error', '')
        shower = show(png, 300, 300, 30)
        yield 1.5
        w.run()
        yield from until(lambda: w.runner is None, 15)
        out['retry_status'] = w.run_status
        shower.kill()
        real_save = core.save
        core.save = lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, 'Access is denied'))
        w.path, w.dirty = Path(path), True
        messages.clear()
        out['failed_save_returned'] = w.save()
        out['failed_save_message'] = [m[2] for m in messages]
        core.save = real_save
        out['save_after_fix'] = w.save()
        result['12_retry'] = out

    gen = script()

    def drive():
        try:
            delay = next(gen)
        except StopIteration:
            w.quit()
            return
        except Exception:
            import traceback
            result['error'] = traceback.format_exc()
            w.quit()
            return
        w.after(int(delay * 1000), drive)
    w.after(500, drive)
    w.after(180000, w.quit)
    w.mainloop()
    try:
        w.dirty = False
        w.quitting = True
        w.close()
    except Exception:
        pass
    return result


def main():
    section, out = sys.argv[1], sys.argv[2]
    args = sys.argv[3:]
    if section == 'savechild':
        section_savechild(*args)
        return
    if section == 'makeold':
        section_makeold(*args)
        return
    fn = dict(startup=section_startup, repeat=section_repeat, ui=section_ui, admin=section_admin,
              kill=section_kill, savecrash=section_savecrash, compat=section_compat, common=section_common)[section]
    try:
        result = fn(*args)
    except Exception:
        import traceback
        result = dict(error=traceback.format_exc())
    json.dump(result, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
