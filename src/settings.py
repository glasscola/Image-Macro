"""Settings kept between starts: recent projects, window place, hotkeys,
and tray choices. Stored per Windows user in
%APPDATA%\\ImageMacro\\settings.json; a broken file means defaults."""
import json
import os
from pathlib import Path

KEYS = tuple(f'f{i}' for i in range(1, 13))
DEFAULTS = dict(recent=[], geometry='1060x720', hotkeys=dict(run='f9', stop='f10', record_end='f7'),
                tray_on_close=False, hide_while_running=False, corner_stop=False, keep_window=False,
                zoomed=False,        # as large as the screen when it was closed
                view='list', side_list=True, side_flow=False, inspector=True,
                favorites=[], tags={}, notices=True, notice_sound=False,
                # v69: 'auto' = a run uses the real mouse, 'manual' = each node has its own
                mouse_mode='auto',
                look='basic',        # 12-24: 'basic' or 'dark' (ui_theme.LOOKS)
                autosave=True)      # 12-24: a work with a file saves itself (saving.py)
RECENT = 10
FAVORITES = 30   # P0-05: pinned projects (kept even when they leave the recent list)


def path():
    base = os.environ.get('IMAGEMACRO_SETTINGS_DIR') or os.environ.get('APPDATA') or str(Path.home())
    folder = Path(base) / 'ImageMacro' if not os.environ.get('IMAGEMACRO_SETTINGS_DIR') else Path(base)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / 'settings.json'


def _usable_size(geometry):
    try:
        width, height = geometry.split('+')[0].split('x')
        return int(width) >= 300 and int(height) >= 240
    except ValueError:
        return False


def _clean(data):
    out = json.loads(json.dumps(DEFAULTS))
    if not isinstance(data, dict):
        return out
    recent = data.get('recent')
    if isinstance(recent, list):
        out['recent'] = [p for p in recent if isinstance(p, str) and len(p) < 1024][:RECENT]
    geometry = data.get('geometry')
    if isinstance(geometry, str) and len(geometry) < 40 and _usable_size(geometry):
        out['geometry'] = geometry
    hotkeys = data.get('hotkeys')
    if isinstance(hotkeys, dict):
        chosen = {k: v for k, v in hotkeys.items() if k in DEFAULTS['hotkeys'] and v in KEYS}
        merged = dict(DEFAULTS['hotkeys'], **chosen)
        if len(set(merged.values())) == len(merged):
            out['hotkeys'] = merged
    if data.get('view') in ('list', 'flow'):
        out['view'] = data['view']          # the view last used
    if data.get('mouse_mode') in ('auto', 'manual'):
        out['mouse_mode'] = data['mouse_mode']
    if data.get('look') in ('basic', 'dark'):
        out['look'] = data['look']
    favorites = data.get('favorites')
    if isinstance(favorites, list):
        out['favorites'] = [p for p in favorites if isinstance(p, str) and len(p) < 1024][:FAVORITES]
    tags = data.get('tags')
    if isinstance(tags, dict):
        out['tags'] = {k: [w for w in v if isinstance(w, str) and 0 < len(w) <= 20][:8] for k, v in list(tags.items())[:200]
                       if isinstance(k, str) and len(k) < 1024 and isinstance(v, list)}
    for key in ('zoomed', 'tray_on_close', 'hide_while_running', 'corner_stop', 'keep_window', 'side_list', 'side_flow',
                'inspector', 'notices', 'notice_sound', 'autosave'):
        if isinstance(data.get(key), bool):
            out[key] = data[key]
    return out


def load():
    try:
        return _clean(json.loads(path().read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return _clean(None)


def save(values):
    try:
        import durable
        durable.write_text(path(), json.dumps(_clean(values), ensure_ascii=False, indent=1))
        return True
    except OSError:
        return False  # settings are a convenience; never block the app


def remember(values, project_path):
    text = str(Path(project_path).resolve())
    values['recent'] = [text] + [p for p in values['recent'] if p.lower() != text.lower()]
    del values['recent'][RECENT:]
