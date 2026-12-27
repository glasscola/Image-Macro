"""What both editor views (list and flow) do to the one project.

No Tk here. Every function changes the project's own steps in place; App.edit
takes the undo copy before and puts it back when problems() finds something
new. The views only draw: neither keeps a project of its own.

Display groups: a top-level step carries step['group'] = id, the tab carries
view_groups = [{id, name, off?}]. They never change what runs, except that
switching a group off disables its steps and remembers (off) which were on.
"""
import copy
import uuid
from collections import namedtuple

import core
import key_node
import loop_end
from imacro_flow import validate_flow
from macro_tabs import tab_count, tab_name, tab_steps

Entry = namedtuple('Entry', 'step parent branch items pos depth')
BRANCHES = ('children', 'otherwise')
RECOGNISE = ('image', 'wait', 'find', 'condition')
YES_NO = ('image', 'condition', 'value_if', 'combo', 'area')     # kinds with both branches
CONTAINERS = YES_NO + ('loop',)


def options(project, tab):
    return project if tab == 0 else project['tabs'][tab - 1]


# -- looking things up ---------------------------------------------------------
def index(steps, parent=None, branch=None, depth=0, out=None):
    """{id: Entry} in the order the steps are written (parents first)."""
    out = {} if out is None else out
    for pos, s in enumerate(steps):
        out[s['id']] = Entry(s, parent, branch, steps, pos, depth)
        for name in BRANCHES:
            index(s[name], s, name, depth + 1, out)
    return out


def jump_targets(steps, uid):
    """The steps a failed step may go on to: those beside it, then the tab's own."""
    entry = index(steps).get(uid)
    near = [c for c in (entry.items if entry else ()) if c['id'] != uid]
    return near + [c for c in steps if c['id'] != uid and not any(c is n for n in near)]


def ancestors(entries, uid):
    out = []
    e = entries.get(uid)
    while e is not None and e.parent is not None:
        out.append((e.parent['id'], e.branch))
        e = entries[e.parent['id']]
    return out


def in_order(entries, ids):
    """ids in the written order, without those inside another chosen step."""
    ids = set(ids)
    return [uid for uid in entries if uid in ids and not any(a in ids for a, _ in ancestors(entries, uid))]


def top_of(entries, uid):
    chain = ancestors(entries, uid)
    return chain[-1][0] if chain else uid


def branch_names(kind):
    if kind in ('image', 'condition'):
        return '있을 때', '없을 때'
    if kind in ('value_if', 'combo', 'area'):
        return '맞을 때', '아닐 때'
    return '반복', ''


def usage(project, image):
    """Where a registered image is used: [(tab, step, role)]."""
    import combo
    out = []
    for tab in range(tab_count(project)):
        for s in core.walk(tab_steps(project, tab)):
            if s.get('image') == image and s['kind'] in RECOGNISE:
                out.append((tab, s, '찾을 이미지'))
            if image in loop_end.images(s):
                out.append((tab, s, '반복을 끝낼 때 볼 이미지'))
            if image in s.get('alternates', ()):
                out.append((tab, s, '다른 모양'))
            if any(c.get('image') == image for c in combo.leaves(s.get('conditions'))):
                out.append((tab, s, '조건'))
            for key, text in (('anchor', '기준점'), ('context', '주변 정보')):
                if isinstance(s.get(key), dict) and s[key].get('image') == image:
                    out.append((tab, s, text))
    return out


def library(project):
    """The images a user registered (not looks learned while running, nor the
    saved surroundings and landmarks of other images)."""
    hidden, shown = set(), set()
    for tab in range(tab_count(project)):
        for s in core.walk(tab_steps(project, tab)):
            for key in ('anchor', 'context'):
                if isinstance(s.get(key), dict):
                    hidden.add(s[key].get('image'))
            hidden.update(s.get('alternates', ()))
            shown.add(s.get('image'))
    return [uid for uid in project['images'] if uid in shown or uid not in hidden]


