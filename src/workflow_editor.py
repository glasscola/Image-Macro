"""Inline action picker and repeat-range interaction for the workflow list."""
import tkinter as tk

import core
from editor_layout import wrap_controls


class WorkflowEditor:
    def show_picker(self, host, owner=None, at=None, *, stages=False):
        if not self.editable():
            return
        if self.picker is not None and self.picker.winfo_exists():
            same_place = self.picker.master is host
            self.picker.destroy()
            if same_place:
                return
        panel = tk.Frame(host, bg='#edf3ff', padx=12, pady=10)
        self.picker = panel
        panel.pack(fill='x', pady=(7, 0))
        if at is None:
            items = owner['children'] if owner else self.tab_steps
            at = (items, len(items))
        title = '다음 단계에 추가' if stages else '이 이미지가 보이면 실행'
        tk.Label(panel, text=title, bg='#edf3ff', fg='#17304e',
                 font=('맑은 고딕', 10, 'bold')).pack(anchor='w')
        inputs = tk.Frame(panel, bg='#edf3ff')
        inputs.pack(fill='x', pady=(6, 0))
        controls = []

        def add(text, cmd, primary=False):
            def invoke():
                panel.destroy()
                cmd()
            controls.append(self.button(inputs,text,invoke,primary))

        if stages:
            add('이미지 캡처', lambda: self.capture_target(at=at), primary=True)
            add('이미지 파일 열기', lambda: self.import_images(at))
        else:
            add('찾은 이미지 클릭', lambda: self.add_detected_click(owner), primary=True)
        add('마우스·키보드 녹화', lambda: self.toggle_record(at))
        for text, kind in [('화면 위치 클릭', 'point'), ('마우스 이동', 'point_move'),
                           ('끌어 놓기', 'drag'), ('휠 굴리기', 'scroll')]:
            add(text, lambda k=kind: self.pick_motion(k, at=at))
        add('마우스 직접 입력', lambda: self.mouse_dialog(at=at))
        add('키·단축키 누르기', lambda: self.key_dialog(at=at))
        if stages:
            add('이미지 조합 조건', lambda: self.combo_dialog(at=at))
        add('글자 입력', lambda: self.text_dialog(at=at))
        add('잠시 기다리기', lambda: self.add_delay(at))
        add('횟수 세기', lambda: self.value_dialog('value_set', at=at))
        add('횟수 조건', lambda: self.value_dialog('value_if', at=at))
        wrap_controls(inputs,controls)
        if host is not self.next_stage:
            self.after_idle(lambda: self.reveal_widget(panel) if panel.winfo_exists() else None)

    def reveal_widget(self, widget):
        self.update_idletasks()
        bottom = widget.winfo_rooty() - self.list.winfo_rooty() + widget.winfo_height()
        height = self.canvas.winfo_height()
        if bottom > self.canvas.canvasy(height):
            self.canvas.yview_moveto(max(0, bottom-height+14) / max(1, self.list.winfo_height()))

    def add_delay(self, at):
        from tkinter import simpledialog
        seconds = simpledialog.askfloat('잠시 기다리기', '몇 초 동안 기다릴까요?',
                                         initialvalue=1, minvalue=0, maxvalue=3600, parent=self)
        if seconds is not None:
            step = core.step('delay')
            step['seconds'] = seconds
            self.insert(step, at)

    def value_dialog(self, kind, at=None, replace=None):
        """Set/add a named number, or run steps only while it meets a test.
        Values start at 0 for every run and are shared by the whole tab."""
        from tkinter import ttk
        s = replace or core.step(kind)
        win = self.dialog(core.KINDS[kind])
        body = tk.Frame(win, padx=16, pady=14)
        body.pack(fill='both', expand=True)
        tk.Label(body, text='값 이름').grid(row=0, column=0, sticky='w')
        name = tk.StringVar(value=s['var'])
        tk.Entry(body, textvariable=name, width=16).grid(row=0, column=1, sticky='w', padx=8, pady=3)
        if kind == 'value_set':
            choice = tk.StringVar(value=s['op'])
            labels = core.VALUE_OPS
            tk.Label(body, text='방법').grid(row=1, column=0, sticky='w')
        else:
            choice = tk.StringVar(value=s['test'])
            labels = core.VALUE_TESTS
            tk.Label(body, text='조건').grid(row=1, column=0, sticky='w')
        names = {label: key for key, label in labels.items()}
        shown = tk.StringVar(value=labels[choice.get()])
        ttk.Combobox(body, textvariable=shown, values=list(names), state='readonly', width=8).grid(
            row=1, column=1, sticky='w', padx=8, pady=3)
        tk.Label(body, text='숫자').grid(row=2, column=0, sticky='w')
        amount = tk.StringVar(value=str(s['amount']))
        tk.Entry(body, textvariable=amount, width=10).grid(row=2, column=1, sticky='w', padx=8, pady=3)
        hint = ('같은 이름의 값은 실행마다 0에서 시작해요. 더하기에 음수를 쓰면 빼요.' if kind == 'value_set'
                else '조건이 맞으면 안쪽 단계를, 아니면 "아닐 때" 단계를 실행해요.')
        tk.Label(body, text=hint, fg='#566981', wraplength=330, justify='left').grid(
            row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))
        note = tk.Label(body, text='', fg='#a92743')
        note.grid(row=4, column=0, columnspan=2, sticky='w')

        def done():
            label = name.get().strip()
            try:
                number = int(amount.get().strip())
            except ValueError:
                number = None
            if not 1 <= len(label) <= 40 or number is None or abs(number) > 10**9:
                note.configure(text='이름은 1~40자, 숫자는 정수로 적어 주세요.')
                return
            values = dict(var=label, amount=number)
            values['op' if kind == 'value_set' else 'test'] = names[shown.get()]
            win.destroy()
            if replace:
                self.change(replace, **values)
            else:
                s.update(values)
                self.insert(s, at)

        row = tk.Frame(body)
        row.grid(row=5, column=0, columnspan=2, sticky='e', pady=(10, 0))
        self.button(row, '취소', win.destroy).pack(side='right')
        self.button(row, '확인', done, True).pack(side='right', padx=(0, 8))

    def add_detected_click(self, owner):
        step = core.step('click')
        step.update(source=owner['id'], configured_target=True)
        self.insert(step, (owner['children'], len(owner['children'])))
