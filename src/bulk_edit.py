"""Common settings of several selected image steps edited at once (v67 §16).
Every field starts at '바꾸지 않음': only the fields the user changes are
written, to every selected image step."""
import tkinter as tk
from tkinter import ttk

KEEP = '바꾸지 않음'
FIELDS = (
    ('threshold', '일치 기준', ((KEEP, None), ('0.8 · 느슨하게', .8), ('0.85', .85), ('0.9 · 기본', .9),
                                ('0.95 · 엄격하게', .95))),
    ('color_match', '색까지 일치', ((KEEP, None), ('켜기', True), ('끄기', False))),
    ('scales', '찾는 크기', ((KEEP, None), ('기본 (0.8~1.2배)', [.8, .9, 1., 1.1, 1.2]),
                            ('넓게 (0.5~2배)', [.5, .67, .8, 1., 1.25, 1.5, 2.]), ('원본 크기만', [1.]))),
    ('stable', '연속 확인 횟수', ((KEEP, None), ('1회 · 기본', 1), ('2회', 2), ('3회', 3))),
    ('priority', '노드 매크로 우선순위', ((KEEP, None),) + tuple((f'{n}' + (' · 기본' if n == 5 else ''), n)
                                                       for n in range(1, 10))),
    ('enabled', '실행 포함', ((KEEP, None), ('포함', True), ('제외', False))),
)


def image_steps(steps, selected):
    return [s for s in steps if s['id'] in selected and s.get('image')]


def values_of(choices):
    """{field: value} of the fields not left at '바꾸지 않음'."""
    out = {}
    for key, _, options in FIELDS:
        label = choices.get(key, KEEP)
        value = dict(options).get(label)
        if label != KEEP and value is not None:
            out[key] = list(value) if isinstance(value, list) else value
    return out


def apply(steps, values):
    for s in steps:
        for key, value in values.items():
            s[key] = list(value) if isinstance(value, list) else value


def open_bulk_editor(app, steps):
    win = app.dialog(f'선택한 이미지 {len(steps)}개 공통 설정')
    tk.Label(win, text='바꿀 항목만 고르세요. ‘바꾸지 않음’인 항목은 각 이미지의 설정을 그대로 둬요.',
             bg='#ffffff', fg='#566981', wraplength=420, justify='left').pack(anchor='w', padx=12, pady=(12, 6))
    grid = tk.Frame(win, bg='#ffffff')
    grid.pack(fill='x', padx=12)
    chosen = {}
    for row, (key, label, options) in enumerate(FIELDS):
        tk.Label(grid, text=label, bg='#ffffff', fg='#14253b').grid(row=row, column=0, sticky='w', pady=3)
        var = tk.StringVar(win, value=KEEP)
        ttk.Combobox(grid, textvariable=var, values=[o[0] for o in options], state='readonly',
                     width=22).grid(row=row, column=1, sticky='w', padx=8, pady=3)
        chosen[key] = var
    buttons = tk.Frame(win, bg='#ffffff')
    buttons.pack(fill='x', padx=12, pady=12)

    def done():
        values = values_of({k: v.get() for k, v in chosen.items()})
        win.destroy()
        if values:
            app.snapshot()
            apply(steps, values)
            app.preview_cache.clear()
            app.render()
    app.button(buttons, '적용', done, True).pack(side='right')
    app.button(buttons, '취소', win.destroy).pack(side='right', padx=6)
    win.bind('<Escape>', lambda _: win.destroy())
    return win