# -- checks ----------------------------------------------------------------------
def problems(project):
    """{(step id or 'flow', text)}: what would stop a run or make it do
    something else. Cheap enough for every edit (no picture is decoded)."""
    import combo
    out = set()
    images = project['images']
    seen = set()
    for tab in range(tab_count(project)):
        entries = index(tab_steps(project, tab))
        order = {uid: n for n, uid in enumerate(entries)}
        board = options(project, tab).get('board', False)
        for uid, e in entries.items():
            s = e.step
            if uid in seen:
                out.add((uid, '같은 단계가 두 번 있어요.'))
            seen.add(uid)
            if e.depth > 24:
                out.add((uid, '중첩이 너무 깊어요 (최대 24).'))
            chain = ancestors(entries, uid)
            if s['kind'] in ('break', 'continue') and not any(entries[a].step['kind'] == 'loop' and b == 'children'
                                                              for a, b in chain):
                out.add((uid, '‘반복 끝내기’와 ‘다음 반복으로’는 반복 안에서만 쓸 수 있어요.'))
            if s['kind'] == 'click':
                src = s.get('source')
                if not src or src not in entries:
                    out.add((uid, '클릭할 이미지를 찾는 단계가 없어요.'))
                elif order[src] > order[uid]:
                    out.add((uid, '이미지를 찾기 전에 클릭하게 돼요.'))
                elif (src, 'otherwise') in chain:
                    out.add((uid, '이미지가 없을 때는 찾은 위치를 클릭할 수 없어요.'))
            if s['kind'] in RECOGNISE and s.get('image') not in images:
                out.add((uid, '이미지를 선택하세요.'))
            if s['kind'] == 'combo':
                try:
                    combo.validate_step(s, images)
                except ValueError as error:
                    out.add((uid, str(error)))
                if board and e.depth == 0 and s['otherwise']:
                    out.add((uid, '노드 매크로에서는 조건의 ‘아닐 때’를 실행하지 않아요.'))
            if 'keys_to' in s:
                reason = key_node.wrong(s) if board and e.depth == 0 else '키보드 노드는 노드 매크로의 맨 바깥에만 둘 수 있어요.'
                if reason:
                    out.add((uid, reason))
            elif board and e.depth == 0 and s['kind'] not in ('image', 'combo'):
                out.add((uid, '노드는 이미지, 이미지 조건, 키보드로 시작해요. 다른 단계는 노드 안에 넣으세요.'))
            if s['kind'] not in CONTAINERS and (s['children'] or s['otherwise']):
                out.add((uid, '이 단계 안에는 다른 단계를 넣을 수 없어요.'))
            if s['kind'] == 'loop' and s['otherwise']:
                out.add((uid, '반복에는 ‘없을 때’가 없어요.'))
    try:
        validate_flow(project)
    except (ValueError, KeyError) as error:
        out.add(('flow', str(error)))
    return out


def run_problems(project, tabs, displays=None):
    """Reasons not to start: [(tab, step id, text)] of steps that would run.
    An off step, or one inside an off step, cannot fail. The same check
    serves a run, a schedule and a section test (P0-06)."""
    return preflight(project, tabs, displays)[0]


def preflight(project, tabs, displays=None):
    """P0-06: (errors, notices), each [(tab, step id or None, text)].
    Errors stop the start; notices are told and the run goes on."""
    errors = _step_problems(project, tabs)
    notices = []
    scope = project.get('run_scope')
    if scope and scope.get('kind') == 'monitor':
        if displays is None:
            try:
                from desktop import monitors
                displays = monitors()
            except Exception:
                displays = None
        if displays is not None and not any(m['device'] == scope['monitor'] for m in displays):
            errors.append((0, None, '움직일 곳의 모니터가 없어요 · 움직일 곳을 다시 고르세요.'))
    speed = project.get('run_speed', 1.)
    if speed != 1.:
        notices.append((0, None, f'{speed:g}배속 · 기다리는 시간이 {1 / speed:.2g}배가 돼요.'))
    for tab in tabs:
        steps = tab_steps(project, tab)
        entries = index(steps)
        board = bool(options(project, tab).get('board'))
        off = 0
        errors += _nothing_to_wait_for(options(project, tab), tab, steps)
        for uid, e in entries.items():
            s = e.step
            if not s['enabled']:
                off += 1
            if not live(entries, uid):
                continue
            if s['kind'] == 'loop':
                end = s.get('end', 'count')
                keys = key_node.is_node(s)
                if keys and key_node.missing(s):
                    errors.append((tab, uid, key_node.missing(s)))
                if not any(c['enabled'] for c in s['children']):
                    errors.append((tab, uid, '노드 안에 누를 키나 글자를 넣어 주세요.' if keys else '반복 안에 켜진 단계가 없어요.'))
                if end in ('appear', 'disappear') and s.get('watch') not in project['images']:
                    errors.append((tab, uid, '반복을 끝낼 때 볼 이미지를 고르세요.'))
                if end == 'combo' and not loop_end.images(s):
                    errors.append((tab, uid, '반복을 끝낼 때 볼 이미지를 고르세요.'))
                if end == 'forever' and not s.get('max_rounds') and not s.get('max_seconds'):
                    notices.append((tab, uid, '끝나지 않는 반복이에요 · 정지 키(F10)로 멈춰요.'))
            if s.get('failure') == 'goto':
                target = s.get('fail_target')
                siblings = e.items
                if target not in {c['id'] for c in siblings} and target not in {c['id'] for c in steps}:
                    errors.append((tab, uid, '실패 때 갈 단계를 같은 묶음이나 맨 위에서 고르세요.'))
                elif target == uid:
                    errors.append((tab, uid, '실패 때 자기 자신으로는 갈 수 없어요.'))
                elif board and target not in {c['id'] for c in siblings if siblings is not steps}:
                    errors.append((tab, uid, '노드 매크로에서는 실패 때 같은 노드 안에서만 이동할 수 있어요.'))
        if off:
            notices.append((tab, None, f'꺼진 단계 {off}개는 건너뛰어요.'))
        for uid, e in entries.items():
            if e.step['kind'] == 'stop' and live(entries, uid):
                after = [c for c in e.items[e.pos + 1:] if c['enabled']]
                if after:
                    notices.append((tab, after[0]['id'], '앞의 ‘정지’ 때문에 이 단계까지 오지 않아요.'))
    return errors, notices


