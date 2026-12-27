"""A keyboard or image macro that is already there, put into a work of nodes
('만들어 둔 매크로 넣기', 12-27): into a node, or as a node of its own. A copy
goes there; the macro itself stays as it is. How often it repeats is not taken
along: a node has its own way to repeat."""
import copy

import boxes
import core
import editor_model as em
import key_node
import search_scope
from macro_tabs import tab_count, tab_name, tab_steps

BEGINS = ('image', 'combo')


def opener(steps):
    """The picture (or condition) a macro begins with, also inside repeats (12-27: '다음'
    repeated until '완료' could not be a node). None: it begins with something else."""
    first = next((s for s in steps if s['enabled']), None)
    while first is not None and first['kind'] == 'loop' and not key_node.is_node(first):
        first = next((s for s in first['children'] if s['enabled']), None)
    return first if first is not None and first['kind'] in BEGINS else None


def sendable(steps):
    return any(s['enabled'] for s in steps)


def works(app):
    """[(place, name)] of the macros of keys or pictures with something in them."""
    p = app.project
    return [(i, tab_name(p, i)) for i in range(tab_count(p)) if app.work_kind(i) != 'nodes' and sendable(tab_steps(p, i))]


def _copies(steps):
    """The steps that are on, with new ids. One that goes to another step on failure
    which is no longer beside it goes nowhere (image_node refuses that)."""
    wrapper = dict(core.step('loop'), children=[s for s in steps if s['enabled']])
    made = em.clone(wrapper)['children']
    here = {s['id'] for s in core.walk(made)}
    for s in core.walk(made):
        s.pop('group', None)
        if s.get('failure') == 'goto' and s.get('fail_target') not in here:
            s['fail_target'] = ''
    return made


def _strays(items):
    """Steps that go to another one on failure which is not in their own list."""
    here = {s['id'] for s in items}
    for s in items:
        if s.get('failure') == 'goto' and s.get('fail_target') not in here:
            yield s
        yield from _strays(s['children'])
        yield from _strays(s['otherwise'])


def without_windows(steps):
    """Takes the window kept in a recording out of its keys: the node has one."""
    windows = set()
    for s in steps:
        for e in s.get('events') or ():
            target = e.pop('target', None)
            if target:
                windows.add(target.get('handle'))
    if len(windows) > 1:
        raise ValueError('키를 여러 창에 나눠 누른 매크로라 노드 하나에 넣을 수 없어요. 창마다 매크로를 나눠 주세요.')


def misfit(steps):
    """The first step that cannot be in a node of keys, whatever window it is for."""
    for s in steps:
        probe = copy.deepcopy(s)
        for e in probe.get('events') or ():
            e.pop('target', None)
        if not key_node.fits(probe):
            return s
    return None


def key_children(steps):
    """Copies of the steps for a node that begins by keyboard, or None when one does not fit in it."""
    made = _copies(steps)
    if misfit(made) is not None:
        return None
    without_windows(made)
    return made


def keyboard_node(steps, to=None):
    """A node of a macro that does not begin with a picture. ValueError says why there can be none."""
    return wrapped(_copies(steps), to)


def wrapped(made, to=None):
    mouse = misfit(made) is not None
    if not mouse:
        try:
            without_windows(copy.deepcopy(made))
            without_windows(made)
        except ValueError:                  # keys for several windows: each keeps its own
            mouse = True
    node = core.step('loop')
    node.update(count=1, keys_to=to, keys_gap=key_node.GAP_SET, name='키보드 노드', children=made)
    if mouse:
        node['with_mouse'] = True
        no_strays(node)
    if key_node.wrong(node):
        raise ValueError(key_node.wrong(node))
    return node


def no_strays(node):
    if any(True for _ in _strays([node])):
        raise ValueError('실패하면 다른 단계로 가는 설정이 있어 노드로 만들 수 없어요. 그 설정을 바꾼 뒤 다시 넣어 주세요.')


