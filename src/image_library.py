"""The user's own pictures, kept apart from every work (12-24).

What is captured or opened is kept here too, on this PC only, so a new work
can use it without capturing it again. A work still holds its own copy: what
is renamed or removed here changes no work, and a work opens on another PC.

    <settings folder>/library/index.json        names and folders
                              <id>.json         one picture with its cut-out
                              <id>.png          the same, small, for the list
                              trash/            removed since the page was opened

The id is made from the pixels, so the same picture is kept once. The index
can be lost: what is on the disk without a line in it is read again. No Tk."""
import contextlib
import copy
import errno
import hashlib
import io
import json
import re
import threading
import time
from pathlib import Path

from PIL import Image

import core
import durable
import settings

NAME, SMALL = 60, 256
ID = re.compile(r'[0-9a-f]{40}')
UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def picture_id(asset):
    out = hashlib.sha1()
    for key in ('data', 'mask', 'alpha'):
        out.update((asset.get(key) or '').encode('ascii') + b'|')
    return out.hexdigest()


def clean_name(name, instead='이미지'):
    return ' '.join(str(name or '').split())[:NAME] or instead


def seen(asset):
    """The picture without its removed background (RGBA)."""
    im = core.decode_image(asset['data']).convert('RGBA')
    cut = asset.get('mask') or asset.get('alpha')
    if cut:
        im.putalpha(core.decode_mask(cut).convert('L').resize(im.size))
    return im


