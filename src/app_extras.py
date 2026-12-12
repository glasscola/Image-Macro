"""Editor conveniences: kept settings, configurable hotkeys, recent projects,
tray icon, scheduled runs, saved run records and the new-version notice.

Each piece degrades quietly: if the tray library, the network or the settings
folder is unavailable, the editor keeps working without it."""
import json
import os
import re
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import core
import settings as stored
from error_report import folder as log_folder, log_error, report
from macro_tabs import tab_count, tab_steps

RELEASES = 'https://api.github.com/repos/glasscola/Image-Macro/releases/latest'
RELEASE_PAGE = 'https://github.com/glasscola/Image-Macro/releases/'
UPDATE_EVERY = 24 * 3600
RUN_RECORDS = 20
HOTKEY_LABELS = {'run': '실행 시작', 'stop': '실행 정지', 'record_end': '녹화 끝내기'}


def version_number(text):
    found = re.search(r'(\d+)(?:\.(\d+))?', text or '')
    return (int(found.group(1)), int(found.group(2) or 0)) if found else (0, 0)


def run_folder():
    path = log_folder() / 'runs'
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_run_record(lines, status, when=None):
    """Write one run's record and keep only the newest RUN_RECORDS files."""
    when = when or datetime.now()
    # Milliseconds in the name, and never an existing name: two runs that end
    # in the same second each keep their own record.
    stamp = f'run-{when:%Y%m%d-%H%M%S}-{when.microsecond // 1000:03d}'
    target = run_folder() / f'{stamp}.txt'
    extra = 1
    while target.exists():
        target = run_folder() / f'{stamp}-{extra}.txt'
        extra += 1
    head = f'Image Macro 실행 기록 · {when:%Y-%m-%d %H:%M:%S} · {status}\n\n'
    target.write_text(head + '\n'.join(lines) + '\n', encoding='utf-8')
    records = sorted(run_folder().glob('run-*.txt'))
    for old in records[:-RUN_RECORDS]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def schedule_label(item):
    if item['kind'] == 'daily':
        return f'매일 {item["time"]}'
    if item['kind'] == 'every':
        return f'{item["minutes"]}분마다'
    return '프로젝트를 열 때'


def due_schedules(items, now, marks, opened):
    """Indices of schedules that should start a run now.
    marks keeps, per schedule, what was last fired (a date or a time)."""
    due = []
    for index, item in enumerate(items):
        if not item.get('enabled', True):
            continue
        key = (index, item['kind'], item.get('time'), item.get('minutes'))
        if item['kind'] == 'daily':
            if now.strftime('%H:%M') == item['time'] and marks.get(key) != now.date():
                marks[key] = now.date()
                due.append(index)
        elif item['kind'] == 'every':
            last = marks.setdefault(key, now.timestamp())
            if now.timestamp() - last >= item['minutes'] * 60:
                marks[key] = now.timestamp()
                due.append(index)
        elif item['kind'] == 'open' and opened:
            due.append(index)
    return due