def begins_with_image(steps):
    """'다시 보일 때마다' has a picture to wait for."""
    first = next((s for s in steps if s['enabled']), None)
    return first is not None and first['kind'] == 'image'


def _nothing_to_wait_for(opts, tab, steps):
    """'다시 보일 때마다' without a picture first pressed its keys without an end (12-27)."""
    if opts.get('board') or not opts.get('repeat_on_reappear') or opts.get('workflow_repeats', 1) or begins_with_image(steps):
        return []
    return [(tab, next((s['id'] for s in steps if s['enabled']), None),
             '‘다시 보일 때마다’는 첫 단계가 이미지일 때 쓸 수 있어요. 반복 횟수를 다시 고르세요.')]


def live(entries, uid):
    """The step and every step around it are on."""
    return entries[uid].step['enabled'] and all(entries[a].step['enabled'] for a, _ in ancestors(entries, uid))


def _step_problems(project, tabs):
    out = []
    found = {}
    for uid, text in problems(project):
        found.setdefault(uid, []).append(text)
    for tab in tabs:
        entries = index(tab_steps(project, tab))
        for uid, e in entries.items():
            if not e.step['enabled'] or not all(entries[a].step['enabled'] for a, _ in ancestors(entries, uid)):
                continue
            out += [(tab, uid, text) for text in found.get(uid, ())]
            src = entries.get(e.step.get('source')) if e.step['kind'] == 'click' else None
            if src is not None and not src.step['enabled']:
                out.append((tab, uid, '클릭할 이미지를 찾는 단계가 꺼져 있어요.'))
    return out + [(0, None, text) for text in found.get('flow', ())]


# -- changing steps ----------------------------------------------------------------
def clone(step):
    """A copy with new ids; what points to a step copied with it (a click's image, where a failure goes, the next row)
    points to its copy (T133: a copy that failed went back to the original)."""
    made = copy.deepcopy(step)
    nodes = list(core.walk([made]))
    ids = {s['id']: uuid.uuid4().hex for s in nodes}
    for node in nodes:
        node['id'] = ids[node['id']]
        for field in ('source', 'fail_target', 'then'):
            if node.get(field) in ids:
                node[field] = ids[node[field]]
    return made


def groups_of(project, tab):
    return {g['id']: g for g in options(project, tab).get('view_groups', ())}


def settle(project, tab):
    """Groups stay one unbroken run of top-level steps: a step that was moved
    away leaves its group, one moved between two members joins it."""
    steps = tab_steps(project, tab)
    opts = options(project, tab)
    groups = groups_of(project, tab)
    for s in core.walk(steps):
        if 'group' in s and s['group'] not in groups:
            s.pop('group')
    for top in steps:
        for s in core.walk(top['children'] + top['otherwise']):
            if 'group' in s:
                leave(groups[s['group']], s)
    for n in range(1, len(steps) - 1):
        a, b = steps[n - 1].get('group'), steps[n + 1].get('group')
        if a and a == b and steps[n].get('group') != a:
            leave(groups.get(steps[n].get('group')), steps[n])
            join(groups[a], steps[n])
    runs = {}
    for n, s in enumerate(steps):
        gid = s.get('group')
        if gid:
            if n and steps[n - 1].get('group') == gid:
                runs[gid][-1].append(s)
            else:
                runs.setdefault(gid, []).append([s])
    for gid, parts in runs.items():
        keep = max(parts, key=len)
        for part in parts:
            if part is not keep:
                for s in part:
                    leave(groups[gid], s)
    drop_row_links(steps)
    used = {s.get('group') for s in steps}
    present = {s['id'] for s in steps}
    left = [g for g in opts.get('view_groups', ()) if g['id'] in used]
    for g in left:
        if 'off' in g:
            g['off'] = [u for u in g['off'] if u in present]
    if left:
        opts['view_groups'] = left
    else:
        opts.pop('view_groups', None)


def drop_row_links(steps):
    """v68: a row link stays only on a row's start step and only to a row
    still there (a step moved inside another, or a row deleted)."""
    tops = {s['id'] for s in steps}
    for top in steps:
        if top.get('then') not in tops or top.get('then') == top['id']:
            top.pop('then', None)
        for s in core.walk(top['children'] + top['otherwise']):
            s.pop('then', None)


def link_rows(project, tab, a, b):
    """v68: after row a, row b runs (the end of a joined to the start of b).
    Only row starts; never a circle. ValueError with a short reason."""
    steps = tab_steps(project, tab)
    tops = {s['id']: s for s in steps}
    if a not in tops:
        raise ValueError('줄의 시작 단계에서만 다른 줄로 이을 수 있어요.')
    if b not in tops:
        raise ValueError('다른 줄의 첫 단계로만 이을 수 있어요 (반복 구간 중간에는 들어갈 수 없어요).')
    if a == b:
        raise ValueError('자기 줄로는 이을 수 없어요.')
    old = tops[a].get('then')
    tops[a]['then'] = b
    try:
        core.row_links(steps)
    except ValueError:
        if old is None:
            tops[a].pop('then')
        else:
            tops[a]['then'] = old
        raise
    return b


