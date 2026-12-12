"""Settings kept between starts: recent projects, window place, hotkeys,
tray and update choices. Stored per Windows user in
%APPDATA%\\ImageMacro\\settings.json; a broken file means defaults."""
import json
import os
from pathlib import Path

KEYS = tuple(f'f{i}' for i in range(1, 13))
DEFAULTS = dict(recent=[], geometry='1060x720', hotkeys=dict(run='f9', stop='f10', record_end='f7'),
                tray_on_close=False, hide_while_running=False, update_check=True, last_update_check=0.,
                skipped_version='')
RECENT = 10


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
    for key in ('tray_on_close', 'hide_while_running', 'update_check'):
        if isinstance(data.get(key), bool):
            out[key] = data[key]
    if isinstance(data.get('last_update_check'), (int, float)):
        out['last_update_check'] = float(data['last_update_check'])
    if isinstance(data.get('skipped_version'), str) and len(data['skipped_version']) < 40:
        out['skipped_version'] = data['skipped_version']
    return out


def load():
    try:
        return _clean(json.loads(path().read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return _clean(None)


def save(values):
    try:
        target = path()
        temp = target.with_suffix('.tmp')
        temp.write_text(json.dumps(_clean(values), ensure_ascii=False, indent=1), encoding='utf-8')
        temp.replace(target)
    except OSError:
        pass  # settings are a convenience; never block the app


def remember(values, project_path):
    text = str(Path(project_path).resolve())
    values['recent'] = [text] + [p for p in values['recent'] if p.lower() != text.lower()]
    del values['recent'][RECENT:]
