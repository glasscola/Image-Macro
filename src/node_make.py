"""What comes at a node's circle (12-27): a small window to choose from, and the
screen of a keyboard or image macro inside the node.

There what is made at a circle is put into the node as soon as the first step is
there ('하는순간 바로 노드로'); a box of keys is opened on the same screen and
stays open until '노드로 돌아가기'. Meanwhile the project itself waits untouched in
app.making and the screen shows a project of these steps only; going back changes
the node in one edit, or not at all when nothing was changed."""
import copy
import tkinter as tk

import boxes
import core
import editor_model as em
import key_node
import message_box as messagebox
import tiles
import to_node
import ui_theme as t
import window_scope
from at_once import held
from editor_menu import open_menu_at

NAMES = {'keys': '키보드 매크로', 'image': '이미지 매크로'}
SHARED = ('run_speed', 'run_scope', 'version')          # what a trial of the macro runs with
NEXT = '다음에 할 일'


def title_of(s, port):
    """What a circle stands for."""
    if port not in ('yes', 'no'):
        return NEXT
    if s['kind'] == 'loop':
        return '노드에서 할 일' if key_node.is_node(s) else '반복할 일'
    if s['kind'] in em.RECOGNISE:
        return '이미지를 찾았을 때' if port == 'yes' else '이미지가 없을 때'
    return '조건이 맞을 때' if port == 'yes' else '조건이 아닐 때'


# -- the small window ---------------------------------------------------------------------
def choose(app, at, owner, title, uid, *, near=False, **place):
    """What to put at (items, pos) of a node. uid: a step of the node; near: this
    is what follows the found picture itself, so its place can be clicked."""
    if not app.editable():
        return None
    of_keys = owner is not None and key_node.is_node(owner)
    keys_only = of_keys and key_node.only_keys(owner)
    rows = []
    if near and not any(c['kind'] == 'click' and c.get('source') == owner['id'] for c in at[0]):
        rows += [q for q in app.near_tiles(owner, False, at) if q[2] == 'click'][:3]
    begin = lambda kind: lambda: start(app, kind, at, owner, title, uid)
    rows.append((NAMES['keys'], '키와 글자를 순서대로 넣어요' if keys_only else '키와 마우스를 순서대로 눌러요', 'key', begin('keys')))
    if not of_keys:
        rows.append((NAMES['image'], '화면에서 이미지를 찾아 눌러요', 'capture', begin('image')))
    x, y = place.get('x'), place.get('y')
    turns = []
    if to_node.works(app):
        turns.append(('만들어 둔 매크로 넣기', '원래 매크로는 그대로 있어요', 'library',
                      lambda: pick_work(app, lambda i: to_node.into_node(app, i, at, owner), x, y, place.get('anchor'))))
    turns.append(('다른 단계', '기다리기, 반복, 글자 입력 등', 'more', lambda: app.add_menu(place.get('anchor'), at, x, y, owner)))
    return tiles.open_tiles(app, [(title, rows)], turns=turns, columns=1, **place)


def pick_work(app, fn, x=None, y=None, anchor=None):
    """The macros that are there, by name; fn(its place)."""
    if x is None:
        x, y = anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height() + 4
    return open_menu_at(app, x, y, [(name, lambda i=i: fn(i), True, False) for i, name in to_node.works(app)])


# -- the screen inside a node -----------------------------------------------------------------
class Making:
    """A macro made at a circle, or (count > 0) the steps of a box that is open."""
    tried = None            # what the node refused: not tried again until it is changed
    note = ''               # more to say when it is put in

    def __init__(self, app, at, owner, title, uid, kind, count=0):
        self.where, self.pos, self.count, self.kind = app.address(at[0]), at[1], count, kind
        self.of_keys = owner is not None and key_node.is_node(owner)       # no picture in there
        self.keys_only = self.of_keys and key_node.only_keys(owner)         # nor the mouse
        self.keys_to = owner.get('keys_to') if self.of_keys else None
        self.number = f'{app.stage_numbers.get(uid, 1):02}번 노드'
        self.title = title
        self.shown = shown(app)
        self.dirty = app.dirty
        self.first = copy.deepcopy(at[0][self.pos:self.pos + count])

    opened = property(lambda self: self.count > 0)

    @property
    def project(self):
        return self.shown[0]

    def left_out(self, step):
        """Recorded with the mouse, and a node of keys is what it is for."""
        return self.keys_only and to_node.misfit([step]) is not None

    def window_place(self):
        """Where the window that gets the keys is now, or None."""
        try:
            return window_scope.rect_of(key_node.window_of(self.keys_to)) if self.keys_to else None
        except (key_node.WindowGone, OSError):
            return None

    def with_it(self, steps, images):
        """The project as it would be with what is made so far (kept in case the program ends)."""
        out = copy.deepcopy(self.project)
        out['images'].update(copy.deepcopy(images))
        tab, uid, branch = self.where
        items = to_node.tab_steps(out, tab)
        items = items if uid is None else em.index(items)[uid].step[branch]
        items[self.pos:self.pos + self.count] = plain(steps)
        return out