def unlink_rows(project, tab, a):
    step = {s['id']: s for s in tab_steps(project, tab)}.get(a)
    if step is not None:
        step.pop('then', None)


def leave(group, step):
    step.pop('group', None)
    if group and 'off' in group and step['id'] in group['off']:
        group['off'].remove(step['id'])
        step['enabled'] = True          # it was on before its group was switched off


def join(group, step):
    step['group'] = group['id']
    if 'off' in group and step['enabled']:
        group['off'].append(step['id'])
        step['enabled'] = False


def place_of(items, step):
    """Position by identity (two steps may look the same)."""
    return next(n for n, s in enumerate(items) if s is step)


def remove(project, tab, ids):
    entries = index(tab_steps(project, tab))
    for uid in in_order(entries, ids):
        e = entries[uid]
        del e.items[place_of(e.items, e.step)]
    settle(project, tab)


KEEP = object()


def move(project, tab, ids, items, pos, to_tab=None, group=KEEP):
    """The chosen steps, in their order, to place pos of the list `items`;
    group: the display group they belong to there (None: no group)."""
    to_tab = tab if to_tab is None else to_tab
    entries = index(tab_steps(project, tab))
    chosen = in_order(entries, ids)
    inside = {id(s[b]) for uid in chosen for s in core.walk([entries[uid].step]) for b in BRANCHES}
    if id(items) in inside:
        raise ValueError('단계를 자기 안으로 옮길 수 없어요.')
    anchor = next((s for s in items[pos:] if s['id'] not in chosen), None)
    groups = groups_of(project, tab)
    stays = items is tab_steps(project, tab)
    steps = []
    for uid in chosen:
        e = entries[uid]
        del e.items[place_of(e.items, e.step)]
        if not stays:
            leave(groups.get(e.step.get('group')), e.step)
        elif group is not KEEP and e.step.get('group') != group:
            # Before settle(): it would take a step beside them for one between two members.
            leave(groups.get(e.step.get('group')), e.step)
            if group in groups:
                join(groups[group], e.step)
        steps.append(e.step)
    at = len(items) if anchor is None else place_of(items, anchor)
    items[at:at] = steps
    settle(project, tab)
    if to_tab != tab:
        settle(project, to_tab)
    return steps


def duplicate(project, tab, ids):
    """Copies right after the last chosen step of each list."""
    entries = index(tab_steps(project, tab))
    by_list = {}
    for uid in in_order(entries, ids):
        by_list.setdefault(id(entries[uid].items), []).append(entries[uid])
    groups = groups_of(project, tab)
    made = []
    for chosen in by_list.values():
        copies = clone(dict(core.step('loop'), children=[e.step for e in chosen]))['children']
        for old, new in zip(chosen, copies):
            group = groups.get(new.get('group'))
            if group and old.step['id'] in group.get('off', ()):
                group['off'].append(new['id'])
        items = chosen[-1].items
        at = place_of(items, chosen[-1].step) + 1
        items[at:at] = copies
        made += copies
    settle(project, tab)
    return made


# -- display groups --------------------------------------------------------------------
def group_of(project, tab, gid):
    return groups_of(project, tab)[gid]


def members(project, tab, gid):
    return [s for s in tab_steps(project, tab) if s.get('group') == gid]


def blocks(project, tab):
    """The top level as drawn: [(group or None, [steps])]."""
    groups = groups_of(project, tab)
    out = []
    for s in tab_steps(project, tab):
        g = groups.get(s.get('group'))
        if g is not None and out and out[-1][0] is g:
            out[-1][1].append(s)
        else:
            out.append((g, [s]))
    return out


def make_group(project, tab, ids, name):
    """Returns the new group. The steps become neighbours (the caller asks
    first when that changes the order, see group_moves)."""
    steps = tab_steps(project, tab)
    chosen = [s for s in steps if s['id'] in set(ids)]
    if not chosen:
        raise ValueError('그룹으로 묶을 단계를 고르세요.')
    old = groups_of(project, tab)
    at = place_of(steps, chosen[0])
    for s in chosen:
        leave(old.get(s.get('group')), s)
        del steps[place_of(steps, s)]
    # Not into the middle of another group: after it.
    while 0 < at < len(steps) and steps[at].get('group') and steps[at - 1].get('group') == steps[at]['group']:
        at += 1
    steps[at:at] = chosen
    group = dict(id=uuid.uuid4().hex, name=name.strip()[:32] or '그룹')
    options(project, tab).setdefault('view_groups', []).append(group)
    for s in chosen:
        join(group, s)
    settle(project, tab)
    return group


def group_moves(project, tab, ids):
    """True when grouping these steps changes the order they run in."""
    ids = set(ids)
    steps = tab_steps(project, tab)
    at = [n for n, s in enumerate(steps) if s['id'] in ids]
    if not at:
        return False
    inner = steps[at[0]].get('group') and at[0] and steps[at[0] - 1].get('group') == steps[at[0]]['group']
    after = at[-1] + 1 < len(steps) and steps[at[-1] + 1].get('group') == steps[at[0]].get('group')
    return at[-1] - at[0] + 1 != len(at) or bool(inner and after)