class Store:
    def __init__(self, folder=None):
        self.folder = Path(folder) if folder else settings.path().parent / 'library'
        self.lock = threading.RLock()
        self.items = None               # {id: dict(id, name, folder, added, size)}, oldest first
        self.folders = []
        self.gone = []                  # removed last: can come back until the trash is emptied
        self.dropped = {}               # and the folders that went with them: {name: ids that were in it}
        self.unsure = 0                 # the list is there and could not be read just now: when it was tried
        self.serial = 0                 # goes up with every change

    # -- reading --------------------------------------------------------------------
    def read(self):
        with self.lock:
            if self.items is None or self.unsure and time.monotonic() - self.unsure > 1:
                if self.items is None:
                    self.empty_trash()
                held = self.unsure
                self.items, self.folders = self._index()
                self.serial += bool(held and not self.unsure)      # the page shows them again
                for path in sorted(self.folder.glob('*.json')) if self.folder.is_dir() else ():
                    if ID.fullmatch(path.stem) and path.stem not in self.items:
                        try:
                            kept = json.loads(path.read_text(encoding='utf-8'))
                            self.items[path.stem] = self._item(path.stem, kept['asset'], kept.get('name'), kept.get('added'))
                        except (OSError, ValueError, KeyError, TypeError, AttributeError):
                            pass            # not a picture of this program: left alone
            return self.items

    def _index(self):
        """The list as it was written last, or the one before where that is damaged. While another program holds
        it, nothing is written over it (12-27: the folders and names were gone for good)."""
        self.unsure = 0
        for name in ('index.json', 'index.bak'):
            for again in range(4):
                try:
                    text = (self.folder / name).read_text(encoding='utf-8')
                    break
                except FileNotFoundError:
                    text = ''
                    break
                except UnicodeDecodeError:
                    text = '?'
                    break
                except OSError:
                    text = None
                    time.sleep(.03)
            if text is None:
                self.unsure = time.monotonic()
                return {}, []
            found = self._listed(text) if text else None
            if found is not None:
                return found
        return {}, []

    def _listed(self, text):
        try:
            data = json.loads(text)
            folders = [clean_name(f) for f in data['folders'] if isinstance(f, str)]
            items = {}
            for q in data['items']:
                if ID.fullmatch(q['id']) and (self.folder / f'{q["id"]}.json').is_file():
                    size = q.get('size')
                    items[q['id']] = dict(id=q['id'], name=clean_name(q.get('name')), folder=q.get('folder') if q.get('folder') in folders else '',
                                          added=float(q.get('added') or 0), size=[int(n) for n in size] if size else [0, 0])
            return items, folders
        except (OSError, ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _item(uid, asset, name, added=None):
        return dict(id=uid, name=clean_name(name), folder='', added=float(added or time.time()), size=list(core.image_size(asset['data'])))

    def listed(self, folder='', wanted=''):
        """The pictures of a folder ('' = those in none), newest first;
        wanted: part of a name, looked for in every folder."""
        wanted = wanted.strip().lower()
        with self.lock:
            found = [q for q in self.read().values() if (wanted in q['name'].lower() if wanted else q['folder'] == folder)]
        return sorted(found, key=lambda q: -q['added'])

    def get(self, uid):
        """A picture as a work keeps it, or None when its file is damaged."""
        try:
            asset = json.loads((self.folder / f'{uid}.json').read_text(encoding='utf-8'))['asset']
            asset['name'] = self.read()[uid]['name']
            core.validate(dict(core.project(), images={'a': asset}), ready=False)
            core.decode_image(asset['data'])
            return asset
        except Exception as error:
            from error_report import log_error
            log_error('이미지 라이브러리', error)
            return None

    def small(self, uid):
        """The picture for the list, or None."""
        path = self.folder / f'{uid}.png'
        try:
            with Image.open(path) as im:
                return im.convert('RGBA')
        except (OSError, ValueError):
            pass
        asset = self.get(uid)
        if asset is None:
            return None
        im = seen(asset)
        im.thumbnail((SMALL, SMALL), Image.Resampling.LANCZOS)
        try:
            data = io.BytesIO()
            im.save(data, format='PNG')
            path.write_bytes(data.getvalue())
        except OSError:
            pass                        # drawn again from the picture next time
        return im

    # -- changing -------------------------------------------------------------------
    def write(self):
        if self.unsure:
            raise PermissionError(errno.EACCES, 'the list of the library is held by another program')
        self.serial += 1
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / 'index.json'
        try:
            kept = path.read_text(encoding='utf-8')
            if self._listed(kept) is not None:
                durable.write_text(self.folder / 'index.bak', kept)
        except (OSError, UnicodeDecodeError):
            pass
        durable.write_text(path, json.dumps(
            dict(version=1, folders=self.folders, items=list(self.items.values())), ensure_ascii=False, indent=1))

    @contextlib.contextmanager
    def changing(self):
        """A change of the list that is written, or did not happen at all: it was shown as done although the disk had
        refused it, and was gone at the next start (12-27). moved: the files moved on the way, [(from, to)]."""
        with self.lock:
            self.read()
            kept, moved = ({uid: dict(q) for uid, q in self.items.items()}, list(self.folders), list(self.gone), dict(self.dropped)), []
            try:
                yield moved
                self.write()
            except OSError:
                self.items, self.folders, self.gone, self.dropped = kept
                for was, to in reversed(moved):
                    with contextlib.suppress(OSError):
                        to.replace(was)
                raise

    def add(self, asset, name=None, folder=''):
        """Keep a picture; the id it has. The same picture is kept once, with what was set for it last."""
        asset = copy.deepcopy(asset)
        uid, name = picture_id(asset), clean_name(name or asset.get('name'))
        with self.lock:
            if uid in self.read():
                old = self.get(uid)         # (None: its file is damaged, this one is whole)
                asset = {**(old or {}), **asset, 'name': self.items[uid]['name']}
                if asset != old:
                    self._keep(uid, asset, self.items[uid])
                return uid
            item = self._item(uid, asset, name)
            item['folder'] = folder if folder in self.folders else ''
            self.folder.mkdir(parents=True, exist_ok=True)
            self._keep(uid, asset, item)
            self.items[uid] = item
            self.write()
        self.small(uid)
        return uid

    def _keep(self, uid, asset, item):
        durable.write_text(self.folder / f'{uid}.json', json.dumps(dict(name=item['name'], added=item['added'], asset=asset), ensure_ascii=False))

    def rename(self, uid, name):
        if uid in self.read() and str(name).strip():
            with self.changing():
                self.items[uid]['name'] = clean_name(name)

    def move(self, ids, folder=''):
        with self.changing():
            for uid in ids:
                if uid in self.items:
                    self.items[uid]['folder'] = folder if folder in self.folders else ''

    def new_folder(self, name='새 폴더'):
        """A folder with this name, or with a number after it when there is one."""
        with self.changing():
            name = clean_name(name, '새 폴더')
            made, n = name, 2
            while made in self.folders:
                made, n = f'{name[:NAME - 4]} {n}', n + 1
            self.folders.append(made)
        return made

    def rename_folder(self, old, name):
        """False: there is one with that name already."""
        with self.lock:
            self.read()
            name = clean_name(name, old)
            if name == old or old not in self.folders:
                return True
            if name in self.folders:
                return False
            with self.changing():
                self.folders[self.folders.index(old)] = name
                for q in self.items.values():
                    if q['folder'] == old:
                        q['folder'] = name
            return True

    def drop_folder(self, name):
        """The folder goes, its pictures stay (in no folder)."""
        with self.changing():
            self._unfold(name)

    def _unfold(self, name):
        if name in self.folders:
            self.folders.remove(name)
            for q in self.items.values():
                if q['folder'] == name:
                    q['folder'] = ''

    def remove(self, ids, folders=()):
        """Take pictures away, and folders (what else is in those stays, in none); bring_back() undoes the
        last time. Returns how many pictures."""
        with self.lock:
            self.read()
            if self.unsure:
                self.write()                # says so, before anything is moved
            self.empty_trash()
            trash = self.folder / 'trash'
            with self.changing() as moved:
                self.dropped = {name: [q['id'] for q in self.items.values() if q['folder'] == name] for name in folders if name in self.folders}
                for name in self.dropped:
                    self._unfold(name)
                for uid in ids:
                    if uid not in self.items:
                        continue
                    trash.mkdir(parents=True, exist_ok=True)
                    was, to = self.folder / f'{uid}.json', trash / f'{uid}.json'
                    was.replace(to)
                    moved.append((was, to))
                    self.gone.append(self.items.pop(uid))
            for q in self.gone:
                with contextlib.suppress(OSError):
                    (self.folder / f'{q["id"]}.png').unlink(missing_ok=True)
            return len(self.gone)

    def bring_back(self):
        with self.changing() as moved:
            self.folders += [name for name in self.dropped if name not in self.folders]
            for q in self.gone:
                was, to = self.folder / 'trash' / f'{q["id"]}.json', self.folder / f'{q["id"]}.json'
                try:
                    was.replace(to)
                    moved.append((was, to))
                    self.items[q['id']] = dict(q, folder=q['folder'] if q['folder'] in self.folders else '')
                except OSError:
                    pass
            for name, ids in self.dropped.items():
                for uid in ids:
                    if uid in self.items and not self.items[uid]['folder']:
                        self.items[uid]['folder'] = name
            self.gone, self.dropped = [], {}
        return len(moved)

    def empty_trash(self):
        """Removed pictures are really gone (a capture may show something private)."""
        with self.lock:
            self.gone, self.dropped = [], {}
            trash = self.folder / 'trash'
            for path in trash.glob('*.json') if trash.is_dir() else ():
                if ID.fullmatch(path.stem):
                    path.unlink(missing_ok=True)

    def export(self, uid, folder):
        """The picture as a png file there, never over another file; its path."""
        asset = self.get(uid)
        if asset is None:
            raise ValueError('이미지를 읽을 수 없어요.')
        im = seen(asset)
        stem = UNSAFE.sub('_', asset['name']).strip(' .') or '이미지'
        for n in range(1, 10000):
            path = Path(folder) / f'{stem}{"" if n == 1 else f" ({n})"}.png'
            try:
                with open(path, 'xb') as f:
                    (im if im.getextrema()[3][0] < 255 else im.convert('RGB')).save(f, format='PNG')
                return path
            except FileExistsError:
                continue
        raise OSError('같은 이름의 파일이 너무 많아요.')
