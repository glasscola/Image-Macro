"""Choosing and changing steps: the one way both editor views, the settings
panel and the menus change the project (mixed into App).

edit(fn) keeps the undo copy, lets fn change the project and puts everything
back when the result could not run (editor_model.problems)."""
import copy
import tkinter as tk

import boxes
import core
import dialogs
import editor_model as em
import key_node
import message_box as messagebox
import node_make
import path_group
import picture_first
import tiles
import to_node
import work_node
from editor_menu import open_menu_at
from macro_tabs import MAX_TABS, tab_count, tab_name, tab_steps
from words import CANNOT

UNDO_DEPTH = 20
CLIP_TEXT = 'Image Macro 단계'


class EditorEdit:
    # -- one way to change the project ------------------------------------------------
    def edit(self, fn, select=None):
        """fn() changes self.project in place; its result is returned (True
        for None), or False when nothing was changed."""
        if not self.editable():
            return False
        before, seen = copy.deepcopy(self.project), self.tab_key()
        old = em.problems(self.project)
        try:
            result = fn()
            self.settle_boxes()
            joined = work_node.follow_all(self, before)
            bad = em.problems(self.project) - old
        except (ValueError, KeyError) as error:
            result, bad = None, {('', str(error) if isinstance(error, ValueError) else '바꿀 단계를 찾을 수 없어요.')}
        except Exception:
            self.project = before
            raise
        if bad:
            self.project = before
            self.render()
            self.refuse(sorted(bad, key=lambda b: b[0] == 'flow')[0][1])
            return False
        if self.project != before:              # the same name or value again is no change (12-27: '저장 안 됨', and an empty undo)
            self.remember(before, seen)
            if self.status.cget('text').startswith(CANNOT):    # perhaps it can now (12-27: it stood there for good)
                self.say('준비')
        if select is not None:
            self.selected = set(select(result) if callable(select) else select)
        self.render()
        if joined:
            self.after(0, work_node.show, self, joined)      # not idle: a page that closes draws once and speaks after that
        return True if result is None else result

    def settle_boxes(self):
        """The boxes of the node view, also while one of them is open."""
        if self.tab_options.get('board') or self.making is not None:
            boxes.settle(self.tab_steps)

    def in_nodes(self):
        """The node view is what is worked in (not a box or a macro opened from it)."""
        return bool(self.tab_options.get('board'))

    def chosen_box(self):
        """The steps of the one box that is chosen in the node view, or None."""
        entry = em.index(self.tab_steps).get(self.main_selected()) if self.in_nodes() else None
        if entry is None or not boxes.fits(entry.step):
            return None
        rows, n = boxes.part_of(entry.items, entry.step['id'])
        return rows[n] if self.selected == {s['id'] for s in rows[n]} else None

    def typed(self):
        """What was typed into the panel is taken over before something else is done with the steps: it was gone
        without a word (12-27). False: it is wrong, and that is told."""
        if self.recorder or self.inspector.commit():
            return True
        self.refuse('고치던 칸의 값이 맞지 않아요. 먼저 고쳐 주세요.')
        return False

    def free(self):
        """Nothing runs that a change would get in the way of; else that is told."""
        if not self.editable():
            self.refuse('녹화를 끝낸 뒤에 할 수 있어요.' if self.recorder else '실행이 끝난 뒤에 할 수 있어요.' if self.runner else '지금 하는 일이 끝난 뒤에 할 수 있어요.')
        return self.editable()

    def places(self):
        return {k: (dict(v['pos']), v.get('stack', True)) for k, v in self.views.items()}

    def arrange(self, fn):
        """A change of where the nodes stand: taken back and saved as any other (12-27: Ctrl+Z took a step away instead)."""
        if not self.editable():
            fn()
            return
        before, was = copy.deepcopy(self.project), self.places()
        fn()
        if self.places() != was:
            self.remember(dict(before, places=was))
        self.render()

    def remember(self, before, seen=None):
        """seen: the work that was shown before the change (one that is deleted is not shown any more)."""
        before.setdefault('places', self.places())
        before['shown'] = seen or self.tab_key()
        self.undo_items.append(before)
        self.undo_items = self.undo_items[-UNDO_DEPTH:]
        self.redo_items.clear()
        self.dirty = True
        self.autosave_wait.touch()

    def snapshot(self):
        self.remember(copy.deepcopy(self.project))

    def refuse(self, text):
        """Why something was not done: in the status line, marked."""
        self.say(text, 'warn')

    def undo(self):
        if self.editable() and not self.inspector.commit():     # a wrong value is what was done last
            self.inspector.refresh(now=True)
            self.say('고치던 칸을 원래 값으로 되돌렸어요.')
            return
        self.restore(self.undo_items, self.redo_items, '방금 한 일을 되돌렸어요.')

    def redo(self):
        self.restore(self.redo_items, self.undo_items, '되돌린 일을 다시 했어요.')

    def restore(self, source, dest, told):
        if not self.editable() or not source:
            return
        key, now = self.tab_key(), self.project
        while True:
            dest.append({'places': self.places(), 'shown': key, **self.project})
            self.project = source.pop()
            if not source or not self.only_empty_work(key, now):
                break
        for k, (pos, stack) in (self.project.pop('places', None) or {}).items():
            if k in self.views:
                self.views[k].update(pos=dict(pos), stack=stack)
        self.show_where(key, now, self.project.pop('shown', None))
        self.clear_tab_run()
        self.selected &= set(em.index(self.tab_steps))
        self.group_shown = None
        self.states.clear()
        self.dirty = True
        self.autosave_wait.touch()
        self.render()
        self.say(told)              # what was said about the step taken back still stood there (12-27)

    def works(self, project):
        return {(project.get('first_tab_id', '') if i == 0 else project['tabs'][i - 1].get('id', '')): (tab_steps(project, i), tab_name(project, i))
                for i in range(tab_count(project))}

    def only_empty_work(self, key, now):
        """All that came or went is a work with nothing in it that is not shown: one more is taken back
        (12-27: 'taken back' was said and nothing was seen)."""
        old, new = self.works(now), self.works(self.project)
        return key in new and old.keys() != new.keys() and all(
            old[k] == new[k] if k in old and k in new else not (old.get(k) or new.get(k))[0] for k in old.keys() | new.keys())

    def show_where(self, key, now, shown):
        """The work that is seen stays when it is the one that changed, else the one where it was done comes."""
        old, new = self.works(now), self.works(self.project)
        keys = list(new)
        back = shown in new and shown not in old        # a work taken away comes back: it is what is seen
        if key in new and not back and (old.get(key) != new[key] or shown not in new):
            shown = key
        self.active_tab = keys.index(shown) if shown in new else min(self.active_tab, len(keys) - 1)

    def step_of(self, uid):
        """(tab, step) of an id anywhere in the project, or None."""
        for tab in [self.active_tab, *(i for i in range(tab_count(self.project)) if i != self.active_tab)]:
            e = em.index(tab_steps(self.project, tab)).get(uid)
            if e:
                return tab, e.step
        return None

    def change(self, s, drop=(), **values):
        """Set fields of one step. A dialog may have kept a step from before
        an undo: it is looked up again by its id."""
        if self.step_of(s['id']) is None:
            if self.editable():
                self.refuse('이 단계는 이미 지워졌어요.')
            return False
        return self.set_fields([s['id']], values, drop)

    def set_fields(self, ids, values, drop=()):
        """The same fields on several steps, undone at once."""
        def fn():
            for uid in ids:                 # wherever it is: the screen may have gone over to the nodes meanwhile
                step = (self.step_of(uid) or {}[uid])[1]
                step.update(copy.deepcopy(values))
                for key in drop:
                    step.pop(key, None)
        return self.edit(fn)

    # -- places ------------------------------------------------------------------------
    def insertion(self):
        """(items, pos) right after the last chosen step."""
        entries = em.index(self.tab_steps)
        chosen = em.in_order(entries, self.selected)
        if chosen:
            e = entries[chosen[-1]]
            return e.items, e.pos + 1
        return self.tab_steps, len(self.tab_steps)

    def address(self, items):
        """Where a list of steps is, so that it can be found in a copy."""
        for tab in range(tab_count(self.project)):
            steps = tab_steps(self.project, tab)
            if steps is items:
                return tab, None, None
            for s in core.walk(steps):
                for b in em.BRANCHES:
                    if s[b] is items:
                        return tab, s['id'], b
        return None

    def at_address(self, where):
        tab, uid, branch = where
        steps = tab_steps(self.project, tab)
        return steps if uid is None else em.index(steps)[uid].step[branch]

    def insert(self, s, at=None, snapshot=True):
        """Add one step (with what is in it) at (items, pos). snapshot=False:
        the caller made the undo copy (a recording, a new picture)."""
        if snapshot and not self.typed():
            return None
        items, pos = self.insertion() if at is None else at
        where = self.address(items)
        if where is None:              # the list was replaced by an undo meanwhile
            items, pos = self.insertion()
            where = self.address(items)

        def fn():
            self.at_address(where).insert(pos, s)
            self.join_group(s)
            em.settle(self.project, where[0])
        if self.recorder or not snapshot:
            if snapshot:
                self.snapshot()
            fn()
            self.settle_boxes()
            self.selected = {s['id']}
            self.render()
        elif not self.edit(fn, [s['id']]):
            return None
        self.reveal(s['id'])
        return s

    def join_group(self, s):
        """A step put right after a chosen member of a display group belongs
        to that group."""
        steps = self.tab_steps
        at = next((n for n, q in enumerate(steps) if q is s), 0)
        gid = steps[at - 1].get('group') if at else None
        if gid and gid == self.group_hint and gid in em.groups_of(self.project, self.active_tab):
            em.join(em.group_of(self.project, self.active_tab, gid), s)

    # -- choosing --------------------------------------------------------------------------
    def select(self, ids, reveal=False):
        ids = set(ids)
        if ids and self.in_nodes():
            ids = boxes.whole(self.tab_steps, ids)      # a box is chosen, moved and deleted as one
        if not self.inspector.commit():
            return False
        shown, self.group_shown = self.group_shown, None
        if ids != self.selected:
            self.selected = ids
            if len(ids) == 1:
                self.anchor = next(iter(ids))
            self.selection_changed()
        elif shown:
            self.fit_panel()
            self.inspector.refresh()
        if reveal and ids:
            self.reveal(self.main_selected())
        return True

    def main_selected(self):
        if len(self.selected) < 2:
            return next(iter(self.selected), None)
        return next((uid for uid in em.index(self.tab_steps) if uid in self.selected), None)

    def toggle_select(self, uid):
        box = boxes.whole(self.tab_steps, {uid}) if self.in_nodes() else {uid}
        self.select(self.selected - box if uid in self.selected else self.selected | box)

    def select_to(self, uid, ids):
        start = self.anchor if self.anchor in self.selected else self.main_selected()      # (steps put in or taken away since)
        if start not in ids or uid not in ids:
            self.select([uid])
            return
        a, b = sorted((ids.index(start), ids.index(uid)))
        self.select(ids[a:b + 1])
        self.anchor = start

    def select_all(self):
        self.select(s['id'] for s in self.tab_steps)

    def select_group(self, gid, on=True):
        ids = {s['id'] for s in em.members(self.project, self.active_tab, gid)}
        self.select(self.selected | ids if on else self.selected - ids)

    def select_group_settings(self, gid):
        if self.select([]):
            self.group_shown = gid
            self.fit_panel()
            self.inspector.refresh()

    def selection_changed(self):
        self.note_group()
        self.view.repaint()
        self.paint_bar()
        self.fit_panel()
        if hasattr(self.page, 'buttons'):
            self.page.buttons()
        self.sidebar.grid_view.draw()
        self.inspector.refresh()

    def note_group(self):
        """The display group a step added next would join."""
        entries = em.index(self.tab_steps)
        uid = self.main_selected()
        self.group_hint = entries[em.top_of(entries, uid)].step.get('group') if uid in entries else None

    def reveal(self, uid, center=False):
        if uid is not None:
            self.view.reveal(uid, center)

    # -- moving, copying, removing ------------------------------------------------------------
    def top_selected(self):
        return [s['id'] for s in self.tab_steps if s['id'] in self.selected]

    def move_steps(self, ids, where):
        """Drag and drop: where = dict(items, pos, gid)."""
        ids = set(ids)
        address, pos, gid = self.address(where['items']), where['pos'], where.get('gid')

        def fn():
            items, tab = self.at_address(address), self.active_tab
            moved = em.move(self.project, tab, ids, items, pos, group=gid)
            if self.making is not None:         # lines of an open box: they belong to where they are put
                boxes.loose(moved)
        return self.edit(fn)

    def nudge(self, d):
        """Alt+Up / Alt+Down: one place up or down in the same list."""
        entries = em.index(self.tab_steps)
        chosen = em.in_order(entries, self.selected)
        if not chosen or not self.editable():
            return
        first, last = entries[chosen[0]], entries[chosen[-1]]
        if any(entries[u].items is not first.items for u in chosen):
            self.refuse('같은 줄에 있는 단계만 함께 옮길 수 있어요.')
            return
        pos = first.pos - 1 if d < 0 else last.pos + 2
        if self.in_nodes():                     # past the whole box beside it
            rows, n = boxes.part_of(first.items, chosen[0 if d < 0 else -1])
            beside = rows[n + d] if 0 <= n + d < len(rows) else []
            pos = first.pos - len(beside) if d < 0 else last.pos + 1 + len(beside)
            if not beside:
                return
        if 0 <= pos <= len(first.items):
            near = first.items[pos if d < 0 else pos - 1]
            self.move_steps(chosen, dict(items=first.items, pos=pos, gid=near.get('group')))
            self.reveal(chosen[0])

    def hidden_in(self, entries, chosen, lost):
        """How many steps would go that are not seen as boxes of their own to be chosen: those in a box, or in a picture."""
        own = {s['id'] for u in chosen if entries[u].step['kind'] in em.RECOGNISE for s in entries[u].step['children'][:1]
               if s['kind'] == 'click' and s.get('source') == u}
        inside = lost - set(chosen) - own
        return len(inside) or (len(chosen) if len(chosen) > 1 and self.chosen_box() else 0)

    def remove_steps(self, ids, ask=True):
        entries = em.index(self.tab_steps)
        ids = {u for u in ids if u in entries}
        lost = {s['id'] for u in ids for s in core.walk([entries[u].step])}
        users = {u for u, e in entries.items() if e.step['kind'] == 'click' and e.step.get('source') in lost} - lost
        if users and not messagebox.askyesno('단계 삭제', f'이 이미지를 클릭하는 단계 {len(users)}개도 함께 지워요.', parent=self, yes='함께 삭제', danger=True):
            return False
        ids |= users
        lost |= users
        chosen = em.in_order(entries, ids)
        if not chosen:
            return False
        hidden = self.hidden_in(entries, chosen, lost) if ask and self.in_nodes() else 0
        if hidden and not messagebox.askyesno('노드에서 지우기', f'안에 있는 단계 {hidden}개도 함께 지울까요?', parent=self, yes='함께 지우기', danger=True):
            return False
        e = entries[chosen[-1]]
        after = next((s for s in e.items[e.pos + 1:] if s['id'] not in lost), None) or next(
            (s for s in reversed(e.items) if s['id'] not in lost), None) or e.parent
        return self.edit(lambda: em.remove(self.project, self.active_tab, ids), [after['id']] if after else [])

    def delete(self):
        if self.editable() and self.selected:
            self.remove_steps(self.selected)

    def duplicate_steps(self, ids=None):
        if not self.typed():
            return
        if not (ids or self.selected):
            if self.tab_steps:
                self.refuse('복제할 단계를 먼저 고르세요.')
            return

        def fn():
            made = em.duplicate(self.project, self.active_tab, ids or self.selected)
            if self.in_nodes():
                boxes.apart(made)               # a copy of a box is another box
            return made
        self.edit(fn, lambda made: [s['id'] for s in made])

    def copy_steps(self, cut=False):
        entries = em.index(self.tab_steps)
        chosen = em.in_order(entries, self.selected)
        if not chosen or not self.editable() or not self.typed():
            return
        entries = em.index(self.tab_steps)
        steps = copy.deepcopy([entries[u].step for u in chosen])
        inside = {s['id'] for s in core.walk(steps)}
        if any(s['kind'] == 'click' and s['source'] not in inside for s in core.walk(steps)):
            self.refuse('‘찾은 위치 클릭’은 이미지 단계와 함께 복사하세요.')
            return
        self.clip = steps
        self.clipboard_clear()         # so that a picture copied later wins
        self.clipboard_append(CLIP_TEXT)
        if cut:
            self.remove_steps(chosen, ask=False)        # nothing is lost: it can be put anywhere
        self.say(f'단계 {len(steps)}개를 {"잘라냈" if cut else "복사했"}어요.')

    def paste_steps(self):
        """True when the clipboard holds steps copied here."""
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ''
        if not self.clip or text != CLIP_TEXT:
            return False
        if not self.typed():
            return True
        items, pos = self.insertion()
        where = self.address(items)

        def fn():
            if any(i not in self.project['images'] for s in core.walk(self.clip) for i in core.step_images(s)):
                raise ValueError('이 작업 파일에 없는 이미지를 쓰는 단계예요.')
            made = em.clone(dict(core.step('loop'), children=self.clip))['children']
            for s in made:
                s.pop('group', None)
            (boxes.apart if self.in_nodes() else boxes.loose)(made)
            self.at_address(where)[pos:pos] = made
            em.settle(self.project, self.active_tab)
            return made
        self.edit(fn, lambda made: [s['id'] for s in made])
        return True

    def in_off_group(self, steps):
        """Said to the user: a step of a switched-off group is not switched by itself."""
        groups = em.groups_of(self.project, self.active_tab)
        found = any('off' in groups.get(s.get('group'), {}) for s in steps)
        if found:
            self.refuse('꺼진 그룹 안의 단계예요. 그룹을 먼저 켜세요.')
        return found

    def toggle_steps(self, ids=None):
        entries = em.index(self.tab_steps)
        steps = [entries[u].step for u in ids or self.selected if u in entries]
        on = not all(s['enabled'] for s in steps)
        if self.in_off_group(steps) or not self.typed():
            return
        self.set_fields([s['id'] for s in steps], dict(enabled=on))

    # -- groups -----------------------------------------------------------------------------------
    def ask_name(self, title, value=''):
        name = dialogs.ask(self, title, '이름 (최대 32자)', value)
        if name is not None and not name.strip():
            self.refuse('이름을 적지 않아 그대로 두었어요.')
        return name.strip()[:32] if name and name.strip() else None

    def group_selected(self):
        ids = self.top_selected()
        if not ids:
            self.refuse('그룹으로 묶을 단계를 고르세요. 안쪽 행동은 묶을 수 없어요.')
            return
        if em.group_moves(self.project, self.active_tab, ids) and not messagebox.askyesno(
                '그룹 묶기', '떨어져 있는 단계예요. 묶으면 첫 단계 자리로 모여 실행 순서가 바뀌어요.', parent=self, yes='묶기'):
            return
        taken = {g['name'] for g in em.groups_of(self.project, self.active_tab).values()}
        name = self.ask_name('그룹 묶기', next(f'그룹 {n}' for n in range(1, 999) if f'그룹 {n}' not in taken))
        if name:
            self.edit(lambda: em.make_group(self.project, self.active_tab, ids, name))

    def move_to_group(self, gid):
        ids = self.top_selected()
        if ids:
            self.edit(lambda: em.add_to_group(self.project, self.active_tab, ids, gid))

    def leave_group(self):
        ids = set(self.top_selected())

        def fn():
            steps = self.tab_steps
            groups = em.groups_of(self.project, self.active_tab)
            for gid in {s.get('group') for s in steps if s['id'] in ids} - {None}:
                members = em.members(self.project, self.active_tab, gid)
                out = [s for s in members if s['id'] in ids]
                rest = [s for s in members if s['id'] not in ids]
                if rest and out[-1] is not members[-1]:     # they go behind the group
                    em.move(self.project, self.active_tab, [s['id'] for s in out], steps, em.place_of(steps, rest[-1]) + 1)
                for s in out:
                    em.leave(groups[gid], s)
            em.settle(self.project, self.active_tab)
        self.edit(fn)

    def group_entries(self):
        """Menu lines: a new group, one of the others, or out of it."""
        ids = self.top_selected()
        groups = em.groups_of(self.project, self.active_tab)
        inside = {s.get('group') for s in self.tab_steps if s['id'] in self.selected}
        rows = [('새 그룹으로 묶기…', self.group_selected, bool(ids), False)]
        rows += [(g['name'], lambda g=gid: self.move_to_group(g), bool(ids), inside == {gid}) for gid, g in groups.items()]
        if inside - {None}:
            rows.append(('그룹에서 빼기', self.leave_group, True, False))
        return rows

    def rename_group(self, gid):
        name = self.ask_name('그룹 이름 바꾸기', em.group_of(self.project, self.active_tab, gid)['name'])
        if name:
            self.edit(lambda: em.group_of(self.project, self.active_tab, gid).update(name=name))

    def switch_group(self, gid):
        on = em.group_on(self.project, self.active_tab, gid)
        self.edit(lambda: em.set_group(self.project, self.active_tab, gid, not on))

    def move_group_to(self, gid, pos):
        self.edit(lambda: em.move_group(self.project, self.active_tab, gid, pos))

    def group_menu(self, gid, x, y):
        if not self.editable():
            return
        tab = self.active_tab
        on = em.group_on(self.project, tab, gid)
        steps = em.members(self.project, tab, gid)
        blocks = em.blocks(self.project, tab)
        at = next(n for n, (g, _) in enumerate(blocks) if g and g['id'] == gid)
        starts = [em.place_of(self.tab_steps, b[0]) for _, b in blocks] + [len(self.tab_steps)]
        open_menu_at(self, x, y, [
            ('안의 단계 모두 선택', lambda: self.select_group(gid), True, False),
            ('이름 바꾸기…', lambda: self.rename_group(gid), True, False),
            ('그룹 끄기 (실행하지 않음)' if on else '그룹 켜기', lambda: self.switch_group(gid), True, False),
            ('이 그룹만 미리보기', lambda: self.open_preview([s['id'] for s in steps]), on, False),
            None,
            ('위로 이동', lambda: self.move_group_to(gid, starts[at - 1]), at > 0, False),
            ('아래로 이동', lambda: self.move_group_to(gid, starts[at + 2]), at < len(blocks) - 1, False),
            ('그룹 복제', lambda: self.edit(lambda: em.copy_group(self.project, tab, gid) and None), True, False),
            ('그룹에 단계 추가…', lambda: self.add_to(gid, x, y), True, False),
            None,
            ('그룹 풀기 (단계는 남김)', lambda: self.edit(lambda: em.ungroup(self.project, tab, gid)), True, False),
            ('그룹과 단계 삭제', lambda: self.remove_steps({s['id'] for s in steps}), True, False)])

    def add_to(self, gid, x, y):
        last = em.members(self.project, self.active_tab, gid)[-1]
        self.select([last['id']])
        self.add_menu(x=x, y=y)

    # -- connections (flow view) -----------------------------------------------------------------------
    def connect_steps(self, a, port, b):
        def fn():
            entries = em.index(self.tab_steps)
            rows, n = boxes.part_of(entries[b].items, b)
            rest = [s['id'] for s in rows[n] if s['id'] != b]
            made = em.connect(self.project, self.active_tab, a, port, b)
            if rest:                            # a box goes there as a whole
                now = em.index(self.tab_steps)[b]
                em.move(self.project, self.active_tab, rest, now.items, now.pos + 1)
            return made
        self.edit(fn, lambda uid: [uid])

    def link_rows(self, a, b):
        """v68: after row a, row b (a line from a row's end to another row's start)."""
        self.edit(lambda: em.link_rows(self.project, self.active_tab, a, b))

    def unlink_rows(self, a):
        self.edit(lambda: em.unlink_rows(self.project, self.active_tab, a))

    def disconnect_steps(self, a, port):
        self.edit(lambda: em.disconnect(self.project, self.active_tab, a, port))

    def add_from(self, uid, port, x, y, before=None):
        """A circle clicked, a line pulled from it to an empty place, or one between two steps (before: the one it
        leads to): choose what comes there."""
        e = em.index(self.tab_steps)[uid]
        first = next((n for n, s in enumerate(e.step['children']) if s['id'] == before), None)
        if first is not None:           # from a picture to what is done there: between the two, not after it all (T133)
            at, owner, port = (e.step['children'], first), e.step, 'yes'
        elif port == 'next':
            at, owner = (e.items, e.pos + 1), e.parent
        else:
            items, owner = e.step['children' if port == 'yes' else 'otherwise'], e.step
            at = items, len(items)
        node_make.choose(self, at, owner, node_make.title_of(e.step, port), uid,
                         near=port == 'yes' and e.step['kind'] in em.RECOGNISE, x=x, y=y)

    def no_other(self, s):
        """A condition card of a watch tab never runs its 'otherwise' part."""
        return bool(self.tab_options.get('board')) and s['kind'] == 'combo' and any(q is s for q in self.tab_steps)

    # -- menus --------------------------------------------------------------------------------------------
    def add_menu(self, button=None, at=None, x=None, y=None, owner=None, above=False, middle=False):
        """What can be added at (items, pos), as tiles; owner: the step it is inside."""
        if not self.editable():
            return
        at = self.insertion() if at is None else at
        if owner is None:
            owner = next((s for s in core.walk(self.tab_steps) if at[0] is s['children'] or at[0] is s['otherwise']), None)
        other = owner is not None and at[0] is owner['otherwise']
        near = self.near_tiles(owner, other, at)
        images = ('이미지', tiles.image_tiles(self, at))
        place = dict(anchor=button, x=x, y=y, above=above, middle=middle)
        if self.tab_options.get('board') and at[0] is self.tab_steps:
            keys = [('키보드로 시작', '고른 창에 키와 글자를 넣어요', 'key', lambda: self.add_key_node(at))]
            ready = [('만들어 둔 매크로 넣기', '복사해서 노드로 만들어요', 'library', lambda: node_make.pick_work(
                self, lambda i: to_node.as_node(self, i, at), x, y, button))] if to_node.works(self) else []
            tiles.open_tiles(self, [('이미지로 시작', images[1]), ('이미지 없이', keys)], turns=ready, note='클릭과 키는 만든 노드 안에 넣어요.', **place)
            return
        if owner is not None and key_node.is_node(owner):
            ready = [('키보드 노드에 넣기', tiles.key_tiles(self, at))] if key_node.only_keys(owner) else [
                ('키보드와 마우스', tiles.input_tiles(self, at)), ('기다리기와 반복', tiles.flow_tiles(self, at))]
            tiles.open_tiles(self, ready, **place)
            return
        if self.making is not None and self.making.keys_only:
            tiles.open_tiles(self, [('키보드 노드에 넣기', [tiles.record_tile(self, at), *tiles.key_tiles(self, at)])], **place)
            return
        inputs = ('키보드와 마우스', [tiles.record_tile(self, at), *tiles.input_tiles(self, at)])
        flow = ('기다리기와 반복', tiles.flow_tiles(self, at, self.inside_loop(at)))
        keys = self.work_kind() == 'keys'
        rest = ('그 밖에', tiles.rest_tiles(self, at, keys))
        sections = ([('여기에 바로 넣기', near)] if near else []) + ([inputs, flow] if keys else [images, inputs, flow])
        tiles.open_tiles(self, sections, more=[rest], **place)

    def add_key_node(self, at):
        """A node without a picture: first the place its keys go to."""
        def made(place):
            s = core.step('loop')
            s.update(count=1, keys_to=place, keys_gap=key_node.GAP_SET, name='키보드 노드')
            self.insert(s, at)
        self.pick_key_place(made)

    def pick_key_place(self, fn):
        """One click on the field (or an empty spot) of the window: fn(place)."""
        from screen_ui import attach, executable, pointer_window, select_screen

        def picked(frame, origin, points, *_):
            window = pointer_window(*points[0])
            if window:
                window['exe'] = executable(window['pid'])
            place = attach(points[0], window)
            if place is None:
                self.refuse('그 자리에는 키를 받을 창이 없어요. 글자를 넣을 칸이 있는 창을 눌러 주세요.')
            else:
                fn(place)
        select_screen(self, 'field', picked)

    def near_tiles(self, owner, other, at):
        """What fits only here: a click on what was just found, looking again."""
        out = []
        source = self.click_source(at)
        if source is not None:
            out.append(('찾은 위치 클릭', '찾은 이미지를 눌러요', 'click', lambda: self.add_detected_click(source, at)))
        if owner is not None and owner['kind'] == 'combo' and not other:
            for uid in self.combo_images(owner)[:8]:
                out.append((f'‘{self.image_name(uid)}’ 클릭', '조건에 넣은 이미지를 눌러요', 'click', lambda i=uid: self.add_image_click(i, at)))
        if other and owner['kind'] == 'image' and not owner.get('retry_count'):
            out.append(('잠시 뒤 다시 찾기', '없으면 기다렸다가 다시 찾아요', 'loop',
                        lambda: self.edit(lambda: em.look_again(self.step_of(owner['id'])[1]))))
        return out

    def click_source(self, at):
        """The image step whose found place a click put here would use."""
        entries = em.index(self.tab_steps)
        items = at[0]
        while items is not self.tab_steps:
            uid, e = next(((u, e) for u, e in entries.items() if items is e.step['children'] or items is e.step['otherwise']), (None, None))
            if uid is None:
                return None
            if e.step['kind'] in em.RECOGNISE and items is e.step['children']:
                return e.step
            items = e.items
        return None

    def inside_loop(self, at):
        entries = em.index(self.tab_steps)
        items = at[0]
        while items is not self.tab_steps:
            e = next((e for e in entries.values() if items is e.step['children'] or items is e.step['otherwise']), None)
            if e is None:
                return False
            if e.step['kind'] == 'loop':
                return True
            items = e.items
        return False

    def add_loop(self, at):
        """Chosen neighbours go into the loop; without any, an empty one."""
        if not self.typed():
            return
        if len(self.selected) > 1:
            self.wrap_repeat()
        else:
            self.insert(dict(core.step('loop'), count=3), at)

    def wrap_repeat(self):
        if not self.typed():
            return
        entries = em.index(self.tab_steps)
        chosen = em.in_order(entries, self.selected)
        if chosen and (entries[chosen[0]].items is not entries[chosen[-1]].items
                       or entries[chosen[-1]].pos - entries[chosen[0]].pos != len(chosen) - 1):
            self.refuse('이어져 있는 단계만 반복으로 묶을 수 있어요.')
        elif chosen:
            self.edit(lambda: em.repeat(self.project, self.active_tab, chosen[0], chosen[-1]), lambda uid: [uid])
        else:
            self.refuse('반복으로 묶을 단계를 먼저 고르세요.')      # (12-24: pressed, nothing said)

    def combo_images(self, owner):
        import combo
        return [c['image'] for c in combo.leaves(owner.get('conditions')) if c['state'] == 'on']

    def image_name(self, uid):
        return self.project['images'].get(uid, {}).get('name') or '이미지'

    def add_image_click(self, image, at):
        """Inside a condition: find this one of its images again, click it."""
        s = core.step('image')
        s.update(image=image, image_action='actions', timeout=3.)
        owner = next((q for q in core.walk(self.tab_steps) if q['children'] is at[0]), {})
        for key in ('roi', 'roi_rel', 'monitor', 'window_scope', 'window'):
            s[key] = copy.deepcopy(owner.get(key, s.get(key)))
        s['children'] = [dict(core.step('click'), source=s['id'], configured_target=True)]
        self.insert(s, at)

    def add_detected_click(self, owner, at=None):
        self.insert(dict(core.step('click'), source=owner['id'], configured_target=True),
                    at or (owner['children'], len(owner['children'])))

    def add_library_step(self, image, at=None):
        s = core.step('image')
        s.update(image=image, image_action='actions', wait_forever=True)
        self.default_scope(s)
        node, told = getattr(at, 'node', ''), []
        if not node:
            return self.insert(s, at)
        where, pos = self.address(at[0]), at[1]

        def fn():
            self.at_address(where).insert(pos, s)
            told.append(picture_first.join(self, node, s))
        if where is None or not self.edit(fn, [s['id']]):
            return None
        self.reveal(s['id'])
        self.say(told[-1])
        return s

    def step_menu(self, uid, x, y):
        if not self.free():
            return
        if uid not in self.selected:
            self.select([uid])
        entries = em.index(self.tab_steps)
        if uid not in entries:
            return
        if self.chosen_box():
            node_make.box_menu(self, uid, x, y)
            return
        e = entries[uid]
        s = e.step
        many = len(self.selected)
        groups = ('그룹…', lambda: open_menu_at(self, x, y, self.group_entries()), True, False)
        if many > 1:
            paths = [u for u in self.selected if u in entries and path_group.is_path(entries[u].step)]
            open_menu_at(self, x, y, [
                (f'{many}개 복제', self.duplicate_steps, True, False),
                (f'{many}개 켜기·끄기', self.toggle_steps, True, False),
                *([(f'경로 {len(paths)}개 합치기', lambda: self.path_merge(paths), True, False)] if len(paths) > 1 else []),
                ('반복으로 묶기', self.wrap_repeat, True, False), groups, None,
                (f'{many}개 삭제', self.delete, True, False)])
            return
        rows = [('수정', lambda: self.open_step(uid)), ('이 단계만 시험', lambda: self.test_one(uid))]
        if s['kind'] in em.RECOGNISE and s.get('image') in self.project['images']:
            rows.append(('지금 화면에서 찾아보기', lambda: self.test_step(s)))
        rows.append(None)
        if s['kind'] in em.CONTAINERS:
            yes, no = em.branch_names(s['kind'])
            rows.append(('키나 글자 추가…' if key_node.only_keys(s) else '단계 추가…' if key_node.is_node(s) else '반복할 단계 추가…' if s['kind'] == 'loop' else f'{yes} 행동 추가…',
                         lambda: self.add_menu(at=(s['children'], len(s['children'])), owner=s, x=x, y=y)))
            if s['kind'] in em.YES_NO and not self.no_other(s):
                rows.append((f'{no} 행동 추가…', lambda: self.add_menu(at=(s['otherwise'], len(s['otherwise'])), owner=s, x=x, y=y)))
            if s.get('retry_count'):
                rows.append(('다시 찾기 없애기', lambda: self.disconnect_steps(uid, 'again')))
        if key_node.is_node(s):
            rows.append((picture_first.NAME + '…', lambda: picture_first.choose(self, uid, x, y)))
        rows.append(('바로 아래에 추가…', lambda: self.add_menu(at=(e.items, e.pos + 1), owner=e.parent, x=x, y=y)))
        if path_group.is_path(s):
            rows.append(('경로 나누기…', lambda: self.path_split(s)))
        if not key_node.is_node(s):
            rows.append(('반복 풀기', lambda: self.disconnect_steps(uid, 'back')) if s['kind'] == 'loop' else ('반복으로 묶기', self.wrap_repeat))
        rows += [None, ('복사    Ctrl+C', self.copy_steps), ('복제    Ctrl+D', lambda: self.duplicate_steps({uid})),
                 ('끄기 (실행하지 않음)' if s['enabled'] else '켜기', lambda: self.toggle_steps({uid}))]
        if e.depth == 0:
            rows += [groups] + ([('다른 작업으로 이동…', lambda: open_menu_at(self, x, y, self.tab_entries(s)))] if self.making is None else [])
        rows += [None, ('삭제    Delete', self.delete)]
        open_menu_at(self, x, y, [r and (*r[:2], True, False) for r in rows])

    def tab_entries(self, s):
        """The works a step can be moved to."""
        if self.making is not None:         # only what is made here goes into the node
            return []
        count = tab_count(self.project)
        node = key_node.is_node(s)              # it can only be among nodes, and a node begins with a picture or the keyboard
        rows = [(tab_name(self.project, i), lambda i=i: self.typed() and self.move_stage_to_tab(s, i), True, False) for i in range(count)
                if i != self.active_tab and (node or s['kind'] in to_node.BEGINS if em.options(self.project, i).get('board') else not node)]
        if count < MAX_TABS and not node:
            rows.append(('새 작업', lambda: self.move_stage_to_tab(s, count), True, False))
        return rows

    def open_step(self, uid):
        """Double click or 'settings': the panel, or a condition's page."""
        if not self.select([uid]) or not self.free():
            return
        s = self.step_of(uid)[1]
        if self.in_nodes() and boxes.fits(s):
            node_make.open_box(self, uid)
        elif s['kind'] == 'combo':
            self.combo_dialog(replace=s)
        else:
            self.focus_inspector()

    def details(self, s):
        self.open_step(s['id'])

    # -- registered pictures ---------------------------------------------------------------------------
    def share_image(self, s, apply, also=None):
        """Change the picture of a step. Other steps use it too: all of them,
        or a copy for this one. apply(entry) changes the picture's entry,
        also(step) the step in the same undo."""
        if not self.editable():
            return False
        twins = work_node.twins(self.project)      # a macro and its node are one place (12-27: '2곳', and the user made one)
        same = lambda uid: twins.get(uid, uid)
        many = len({same(u['id']) for _, u, _ in em.usage(self.project, s['image'])})
        only = False
        if many > 1:
            answer = messagebox.askyesnocancel(
                '함께 쓰는 이미지', f'이 이미지는 {many}곳에서 쓰고 있어요. 어디까지 바꿀까요?',
                parent=self, yes=f'{many}곳 모두 바꾸기', no='이 단계만 바꾸기')
            if answer is None:
                return False
            only = not answer

        def fn():
            step, was = self.step_of(s['id'])[1], s['image']
            image = em.own_image(self.project, step) if only else was
            apply(self.project['images'][image])
            for _, q, _ in em.usage(self.project, was) if only else ():
                if same(q['id']) == same(step['id']) and q.get('image') == was:
                    q['image'] = image
            if also:
                also(step)
        return self.edit(fn)

    def remove_image(self, uid):
        uses = em.usage(self.project, uid)
        if uses:
            places = '\n'.join(f'· {em.place(self.project, tab, s["id"])} ({role})' for tab, s, role in uses[:8])
            more = f'\n· 그 밖에 {len(uses) - 8}곳' if len(uses) > 8 else ''
            messagebox.showinfo('사용 중인 이미지', f'아래 단계에서 쓰고 있어 지울 수 없어요.\n\n{places}{more}', parent=self)
        else:
            self.edit(lambda: self.project['images'].pop(uid) and None)

    def rename_image(self, uid):
        name = self.ask_name('이미지 이름', self.image_name(uid))
        if name:
            self.edit(lambda: self.project['images'][uid].update(name=name))

    def image_menu(self, uid, x, y):
        if not self.editable():
            return
        uses = em.usage(self.project, uid)
        places = lambda: open_menu_at(self, x, y, [
            (f'{em.place(self.project, tab, s["id"])} · {role}', lambda t=tab, i=s['id']: self.go_to(t, i), True, False) for tab, s, role in uses[:20]])
        open_menu_at(self, x, y, [
            ('단계로 추가', lambda: self.add_library_step(uid), True, False),
            ('이름 바꾸기…', lambda: self.rename_image(uid), True, False),
            ('라이브러리에 넣기', lambda: (self.keep_picture(uid), self.say('이미지 라이브러리에도 넣었어요.')), True, False),
            (f'쓰는 곳 {len(uses)}개 보기…' if uses else '쓰는 곳 없음', places, bool(uses), False),
            None,
            ('삭제', lambda: self.remove_image(uid), True, False)])

    def go_to(self, tab, uid):
        if tab != self.active_tab:
            self.select_tab(tab)
        if self.select([uid]):
            self.reveal(uid, True)

    def pick_library(self, at):
        self.library_pick('추가할 이미지', lambda uid: self.add_library_step(uid, at))

    # -- P1-04 area change, P1-01 scene save ---------------------------------------------
    def add_area_step(self, at=None):
        from screen_ui import select_screen
        at = self.insertion() if at is None else at

        def picked(_, roi):
            s = core.step('area')
            s.update(areas=[dict(id='영역1', rect=[int(v) for v in roi])], area_match='all', timeout=30.)
            self.insert(s, at)
        select_screen(self, 'image', picked)

    def add_area(self, s):
        from screen_ui import select_screen

        def picked(_, roi):
            names = {a['id'] for a in s.get('areas') or ()}
            n = next(i for i in range(1, 100) if f'영역{i}' not in names)
            self.change(s, areas=list(s.get('areas') or []) + [dict(id=f'영역{n}', rect=[int(v) for v in roi])])
        if len(s.get('areas') or ()) >= 50:
            self.refuse('영역은 50곳까지예요.')
            return
        select_screen(self, 'image', picked)

    def add_snap_step(self, at=None):
        s = core.step('snap')
        s.update(snap=dict(name='화면', fmt='png', stable=.5, max_saves=0, markers=[]), timeout=60.)
        self.insert(s, self.insertion() if at is None else at)
