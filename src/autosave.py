"""Automatic recovery copies (P0-05).

While a project is being edited the app writes a normal project file into
%LOCALAPPDATA%\\ImageMacro\\recovery\\<key>\\ every few seconds of idle time.
The user's own file and its .bak1..3 are never written here.

Layout (one folder per original file, key = sha1 of the absolute path):
    recovery/<key>/<session>-<YYYYmmdd-HHMMSS-fff>.imacro.json   the project
    recovery/<key>/<session>-<YYYYmmdd-HHMMSS-fff>.meta.json      sidecar
The sidecar holds {original, saved, session}; it is written (atomically)
before the project file and removed again when the project write fails, so
a project file without a sidecar means something went wrong and is listed as
broken. A recovery file is a plain project file: core.load opens it.

Each app start has its own session id. Files left by another session are
what a crash leaves behind; pending() lists them. Note: a second instance
that is still running also counts as "another session".

Debounce is pure timing logic polled from the app's existing poll loop.
No function here raises into the UI: errors become None/False and
Recovery.last_error (short Korean text)."""
import copy
import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path

KEEP = 10
LEFT = 3                    # newest copies kept of every work an earlier session left
MAX_NAME = 200
PROJECT_SUFFIX = '.imacro.json'
META_SUFFIX = '.meta.json'


def default_folder():
    base = os.environ.get('IMAGEMACRO_RECOVERY_DIR')
    if base:
        return Path(base)
    base = os.environ.get('LOCALAPPDATA') or os.environ.get('APPDATA') or str(Path.home())
    return Path(base) / 'ImageMacro' / 'recovery'


def count_steps(project):
    """Steps in all tabs, counting inside 'children' and 'otherwise'.
    Tolerant of raw JSON; None when the shape is not a project."""
    if not isinstance(project, dict) or not isinstance(project.get('steps'), list):
        return None

    def walk(steps):
        total = 0
        for s in steps if isinstance(steps, list) else ():
            if isinstance(s, dict) and not s.get('made_from'):        # (the node of a macro: the same steps again)
                total += 1 + walk(s.get('children')) + walk(s.get('otherwise'))
        return total
    total = walk(project['steps'])
    for tab in project.get('tabs') or ():
        if isinstance(tab, dict):
            total += walk(tab.get('steps'))
    return total


