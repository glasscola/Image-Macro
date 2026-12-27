"""Editor conveniences: kept settings, configurable hotkeys, recent projects,
and the tray icon (scheduled runs: schedules.py).

Each piece degrades quietly: if the tray library, the network or the settings
folder is unavailable, the editor keeps working without it."""
import tkinter as tk
from pathlib import Path

import at_once
import message_box as messagebox
import settings as stored
from error_report import log_error


def on_a_screen(geometry):
    """Whether its title line can be reached: a second screen may be gone since the window was closed there (T132)."""
    import re
    from desktop import monitors
    found = re.fullmatch(r'(\d+)x(\d+)\+(-?\d+)\+(-?\d+)', geometry)
    if found is None:
        return True                     # only a size: Windows places it
    wide, _, x, y = map(int, found.groups())
    try:
        rects = [m['rect'] for m in monitors()]
    except Exception:
        return True
    return any(min(x + wide, l + w) - max(x, l) >= 120 and t - 20 <= y <= t + h - 40 for l, t, w, h in rects)


def within_screen(geometry):
    """The same window with its X where it can be pressed: another screen may be smaller (12-27)."""
    import re
    from desktop import monitors
    found = re.fullmatch(r'(\d+)x(\d+)\+(-?\d+)\+(-?\d+)', geometry)
    if found is None:
        return geometry
    wide, high, x, y = map(int, found.groups())
    try:
        rects = [m['rect'] for m in monitors()]
    except Exception:
        return geometry
    if not rects or any(l <= x + wide - 30 <= l + w and t <= y + 15 <= t + h for l, t, w, h in rects):
        return geometry
    l, t, w, h = max(rects, key=lambda r: min(x + wide, r[0] + r[2]) - max(x, r[0]))
    wide, high = min(wide, w - 20), min(high, h - 100)
    return f'{wide}x{high}+{max(l, min(x, l + w - wide - 20))}+{max(t, min(y, t + h - high - 100))}'


class AppExtras:
    # ----- settings and hotkeys -------------------------------------------
    def load_settings(self):
        self.settings = stored.load()
        self.tray = None
        self.quitting = False
        self.schedule_marks = {}
        self.project_opened = False
        try:
            if not on_a_screen(self.settings['geometry']):
                self.settings['geometry'] = stored.DEFAULTS['geometry']
            self.settings['geometry'] = within_screen(self.settings['geometry'])
            self.geometry(self.settings['geometry'])
            if self.settings['zoomed']:
                self.after_idle(self.state, 'zoomed')
        except tk.TclError:
            pass

    def save_settings(self):
        try:
            # Only a window that is on screen has a real size (before that Tk says 1x1).
            if self.state() == 'normal' and self.winfo_ismapped() and self.winfo_width() >= 300:
                self.settings['geometry'] = self.geometry()
            if self.winfo_ismapped() and self.state() in ('normal', 'zoomed'):
                self.settings['zoomed'] = self.state() == 'zoomed'
        except tk.TclError:
            pass
        return stored.save(self.settings)

    def start_hotkeys(self):
        from win_input import HotKeys
        if self.hotkeys is not None:
            self.hotkeys.stop()
            self.hotkeys = None
        keys = self.settings['hotkeys']
        import recording
        recording.RESERVED = set(keys.values())  # never recorded as part of a macro
        listener = HotKeys({
            keys["run"]: lambda: self.queue.put(('run_request', None)),
            keys["record_end"]: lambda: self.queue.put(('record_end_request', None)),
            keys["stop"]: lambda: (self.stop_at_once(), self.queue.put(('stop', f'{keys["stop"].upper()} 단축키')))})
        listener.start()
        self.hotkeys = listener

    def try_hotkeys(self, wait=3):
        """start_hotkeys(), and again by itself while Windows (or a program that
        guards it) refuses: nothing the user could do about it, so the foot of
        the window only tells that the keys are off (12-24)."""
        job, self.hotkey_job = getattr(self, 'hotkey_job', None), None
        if job is not None:
            self.after_cancel(job)
        try:
            self.start_hotkeys()
        except (OSError, RuntimeError) as error:
            if wait == 3:                  # once, not at every try
                log_error('전역 단축키', error)
            self.hotkey_job = self.after(wait * 1000, self.try_hotkeys, min(60, wait * 2))
        self.show_hotkeys()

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
            entries.append((f'최근: {label}', lambda p=path: self.open_recent(p), path.is_file(), False))
        return entries

    def open_recent(self, path):
        if not path.is_file():
            from start_page import forget
            forget(self, path)
            messagebox.showinfo('최근 작업', '파일을 찾을 수 없어 목록에서 뺐어요.', parent=self)
            return
        if self.editable() and self.abandon():
            self.read(path)

    def settings_dialog(self):
        from settings_window import open_settings
        open_settings(self)

    # ----- tray -------------------------------------------------------------
    def start_tray(self):
        """Notification-area icon (own Win32 code, win_tray.py, in place of
        pystray). It runs its own message loop thread; every menu choice goes
        through the editor's queue."""
        if self.tray is not None:
            return True
        try:
            from win_tray import Tray
            icon_file = Path(__file__).with_name('image-macro.ico')
            send = lambda kind: (lambda: self.queue.put(('tray', kind)))
            tray = Tray(icon_file if icon_file.is_file() else None, 'Image Macro', [
                ('창 열기', send('show'), True),
                ('실행 시작', send('run')),
                ('실행 정지', send('stop')),
                None,
                ('끝내기', send('quit'))])
            tray.run_detached()
            self.tray = tray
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

    def deiconify(self):
        if self.state() == 'normal':
            return super().deiconify()
        at_once.come_back(self, super().deiconify)      # black for .05 s after a recording (12-26)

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
            self.show_window()
            if self.grab_current() is None:         # a question is open already: that one is answered first
                self.quitting = True
                self.close()

    def run_request(self):
        if self.recorder:
            return
        if self.runner:
            self.status.configure(text='이미 실행 중이에요.')
            return
        if self.busy or self.grab_current() or self.inspector.listening():
            self.refuse('지금 열린 창이나 확인을 마친 뒤 실행하세요.')
            return
        self.run_shown()

    # ----- events ------------------------------------------------------------
    def extra_event(self, kind, value):
        if kind == 'run_request':
            self.run_request()
        elif kind == 'tray':
            self.tray_event(value)
        elif kind == 'saved_itself':
            self.saved_itself(*value)
        else:
            return False
        return True