class AppExtras:
    # ----- settings and hotkeys -------------------------------------------
    def load_settings(self):
        self.settings = stored.load()
        self.tray = None
        self.quitting = False
        self.schedule_marks = {}
        self.project_opened = False
        try:
            self.geometry(self.settings['geometry'])
        except tk.TclError:
            pass

    def save_settings(self):
        try:
            # Only a window that is on screen has a real size (before that Tk says 1x1).
            if self.state() == 'normal' and self.winfo_ismapped() and self.winfo_width() >= 300:
                self.settings['geometry'] = self.geometry()
        except tk.TclError:
            pass
        stored.save(self.settings)

    def start_hotkeys(self):
        from pynput import keyboard
        if self.hotkeys is not None:
            self.hotkeys.stop()
            self.hotkeys = None
        keys = self.settings['hotkeys']
        import recording
        recording.RESERVED = set(keys.values())  # never recorded as part of a macro
        listener = keyboard.GlobalHotKeys({
            f'<{keys["run"]}>': lambda: self.queue.put(('run_request', None)),
            f'<{keys["record_end"]}>': lambda: self.queue.put(('record_end_request', None)),
            f'<{keys["stop"]}>': lambda: self.queue.put(('stop', f'{keys["stop"].upper()} 단축키'))})
        listener.start()
        self.hotkeys = listener

    def hotkey_name(self, action):
        return self.settings['hotkeys'][action].upper()

    def remember_project(self, path):
        stored.remember(self.settings, path)
        self.save_settings()

    def recent_entries(self):
        entries = []
        for text in self.settings['recent'][:8]:
            path = Path(text)
            label = path.name if len(path.name) < 48 else path.name[:45] + '…'
            entries.append((f'최근 · {label}', lambda p=path: self.open_recent(p), path.is_file(), False))
        return entries

    def open_recent(self, path):
        if not path.is_file():
            self.settings['recent'] = [p for p in self.settings['recent'] if Path(p) != path]
            self.save_settings()
            messagebox.showinfo('최근 프로젝트', '파일을 찾을 수 없어 목록에서 뺐습니다.', parent=self)
            return
        if self.editable() and self.abandon():
            self.read(path)

    def settings_dialog(self):
        if not self.editable():
            return
        win = self.dialog('설정')
        body = tk.Frame(win, padx=16, pady=14)
        body.pack(fill='both', expand=True)
        tk.Label(body, text='단축키', font=('맑은 고딕', 10, 'bold')).grid(row=0, column=0, sticky='w')
        choices = {}
        for row, (action, label) in enumerate(HOTKEY_LABELS.items(), 1):
            tk.Label(body, text=label).grid(row=row, column=0, sticky='w', pady=3)
            var = tk.StringVar(value=self.hotkey_name(action))
            ttk.Combobox(body, textvariable=var, values=[k.upper() for k in stored.KEYS],
                         state='readonly', width=6).grid(row=row, column=1, sticky='w', padx=(12, 0))
            choices[action] = var
        options = {}
        for row, (key, label) in enumerate([
                ('tray_on_close', '닫기(X)를 누르면 알림 영역으로 숨기기'),
                ('hide_while_running', '실행하는 동안 창을 알림 영역으로 숨기기'),
                ('update_check', '하루 한 번 새 버전 확인')], 5):
            var = tk.BooleanVar(value=self.settings[key])
            tk.Checkbutton(body, text=label, variable=var).grid(row=row, column=0, columnspan=2, sticky='w')
            options[key] = var
        note = tk.Label(body, text='', fg='#a92743')
        note.grid(row=9, column=0, columnspan=2, sticky='w', pady=(6, 0))

        def done():
            keys = {action: var.get().lower() for action, var in choices.items()}
            if len(set(keys.values())) != len(keys):
                note.configure(text='단축키가 서로 겹치지 않게 골라 주세요.')
                return
            self.settings['hotkeys'] = keys
            for key, var in options.items():
                self.settings[key] = bool(var.get())
            self.save_settings()
            try:
                self.start_hotkeys()
            except (OSError, RuntimeError) as error:
                self.status.configure(text=f'전역 단축키 · {report("전역 단축키", error)}')
            if (self.settings['tray_on_close'] or self.settings['hide_while_running']) and self.tray is None:
                self.start_tray()
            win.destroy()

        buttons = tk.Frame(body)
        buttons.grid(row=10, column=0, columnspan=2, sticky='e', pady=(12, 0))
        self.button(buttons, '취소', win.destroy).pack(side='right')
        self.button(buttons, '저장', done, True).pack(side='right', padx=(0, 8))

    # ----- tray -------------------------------------------------------------
    def start_tray(self):
        """Notification-area icon. pystray runs its own message loop thread;
        every menu choice goes through the editor's queue."""
        if self.tray is not None:
            return True
        try:
            import pystray
            from PIL import Image, ImageDraw
            icon_file = Path(__file__).with_name('image-macro.ico')
            if icon_file.is_file():
                picture = Image.open(icon_file)
            else:
                picture = Image.new('RGB', (64, 64), '#244ed0')
                ImageDraw.Draw(picture).rectangle((16, 16, 48, 48), outline='white', width=5)
            send = lambda kind: (lambda icon, item: self.queue.put(('tray', kind)))
            menu = pystray.Menu(
                pystray.MenuItem('창 열기', send('show'), default=True),
                pystray.MenuItem('실행 시작', send('run')),
                pystray.MenuItem('실행 정지', send('stop')),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem('끝내기', send('quit')))
            self.tray = pystray.Icon('ImageMacro', picture, 'Image Macro', menu)
            self.tray.run_detached()
            return True
        except Exception as error:
            self.tray = None
            log_error('알림 영역 아이콘', error)
            return False

    def stop_tray(self):
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception as error:
                log_error('알림 영역 아이콘 닫기', error)
            self.tray = None

    def show_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def hide_to_tray(self):
        if self.start_tray():
            self.withdraw()
            return True
        return False

    def tray_event(self, kind):
        if kind == 'show':
            self.show_window()
        elif kind == 'run':
            self.run_request()
        elif kind == 'stop':
            self.stop('알림 영역 메뉴')
        elif kind == 'quit':
            self.quitting = True
            self.show_window()
            self.close()

    def run_request(self):
        if self.recorder:
            return
        if self.runner:
            self.status.configure(text='이미 실행 중입니다.')
            return
        if not self.runnable_tabs():
            self.status.configure(text='실행할 단계가 없습니다.')
            return
        self.run()

    # ----- schedules --------------------------------------------------------
    def check_schedules(self):
        items = self.project.get('schedules') or []
        opened, self.project_opened = self.project_opened, False
        if not items:
            return
        due = due_schedules(items, datetime.now(), self.schedule_marks, opened)
        if not due:
            return
        label = schedule_label(items[due[0]])
        if not self.editable():
            self.event('log', f'예약 실행 ({label}) · 이미 실행 중이거나 녹화 중이라 건너뜀')
            return
        self.status.configure(text=f'예약 실행 시작 · {label}')
        self.run()
        if self.runner:
            self.event('log', f'예약 실행 시작 · {label}')

    def schedule_dialog(self):
        if not self.editable():
            return
        items = [dict(item) for item in self.project.get('schedules') or []]
        win = self.dialog('예약 실행')
        body = tk.Frame(win, padx=16, pady=14)
        body.pack(fill='both', expand=True)
        tk.Label(body, text='이 프로젝트가 열려 있는 동안 정해진 때에 실행합니다.\n'
                            '이미 실행 중이면 그 차례는 건너뜁니다.', justify='left').pack(anchor='w')
        listing = tk.Listbox(body, height=6, width=34)
        listing.pack(fill='x', pady=(10, 6))

        def refresh():
            listing.delete(0, 'end')
            for item in items:
                listing.insert('end', schedule_label(item) + ('' if item.get('enabled', True) else ' (꺼짐)'))
        refresh()
        add = tk.Frame(body)
        add.pack(fill='x')
        kind = tk.StringVar(value='daily')
        at = tk.StringVar(value=datetime.now().strftime('%H:%M'))
        minutes = tk.StringVar(value='30')
        for text, value in [('매일', 'daily'), ('간격', 'every'), ('열 때', 'open')]:
            tk.Radiobutton(add, text=text, value=value, variable=kind).pack(side='left')
        tk.Entry(add, textvariable=at, width=6).pack(side='left', padx=(8, 2))
        tk.Label(add, text='시각').pack(side='left')
        tk.Entry(add, textvariable=minutes, width=5).pack(side='left', padx=(8, 2))
        tk.Label(add, text='분마다').pack(side='left')
        note = tk.Label(body, text='', fg='#a92743')
        note.pack(anchor='w')

        def append():
            item = dict(kind=kind.get(), enabled=True)
            if item['kind'] == 'daily':
                item['time'] = at.get().strip().zfill(5)
            elif item['kind'] == 'every':
                try:
                    item['minutes'] = int(minutes.get())
                except ValueError:
                    item['minutes'] = 0
            try:
                core.validate_schedules(dict(schedules=items + [item]))
            except ValueError:
                note.configure(text='시각은 13:30처럼, 간격은 1~1440분으로 적어 주세요. (최대 20개)')
                return
            note.configure(text='')
            items.append(item)
            refresh()

        def remove():
            for index in reversed(listing.curselection()):
                del items[index]
            refresh()

        def toggle():
            for index in listing.curselection():
                items[index]['enabled'] = not items[index].get('enabled', True)
            refresh()

        def done():
            self.snapshot()
            self.project['schedules'] = items
            self.schedule_marks.clear()
            self.update_header()
            win.destroy()

        row = tk.Frame(body)
        row.pack(fill='x', pady=(8, 0))
        self.button(row, '추가', append).pack(side='left')
        self.button(row, '켜기/끄기', toggle).pack(side='left', padx=6)
        self.button(row, '삭제', remove).pack(side='left')
        self.button(row, '취소', win.destroy).pack(side='right')
        self.button(row, '저장', done, True).pack(side='right', padx=(0, 8))

    # ----- run records ------------------------------------------------------
    def keep_run_record(self):
        if not self.log:
            return
        try:
            save_run_record(list(self.log), self.run_status)
        except OSError as error:
            log_error('실행 기록 저장', error)

    def open_run_folder(self):
        try:
            os.startfile(run_folder())
        except OSError as error:
            messagebox.showerror('실행 기록', report('실행 기록 폴더', error), parent=self)

    def export_log(self, parent=None):
        name = filedialog.asksaveasfilename(parent=parent or self, defaultextension='.txt',
                                            initialfile=f'실행기록-{datetime.now():%Y%m%d-%H%M}.txt',
                                            filetypes=[('텍스트', '*.txt')])
        if not name:
            return
        try:
            Path(name).write_text('\n'.join(self.log) + '\n', encoding='utf-8')
        except OSError as error:
            messagebox.showerror('내보내기', report('실행 기록 내보내기', error), parent=parent or self)

    # ----- learned looks ----------------------------------------------------
    LEARNED_NAME = '실행 중 찾은 모양'
    LEARNED_KEEP = 3

    def toggle_keep_learned(self):
        self.snapshot()
        self.project['keep_learned'] = not self.project.get('keep_learned', False)
        self.update_header()
        self.status.configure(text='찾은 모양을 프로젝트에 저장합니다.' if self.project['keep_learned']
                              else '찾은 모양을 이번 실행에만 씁니다.')

    def keep_learned_looks(self, runner):
        """After a run: add the looks it learned to their steps as other
        looks (at most LEARNED_KEEP per step, never past 8 in all)."""
        if not self.project.get('keep_learned') or runner is None:
            return 0
        runners = list(runner.runners.values()) if hasattr(runner, 'runners') else [runner]
        if not any(getattr(item, 'learned_images', None) for item in runners):
            return 0
        self.snapshot()
        added = 0
        for item in runners:
            for sid, image, dpi in list(getattr(item, 'learned_images', {}).values()):
                found = None
                for index in range(tab_count(self.project)):
                    found = self.locate(sid, tab_steps(self.project, index))
                    if found:
                        break
                if not found:
                    continue
                step = found[2]
                looks = step.setdefault('alternates', [])
                kept = [uid for uid in looks
                        if self.project['images'].get(uid, {}).get('name') == self.LEARNED_NAME]
                if len(looks) >= 8:
                    if not kept:
                        continue
                    looks.remove(kept[0])
                    self.project['images'].pop(kept[0], None)
                elif len(kept) >= self.LEARNED_KEEP:
                    looks.remove(kept[0])
                    self.project['images'].pop(kept[0], None)
                try:
                    uid = self.asset(image, self.LEARNED_NAME)
                except ValueError:
                    continue
                self.project['images'][uid]['dpi'] = dpi
                looks.append(uid)
                added += 1
        if added:
            self.preview_cache.clear()
            self.event('log', f'실행 중 찾은 모양 {added}개를 단계에 저장했습니다. 프로젝트를 저장하면 남습니다.')
        return added

    # ----- new version notice -----------------------------------------------
    def check_update_later(self, force=False):
        if not force and (not self.settings['update_check'] or
                          time.time() - self.settings['last_update_check'] < UPDATE_EVERY):
            return
        current = version_number(self.APP_VERSION)

        def work():
            try:
                request = urllib.request.Request(RELEASES, headers={
                    'User-Agent': 'ImageMacro', 'Accept': 'application/vnd.github+json'})
                with urllib.request.urlopen(request, timeout=6) as response:
                    data = json.loads(response.read(200_000).decode('utf-8'))
                tag = str(data.get('tag_name', ''))[:40]
                page = str(data.get('html_url', ''))
                if not page.startswith(RELEASE_PAGE):
                    page = RELEASE_PAGE
                newer = version_number(tag) > current
                self.queue.put(('update_result', (tag if newer else '', page, force)))
            except urllib.error.HTTPError as error:
                # The server answered but gave no release (for example the
                # repository is not public): not a connection problem.
                log_error('새 버전 확인', error)
                if force:
                    self.queue.put(('update_result', (False, '', force)))
            except Exception as error:
                log_error('새 버전 확인', error)
                if force:
                    self.queue.put(('update_result', (None, '', force)))
        threading.Thread(target=work, daemon=True).start()

    def update_result(self, tag, page, force):
        self.settings['last_update_check'] = time.time()
        self.save_settings()
        if tag is None:
            messagebox.showinfo('새 버전 확인', '지금은 확인할 수 없습니다. 인터넷 연결을 확인하세요.', parent=self)
            return
        if tag is False:
            messagebox.showinfo('새 버전 확인', '배포 정보를 받지 못했습니다. 배포 페이지에서 직접 확인하세요.', parent=self)
            return
        if not tag:
            if force:
                messagebox.showinfo('새 버전 확인', '지금 쓰는 판이 최신입니다.', parent=self)
            return
        if tag == self.settings['skipped_version'] and not force:
            return
        if messagebox.askyesno('새 버전', f'새 판 {tag}이(가) 나왔습니다. 내려받는 페이지를 열까요?\n'
                                        '(아니요를 누르면 이 판은 다시 알리지 않습니다.)', parent=self):
            webbrowser.open(page)
        else:
            self.settings['skipped_version'] = tag
            self.save_settings()

    def extra_event(self, kind, value):
        if kind == 'run_request':
            self.run_request()
        elif kind == 'tray':
            self.tray_event(value)
        elif kind == 'update_result':
            self.update_result(*value)
        else:
            return False
        return True