def gate_of(picture):
    """A copy of a picture that only begins the node."""
    gate = copy.deepcopy(picture)
    gate.update(id=core.step('image')['id'], children=[], otherwise=[])
    gate.pop('came', None)
    if gate['kind'] == 'image':
        gate.update(image_action='actions', repeat_while_visible=False)
    if gate.get('failure') == 'goto':
        gate.update(failure='stop', fail_target='')
    return gate


def fits_first(first, rest):
    """ValueError when a node that begins with this picture could not have the rest after it."""
    if rest and first.get('repeat_while_visible'):
        raise ValueError('첫 이미지가 ‘보이는 동안 반복’이라 뒤의 단계를 함께 넣을 수 없어요. 반복을 ‘한 번’으로 바꾼 뒤 다시 넣어 주세요.')
    if rest and sendable(first['otherwise']):
        raise ValueError('첫 이미지에 ‘없을 때’ 하는 단계가 있어 뒤의 단계를 함께 넣을 수 없어요. 그 단계를 지우거나 끈 뒤 다시 넣어 주세요.')
    if rest and first['kind'] == 'image' and first.get('image_action') == 'click':
        raise ValueError('첫 이미지의 클릭을 별도 단계로 바꾼 뒤 다시 넣어 주세요.')


def image_node(steps):
    """The first picture (or condition) with everything after it inside."""
    made = _copies(steps)
    if made[0]['kind'] not in BEGINS:       # it begins with a repeat: its picture starts the node, the repeat works in it
        gate = gate_of(opener(made))
        made.insert(0, gate)
    first, rest = made[0], made[1:]
    fits_first(first, rest)
    first['children'].extend(rest)
    no_strays(first)
    return first


def put(app, made, where, pos, told, *, scopes=True, images=None, instead=0):
    """The made steps to place pos of the list at `where`; undone at once. False: refused.
    scopes: a picture that looks everywhere looks in what this work has chosen;
    instead: how many steps there they take the place of."""
    def fn():
        app.project['images'].update(images or {})
        options = em.options(app.project, where[0])
        for s in core.walk(made):
            if scopes and s['kind'] in search_scope.SEARCH_KINDS and search_scope.mode(s) == 'all':
                app.default_scope(s, options)
        app.at_address(where)[pos:pos + instead] = made
        em.settle(app.project, where[0])
    if app.edit(fn, [s['id'] for s in made[:1]]) is False:
        return False
    if made:
        app.reveal(made[0]['id'])
    app.say(told)
    return True


def told_of(app, index):
    return f'‘{tab_name(app.project, index)}’의 단계를 넣었어요. 원래 매크로도 그대로 남아 있어요.'


def into_node(app, index, at, owner):
    """The steps of a macro into the list at[0] of a node."""
    steps, where = tab_steps(app.project, index), app.address(at[0])
    if where is None:
        return
    try:
        made = key_children(steps) if owner is not None and key_node.only_keys(owner) else _copies(steps)
        if made is not None and owner is not None and key_node.is_node(owner) and key_node.wrong(dict(owner, children=made)):
            raise ValueError(key_node.wrong(dict(owner, children=made)))
    except ValueError as error:
        app.refuse(str(error))
        return
    if made is None:
        refuse_key(app, steps)
    else:
        boxes.apart(made)               # a macro put there is a box of its own
        put(app, made, where, at[1], told_of(app, index))


def refuse_key(app, steps):
    wrong = misfit([s for s in steps if s['enabled']])
    app.refuse(f'‘{app.caption(wrong)[0]}’ 단계는 키보드 노드에 넣을 수 없어요. 키, 글자, 기다리기만 넣을 수 있어요.')


def as_node(app, index, at):
    """A macro as a node of its own: one that begins with a picture, or one of keys."""
    steps, where = tab_steps(app.project, index), app.address(at[0])
    told = told_of(app, index).replace('의 단계를 넣었어요', '으로 노드를 만들었어요')
    try:
        if opener(steps) is not None:
            put(app, [image_node(steps)], where, at[1], told)
            return
        node = keyboard_node(steps)
    except ValueError as error:
        app.refuse(str(error))
        return
    if key_node.missing(node):
        app.pick_key_place(lambda to: put(app, [dict(node, keys_to=to)], where, at[1], told))
    else:
        put(app, [node], where, at[1], told)
