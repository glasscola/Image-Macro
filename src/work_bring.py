"""What changed in a macro, brought over into its node somebody worked on (12-27).

A node made of keys has the steps of its macro inside; one that begins with a
picture is that picture with everything after it inside. Here both are laid
open as the list they came from, changed as the macro was (what is new, what
stands elsewhere, what is gone, what is set differently) and put together
again. What was put into the node or set in it there stays."""
import copy

import boxes
import core
import editor_model as em
import key_node
import to_node

LINKS = ('source', 'fail_target', 'then')
OF_NODE = ('then', 'priority', 'rearm', 'rearm_seconds', 'keys_to', 'keys_gap', 'end', 'count', 'made_from', 'name')     # said of a node, not of its macro
PARTS = ('id', 'children', 'otherwise', 'box', 'group', 'made_from')
GATE = ('image_action', 'repeat_while_visible', 'failure', 'fail_target')      # a picture that only begins the node has its own


class Bring:
    def __init__(self, node, old, new, fit):
        self.old, self.new, self.fit = old, new, fit
        self.was, self.now = em.index(old), em.index(new)
        self.root = copy.deepcopy(node)
        self.ids = dict(node['made_from']['ids'])
        self.of = {v: k for k, v in self.ids.items()}
        self.made, self.moved = [], False
        self.own_first = bool(node['made_from'].get('own_first'))       # its picture was put there in the node view (picture_first)
        self.round = node['made_from'].get('round')                     # and what it repeated stands in this step
        self.flat = self.opened()

    # -- laid open ---------------------------------------------------------------------------
    def opened(self):
        root, uid = self.root, self.of.get(self.root['id'], 'node')
        self.head = None if uid == 'node' else uid
        if self.head is None:
            return root['children']
        tops = {s['id'] for s in self.old} - {uid}
        at = next((n for n, s in enumerate(root['children']) if self.of.get(s['id']) in tops), len(root['children']))
        rest, root['children'] = root['children'][at:], root['children'][:at]
        return [root, *rest]

    def here(self):
        return em.index(self.flat)

    def inner(self, parent, branch):
        """The list in the node that stands for one of the macro; None: it is not there."""
        if parent is None:
            own = next((s for s in self.flat if s['id'] == self.round), None) if self.round else None
            return self.flat if own is None else own['children']
        at = self.here().get(self.ids.get(parent['id']))
        return at.step[branch] if at else None

    def own(self, step):
        """Something in it does not come from the macro as it is now."""
        return any(self.of.get(s['id']) is None or self.of[s['id']] in self.now for s in core.walk([step]))

    # -- the same changes ------------------------------------------------------------------------
    def lists(self):
        """(items now, items before, parent, branch) of every list of the macro, from the outside in."""
        yield self.new, self.old, None, None
        for s in core.walk(self.new):
            e = self.was.get(s['id'])
            for b in em.BRANCHES:
                if s[b] or e and e.step[b]:
                    yield s[b], e.step[b] if e else [], s, b

    def place(self):
        for items, before, parent, branch in self.lists():
            now, was = [s['id'] for s in items], [s['id'] for s in before]
            target = self.inner(parent, branch)
            if target is None:
                if parent['id'] not in self.ids:        # moved into something that is off: so are they
                    self.off(items)
                continue
            for n, s in enumerate(items):
                if s['id'] in was and s['id'] in self.ids:
                    continue
                step = self.taken(s) if s['id'] in self.was and s['id'] in self.ids else self.fresh(s)
                if step is not None:
                    self.moved = True
                    target.insert(self.beside(target, now, n), step)
            if [u for u in was if u in now] != [u for u in now if u in was]:
                spots = [n for n, s in enumerate(target) if self.of.get(s['id']) in now]
                steps = sorted((target[n] for n in spots), key=lambda s: now.index(self.of[s['id']]))
                for n, s in zip(spots, steps):
                    target[n] = s
                self.moved = True

    def off(self, items):
        for s in items:
            step = self.taken(s) if s['id'] in self.was and s['id'] in self.ids else None
            if step is not None:
                self.forget(step)

    def forget(self, step):
        """It comes back when it is on again."""
        for q in core.walk([step]):
            self.ids.pop(self.of.pop(q['id'], None), None)

    def beside(self, target, now, n):
        at = {self.of.get(s['id']): k for k, s in enumerate(target)}
        before = next((at[u] for u in reversed(now[:n]) if u in at), None)
        if before is not None:
            return before + 1
        end = len(target)
        while self.own_first and end and target[end - 1]['kind'] == 'delay' and target[end - 1]['id'] not in self.of:
            end -= 1            # the wait between two rounds stays the last (picture_first)
        return next((at[u] for u in now[n + 1:] if u in at), end)

    def taken(self, s):
        """A step that stands somewhere else now, with what was done to it. None: it was removed in the node."""
        at = self.here().get(self.ids[s['id']])
        if at is None:
            return None
        at.step.pop('box', None)
        return at.items.pop(at.pos)

    def fresh(self, s):
        """A step the node does not have yet. (What is in it comes with its own list.)"""
        if not s['enabled'] or s['id'] in self.ids:
            return None
        made = em.clone(dict(s, children=[], otherwise=[]))
        for k in ('group', 'box'):
            made.pop(k, None)
        if key_node.only_keys(self.root):
            if to_node.misfit([made]) is not None:
                self.root['with_mouse'] = True
            else:
                to_node.without_windows([made])
        self.ids[s['id']], self.of[made['id']] = made['id'], s['id']
        self.made.append((s, made))
        return made

    def join(self):
        for s, made in self.made:
            for k in LINKS:
                if s.get(k) in self.ids:
                    made[k] = self.ids[s[k]]
                elif k == 'fail_target' and s.get(k):
                    made[k] = ''
        self.fit([made for _, made in self.made])

    def remove(self):
        """False: the picture the node begins with is gone, but not what was put into it."""
        for uid in [u for u in self.was if u not in self.now and u in self.ids]:
            at = self.here().get(self.ids[uid])
            if at is None:
                continue
            if not self.own(at.step):
                at.items.pop(at.pos)
            elif at.step is self.root:
                return False
        return True

    def fields(self):
        for uid, e in self.now.items():
            at = self.here().get(self.ids.get(uid))
            if uid in self.was and at is not None:
                self.same(at.step, self.was[uid].step, e.step)
        first = to_node.opener(self.new)
        if self.head is None and not self.own_first and not key_node.is_node(self.root) and first is not None and first['id'] in self.was:
            self.same(self.root, self.was[first['id']].step, first, GATE)

    def same(self, step, old, new, but=()):
        for k in set(new) | set(old):
            a, b = old.get(k), new.get(k)
            if k in PARTS or k in but or a == b:
                continue
            if k in LINKS:
                a, b = self.ids.get(a, a), self.ids.get(b, b)
            if k == 'events' and key_node.only_keys(self.root):
                a, b = plain(a), plain(b)
            if step.get(k) == a or k == 'events' and plain(step.get(k)) == plain(a):            # changed in the node too: that stays
                if k in new:
                    step[k] = copy.deepcopy(b)
                else:
                    step.pop(k, None)

    # -- put together again -------------------------------------------------------------------------
    def closed(self):
        if self.own_first:
            self.root['children'] = self.flat
            return self.root
        first = next((s for s in self.new if s['enabled']), None)
        opener = to_node.opener(self.new)
        if opener is None:
            return self.of_keys()
        if opener is not first:             # it begins with a repeat: the picture in it begins the node
            if self.head is None and not key_node.is_node(self.root):
                self.root['children'] = self.flat
                return self.root
            at = self.here().get(self.ids.get(opener['id']))
            if at is None:
                return self.anyhow()
            gate = to_node.gate_of(at.step)
            self.ids['node'] = gate['id']
            return self.headed(gate, self.flat)
        at = next((n for n, s in enumerate(self.flat) if s['id'] == self.ids.get(first['id'])), None)
        if at is None:
            return self.anyhow()
        head, stay = self.flat[at], []
        for s in self.flat[:at]:            # before it: put there in the node, or off
            if s['enabled'] or any(q['id'] not in self.of for q in core.walk([s])):
                stay.append(s)
            else:
                self.forget(s)
        if key_node.is_node(self.root):
            self.windows()
        return self.headed(head, [*stay, *self.flat[at + 1:]])

    def anyhow(self):
        """The step it should begin with was taken out of the node there: it goes on with what it has."""
        if self.head is None:
            self.root['children'] = self.flat
            return self.root
        if self.flat[0]['kind'] in to_node.BEGINS:
            return self.headed(self.flat[0], self.flat[1:])
        return self.of_keys()

    def headed(self, head, rest):
        """A node that begins with this picture, the others inside after its own."""
        if head is not self.root or self.moved and rest:
            to_node.fits_first(head, rest)
        head['children'].extend(rest)
        to_node.no_strays(head)
        if head is not self.root and not key_node.is_node(self.root):
            for k in OF_NODE:
                if k in self.root and k != 'name':
                    head[k] = self.root.pop(k)
        return head

    def of_keys(self):
        if key_node.is_node(self.root):
            self.root['children'] = self.flat
            return self.root
        for s in self.flat:
            for k in ('priority', 'rearm', 'rearm_seconds', 'then'):
                s.pop(k, None)
        node = to_node.wrapped(self.flat)
        self.ids['node'] = node['id']
        return node

    def windows(self):
        """Keys out of a node of keys go to the window kept in the macro again."""
        for s in core.walk(self.flat):
            e = self.now.get(self.of.get(s['id']))
            if e is not None and e.step.get('events') and s.get('events') == plain(e.step['events']):
                s['events'] = copy.deepcopy(e.step['events'])


def plain(events):
    return [{k: v for k, v in e.items() if k != 'target'} for e in events or ()]


def brought(node, old, new, fit):
    """The node after the same changes. None: what it began with is gone and what is left belongs to the node view."""
    b = Bring(node, old, new, fit)
    b.place()
    b.join()
    if not b.remove() or not b.flat and not b.own_first:
        return None
    b.fields()
    out = b.closed()
    out['made_from'] = dict(node['made_from'], ids=b.ids)
    boxes.settle([out])
    return out
