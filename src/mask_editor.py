"""Cut-out editor: choose which pixels of a registered image are compared.

Opened from the capture confirmation and from a card's '찾는 방법' menu.
Automatic background removal, eraser and restore brushes, brush size, zoom,
undo/redo, reset, the original shown for comparison and a quality check of
the mask; the original image is never changed, only the mask (see masks.py).
"""
import tkinter as tk
from PIL import ImageTk

import masks

WHITE = '#ffffff'
INK = '#14253b'
MUTED = '#566981'


CHECK_DELAY = 400   # ms without an edit before the cut-out is checked again


def open_mask_editor(app, image, mask, on_done, *, outside=None, check=None):
    """on_done(mask or None) after 확인; nothing after 취소. None = compare all.
    check(mask) -> text: run on a background thread CHECK_DELAY ms after the
    last edit (F5: original and cut-out searched on the capture screen); a
    result of an older edit never replaces a newer one."""
    win = app.dialog('배경 지우기 (누끼)')
    win.attributes('-topmost', True)
    state = dict(mask=mask.copy() if mask is not None else masks.full(image.size), undo=[], redo=[],
                 keep=False, original=False)
    longest = max(image.size)
    zoom = dict(scale=max(1, min(8, 480 // max(1, longest))))
    tk.Label(win, text='회색 바둑판 부분은 비교하지 않아요. 배경·투명 부분·바뀌는 주변을 지우세요.',
             bg=WHITE, fg=INK, padx=12, pady=6, justify='left', wraplength=520).pack(anchor='w')
    canvas = tk.Canvas(win, width=image.width * zoom['scale'], height=image.height * zoom['scale'], bg=WHITE,
                       highlightthickness=1, highlightbackground='#dae3ee', cursor='crosshair')
    canvas.pack(padx=12, pady=4)
    status = tk.Label(win, text='', bg=WHITE, fg=MUTED, padx=12, anchor='w')
    status.pack(fill='x')
    checked = tk.Label(win, text='', bg='#edf2ff', fg=INK, padx=12, pady=4, anchor='w', justify='left',
                       wraplength=520)
    if check is not None:
        checked.pack(fill='x', padx=12, pady=(2, 0))
    pending = dict(after=None, edit=0)
    tools = tk.Frame(win, bg=WHITE, padx=12, pady=4)
    tools.pack(fill='x')
    size = tk.IntVar(win, value=max(2, min(16, longest // 12)))
    mode = tk.StringVar(win, value='erase')

    def redraw():
        scale = zoom['scale']
        canvas.configure(width=image.width * scale, height=image.height * scale)
        shown = masks.preview(image, None if state['original'] else state['mask'], scale)
        photo = ImageTk.PhotoImage(shown, master=win)
        canvas.delete('all')
        canvas.create_image(0, 0, image=photo, anchor='nw')
        canvas.photo = photo
        share = masks.ratio(state['mask'])
        problem = masks.problem(state['mask'])
        warnings = [] if problem else masks.quality(image, state['mask'])
        text = problem or ' · '.join([f'비교하는 부분 {share:.0%}'] + warnings)
        status.configure(text=('원본을 보고 있어요 · ' if state['original'] else '') + text,
                         fg='#a92743' if problem else '#b54708' if warnings else MUTED)
        ok.configure(state='disabled' if problem else 'normal')
        if check is not None and not state['original']:
            schedule_check()

    def schedule_check():
        pending['edit'] += 1
        if pending['after'] is not None:
            win.after_cancel(pending['after'])
        pending['after'] = win.after(CHECK_DELAY, run_check)

    def run_check():
        import threading
        pending['after'] = None
        edit, current = pending['edit'], state['mask'].copy()
        if masks.problem(current):
            return
        checked.configure(text='배경 제거본을 다시 검사하는 중…')

        outcome = {}

        def work():
            try:
                outcome['text'] = check(None if masks.ratio(current) >= .999 else current)
            except Exception as error:
                outcome['text'] = f'검사하지 못했어요 · {str(error)[:80]}'

        worker = threading.Thread(target=work, daemon=True, name='Image Macro mask check')
        worker.start()

        def show():
            # Tk is touched on its own thread only; a newer edit was made
            # meanwhile: its own check shows instead.
            if not win.winfo_exists():
                return
            if worker.is_alive():
                win.after(60, show)
            elif edit == pending['edit']:
                checked.configure(text=outcome.get('text', ''))
        win.after(60, show)

    def remember():
        state['undo'].append(state['mask'].copy())
        del state['undo'][:-30]
        state['redo'].clear()

    def paint(event):
        if state['original']:
            return
        scale = zoom['scale']
        x, y = event.x / scale, event.y / scale
        state['mask'] = masks.brush(state['mask'], x, y, size.get() / 2, mode.get() == 'restore')
        redraw()

    def press(event):
        remember()
        paint(event)

    def automatic():
        remember()
        state['mask'] = masks.auto(image, outside=outside)
        redraw()

    def undo():
        if state['undo']:
            state['redo'].append(state['mask'])
            state['mask'] = state['undo'].pop()
            redraw()

    def redo():
        if state['redo']:
            state['undo'].append(state['mask'])
            state['mask'] = state['redo'].pop()
            redraw()

    def zoom_by(step):
        limit = max(1, 900 // max(1, longest))
        zoom['scale'] = max(1, min(max(2, limit), zoom['scale'] + step))
        redraw()

    def compare(_=None):
        state['original'] = not state['original']
        before.configure(text='편집 보기' if state['original'] else '원본 보기')
        redraw()

    def reset():
        remember()
        state['mask'] = masks.full(image.size)
        redraw()

    def finish():
        if masks.problem(state['mask']):
            return
        win.destroy()
        on_done(masks.stored(state['mask']))

    canvas.bind('<Button-1>', press)
    canvas.bind('<B1-Motion>', paint)
    app.button(tools, '자동 배경 지우기', automatic, True).pack(side='left')
    for label, value in (('지우개', 'erase'), ('복원', 'restore')):
        tk.Radiobutton(tools, text=label, variable=mode, value=value, bg=WHITE, fg=INK,
                       activebackground=WHITE).pack(side='left', padx=(10, 0))
    tk.Label(tools, text='크기', bg=WHITE, fg=INK).pack(side='left', padx=(12, 2))
    tk.Scale(tools, from_=1, to=32, orient='horizontal', variable=size, length=110, showvalue=True,
             bg=WHITE, highlightthickness=0).pack(side='left')
    controls = tk.Frame(win, bg=WHITE, padx=12, pady=10)
    controls.pack(fill='x')
    ok = app.button(controls, '확인', finish, True)
    ok.pack(side='right')
    app.button(controls, '취소', win.destroy).pack(side='right', padx=6)
    app.button(controls, '되돌리기', undo).pack(side='left')
    app.button(controls, '다시하기', redo).pack(side='left', padx=(6, 0))
    app.button(controls, '모두 복원', reset).pack(side='left', padx=6)
    before = app.button(controls, '원본 보기', compare)
    before.pack(side='left')
    app.button(tools, '－', lambda: zoom_by(-1)).pack(side='right')
    app.button(tools, '＋', lambda: zoom_by(1)).pack(side='right', padx=4)
    tk.Label(tools, text='확대', bg=WHITE, fg=INK).pack(side='right', padx=(12, 2))
    win.bind('<Control-z>', lambda _: undo())
    win.bind('<Control-y>', lambda _: redo())
    win.bind('<Escape>', lambda _: win.destroy())
    redraw()
    return win
