"""A keyboard or image macro is a node of the 노드 매크로 as well (12-27).

What is made in one of those two is there at once: added, changed and removed
together, in the same edit, so that one undo takes back both. The macro itself
stays where it is, since every kind runs only its own. The node knows what it
came from ('made_from': the work, which step became which, and how it looked).
As long as nobody worked on it in the node view it is made anew each time;
after that only what changed in the macro is brought over (work_bring), and what
was put into the node there stays. While every step of the macro is off its node
is off too, with everything that was set in it."""
import copy
import json

import boxes
import core
import editor_model as em
import key_node
import search_scope
import to_node
from macro_tabs import MAX_TABS, tab_count, tab_name, tab_steps
from words import after
from work_bring import LINKS, OF_NODE, brought


def key_of(project, index):
    return project.get('first_tab_id', '') if index == 0 else project['tabs'][index - 1].get('id', '')


def looks(node):
    """The node as text, without ids: the same text, nobody changed it. (Its own settings do not count.)"""
    ids, groups = {s['id']: n for n, s in enumerate(core.walk([node]))}, {}

    def plain(s):
        out = {k: v for k, v in s.items() if k not in ('id', 'group', 'made_from') and not (s is node and k in OF_NODE)}
        for k in LINKS:
            if out.get(k):
                out[k] = ids.get(out[k], 'elsewhere')
        if out.get('box'):
            out['box'] = groups.setdefault(out['box'], len(groups))
        for b in em.BRANCHES:
            out[b] = [plain(c) for c in s[b]]
        return out
    return json.dumps(plain(node), sort_keys=True, ensure_ascii=False, default=list)


def linked(project, work):
    """(tab, place, node) made from this work, or None."""
    for tab in range(tab_count(project)):
        if em.options(project, tab).get('board'):
            for n, s in enumerate(tab_steps(project, tab)):
                made = s.get('made_from') or {}
                if made.get('work') == work and s['id'] in made['ids'].values():      # (a copy of it is one of its own)
                    return tab, n, s
    return None


def twins(project):
    """{step of a node: the step of the macro it stands for}"""
    out, where = {}, macros(project)
    for tab in range(tab_count(project)):
        for s in tab_steps(project, tab) if em.options(project, tab).get('board') else ():
            made = s.get('made_from') or {}
            if made.get('work') in where:
                out.update({v: k for k, v in made['ids'].items() if k != 'node'})
                first = to_node.opener(tab_steps(project, where[made['work']]))
                if first is not None and not made.get('own_first') and made['ids'].get('node') == s['id']:
                    out[s['id']] = first['id']
    return out


def once(project, indices):
    """(project, indices) to run all works: a node made from a macro that runs too stays out, or both would
    click (12-27, a schedule for all works)."""
    where = macros(project)
    seen = {k for k, i in where.items() if i in indices}
    out = dict(project, tabs=[dict(q) for q in project.get('tabs', [])])
    for i in indices:
        if em.options(project, i).get('board'):
            steps = [dict(s, enabled=False) if (s.get('made_from') or {}).get('work') in seen else s for s in tab_steps(project, i)]
            (out if i == 0 else out['tabs'][i - 1])['steps'] = steps
    return out, [i for i in indices if to_node.sendable(tab_steps(out, i))]


def build(steps, keep=None):
    """(node, {step of the macro: step of the node}) of the steps that are on. ValueError says why there can be none.
    keep: the ids it had, so that what points to them still does."""
    marked = copy.deepcopy(steps)
    for s in core.walk(marked):
        s['came'] = s['id']
    if to_node.opener(marked) is not None:
        node = to_node.image_node(marked)
    else:
        node = to_node.keyboard_node(marked)
    ids, new = {}, {}
    for s in core.walk([node]):
        came = s.pop('came', None)
        uid = (keep or {}).get(came if came else 'node')
        new[s['id']] = uid or s['id']
        ids[came if came else 'node'] = new[s['id']]
    for s in core.walk([node]):
        s['id'] = new[s['id']]
        for k in LINKS:
            if s.get(k) in new:
                s[k] = new[s[k]]
    return node, ids