def plain(steps):
    """Copies without the groups of the list they were made in."""
    made = copy.deepcopy(steps)
    for s in core.walk(made):
        s.pop('group', None)
    return made


def shown(app):
    return app.project, app.undo_items, app.redo_items, app.active_tab, set(app.selected)


def show(app, what):
    app.project, app.undo_items, app.redo_items, app.active_tab, app.selected = what
    app.group_shown = None
    app.clear_tab_run()
    app.states.clear()
    app.hide_result()


def enter(app, making, steps, selected=()):
    """The screen of these steps instead of the nodes."""
    home = app.project
    options = em.options(home, making.where[0])
    own = dict(core.project(), first_tab_name=NAMES[making.kind], images=copy.deepcopy(home['images']), steps=steps)
    own.update({k: copy.deepcopy(home[k]) for k in SHARED if k in home})
    if options.get('search_scope'):
        own['search_scope'] = copy.deepcopy(options['search_scope'])
    with held(app):
        show(app, (own, [], [], 0, set(selected)))
        app.making = making
        app.name_tabs()
        app.make_kind(app.tab_key(), making.kind)
        app.render()


def start(app, kind, at, owner, title, uid):
    """From a circle to the screen of a keyboard or image macro."""
    if not app.editable() or app.making is not None or not app.inspector.commit():
        return
    making = Making(app, at, owner, title, uid, kind)
    if making.where is None:
        return
    enter(app, making, [])
    app.say('왼쪽에서 할 일을 고르세요. 하나를 만들면 바로 노드로 돌아가요.')


def open_box(app, uid):
    """A box of keys, opened on the same screen as a keyboard macro."""
    if not app.editable() or app.making is not None or not app.inspector.commit():
        return
    entry = em.index(app.tab_steps)[uid]
    rows, n = boxes.part_of(entry.items, uid)
    part = rows[n]
    failed = [s['id'] for s in part if app.states.get(s['id'], ('',))[0] == 'error']
    at = entry.items, sum(len(row) for row in rows[:n])
    making = Making(app, at, entry.parent, boxes.title(part), uid, 'keys', len(part))
    enter(app, making, copy.deepcopy(part), failed[:1] or ([uid] if len(part) == 1 else ()))
    app.say('여기서 고친 내용은 노드로 돌아가면 그대로 들어가요.')


def arrived(app, making):
    """Something was made at a circle: back to the node with it, once nothing is open any more."""
    if app.making is not making or making.opened or not app.tab_steps or app.page is not None or not app.editable():
        return
    if app.grab_current():
        app.after(80, arrived, app, making)
    elif making.tried != app.tab_steps:
        making.tried = copy.deepcopy(app.tab_steps)
        finish(app)


def back(app):
    """'노드로 돌아가기': with what is there. False: the node cannot take it, or something is unfinished."""
    making = app.making
    if making is None:
        return True
    return finish(app) if app.tab_steps or making.opened else leave(app)


def fitting(app, made):
    """Can a node of keys take these steps? If not, the user is told which one."""
    wrong = to_node.misfit(made)
    if wrong is not None:
        app.select([wrong['id']])
        app.refuse(f'‘{app.caption(wrong)[0]}’ 단계는 키보드 노드에 넣을 수 없어요. 이 단계를 지우고 다시 돌아가세요.')
        return False
    try:
        to_node.without_windows(made)
    except ValueError as error:
        app.refuse(str(error))
        return False
    return True


def finish(app):
    """The steps go into the node, which is shown again."""
    making = app.making
    if making is None or not app.editable() or not app.inspector.commit() or not app.leave_page():
        return False
    made = plain(app.tab_steps)
    if made == making.first:
        return leave(app)
    if not making.opened:
        boxes.loose(made)                       # what is made at a box goes on in that box
    if making.keys_only and not fitting(app, made):
        return False
    own, key, dirty = shown(app), app.tab_key(), app.dirty
    with held(app):
        show(app, making.shown)
        app.making = None
        told = f'{making.number}에 {"고친 내용을 " if making.opened else ""}넣었어요.' + making.note
        if to_node.put(app, made, making.where, making.pos, told, scopes=False, images=own[0]['images'], instead=making.count):
            app.views.pop(key, None)
            return True
        why = app.status.cget('text')           # it cannot run there: back to it, nothing is lost
        making.shown = shown(app)               # (what edit put back is a copy)
        show(app, own)
        app.making, app.dirty = making, dirty
        app.render()
        app.refuse(why)
    return False


def leave(app):
    """Back without a change."""
    making, key = app.making, app.tab_key()
    if not app.editable() or not app.leave_page():
        return False
    with held(app):
        show(app, making.shown)
        app.making, app.dirty = None, making.dirty
        app.views.pop(key, None)
        if app.dirty:
            app.autosave_wait.touch()
        else:
            app.drop_recovery()                 # what was kept of the macro
        app.render()
        app.say('노드는 그대로예요.')
    return True


