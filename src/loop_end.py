"""What ends a repeat, as the settings panel shows it (12-24): '이미지가 보이면'
and '이미지가 사라지면' take one picture or several.

The project keeps what the run has always read: one picture in 'watch', several
as the conditions of 'end_group'. An older group that says more than that
(seen and gone mixed, 'N of them', held for a time) stays as it is. No Tk."""
import copy

import combo
from words import after

# Where a condition looks: the same keys as a step's own search area.
SCOPE = ('roi', 'roi_rel', 'monitor', 'scope_auto', 'window_scope', 'scope_explicit', 'window')
STATES = {'appear': 'on', 'disappear': 'off'}


def images(step):
    """Every picture that ends this repeat (or ends it before its count)."""
    if step.get('end', 'count') == 'combo':
        return [c.get('image') for c in combo.leaves((step.get('end_group') or {}).get('conditions'))]
    return [step['watch']] if step.get('watch') else []


def read(step):
    """(kind, pictures, 'all' or 'any'), or None for an older group that has
    to be shown in words."""
    end = step.get('end', 'count')
    if end != 'combo':
        return end, images(step), 'all'
    group = step.get('end_group') or {}
    rows = group.get('conditions') or []
    if not rows:
        return 'appear', [], 'all'
    states = {'?' if combo.is_group(c) else c.get('state') for c in rows}
    kind = next((k for k, state in STATES.items() if states == {state}), None)
    if kind is None or group.get('match', 'all') not in ('all', 'any') or group.get('timing', 'now') != 'now':
        return None
    return kind, images(step), group.get('match', 'all')


def write(step, kind, pictures=(), match='all'):
    """Change the step in place. Another ending than by pictures keeps none."""
    old = step.pop('end_group', None) or {}
    pictures = list(dict.fromkeys(pictures)) if kind in STATES else []
    if len(pictures) < 2:
        step.update(end=kind, watch=pictures[0] if pictures else '', watch_action='break')
        if old:
            step.update({k: copy.deepcopy(old[k]) for k in SCOPE if k in old})
        return
    place = old or step
    group = {k: copy.deepcopy(place.get(k)) for k in SCOPE if k in place}
    group['conditions'] = [dict(image=uid, state=STATES[kind]) for uid in pictures]
    if match == 'any':
        group['match'] = 'any'
    step.update(end='combo', watch='', watch_action='break', end_group=group)


def words(step, name):
    """'‘확인’ 외 1개가 모두 보이면 끝냄', or '' when no picture ends it.
    name(uid) -> what a picture is called."""
    said = read(step)
    if said is None:
        return '따로 정한 조건이 맞으면 끝냄'
    kind, pictures, match = said
    if not pictures:
        return ''
    first = name(pictures[0])
    more = f' 외 {len(pictures) - 1}개가 ' + ('하나라도' if match == 'any' else '모두') if len(pictures) > 1 else after(first, '이', '가')
    return f'‘{first}’{more} ' + ('사라지면' if kind == 'disappear' else '보이면') + ' 끝냄'