def add_to_group(project, tab, ids, gid):
    ids = set(ids)
    steps = tab_steps(project, tab)
    last = members(project, tab, gid)[-1]
    groups = groups_of(project, tab)
    chosen = [s for s in steps if s['id'] in ids and s.get('group') != gid]
    for s in chosen:
        leave(groups.get(s.get('group')), s)
        del steps[place_of(steps, s)]
    at = place_of(steps, last) + 1
    steps[at:at] = chosen
    for s in chosen:
        join(groups[gid], s)
    settle(project, tab)


def ungroup(project, tab, gid):
    group = group_of(project, tab, gid)
    for s in members(project, tab, gid):
        leave(group, s)
    settle(project, tab)


def group_on(project, tab, gid):
    return 'off' not in group_of(project, tab, gid)


def set_group(project, tab, gid, on):
    """Off: no step of the group runs. On again: only those that were on."""
    group = group_of(project, tab, gid)
    if on and 'off' in group:
        before = set(group.pop('off'))
        for s in members(project, tab, gid):
            s['enabled'] = s['enabled'] or s['id'] in before
    elif not on and 'off' not in group:
        group['off'] = [s['id'] for s in members(project, tab, gid) if s['enabled']]
        for s in members(project, tab, gid):
            s['enabled'] = False


def copy_group(project, tab, gid):
    """The whole group once more, right after it."""
    group = group_of(project, tab, gid)
    source = members(project, tab, gid)
    made = clone(dict(core.step('loop'), children=source))['children']
    twin = dict(id=uuid.uuid4().hex, name=(group['name'] + ' 복사')[:32])
    if 'off' in group:
        ids = {a['id']: b['id'] for a, b in zip(source, made)}
        twin['off'] = [ids[u] for u in group['off'] if u in ids]
    for s in made:
        s['group'] = twin['id']
    steps = tab_steps(project, tab)
    at = place_of(steps, source[-1]) + 1
    steps[at:at] = made
    options(project, tab)['view_groups'].append(twin)
    settle(project, tab)
    return twin


def move_group(project, tab, gid, pos):
    """The whole group to place pos of the top level (never into another)."""
    steps = tab_steps(project, tab)
    while 0 < pos < len(steps) and steps[pos].get('group') and steps[pos].get('group') != gid \
            and steps[pos - 1].get('group') == steps[pos]['group']:
        pos += 1
    move(project, tab, [s['id'] for s in members(project, tab, gid)], steps, pos)


# -- connections (flow view) -------------------------------------------------------------
def connect(project, tab, a, port, b):
    """Join the output `port` of step a to step b: 'next', 'yes' or 'no'.
    'next' to a step written earlier in the same list repeats from there.
    Only the order and the nesting of steps change, so the list shows the
    very same thing. Raises ValueError with the reason when the program
    cannot run such a path."""
    entries = index(tab_steps(project, tab))
    ea, eb = entries[a], entries[b]
    board = options(project, tab).get('board', False)
    up = any(u == b for u, _ in ancestors(entries, a))
    if port in ('yes', 'no'):
        if port == 'no' and ea.step['kind'] == 'image' and (a == b):
            return look_again(ea.step)
        if a == b:
            raise ValueError('자기 자신으로 이을 수 없어요.')
        if up:
            raise ValueError('위 단계로 돌아가려면 두 단계를 반복으로 묶으세요.')
        if ea.step['kind'] not in CONTAINERS:
            raise ValueError('이 단계에는 하위 행동을 붙일 수 없어요.')
        if port == 'no' and ea.step['kind'] not in YES_NO:
            raise ValueError('이 단계에는 ‘없을 때’가 없어요.')
        if port == 'no' and board and ea.depth == 0 and ea.step['kind'] == 'combo':
            raise ValueError('노드 매크로에서는 조건의 ‘아닐 때’를 실행하지 않아요.')
        items = ea.step['children' if port == 'yes' else 'otherwise']
        move(project, tab, [b], items, len(items))
        return b
    if port != 'next':
        raise ValueError('지원하지 않는 연결이에요.')
    if a == b:
        raise ValueError('자기 자신으로 이을 수 없어요.')
    if up:
        # From the 'not there' steps back to their image: look again.
        chain = dict(ancestors(entries, a))
        if entries[b].step['kind'] == 'image' and chain.get(b) == 'otherwise':
            return look_again(entries[b].step)
        raise ValueError('위 단계로 돌아가려면 두 단계를 반복으로 묶으세요.')
    if board and ea.depth == 0:
        raise ValueError('노드는 각각 따로 실행되어 순서로 이을 수 없어요.')
    if ea.items is eb.items and eb.pos < ea.pos:
        return repeat(project, tab, b, a)
    move(project, tab, [b], ea.items, place_of(ea.items, ea.step) + 1)
    return b


