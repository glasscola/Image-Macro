"""A node that begins by keyboard is made to begin with a picture (12-27): it is
the same node with its keys, which now wait until the picture is there.

The place for the picture ('Before') goes through the ways a picture comes in: a
capture, a file, a saved one. The moment it is a step (inside that same edit) the
keys move behind it, so that one undo brings the node of keys back. A number of
rounds stays as a repeat in the node. What is made in a macro afterwards still
comes into it (work_bring, 'own_first')."""
import copy

import core
import editor_model as em
import key_node
import tiles
import work_bring
import work_node
from macro_tabs import tab_steps

NAME = '이미지로 시작하기'
NOTE = '이미지가 보이면 넣어 둔 키를 이어서 눌러요. 키는 그대로 남아요.'
WHERE = '이미지를 찾으면 넣어 둔 키를 이어서 눌러요. 키는 그때 맨 앞에 있는 창에 들어가요. 먼저 이 이미지를 눌러야 하는 곳이면 켜 두세요.'


class Before(tuple):
    """(items, pos) of a node of keys, for the picture it is to begin with."""
    node = ''


def choose(app, uid, x=None, y=None, anchor=None):
    """Which picture: captured, from a file or a saved one."""
    if not app.editable() or not app.inspector.commit():
        return None
    entry = em.index(app.tab_steps).get(uid)
    if entry is None or not key_node.is_node(entry.step):
        return None
    at = Before((entry.items, entry.pos))
    at.node = uid
    return tiles.open_tiles(app, [(NAME, tiles.image_tiles(app, at)[:-1])], x=x, y=y, anchor=anchor, note=NOTE)


def join(app, uid, step):
    """Inside the edit that made the picture `step`: the node `uid` becomes it. -> what to tell"""
    entry = em.index(app.tab_steps).get(uid)
    if entry is None or not key_node.is_node(entry.step):
        raise ValueError('이미지로 시작할 키보드 노드가 없어요. 노드를 다시 골라 주세요.')
    node, own = entry.step, None
    steps = node['children']
    made = copy.deepcopy(node.get('made_from'))
    if made is not None:
        windows_back(app.project, made, steps)
    if node.get('end') != 'forever' and node['count'] > 1 and steps:
        own = core.step('loop')
        own.update(count=node['count'], children=[*steps, dict(core.step('delay'), seconds=float(node.get('keys_gap', key_node.GAP_SET)))])
        steps = [own]
    if steps and node.get('before'):
        steps[0]['before'] = steps[0].get('before', 0) + node['before']
    step['children'].extend(steps)
    step['enabled'] = node['enabled']
    for k in ('group', 'priority'):
        step.pop(k, None)
        if k in node:
            step[k] = node[k]
    if made is not None:
        made['ids']['node'] = step['id']
        made.update(own_first=True, **({'round': own['id']} if own else {}))
        step['made_from'] = made
    entry.items[:] = [s for s in entry.items if s is not node]
    return told(step, own)


def told(step, own):
    out = '이제 이미지가 나타날 때마다 넣어 둔 키를 눌러요.'
    if own:
        out += f' {own["count"]}회 반복은 노드 안에 그대로 있어요.'
    if key_node.begins(step['children']) is False:
        out += ' 키는 그때 맨 앞에 있는 창에 들어가요.'
    return out


def windows_back(project, made, steps):
    """Recorded keys go only to the window they were recorded for again; a node of keys had one for all of them."""
    tab = work_node.macros(project).get(made['work'])
    if tab is None:
        return
    here = {s['id']: s for s in core.walk(steps)}
    for s in core.walk(tab_steps(project, tab)):
        mine = here.get(made['ids'].get(s['id']))
        if mine is not None and mine.get('events') and mine['events'] == work_bring.plain(s.get('events')):
            mine['events'] = copy.deepcopy(s['events'])