def _read_project(path):
    """Raw project JSON or None (missing, too big, not JSON, not a project)."""
    try:
        import core
        limit = getattr(core, 'MAX_PROJECT_BYTES', 200 * 1024 * 1024)
    except Exception:
        limit = 200 * 1024 * 1024
    try:
        path = Path(path)
        if path.stat().st_size > limit:
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get('format') != 'ImageMacro' or not isinstance(data.get('steps'), list):
        return None
    return data


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Recovery:
    def __init__(self, folder=None, session=None, keep=KEEP, clock=time.time):
        self.folder = Path(folder) if folder else default_folder()
        session = str(session) if session else uuid.uuid4().hex[:12]
        if not session.isalnum() or len(session) > 40:
            raise ValueError('session must be letters and digits')
        self.session = session
        self.keep = max(1, int(keep))
        self.clock = clock
        self.last_error = ''
        # T85: writes and clears one at a time; a write asked for before the
        # last clear of its file is dropped (it would bring back a copy the
        # user's save had just removed).
        self._lock = threading.Lock()
        self._cleared = {}

    def ticket(self, original_path):
        """Taken with the snapshot: write() drops the copy if the file's
        copies were cleared after this."""
        with self._lock:
            return self._cleared.get(self.key(original_path), 0)

    # -- naming ---------------------------------------------------------
    @staticmethod
    def key(original_path):
        if not original_path:
            return 'untitled'
        text = os.path.normcase(os.path.abspath(str(original_path)))
        return hashlib.sha1(text.encode('utf-8')).hexdigest()[:16]

    def check_target(self, path):
        """'' when path is a safe place inside the recovery folder, else a
        Korean reason. Relative paths are read from the recovery folder."""
        try:
            path = Path(path)
            if '..' in path.parts:
                return '복구 폴더 밖의 경로는 쓸 수 없어요.'
            if len(path.name) > MAX_NAME:
                return '파일 이름이 너무 길어요.'
            full = path if path.is_absolute() else self.folder / path
            root = self.folder.resolve()
            resolved = full.resolve()
            if resolved == root or not resolved.is_relative_to(root):
                return '복구 폴더 밖의 경로는 쓸 수 없어요.'
            if resolved.is_dir():
                return '같은 이름의 폴더가 있어요.'
        except (OSError, ValueError, RuntimeError):
            return '경로를 확인할 수 없어요.'
        return ''

    def _files(self, key_dir):
        """Project files in one key folder, oldest first (names sort by time)."""
        try:
            items = [p for p in key_dir.iterdir() if p.name.endswith(PROJECT_SUFFIX) and p.is_file()]
        except OSError:
            return []
        return sorted(items, key=lambda p: (p.name.split('-', 1)[-1], p.name))

    @staticmethod
    def _meta_of(path):
        return path.with_name(path.name[:-len(PROJECT_SUFFIX)] + META_SUFFIX)

    @staticmethod
    def _session_of(path):
        return path.name.split('-', 1)[0]

    # -- writing --------------------------------------------------------
    def write(self, project, original_path, ticket=None, owned=False):
        """Write one recovery copy; its path, or None (see last_error).
        owned: project is already a copy made for this write (not copied again)."""
        with self._lock:
            if ticket is not None and ticket != self._cleared.get(self.key(original_path), 0):
                return None         # cleared since the snapshot: nothing to keep
            return self._write(project, original_path, owned)

    def _write(self, project, original_path, owned):
        target = meta = None
        try:
            import core
            data = project if owned else copy.deepcopy(project)
            data['version'] = 2 if core.needs_v2(data) else 1
            core.validate(data, ready=False)
            text = json.dumps(data, ensure_ascii=False, indent=2)
            key_dir = self.folder / self.key(original_path)
            key_dir.mkdir(parents=True, exist_ok=True)
            now = self.clock()
            stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(now)) + f'-{int(now * 1000) % 1000:03d}'
            base, n = f'{self.session}-{stamp}', 1
            while (key_dir / (base + PROJECT_SUFFIX)).exists():
                n += 1
                base = f'{self.session}-{stamp}_{n}'
            target = key_dir / (base + PROJECT_SUFFIX)
            meta = key_dir / (base + META_SUFFIX)
            reason = self.check_target(target)
            if not reason and original_path:
                orig = Path(original_path).resolve()
                resolved = target.resolve()
                if resolved == orig or (resolved.parent == orig.parent and resolved.name.startswith(orig.name)):
                    reason = '원본 파일 자리에는 복구본을 쓰지 않아요.'
            if reason:
                self.last_error = reason
                return None
            info = dict(original=str(Path(original_path).resolve()) if original_path else None,
                        saved=now, session=self.session)
            self._atomic(meta, json.dumps(info, ensure_ascii=False))
            self._atomic(target, text)
        except OSError:
            self.last_error = '복구본을 저장하지 못했어요. 디스크 공간이나 권한을 확인하세요.'
            for p in (target, meta):
                if p is not None:
                    _remove(p)
            return None
        except Exception:   # validation of a half-edited project; never into the UI
            self.last_error = '지금 내용은 복구본으로 저장할 수 없어요.'
            return None
        self.last_error = ''
        self._prune(target.parent)
        return str(target)

    @staticmethod
    def _atomic(path, text):
        import durable
        durable.write_text(path, text)   # on the disk before the name is swapped (T72)

    def _works(self, key_dir):
        """{session: its project files, oldest first} of one key folder."""
        out = {}
        for p in self._files(key_dir):
            out.setdefault(self._session_of(p), []).append(p)
        return out

    def _prune(self, key_dir):
        """Counted for every session by itself (12-25): the works without a
        name share a folder, and a new one pushed out what a crash had left."""
        for session, files in self._works(key_dir).items():
            keep = self.keep if session == self.session else min(LEFT, self.keep)
            for old in files[:max(0, len(files) - keep)]:
                self.discard(old)

    # -- cleaning -------------------------------------------------------
    def discard(self, path):
        """Delete one recovery file and its sidecar. True when gone."""
        path = Path(path)
        if self.check_target(path) or not path.name.endswith(PROJECT_SUFFIX):
            return False
        _remove(self._meta_of(path))
        _remove(path)
        return not path.exists()

    def discard_work(self, path):
        """Delete every copy of the work this copy belongs to. True when gone."""
        path = Path(path)
        if self.check_target(path) or not path.name.endswith(PROJECT_SUFFIX):
            return False
        with self._lock:
            session = self._session_of(path)
            for p in self._works(path.parent).get(session, ()):
                self.discard(p)
            left = self._works(path.parent).get(session)
            try:
                path.parent.rmdir()     # only when empty
            except OSError:
                pass
        return not left

    def clear(self, original_path):
        """Delete this session's copies of one file (after a manual save or
        a clean close). Other sessions' copies stay."""
        key = self.key(original_path)
        with self._lock:
            self._cleared[key] = self._cleared.get(key, 0) + 1
            key_dir = self.folder / key
            for p in self._files(key_dir):
                if self._session_of(p) == self.session:
                    self.discard(p)
            try:
                key_dir.rmdir()     # only when empty
            except OSError:
                pass

    # -- after a crash --------------------------------------------------
    def pending(self):
        """Copies left by other sessions, newest first. A copy whose project
        or sidecar cannot be read is listed with broken=True."""
        out = [self._item(p, session) for key_dir in self._folders()
               for session, files in self._works(key_dir).items() if session != self.session for p in files]
        return sorted(out, key=lambda i: i['saved'] or 0, reverse=True)

    def pending_works(self):
        """The same, one line for a work: its newest copy that can be read.
        Older copies are not even opened (a copy holds all its pictures)."""
        out = []
        for key_dir in self._folders():
            for session, files in self._works(key_dir).items():
                if session != self.session:
                    item = next((i for i in (self._item(p, session) for p in reversed(files)) if not i['broken']), None)
                    if item:
                        out.append(item)
        return sorted(out, key=lambda i: i['saved'] or 0, reverse=True)

    def _folders(self):
        try:
            return [d for d in self.folder.iterdir() if d.is_dir()]
        except OSError:
            return []

    def _item(self, p, session):
        item = dict(path=str(p), original=None, saved=None, session=session, original_mtime=None,
                    original_exists=False, steps_recovery=None, steps_original=None,
                    newer=False, broken=False)
        try:
            info = json.loads(self._meta_of(p).read_text(encoding='utf-8'))
            saved = float(info['saved'])
            original = info.get('original')
            if original is not None and not isinstance(original, str):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            info = None
        data = _read_project(p)
        if info is None or data is None:
            try:
                item['saved'] = p.stat().st_mtime
            except OSError:
                pass
            item['broken'] = True
            return item
        item.update(original=original, saved=saved, steps_recovery=count_steps(data))
        if original:
            try:
                item['original_mtime'] = os.stat(original).st_mtime
                item['original_exists'] = True
            except OSError:
                pass
            if item['original_exists']:
                item['steps_original'] = count_steps(_read_project(original))
        # newer: the copy was written after the original was last saved
        # (an original that no longer exists counts as older)
        item['newer'] = item['original_mtime'] is None or saved > item['original_mtime']
        return item


class Debounce:
    """touch() on every edit; due() is True once, `delay` seconds after the
    last edit, unless saved() came first. No threads."""

    def __init__(self, delay=5.0, clock=time.monotonic):
        self.delay = float(delay)
        self.clock = clock
        self.dirty = False
        self.last = None

    def touch(self):
        self.dirty = True
        self.last = self.clock()

    def due(self):
        if self.dirty and self.clock() - self.last >= self.delay:
            self.dirty = False
            return True
        return False

    def saved(self):
        self.dirty = False