def repeat(project, tab, first, last, count=3):
    """Put the steps from first to last (neighbours in one list) in a loop."""
    entries = index(tab_steps(project, tab))
    a, b = entries[first], entries[last]
    if a.items is not b.items or a.pos > b.pos:
        raise ValueError('같은 줄에 이어진 단계만 반복으로 묶을 수 있어요.')
    if options(project, tab).get('board') and a.depth == 0:
        raise ValueError('반복은 노드 안에 넣으세요. 노드 바깥에는 둘 수 없어요.')
    chosen = a.items[a.pos:b.pos + 1]
    if leaves_loop(chosen):
        raise ValueError('‘반복 끝내기’나 ‘다음 반복으로’가 들어 있어 묶으면 뜻이 달라져요.')
    groups = groups_of(project, tab)
    shared = {s.get('group') for s in chosen}
    loop = core.step('loop')
    loop.update(count=count, children=list(chosen))
    for s in chosen:
        leave(groups.get(s.get('group')), s)
    a.items[a.pos:b.pos + 1] = [loop]
    if len(shared) == 1 and (gid := shared.pop()) in groups:
        join(groups[gid], loop)
    settle(project, tab)
    return loop['id']


def leaves_loop(steps):
    """A 'break' or 'continue' in here that belongs to a loop further out."""
    entries = index(steps)
    return any(e.step['kind'] in ('break', 'continue')
               and not any(entries[a].step['kind'] == 'loop' for a, _ in ancestors(entries, uid))
               for uid, e in entries.items())


def unwrap(project, tab, uid):
    """A loop's steps once, in its place."""
    e = index(tab_steps(project, tab))[uid]
    if e.step['kind'] != 'loop':
        raise ValueError('반복이 아니에요.')
    if key_node.is_node(e.step):
        raise ValueError('키보드 노드는 풀 수 없어요. 필요 없으면 삭제하세요.')
    inner = e.step['children']
    if leaves_loop(inner):
        raise ValueError('안에 있는 ‘반복 끝내기’와 ‘다음 반복으로’를 먼저 지우세요.')
    group = groups_of(project, tab).get(e.step.get('group'))
    if group:
        leave(group, e.step)
    if not e.step['enabled']:           # what did not run must not run now
        for s in inner:
            s['enabled'] = False
    if group:
        for s in inner:
            join(group, s)
    e.items[e.pos:e.pos + 1] = inner
    settle(project, tab)
    return [s['id'] for s in inner]


def look_again(step, count=3, wait=1.):
    """'없을 때 → 1초 대기 → 다시 찾기', a limited number of times."""
    step.update(retry_count=count, retry_wait=wait, wait_forever=False, image_mode='wait')
    return step['id']


def disconnect(project, tab, a, port):
    """Take away what hangs on an output: its steps move right after a, in
    the list a is in; a loop-back line takes its loop or 'look again' away."""
    e = index(tab_steps(project, tab))[a]
    if port == 'again':
        e.step.pop('retry_count', None)
        e.step.pop('retry_wait', None)
        return
    if port == 'back':
        unwrap(project, tab, a)
        return
    branch = {'yes': 'children', 'no': 'otherwise'}.get(port)
    if branch is None:
        raise ValueError('순서 선은 끊을 수 없어요. 다른 단계에 이어 순서를 바꾸세요.')
    ids = [s['id'] for s in e.step[branch]]
    if ids:
        move(project, tab, ids, e.items, place_of(e.items, e.step) + 1)


# -- one shared picture ---------------------------------------------------------------------
def own_image(project, step):
    """Give this step its own copy of a picture other steps also use."""
    uid = uuid.uuid4().hex
    project['images'][uid] = copy.deepcopy(project['images'][step['image']])
    step['image'] = uid
    return uid


# -- words for a row --------------------------------------------------------------------------
def keys_of(step):
    """(keys, mode) of a key step, or None. mode: 'chord' or 'sequence'."""
    if step['kind'] in ('key', 'hold'):
        return [k for k in step['key'].split('+') if k], 'chord'
    if step['kind'] != 'record':
        return None
    given = step.get('key_input')
    if given:
        return list(given['keys']), given['mode']
    events = step.get('events') or []
    if not events or any(e.get('type') != 'key' for e in events):
        return None
    downs = [e.get('key') or f'vk:{e.get("vk")}' for e in events if e.get('down')]
    if not downs:
        return None
    held = most = 0
    for e in events:
        held += 1 if e.get('down') else -1
        most = max(most, held)
    return downs, 'chord' if most == len(downs) else 'sequence'


KEY_TEXT = {'enter': 'Enter', 'space': 'Space', 'esc': 'Esc', 'tab': 'Tab', 'backspace': '백스페이스', 'delete': 'Del',
            'ctrl': 'Ctrl', 'shift': 'Shift', 'alt': 'Alt', 'cmd': 'Win', 'up': '위', 'down': '아래', 'left': '왼쪽',
            'right': '오른쪽', 'page_up': 'PgUp', 'page_down': 'PgDn', 'home': 'Home', 'end': 'End', 'insert': 'Ins',
            'caps_lock': 'Caps'}


def key_text(key):
    key = key[:-2] if key.endswith(('_l', '_r')) else key
    if key.startswith('vk:'):
        return '키'
    return KEY_TEXT.get(key, key.upper() if len(key) <= 3 else key.replace('_', ' ').title())