def drop(app):
    """'넣지 않고 돌아가기'. False: the user stays."""
    n = len(app.tab_steps)
    if app.making is None or not app.editable():
        return app.making is None
    if (not n or messagebox.askyesno('넣지 않고 돌아가기', f'만들던 단계 {n}개를 버리고 노드로 돌아갈까요?', parent=app,
                                       yes='버리기', danger=True)):
        return leave(app)
    return False


class MakeBar(tk.Frame):
    """Above the steps while a node is open: the way back at the left, and where the user is."""

    def __init__(self, parent, app):
        super().__init__(parent, bg=t.TINT)
        self.app = app
        p = t.px
        self.back = t.Btn(self, '노드로 돌아가기', lambda: back(app), 'primary', height=38, size=15, pad=18,
                          tip='고친 내용을 노드에 넣고 노드 화면으로 돌아가요 (Esc)')
        self.back.pack(side='left', padx=(p(18), p(16)), pady=p(8))
        self.stop = t.Btn(self, '넣지 않고 돌아가기', lambda: drop(app), 'plain', height=38, size=15, pad=14, tip='만들던 단계를 버리고 돌아가요')
        self.where = tk.Label(self, bg=t.TINT, fg=t.INK, font=t.font(16, True))
        self.where.pack(side='left', padx=(0, p(12)))
        self.title = tk.Label(self, bg=t.TINT, fg=t.MUTED, font=t.font(14), anchor='w')
        self.title.pack(side='left', fill='x', expand=True, padx=(0, p(12)))

    def update_words(self, can):
        app, making = self.app, self.app.making
        if making is None:
            return
        self.where.configure(text=making.number + (' 안' if making.opened else '에 넣기'))
        self.title.configure(text=(f'{len(app.tab_steps)}단계 · 줄을 고르면 나누거나 끼워 넣어요'
                                   if making.opened else making.title))
        stop = bool(app.tab_steps) and not making.opened       # only after the node refused it
        if stop != bool(self.stop.winfo_manager()):
            self.stop.pack(side='right', padx=(t.px(8), t.px(18)), before=self.where) if stop else self.stop.pack_forget()
        for b in (self.stop, self.back):
            b.set(state='normal' if can else 'disabled')


# -- the boxes: divided, taken apart, joined (in the node view and inside the open box) -------------
def items_of(app, uid):
    return em.index(app.tab_steps)[uid].items


def cut_after(app, uid):
    if app.edit(lambda: boxes.cut(items_of(app, uid), uid)):
        app.say('여기서 두 상자로 나눴어요. 실행하는 순서는 그대로예요.')


def take_apart(app):
    """The chosen lines as a box of their own."""
    entries = em.index(app.tab_steps)
    chosen = em.in_order(entries, app.selected)
    if not chosen or entries[chosen[0]].items is not entries[chosen[-1]].items \
            or entries[chosen[-1]].pos - entries[chosen[0]].pos != len(chosen) - 1:
        app.refuse('이어져 있는 줄만 따로 뗄 수 있어요.')
    elif app.edit(lambda: boxes.take_apart(items_of(app, chosen[0]), set(chosen))):
        app.say(f'{len(chosen)}단계를 따로 떼어 상자 하나로 만들었어요.')


def join_before(app, uid):
    if app.edit(lambda: boxes.join(items_of(app, uid), uid)):
        app.say('앞 상자와 합쳤어요.')


def picture_after(app, uid, x, y):
    """A picture between two lines of the open box: what follows waits for it."""
    entry = em.index(app.tab_steps)[uid]
    at = entry.items, entry.pos + 1
    tiles.open_tiles(app, [('여기에 넣을 이미지', tiles.image_tiles(app, at)[:-1])], x=x, y=y,
                     note='이미지가 보일 때까지 기다린 뒤 아래 단계를 이어서 해요.')


def box_menu(app, uid, x, y):
    """The menu of a box of keys in the node view."""
    rows, n = boxes.part_of(items_of(app, uid), uid)
    part = rows[n]
    on = any(s['enabled'] for s in part)
    ids = {s['id'] for s in part}
    alone = [('이 단계만 시험', lambda: app.test_one(uid), True, False)] if len(part) == 1 else [
        ('이 상자만 미리보기', lambda: app.open_preview([s['id'] for s in part]), on, False)]
    open_menu_at(app, x, y, [
        ('수정', lambda: open_box(app, uid), True, False), *alone, None,
        ('앞 상자와 합치기', lambda: join_before(app, uid), boxes.before(rows, n), False),
        ('반복으로 묶기', app.wrap_repeat, True, False), None,
        ('복사    Ctrl+C', app.copy_steps, True, False), ('복제    Ctrl+D', lambda: app.duplicate_steps(ids), True, False),
        ('끄기 (실행하지 않음)' if on else '켜기', lambda: app.toggle_steps(ids), True, False), None,
        ('삭제    Delete', app.delete, True, False)])