def signed(node, work, ids):
    boxes.settle([node])
    node['made_from'] = dict(work=work, ids=ids, looks=looks(node))
    return node


def scoped(app, tab, steps):
    """A picture that looks everywhere looks, in a node, in the window it was captured in."""
    for s in core.walk(steps):
        if s['kind'] in search_scope.SEARCH_KINDS and search_scope.mode(s) == 'all':
            app.default_scope(s, em.options(app.project, tab))


def anew(node, steps, work, fit):
    """The node made again from its macro; what was set for the node itself stays."""
    made, ids = build(steps, node['made_from']['ids'])
    if key_node.is_node(made) == key_node.is_node(node):
        made.update({k: node[k] for k in OF_NODE if k in node and k != 'made_from' and (k != 'name' or key_node.is_node(node))})
    fit([made])
    return signed(made, work, ids)


def place(app):
    """The list of nodes a new one goes into; a 노드 매크로 is begun when there is none. (tab, begun)"""
    p = app.project
    boards = [i for i in range(tab_count(p)) if em.options(p, i).get('board')]
    if boards:
        return next((i for i in boards if key_of(p, i) == app.last_work.get('nodes')), boards[0]), False
    if tab_count(p) >= MAX_TABS:
        raise ValueError(f'작업이 {MAX_TABS}개라 노드 매크로를 만들지 못했어요. 쓰지 않는 작업을 지워 주세요.')
    p.setdefault('tabs', []).append(dict(app.empty_tab(), board=True, card_failure='skip_run'))
    return tab_count(p) - 1, True


def macros(project):
    """{work: its place} of the keyboard and image macros."""
    return {key_of(project, i): i for i in range(tab_count(project)) if not em.options(project, i).get('board') and key_of(project, i)}


def follow_all(app, before):
    """Inside an edit (before: the project as it was): the nodes of every macro that is different now.
    A macro that was deleted takes its node along. -> what to tell about the one that is shown."""
    if app.making is not None:
        return None
    was, now, told = macros(before), macros(app.project), None
    for work in was:
        if work not in now and left(app.project, work):
            told = dict(gone=True)
    known = {s['id'] for tab in was.values() for s in core.walk(tab_steps(before, tab))}
    for work, tab in now.items():       # (a new one with steps of another: they were moved there)
        if work in was or tab == app.active_tab or any(s['id'] in known for s in tab_steps(app.project, tab)):
            said = follow(app, tab, tab_steps(before, was[work]) if work in was else [])
            told = said or told if tab == app.active_tab else told
    return told


def left(project, work):
    """Its macro is gone: so is the node, but for what somebody put into it in the node view. True: it went."""
    at = linked(project, work)
    if at is None:
        return False
    home, n, node = at
    if node['made_from']['looks'] == looks(node):
        del tab_steps(project, home)[n]
        em.settle(project, home)
        return True
    node.pop('made_from')
    return False