def key_words(step):
    """'Enter 입력', '[ Ctrl ] + [ C ]', '[ Q ] → [ E ]', '[ Q ] 2초'."""
    keys, mode = keys_of(step)
    note = key_note(step)
    if len(keys) == 1 and not note:
        return f'{key_text(keys[0])} 입력'
    return (' + ' if mode == 'chord' else ' → ').join(f'[ {key_text(k)} ]' for k in keys) + (' ' + note if note else '')


def key_note(step):
    """How long or how often, when it is more than one press."""
    given = step.get('key_input') or {}
    hold = step['seconds'] if step['kind'] == 'hold' else given.get('hold', 0)
    out = [f'{hold:g}초'] if hold >= .3 else []
    if given.get('repeat', 1) > 1:
        out.append(f'{given["repeat"]}회')
    return ' '.join(out)


BUTTON_TEXT = {'left': '왼쪽', 'right': '오른쪽', 'middle': '가운데', 'x1': '뒤로 버튼', 'x2': '앞으로 버튼'}


def mouse_words(step):
    """'왼쪽 클릭', '더블 클릭', '드래그', '휠 아래로 3칸', '마우스 이동', or '' for
    a step that is something else."""
    kind = step['kind']
    if kind in ('click', 'point'):
        return clicks_text(step['button'], step.get('clicks', 1))
    if kind == 'drag':
        return '드래그'
    if kind == 'scroll':
        return wheel_text(step['scroll'])
    events = step.get('events') or []
    kinds = {e.get('type') for e in events}
    if kind != 'record' or not kinds or kinds - {'mouse', 'move', 'scroll'}:
        return ''
    if kinds == {'move'}:
        return '마우스 이동'
    if 'mouse' not in kinds:
        return wheel_text(sum(e.get('dy', 0) for e in events if e['type'] == 'scroll'))
    downs = [e for e in events if e['type'] == 'mouse' and e.get('down')]
    if 'scroll' in kinds or len({e.get('button') for e in downs}) != 1:
        return ''
    ups = [e for e in events if e['type'] == 'mouse' and not e.get('down')]
    far = any(abs(a.get('x', 0) - b.get('x', 0)) + abs(a.get('y', 0) - b.get('y', 0)) > 5 for a, b in zip(downs, ups))
    if far or len(downs) == 1 and 'move' in kinds:
        return '드래그'
    return clicks_text(downs[0].get('button', 'left'), len(downs))


def clicks_text(button, n):
    if button == 'left' and n == 2:
        return '더블 클릭'
    return f'{BUTTON_TEXT.get(button, button)} 클릭' + (f' {n}회' if n > 1 else '')


def wheel_text(n):
    return ('휠 아래로' if n < 0 else '휠 위로') + (f' {abs(n)}칸' if abs(n) > 1 else '') if n else '휠 옆으로'


def short(step):
    """One action in a word or two, for the line of the step it belongs to."""
    import path_group
    kind = step['kind']
    if keys_of(step):
        return key_words(step)
    if kind in RECOGNISE:
        return '이미지 찾기'
    if path_group.is_path(step) and len(step['events']) > 1:
        return '마우스 경로'
    return mouse_words(step) or {
        'delay': f'{step["seconds"]:g}초 기다리기', 'text': '글자 입력', 'value_set': '횟수 세기', 'value_if': '횟수 조건',
        'combo': '조건', 'loop': loop_words(step), 'break': '반복 끝내기', 'continue': '다음 반복으로',
        'stop': '실행 끝내기', 'area': '화면 변화 조건', 'snap': '화면 저장'}.get(kind, step['name'][:8])


def summary(step):
    """What a step does when it applies: its enabled children in order."""
    return [short(s) for s in step['children'] if s['enabled']]


def count_images(steps):
    return sum(s['kind'] in RECOGNISE for s in core.walk(steps))


def place(project, tab, uid):
    """'기본 작업 · 4단계' for lists of where something is used."""
    entries = index(tab_steps(project, tab))
    n = entries[top_of(entries, uid)].pos + 1 if uid in entries else 0
    return f'{tab_name(project, tab)} · {n}단계'


# -- P1-05: run presets ---------------------------------------------------------------
PRESET_KEYS = ('name', 'run_speed', 'workflow_repeats', 'off', 'run_scope')


def make_preset(project, name, tab=0):
    """The run settings of now: speed, rounds, steps that are off, scope."""
    steps = list(core.walk(tab_steps(project, tab)))
    off = [s['id'] for s in steps if not s['enabled']]
    return dict(name=str(name).strip()[:30] or '저장해 둔 설정', run_speed=project.get('run_speed', 1.),
                workflow_repeats=options(project, tab).get('workflow_repeats', 1), off=off,
                known=[s['id'] for s in steps],
                run_scope=copy.deepcopy(project.get('run_scope')))


def inside_rect(inner, outer):
    return (inner[0] >= outer[0] and inner[1] >= outer[1] and inner[0] + inner[2] <= outer[0] + outer[2]
            and inner[1] + inner[3] <= outer[1] + outer[3])


