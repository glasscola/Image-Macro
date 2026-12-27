"""Adding, removing and changing the independent workflows of a project, and
what their runs report."""
import uuid

import core
import editor_model as em
import message_box as messagebox
from macro_tabs import MAX_TABS, tab_count, tab_name, tab_steps

# What belongs to one workflow (the first one keeps it in the project itself).
OF_A_TAB = ('workflow_repeats', 'repeat_on_reappear', 'routes', 'ranges', 'repeat_enabled', 'board', 'card_failure', 'input_priority',
            'search_scope', 'view_groups', 'saved_flow')


class TabEditor:
    active_tab = 0

    @property
    def tab_steps(self):
        return tab_steps(self.project, self.active_tab)

    @property
    def tab_options(self):
        return self.project if self.active_tab == 0 else self.project['tabs'][self.active_tab - 1]

    def select_tab(self, index):
        if self.active_tab == index:
            return True
        if self.recorder or not self.inspector.commit() or not self.leave_page():
            return False
        self.active_tab = index
        self.selected.clear()
        self.group_shown = None
        self.current = self.tab_current.get(index)
        self.cycle_caption = self.tab_cycles.get(index, '')
        self.last_wait_state = None
        kept = self.tab_view().get('scroll', 0)
        self.render()
        if self.editable():
            self.say('준비')                       # what was said is about the work before (12-27)
        if not self.start_box.winfo_manager():
            self.tab_view()['scroll'] = kept        # drawing it wrote the place of the work before over it (12-27)
            self.view.restore_scroll()
        return True

    def available_tab_name(self):
        names = {tab_name(self.project, index) for index in range(tab_count(self.project))}
        return next(f'작업 {number}' for number in range(1, MAX_TABS + 1)
                    if f'작업 {number}' not in names)

    def add_tab(self, kind=None):
        """kind: 'keys', 'image' or 'nodes' (start_page); None: an ordinary work."""
        if self.editable() and self.making is None and tab_count(self.project) < MAX_TABS and self.leave_page():
            tab = self.empty_tab()
            if kind == 'nodes':
                tab.update(board=True, card_failure='skip_run')

            def fn():
                self.project.setdefault('tabs', []).append(tab)
            if self.edit(fn):
                self.at_start = False
                if kind:
                    self.make_kind(tab['id'], kind)
                self.select_tab(tab_count(self.project) - 1)

    def empty_tab(self):
        return {'id': uuid.uuid4().hex, 'name': self.available_tab_name(), 'steps': []}

    def rename_tab(self):
        if not self.editable():
            return
        name = self.ask_name('작업 이름 바꾸기', tab_name(self.project, self.active_tab))
        if name and name != tab_name(self.project, self.active_tab):
            self.edit(lambda: self.tab_options.update({'name' if self.active_tab else 'first_tab_name': name}))

    def remove_tab(self):
        if not self.editable() or tab_count(self.project) < 2 or not self.leave_page():
            return
        if self.tab_steps and not messagebox.askyesno('작업 삭제', '이 작업과 안에 있는 단계를 모두 삭제할까요?', parent=self, yes='삭제', danger=True):
            return
        before = self.active_tab

        def fn():
            tabs = self.project['tabs']
            if before:
                tabs.pop(before - 1)
            else:                              # the second tab becomes the first one
                first = tabs.pop(0)
                for key in OF_A_TAB:
                    self.project.pop(key, None)
                    if key in first:
                        self.project[key] = first[key]
                self.project['steps'] = first['steps']
                self.project['first_tab_name'] = first['name']
                self.project['first_tab_id'] = first.get('id') or uuid.uuid4().hex
            self.active_tab = min(before, tab_count(self.project) - 1)
            self.selected.clear()
            self.states.clear()
            self.clear_tab_run()
        if self.edit(fn):
            self.view.restore_scroll()
        else:
            self.active_tab = before
            self.render()

    def move_stage_to_tab(self, step, index):
        nodes = {node['id'] for node in core.walk([step])}

        def crosses(node):
            return bool(node['source']) and ((node['id'] in nodes) != (node['source'] in nodes))
        if any(crosses(node) for node in core.walk(self.tab_steps)):
            self.refuse('다른 단계의 인식 결과와 연결되어 있어 옮길 수 없어요.')
            return
        uid, here = step['id'], self.active_tab

        def fn():
            if index == tab_count(self.project):
                self.project.setdefault('tabs', []).append(self.empty_tab())
            s = self.step_of(uid)[1]
            em.leave(em.groups_of(self.project, here).get(s.get('group')), s)
            self.tab_steps[:] = [q for q in self.tab_steps if q is not s]
            tab_steps(self.project, index).append(s)
            em.settle(self.project, here)
            em.settle(self.project, index)
        if self.edit(fn):
            self.go_to(index, uid)

    def clear_tab_run(self):
        self.tab_status.clear()
        self.tab_current.clear()
        self.tab_cycles.clear()
        self.current = None
        self.cycle_caption = ''

    def tab_run_event(self, index, kind, value):
        visible = index == self.active_tab
        name = tab_name(self.project, index)
        if kind == 'state':
            self.tab_status[index] = value
            if value == '정지됨':
                uid = self.tab_current.get(index)
                if uid and self.states.get(uid, ('',))[0] in ('running', 'paused'):
                    self.set_state(uid,'stopped','정지됨')
            self.event('log', f'[{name}] {value}', counted=True)
        elif kind == 'log':
            self.event(kind, f'[{name}] {value}', counted=True)
            return
        elif kind == 'workflow_iteration':
            n, total = value
            self.tab_cycles[index] = f'전체 {n}/{total}회 · ' if total else f'전체 {n}번째 · '
            nodes = [node['id'] for node in core.walk(tab_steps(self.project, index))]
            for uid in nodes:
                self.states.pop(uid, None)
            if visible:
                self.cycle_caption=self.tab_cycles[index]
                self.to_paint |= set(nodes)
            return
        elif kind == 'active':
            self.tab_current[index] = value
            node = next(node for node in core.walk(tab_steps(self.project,index)) if node['id']==value)
            watching = node['kind'] in ('image','find','wait','condition')
            self.tab_status[index] = '감시 중' if watching else '동작 중'
            if not visible:
                self.set_state(value,'running','이미지 찾는 중' if watching else '실행 중')
        elif kind in ('waiting','image_iteration','seen','step_done','step_skipped','step_error','iteration'):
            if kind == 'waiting':
                self.tab_status[index] = '감시 중'
            if not visible:
                self.update_hidden_step(index,kind,value)
        if kind != 'state' and (visible or kind in ('input_blocked','input_clear')):
            self.event(kind,value,counted=True)
        (self.sidebar if self.side_shown else self.rail).paint_tab(index)

    def update_hidden_step(self, index, kind, value):
        if kind == 'waiting':
            self.set_state(value[0],'running',f'기다리는 중 · {value[1]}초')
        elif kind == 'image_iteration':
            self.set_state(value[0],'running',f'{value[1]}회째 반복 중')
        elif kind == 'step_done':
            self.step_over(value)
            self.keep_record('done', value, '완료')
        elif kind == 'seen':
            self.found_step(value)
        elif kind == 'step_skipped':
            self.set_state(value,'stopped','동작 건너뜀')
        elif kind == 'step_error':
            self.set_state(value[0],'error','! 실패')
            self.keep_record('error', value[0], str(value[1]))
            self.last_error = f'{tab_name(self.project,index)} · {value[1]}'
            self.failed_at = value[0]
        elif kind == 'iteration':
            loop = next(node for node in core.walk(tab_steps(self.project,index)) if node['id']==value[0])
            for child in core.walk(loop['children']):
                self.states.pop(child['id'],None)
            self.set_state(value[0],'running',em.round_words(value[1],value[2]))
