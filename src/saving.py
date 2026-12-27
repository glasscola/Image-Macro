"""A work that has a file keeps itself saved (12-24): a few seconds after the
last change it is written into its own file, on a thread of its own.

What was in the file when it was opened (or last saved by hand) stays as the
first of the earlier versions (.bak1), however often the work saves itself, and
the menu of the work can go back to it. The file is left alone, and the user is
told, when somebody else changed it meanwhile or when it would need another
name; a recovery copy (autosave.py) is written then, as for a work without a
file."""
import copy
import threading
import time
from pathlib import Path

import core
import message_box as messagebox
from editor_menu import open_editor_menu
from error_report import log_error, public_message

TRIES = 4
WHY = {'changed': '다른 곳에서 이 파일을 바꿔 자동 저장을 멈췄어요. 지금 내용으로 바꾸려면 Ctrl+S를 누르세요.',
       'form': '새 조건이 들어 있어 새 파일로 저장해야 해요. Ctrl+S를 누르세요.',
       'failed': '자동 저장을 하지 못했어요. 디스크 공간과 폴더 권한을 확인하세요.'}


def stamp(path):
    """What tells that a file is still the one we know; None: not there."""
    try:
        found = Path(path).stat()
        return found.st_mtime_ns, found.st_size
    except (OSError, TypeError):
        return None


def version_words(when):
    """'12월 24일 오후 6:20' for a file time."""
    at = time.localtime(when)
    return f'{at.tm_mon}월 {at.tm_mday}일 {"오전" if at.tm_hour < 12 else "오후"} {at.tm_hour % 12 or 12}:{at.tm_min:02d}'


class Saving:
    def start_saving(self):
        self.save_lock = threading.Lock()      # one writer of the file at a time
        self.save_ticket = 0                   # a write that is no longer the newest does nothing
        self.file_stamp = None                 # None: this work does not save itself
        self.version_kept = False              # .bak1 already holds what was opened
        self.save_failures = 0

    def file_settled(self):
        """The work was opened, begun or saved by hand: self.path is what counts now."""
        with self.save_lock:
            self.save_ticket += 1
            self.file_stamp = stamp(self.path) if self.path else None
            self.version_kept = False
            self.save_failures = 0

    def saves_itself(self):
        return bool(self.path and self.settings['autosave'] and self.file_stamp is not None)

    def save_word(self):
        """Beside the work's name."""
        if not self.dirty:
            return '저장됨' if self.path else ''
        return '저장 중' if self.saves_itself() and self.making is None else '저장 안 됨'

    def save_tip(self):
        """How this work is kept (the user asked how it saves itself, 12-27)."""
        if not self.path:
            return '한 번 저장하면 그 뒤로는 고칠 때마다 저절로 저장돼요' if self.settings['autosave'] else '‘새 작업’을 누르고 ‘저장’을 누르세요'
        if self.saves_itself() and self.making is not None:
            return '노드로 돌아가면 저절로 저장돼요'
        if self.saves_itself():
            return '고치고 5초 뒤에 저절로 저장돼요'
        return '저절로 저장하지 않아요. Ctrl+S를 눌러 저장하세요'

    def write_file(self, data, path):
        """Under save_lock. '' when it is written, else a key of WHY."""
        try:
            if stamp(path) != self.file_stamp:
                return 'changed'
            if core.needs_v2(data) and core.file_version(path) == 1:
                return 'form'
            core.save(data, path, keep=not self.version_kept)
        except Exception as error:
            log_error('자동 저장', error)
            return 'failed'
        self.version_kept = True
        self.file_stamp = stamp(path)
        return ''

    def autosave_now(self):
        """Some seconds after the last change (poll)."""
        if self.making is not None:         # the file waits until the user is back in the nodes; what is made so far is not lost either
            self.write_recovery(self.making.with_it(self.tab_steps, self.project['images']))
            return
        if not self.saves_itself():
            self.write_recovery()
            return
        data, path = copy.deepcopy(self.project), self.path
        data['editor_view'] = self.kept_view()
        self.save_ticket += 1
        ticket = self.save_ticket

        def work():
            with self.save_lock:
                if ticket != self.save_ticket:
                    return
                why = self.write_file(data, path)
            self.queue.put(('saved_itself', (ticket, why, data.get('version'))))
        threading.Thread(target=work, daemon=True, name='Image Macro save').start()

    def saved_itself(self, ticket, why, version):
        if self.making is not None:         # it is of the work that waits
            self.after(500, self.saved_itself, ticket, why, version)
            return
        if ticket != self.save_ticket:
            return
        if why:
            self.not_saved(why)
            return
        self.save_failures = 0
        if version:
            self.project['version'] = version
        if not self.autosave_wait.dirty:       # nothing was changed while it was written
            self.dirty = False
            self.drop_recovery(self.path)
        self.fit_top()

    def not_saved(self, why):
        self.write_recovery()
        self.save_failures += 1
        if why != 'failed' or self.save_failures >= TRIES:
            self.file_stamp = None             # from here on only 저장 writes the file
        else:
            self.autosave_wait.touch()         # held for a moment by another program: once more
        self.fit_top()
        self.refuse(WHY[why])

    def save_before_leaving(self):
        """Closing or opening another work: written now, without a question.
        False when it could not be."""
        if not self.saves_itself():
            return False
        data = dict(self.project, editor_view=self.kept_view())
        with self.save_lock:
            self.save_ticket += 1
            why = self.write_file(data, self.path)
        if why:
            self.not_saved(why)
            return False
        self.project['version'] = data['version']
        self.dirty = False
        self.drop_recovery(self.path)
        return True

    # -- earlier versions ------------------------------------------------------------
    def earlier_versions(self):
        return core.backups(self.path) if self.path else []

    def earlier_menu(self):
        found = [(q, q.stat().st_mtime) for q in self.earlier_versions()]
        words = [version_words(when) for _, when in found]
        if len(set(words)) < len(words):        # two of the same minute could not be told apart (12-27)
            words = [f'{word} {time.localtime(when).tm_sec}초' for word, (_, when) in zip(words, found)]
        rows = [(word + '에 저장한 내용', lambda b=q: self.go_back(b), True, False) for word, (q, _) in zip(words, found)]
        if rows and self.editable():
            open_editor_menu(self, self.file_button, rows)

    def go_back(self, backup):
        """Show an earlier version; the present one becomes the newest of the earlier ones."""
        if not self.editable():
            return
        try:
            project = core.load(backup)        # first: saving the present one moves the names along
        except Exception as error:
            messagebox.showerror('이전에 저장한 내용을 열 수 없음', public_message(error), parent=self)
            return
        if not self.abandon():
            return
        self.take_project(project, self.path)
        self.dirty = True
        self.autosave_wait.touch()
        self.update_header()
        self.say('이전에 저장한 내용으로 되돌렸어요. 조금 전 내용도 같은 목록에 남아 있어요.')
