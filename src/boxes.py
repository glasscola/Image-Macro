"""Keys and mouse steps that follow each other are one box in the node view (12-27).

Only what is seen: the steps stay in their list, one after the other, and run as
before. Every step of a box carries the box's own number ('box'), so that a step
taken away, or a picture put in between and removed again, changes no other box
(tried on 5,000 works with 40 random changes each: a mark on the first step alone
went wrong 2,139 times, a number for every box never)."""
import uuid

import editor_model as em

INSIDE = ('key', 'hold', 'text', 'record', 'point', 'drag', 'scroll', 'delay')      # what a box holds
TITLE = '키보드 매크로'


def fits(s):
    """Can this step stand in a box with others? A picture, the click on it, a condition, a repeat, a count never do."""
    return s['kind'] in INSIDE and not s['children'] and not s['otherwise']


def number(s):
    kept = s.get('box')
    return kept if isinstance(kept, str) else None


def parts(items):
    """The steps of a list as they are drawn: [[steps of one box], ...]. A step without a number goes with the one before."""
    out = []
    for s in items:
        last = out[-1][-1] if out else None
        if last is not None and fits(s) and fits(last) and number(s) in (None, number(last)):
            out[-1].append(s)
        else:
            out.append([s])
    return out


def new_number():
    return uuid.uuid4().hex[:12]


def settle(steps):
    """Every box has a number of its own afterwards (inside an edit)."""
    used = set()

    def visit(items):
        raw = given = None              # the number the running box had in the list, and the one it has now
        open_ = False
        for n, s in enumerate(items):
            if not fits(s):
                s.pop('box', None)
                open_ = False
            else:
                mine = number(s)
                if not open_ or mine not in (None, raw):
                    if mine is None:    # the first of a box, just put there: it belongs to what follows it
                        after = next((number(q) for q in _run(items, n) if number(q)), None)
                        mine = after
                    raw, open_ = mine, True
                    given = mine if mine and mine not in used else new_number()
                    used.add(given)
                s['box'] = given
            visit(s['children'])
            visit(s['otherwise'])
    visit(steps)


def _run(items, n):
    """The steps from place n that could be one box."""
    for s in items[n:]:
        if not fits(s):
            return
        yield s


def part_of(items, uid):
    """(all boxes of the list, which of them holds this step)."""
    rows = parts(items)
    return rows, next(n for n, row in enumerate(rows) if any(s['id'] == uid for s in row))


def whole(steps, ids):
    """These steps with everything that is in the same box."""
    out = set(ids)

    def visit(items):
        for part in parts(items):
            here = {s['id'] for s in part}
            if len(part) > 1 and here & out:
                out.update(here)
            for s in part:
                visit(s['children'])
                visit(s['otherwise'])
    visit(steps)
    return out


# -- dividing and joining (inside an edit) -----------------------------------------------------
def cut(items, uid):
    """What comes after this step in its box is a box of its own."""
    rows, n = part_of(items, uid)
    at = next(i for i, s in enumerate(rows[n]) if s['id'] == uid)
    mine = new_number()
    for s in rows[n][at + 1:]:
        s['box'] = mine


def take_apart(items, ids):
    """The chosen steps, which follow each other, as a box of their own; what is before and after them too."""
    rows = parts(items)
    for part in rows:
        chosen = [i for i, s in enumerate(part) if s['id'] in ids]
        if not chosen:
            continue
        own, rest = new_number(), new_number()
        for i, s in enumerate(part):
            if i > chosen[-1]:
                s['box'] = rest
            elif i >= chosen[0]:
                s['box'] = own


def join(items, uid):
    """The box of this step goes on from the one before it."""
    rows, n = part_of(items, uid)
    if not before(rows, n):
        raise ValueError('앞에 합칠 키보드 상자가 없어요. 바로 앞 상자가 키와 마우스일 때만 합칠 수 있어요.')
    kept = number(rows[n - 1][-1]) or new_number()
    for s in rows[n - 1] + rows[n]:
        s['box'] = kept


def before(rows, n):
    """Is there a box right before this one that it can be joined with?"""
    return n > 0 and fits(rows[n][0]) and fits(rows[n - 1][0])


def loose(steps):
    """Without numbers: they join whatever they are put beside."""
    for s in steps:
        s.pop('box', None)


def apart(steps):
    """Copies that shall not run into the box they are put beside: numbers of their own, divided as they were."""
    made = {}
    for part in parts(steps):
        if fits(part[0]):
            mine = made.setdefault(number(part[0]) or id(part[0]), new_number())
            for s in part:
                s['box'] = mine


# -- words ----------------------------------------------------------------------------------------
def word(s):
    """A step inside a box as short as it can be told: 'A', 'Ctrl + S', '“안녕”', '클릭', '1초'."""
    keys = em.keys_of(s)
    if keys:
        return ('+' if keys[1] == 'chord' else ', ').join(em.key_text(k) for k in keys[0])
    if s['kind'] == 'text':
        text = ' '.join(s['text'].split())
        return f'“{text[:8]}{"…" if len(text) > 8 else ""}”' if text else '글자 입력'
    if s['kind'] == 'delay':
        return f'{s["seconds"]:g}초'
    return em.short(s).replace('왼쪽 클릭', '클릭')


def title(part):
    return f'{TITLE} · {len(part)}단계'


# What a run does in a box: the first of these states that one of its steps is in.
SEEN = ('error', 'paused', 'running', 'lit', 'stopped')


def state_of(part, states, runs):
    """(state, words) of a box while and after it runs: where it is, or which step failed."""
    if len(part) == 1:
        return states.get(part[0]['id'], ('', ''))
    now = [states.get(s['id'], ('', ''))[0] for s in part]
    n = next((i for look in SEEN for i, state in enumerate(now) if state == look), None)
    if n is not None and now[n] == 'error':
        return 'error', f'{n + 1}번째 ‘{word(part[n])}’'
    if n is not None and now[n] != 'stopped':
        return ('running' if now[n] == 'lit' else now[n]), f'{n + 1}/{len(part)}'
    done = sum(state == 'done' for state in now)
    if done and done == sum(s['enabled'] for s in part):
        return 'done', ''
    if done and runs and n is None:       # between two of its steps
        return 'running', f'{done}/{len(part)}'
    return '', ''