def apply_preset(project, preset, tab=0, displays=None):
    """A copy of the project with the preset applied; the project itself is
    not changed. A preset can only narrow the project's run scope.
    Raises ValueError when it would widen it."""
    import run_scope
    out = copy.deepcopy(project)
    speed = preset.get('run_speed', 1.)
    if not isinstance(speed, (int, float)) or not .5 <= speed <= 1.5:
        raise ValueError('저장해 둔 설정의 속도는 0.5~1.5배속이에요.')
    out['run_speed'] = float(speed)
    repeats = preset.get('workflow_repeats', 1)
    if type(repeats) is not int or not 0 <= repeats <= 100000:
        raise ValueError('저장해 둔 설정의 반복 횟수가 올바르지 않아요.')
    options(out, tab)['workflow_repeats'] = repeats
    off = set(preset.get('off') or ())
    steps = list(core.walk(tab_steps(out, tab)))
    known = preset.get('known')
    if known and not set(known) & {s['id'] for s in steps}:
        raise ValueError('이 설정을 저장한 뒤 작업이 바뀌었어요. 설정을 다시 저장해 주세요.')
    for s in steps:
        # T09 S5: a preset only turns steps off; a step that is off in the
        # work now stays off (switched off or added after the preset).
        s['enabled'] = s.get('enabled', True) and s['id'] not in off
    scope, limit = preset.get('run_scope'), project.get('run_scope')
    run_scope.validate(scope)
    if limit is not None and scope != limit:
        if scope is None:
            raise ValueError('저장해 둔 설정으로는 작업의 ‘움직일 곳’보다 넓게 실행할 수 없어요.')
        if displays is None:
            from desktop import monitors
            displays = monitors()
        try:
            a = run_scope.allowed(scope, displays, None if scope['kind'] != 'window' else (lambda w: None))
            b = run_scope.allowed(limit, displays, None)
        except Exception:
            raise ValueError('저장해 둔 설정의 ‘움직일 곳’을 지금 확인할 수 없어요.') from None
        if b is not None and (a is None or not inside_rect(a, b)):
            raise ValueError('저장해 둔 설정으로는 작업의 ‘움직일 곳’보다 넓게 실행할 수 없어요.')
    out['run_scope'] = copy.deepcopy(scope)
    return out


def area_words(step):
    """Stabilisation P0-05: the area condition in words, from the very data
    the run judges with (area_change._judge): areas to change, to stay the
    same and ignored, by their number in the list; how many of the changing
    ones must change; and when. Before 2026-12-21 the list said '영역 5곳 중
    모두 바뀌면' for 1·3·5 changing and 2·4 staying. Shared by the list,
    the flow, the settings and the preview; it never changes the step."""
    wants = {'changed': [], 'unchanged': [], 'ignore': []}
    for n, a in enumerate(step.get('areas') or [], 1):
        want = a.get('want', 'changed') if isinstance(a, dict) else 'changed'
        wants.get(want, wants['changed']).append(str(n))
    timing = step.get('area_timing', 'now')
    within = step.get('area_within', 2.)
    if timing == 'quiet':
        counted = sorted(wants['changed'] + wants['unchanged'], key=int)
        out = [f'{"·".join(counted)} {within:g}초 동안 변화 없음'] if counted else []
    else:
        out = []
        if wants['changed']:
            match, count = step.get('area_match', 'all'), step.get('area_count', 1)
            ids = '·'.join(wants['changed'])
            # One area: '변화 3' is the whole rule unless a count says otherwise.
            single = len(wants['changed']) == 1 and (match in ('all', 'any') or count == 1)
            if timing == 'order':
                out.append(f'변화 {ids} 순서대로')
            elif match == 'all' or single:
                out.append(f'변화 {ids}')
            elif match == 'any':
                out.append(f'변화 {ids} 중 하나')
            elif match == 'atleast':
                out.append(f'변화 {ids} 중 {count}곳 이상')
            else:
                out.append(f'변화 {ids} 중 정확히 {count}곳')
        if wants['unchanged']:
            out.append('유지 ' + '·'.join(wants['unchanged']))
    if wants['ignore']:
        out.append('무시 ' + '·'.join(wants['ignore']))
    words = '  '.join(out) or '영역 없음'
    if timing == 'within':
        words += f' · {within:g}초 안에'
    elif timing == 'order':
        words += f' · {within:g}초 안에'
    elif timing == 'settled':
        words += f' · 바뀐 뒤 {within:g}초 멈춤'
    return words


def loop_words(step):
    end = (loop_end.read(step) or ('combo',))[0]
    if key_node.is_node(step) and end == 'count' and step['count'] == 1:
        return '한 번'
    return {'count': f'{step["count"]}회 반복', 'forever': '계속 반복', 'time': f'{step.get("end_seconds", 60):g}초 반복',
            'appear': '보일 때까지 반복', 'disappear': '사라질 때까지 반복', 'combo': '조건까지 반복'}.get(end, '반복')


def round_words(done, total):
    """Which round a repeat is in; without a total when it ends another way."""
    return f'반복 {done}/{total}' if total else f'반복 {done}회째'


def key_node_words(step):
    """Whose keys a node that begins by keyboard presses, and how often."""
    to = step['keys_to']
    title = to['title'] if to else '창을 골라 주세요' if key_node.needs_window(step) else '키와 마우스' if key_node.uses_mouse(step) else '키보드'
    return f'{title[:22]}{"…" if len(title) > 22 else ""} · {loop_words(step)}'