def follow(app, tab, old):
    """Inside an edit of the macro at tab (old: its steps before): its node becomes what the macro is now.
    -> None, or what to tell and where to go (show)."""
    new = tab_steps(app.project, tab)
    if app.making is not None or em.options(app.project, tab).get('board') or old == new:
        return None
    work = key_of(app.project, tab)
    before = {s['id'] for s in core.walk(old)}
    added = [s for s in core.walk(new) if s['id'] not in before]
    at = linked(app.project, work)
    if at is None and not added:
        return None
    alive = to_node.sendable(new)
    if at is not None and new and not alive:
        return asleep(at[2], old)
    problems, items, kept, begun = em.problems(app.project), None, None, False
    woke = at is not None and at[2]['made_from'].get('off') is not None
    try:
        node = None
        if at is not None:
            home, n, node = at
            fit = lambda steps: scoped(app, home, steps)
            items = tab_steps(app.project, home)
            kept = list(items)
            was = node['id']
            node, old = awake(node, old)
            if node['made_from']['looks'] == looks(node):
                items[n:n + 1] = [anew(node, new, work, fit)] if alive else []
                node = items[n] if alive else None
            else:
                changed = brought(node, old, new, fit)
                if changed is None:             # what is left of it belongs to the node view now
                    items[n] = {k: v for k, v in node.items() if k != 'made_from'}
                    node = None
                else:
                    items[n] = node = changed
            if node is not None and node['id'] != was:
                for s in items:
                    if s.get('then') == was:
                        s['then'] = node['id']
        if node is None and alive and (added or at is not None):
            home, begun = place(app)
            if items is not tab_steps(app.project, home):
                items = tab_steps(app.project, home)
                kept = list(items)
            made, ids = build(new)
            scoped(app, home, [made])
            node = signed(made, work, ids)
            items.append(node)
        if items is not None:
            em.settle(app.project, home)
        bad = em.problems(app.project) - problems
        if bad:
            raise ValueError(sorted(bad)[0][1])
    except ValueError as error:                 # the macro itself is changed all the same
        if begun:
            app.project['tabs'].pop()
        elif items is not None:
            items[:] = kept
        again = at is not None and at[2]['made_from'].get('was') is not None
        if at is not None and not again:
            at[2]['made_from']['was'] = copy.deepcopy(old)      # all of it is brought over once it can be
        return dict(why=str(error)) if added or at is not None and not again else None
    if woke and node is not None and not added:
        return dict(on=True)
    if not added or node is None:
        return dict(gone=True) if at is not None and len(items) < len(kept) else None
    ids = node['made_from']['ids']
    picture = next((s for s in added if s['kind'] in to_node.BEGINS and s['id'] in ids), None)
    return dict(work=work, node=node['id'], picture=ids[picture['id']] if picture else None, name=app.caption(picture)[0] if picture else '')


def asleep(node, old):
    """Every step of its macro is off: so is the node. It stays with what was set in it (12-27, the chosen window was gone)."""
    made = node['made_from']
    if made.get('off') is not None:
        return None
    made.update(off=node['enabled'], was=made.get('was') or copy.deepcopy(old))
    node['enabled'] = False
    return dict(off=True)


def awake(node, old):
    """(the node as it was before it was off, what the macro was when they last were the same)"""
    node = copy.deepcopy(node)
    made = node['made_from']
    if made.get('off') is not None:
        node['enabled'] = made.pop('off')
    return node, made.pop('was', None) or old


def show(app, told):
    """After such an edit: to the node when a picture was put in; keys are only told, more of them follow."""
    if app.making is not None or not app.editable():
        return
    if 'gone' in told:
        app.say('노드 매크로에 있던 노드도 함께 지웠어요.')
        return
    if 'off' in told:
        app.say('단계를 모두 꺼서 노드도 꺼 두었어요. 다시 켜면 노드도 켜져요.')
        return
    if 'on' in told:
        app.say('노드도 다시 켰어요.')
        return
    if 'why' in told:
        app.refuse(told['why'] + ' 여기서 실행하면 돼요.')
        return
    at = linked(app.project, told['work'])
    if at is None or at[2]['id'] != told['node']:
        return
    if told['picture'] and app.page is None:
        app.go_to(at[0], told['picture'])
        app.say(f'‘{told["name"]}’{after(told["name"], "을", "를")} 노드로 만들었어요. 이어서 할 일은 ‘+ 다음 할 일’을 눌러 넣으세요.')
    elif key_node.is_node(at[2]) and key_node.missing(at[2]):
        app.say(f'‘{tab_name(app.project, at[0])}’ 노드에도 넣었어요. 노드로 실행하려면 노드에서 키를 받을 창을 골라 주세요.')
    else:
        app.say(f'‘{tab_name(app.project, at[0])}’ 노드에도 넣었어요.')
