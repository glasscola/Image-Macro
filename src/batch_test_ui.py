"""The batch recognition test window (v67 §8). Nothing is clicked or typed."""
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import batch_test
import core
import dialogs
from image_files import IMAGE_TYPES
import ui_theme as t

SCOPE_LABELS = (('tab', '현재 작업'), ('all', '모든 작업'), ('selected', '선택한 이미지'),
                ('retry', '못 찾은 이미지'))
SOURCE_LABELS = (('desktop', '지금 화면'), ('file', '이미지 파일'),
                 ('folder', '이미지 폴더'))


class BatchTestUI:
    batch_rows = ()
    batch_screens = ()

    def batch_test_dialog(self):
        import diagnostics
        if self.runner:
            messagebox.showinfo('여러 화면으로 시험', '실행 중에는 시험할 수 없어요.', parent=self)
            return
        developer = diagnostics.ENABLED or diagnostics.DRY_RUN
        win, body, foot = dialogs.form(self, '이미지가 잘 찾아지는지 보기')
        screen = win.winfo_screenwidth() - t.px(40), win.winfo_screenheight() - t.px(120)
        win.geometry(f'{min(t.px(1120), screen[0])}x{min(t.px(720), screen[1])}')
        win.minsize(min(t.px(820), screen[0]), min(t.px(520), screen[1]))
        dialogs.words(body, '등록한 이미지를 화면에서 찾아보기만 해요. 클릭과 키 입력은 하지 않아요.', fg=t.MUTED, pady=(0, t.px(10)))
        options = tk.Frame(body, bg=t.WHITE)
        options.pack(fill='x')

        def choices(row, text, labels):
            tk.Label(options, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14, True)).grid(row=row, column=0, sticky='w', padx=(0, t.px(16)))
            seg = t.Segment(options, labels, labels[0][0], size=13)
            seg.grid(row=row, column=1, sticky='w', pady=t.px(3))
            return seg
        scope, source = choices(0, '시험할 이미지', SCOPE_LABELS), choices(1, '시험할 화면', SOURCE_LABELS)
        for key, can in (('selected', self.selected), ('retry', batch_test.retry_ids(self.batch_rows))):
            scope.buttons[key].set(state='normal' if can else 'disabled')
        actions = tk.Frame(body, bg=t.WHITE)
        actions.pack(fill='x', pady=(t.px(10), t.px(4)))
        bar = tk.Canvas(actions, bg=t.HEAD, width=t.px(180), height=t.px(6), highlightthickness=0)
        status = tk.Label(actions, text='', bg=t.WHITE, fg=t.MUTED, font=t.font(13), justify='left', anchor='w')
        totals = dialogs.words(body, '', bold=True, side='bottom', pady=(t.px(8), 0))

        table = tk.Frame(body, bg=t.WHITE)
        table.pack(fill='both', expand=True, pady=(t.px(6), 0))
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(0, weight=1)
        left = tk.Frame(table, bg=t.WHITE, highlightthickness=1, highlightbackground=t.LINE)
        left.grid(row=0, column=0, sticky='nsew')
        columns = [key for key, _ in batch_test.COLUMNS if key != 'tab_name'] + (['reason'] if developer else [])
        tree = ttk.Treeview(left, columns=columns, show='tree headings', height=4, style='Batch.Treeview')
        tree.heading('#0', text='번호', anchor='w')
        tree.column('#0', width=t.px(110), stretch=False)
        labels = dict(batch_test.COLUMNS, reason='사유', count='개수', scale='크기', ms='시간')
        widths = dict(screen=90, name=110, result=120, count=48, point=90, scale=52, ms=72, method=110, reason=220)
        for key in columns:
            tree.heading(key, text=labels[key], anchor='w')
            tree.column(key, width=t.px(widths.get(key, 80)), minwidth=t.px(widths.get(key, 80)), stretch=key in ('name', 'result'))
        style = ttk.Style(win)
        style.layout('Batch.Treeview', [('Treeview.treearea', dict(sticky='nswe'))])
        style.configure('Batch.Treeview', rowheight=t.px(40), font=t.font(13), background=t.WHITE, fieldbackground=t.WHITE, foreground=t.INK,
                        borderwidth=0)
        style.configure('Batch.Treeview.Heading', font=t.font(13, True), foreground='#101828')     # Windows draws it light
        style.map('Batch.Treeview', background=[('selected', t.TINT2)], foreground=[('selected', t.INK)])
        down, across = t.Bar(left, tree.yview), t.Bar(left, tree.xview, orient='horizontal')
        tree.configure(yscrollcommand=down.set, xscrollcommand=across.set)
        down.pack(side='right', fill='y')
        across.pack(side='bottom', fill='x')
        tree.pack(side='left', fill='both', expand=True)
        right = tk.Frame(table, bg=t.SOFT, width=t.px(250))
        right.grid(row=0, column=1, sticky='ns', padx=(t.px(12), 0))
        right.pack_propagate(False)
        preview = tk.Label(right, bg=t.SOFT, text='결과 화면이\n여기에 보여요', fg=t.MUTED, font=t.font(13))
        preview.pack(fill='both', expand=True)

        def grown(done, total):
            w = bar.winfo_width() * done / max(1, total)
            bar.delete('all')
            bar.create_rectangle(0, 0, w, bar.winfo_height(), fill=t.ACCENT, width=0)

        state = dict(cancel=False, worker=None, screens=[], rows=[], photos={})

        def thumb(key):
            if key not in state['photos']:
                try:
                    im = core.decode_image(self.project['images'][key]['data'])
                    im.thumbnail((t.px(60), t.px(30)))
                    state['photos'][key] = ImageTk.PhotoImage(im, master=win)
                except Exception:
                    state['photos'][key] = None
            return state['photos'][key]

        def show_screen(name):
            for screen_name, image, kind, origin in state['screens']:
                if screen_name != name:
                    continue
                rows = [r for r in state['rows'] if r['screen'] == name]
                im = batch_test.annotate(image, rows, origin)
                width, height = max(80, right.winfo_width() - 8), max(80, right.winfo_height() - 8)
                im.thumbnail((width, height))
                photo = ImageTk.PhotoImage(im, master=win)
                preview.configure(image=photo, text='')
                preview.photo = photo
                return

        def fill(rows):
            tree.delete(*tree.get_children())
            for n, r in enumerate(rows, 1):
                values = []
                for key in columns:
                    value = r.get(key)
                    if key == 'point' and value:
                        value = f'{value[0]}, {value[1]}'
                    elif key == 'ms' and value is not None:
                        value = f'{value} ms'
                    values.append('' if value is None else value)
                tag = r['outcome']
                tree.insert('', 'end', iid=str(n - 1), text=f'  {n}', image=thumb(r['image']) or '',
                            values=values, tags=(tag,))
            tree.tag_configure('missed', foreground=t.RED)
            tree.tag_configure('held', foreground=t.AMBER)
            s = batch_test.summary(rows)
            if s['total']:
                totals.configure(text=f'전체 {s["total"]}건 · 찾음 {s["found"]} · 못 찾음 {s["missed"]} · '
                                      f'보류 {s["held"]} · 평균 {s["mean_ms"]} ms · 느린 쪽 {s["p95_ms"]} ms · '
                                      f'합계 {s["total_ms"] / 1000:.1f}초')

        def selected_row(_=None):
            chosen = tree.selection()
            if chosen:
                show_screen(state['rows'][int(chosen[0])]['screen'])
        tree.bind('<<TreeviewSelect>>', selected_row)

        def read_screens():
            kind = source.value
            if kind == 'file':
                path = filedialog.askopenfilename(parent=win, title='저장된 화면 이미지',
                                                  filetypes=[('이미지', ' '.join('*.' + x for x in IMAGE_TYPES)), ('모든 파일', '*.*')])
                if not path:
                    return None
                return [(os.path.basename(path), Image.open(path).convert('RGB'), 'file', (0, 0))]
            if kind == 'folder':
                folder = filedialog.askdirectory(parent=win, title='화면 이미지 폴더')
                if not folder:
                    return None
                paths = batch_test.screen_files(folder)
                if not paths:
                    messagebox.showinfo('여러 화면으로 시험', '폴더에 화면 이미지가 없어요.', parent=win)
                    return None
                return [(os.path.basename(p), Image.open(p).convert('RGB'), 'file', (0, 0)) for p in paths]
            import desktop, screen_ui
            screen_ui.hide(win)
            screen_ui.hide(self)
            self.update()
            self.after(250)
            try:
                image = desktop.capture(None)
                origin = tuple(desktop.bounds()[:2])
            finally:
                self.deiconify()
                win.deiconify()
            return [('지금 화면', image, 'desktop', origin)]

        def start():
            if state['worker'] is not None:
                return
            chosen = batch_test.targets(self.project, scope.value, self.active_tab, self.selected,
                                        batch_test.retry_ids(self.batch_rows))
            if not chosen:
                messagebox.showinfo('여러 화면으로 시험', '시험할 이미지가 없어요.', parent=win)
                return
            try:
                screens = read_screens()
            except Exception:
                messagebox.showerror('여러 화면으로 시험', '화면을 읽을 수 없어요.', parent=win)
                return
            if not screens:
                return
            state.update(cancel=False, screens=screens, rows=[])
            whole = len(chosen) * len(screens)
            bar.pack(side='right')
            grown(0, whole)
            status.configure(text=f'이미지 {len(chosen)}개를 화면 {len(screens)}장에서 찾는 중…')
            go.configure(state='disabled')
            stop.configure(state='normal')
            outcome = {}

            def progress(done, total):
                outcome['done'] = done

            def work():
                try:
                    outcome['rows'] = batch_test.run(
                        self.project, chosen, [(n, im, k) for n, im, k, _ in screens], progress=progress,
                        cancel=lambda: state['cancel'], developer=developer)
                except batch_test.Cancelled:
                    outcome['cancelled'] = True
                except Exception as error:
                    outcome['error'] = error
            worker = threading.Thread(target=work, daemon=True, name='Image Macro batch test')
            state['worker'] = worker
            worker.start()

            def poll():
                if not win.winfo_exists():
                    state['cancel'] = True
                    return
                grown(outcome.get('done', 0), whole)
                if worker.is_alive():
                    win.after(100, poll)
                    return
                state['worker'] = None
                bar.pack_forget()
                go.configure(state='normal')
                stop.configure(state='disabled')
                if 'cancelled' in outcome:
                    status.configure(text='취소했어요.')
                    return
                if 'error' in outcome:
                    status.configure(text='시험을 마치지 못했어요.')
                    return
                rows = outcome['rows']
                state['rows'] = rows
                self.batch_rows = rows
                self.batch_screens = screens
                status.configure(text='끝났어요. 줄을 고르면 그 화면에 상자가 보여요.')
                fill(rows)
                save.configure(state='normal')
                show_screen(screens[0][0])
            win.after(100, poll)

        def cancel():
            state['cancel'] = True
            status.configure(text='취소하는 중…')

        def save_table():
            if not state['rows']:
                return
            path = filedialog.asksaveasfilename(parent=win, title='결과 저장', defaultextension='.csv',
                                                filetypes=[('표 파일', '*.csv')], initialfile='일괄 인식 결과.csv')
            if path:
                batch_test.save_csv(state['rows'], path, developer)
                status.configure(text='결과를 저장했어요.')

        def close():
            state['cancel'] = True
            win.destroy()
        go = t.Btn(actions, '시험 시작', start, kind='primary', height=36)
        go.pack(side='left')
        stop = t.Btn(actions, '취소', cancel, height=36, state='disabled')
        stop.pack(side='left', padx=t.px(8))
        status.pack(side='left', padx=t.px(8))
        dialogs.buttons(win, foot, '닫기', close, close=None)
        save = t.Btn(foot, '결과 저장', save_table, height=38, state='disabled')
        save.pack(side='left')
        win.protocol('WM_DELETE_WINDOW', close)
        win.bind('<Escape>', lambda _: close())
        if self.batch_rows:
            state['rows'] = list(self.batch_rows)
            state['screens'] = list(self.batch_screens)
            fill(state['rows'])
            if state['screens']:
                win.after(150, lambda: show_screen(state['screens'][0][0]))
            save.configure(state='normal')
            status.configure(text='지난 시험 결과예요.')

    # -- §9: one registered image analysed, recommendations applied on request --
    def image_advice_dialog(self, s):
        import image_advice
        try:
            import desktop
            dpis = [m.get('dpi', 96) for m in desktop.monitors()]
        except Exception:
            dpis = []
        try:
            out = image_advice.analyze(self.project, s, dpis)
        except Exception:
            messagebox.showerror('이미지 분석', '이미지를 분석하지 못했어요.', parent=self)
            return
        win, body, foot = dialogs.form(self, '이미지 분석')
        top = tk.Frame(body, bg=t.WHITE)
        top.pack(fill='x', pady=(0, t.px(10)))
        try:
            im = core.decode_image(self.project['images'][s['image']]['data'])
            im.thumbnail((t.px(160), t.px(110)))
            photo = ImageTk.PhotoImage(im, master=win)
            shown = tk.Label(top, image=photo, bg=t.SOFT)
            shown.photo = photo
            shown.pack(side='left', padx=(0, t.px(14)))
        except Exception:
            pass
        m = out['measures']
        facts = [f'종류: {out["kind_text"]}', f'크기: 가로 {m["width"]}, 세로 {m["height"]}']
        if out['text']:
            facts.append(f'읽은 글자: {out["text"]}')
        dialogs.words(top, '\n'.join(facts), side='left')
        if not out['advice']:
            dialogs.words(body, '지금 설정으로 충분해요.')
        chosen = []
        actions = dict(anchor=('기준점 고르기', lambda: self.set_anchor(s)),
                       mask=('배경 지우기', lambda: self.edit_mask(s)),
                       scope=('찾을 범위', lambda: self.choose_scope([s])),
                       recapture=('다시 캡처', lambda: self.capture_target(replace=s)))
        for a in out['advice']:
            row = tk.Frame(body, bg=t.WHITE)
            row.pack(fill='x', pady=t.px(4))
            if a.get('action') in actions:
                label, fn = actions[a['action']]
                t.Btn(row, label, lambda fn=fn: (win.destroy(), fn()), height=34).pack(side='right', padx=(t.px(12), 0))
            if 'values' in a:
                box = t.Check(row, a['text'], True)
                box.configure(wraplength=t.px(400))
                box.pack(side='left')
                chosen.append((box, a['values']))
            else:
                dialogs.words(row, a['text'], wrap=400, side='left')

        def apply():
            values = {}
            for box, v in chosen:
                if box.value:
                    values.update(v)
            if values:
                self.change(s, **values)
            win.destroy()
        if chosen:
            dialogs.buttons(win, foot, '적용', apply)
        else:
            dialogs.buttons(win, foot, '닫기', win.destroy, close=None)

    # -- §10: look-alike registered images -----------------------------------------
    def conflict_dialog(self):
        import image_advice
        win, body, foot = dialogs.form(self, '비슷한 이미지 검사')
        status = dialogs.words(body, '등록한 이미지끼리 비교하는 중…')
        dialogs.buttons(win, foot, '닫기', win.destroy, close=None)
        win.update()
        try:
            found = image_advice.conflicts(self.project)
        except Exception:
            status.configure(text='비교하지 못했어요.')
            return
        if not found:
            status.configure(text='헷갈릴 만큼 비슷한 이미지가 없어요.')
            return
        status.configure(text=f'헷갈릴 수 있는 이미지 {len(found)}쌍이 있어요.')
        area = t.Scroll(body)
        area.canvas.configure(width=t.px(640), height=min(t.px(520), t.px(170) * len(found)))
        area.pack(fill='both', expand=True, pady=(t.px(8), 0))
        win.bind('<MouseWheel>', area.wheel)
        inner = area.body
        photos = []
        for c in found:
            box = tk.Frame(inner, bg=t.WHITE)
            box.pack(fill='x', pady=t.px(6))
            tk.Frame(box, bg=t.LINE, height=1).pack(fill='x', pady=(0, t.px(8)))
            kind = '작은 이미지가 큰 이미지 안에 들어 있음' if c['kind'] == 'inside' else '모양이 거의 같음'
            dialogs.words(box, f'{c["name_a"]}, {c["name_b"]}', bold=True)
            dialogs.words(box, kind, 13, fg=t.MUTED, pady=(0, t.px(4)))
            try:
                im = image_advice.compare_image(self.project, c['a'], c['b'], 64)
                im.thumbnail((t.px(600), t.px(90)))
                photo = ImageTk.PhotoImage(im, master=win)
                photos.append(photo)
                tk.Label(box, image=photo, bg=t.WHITE).pack(anchor='w')
            except Exception:
                pass
            for line in c['advice']:
                dialogs.words(box, line, 13, fg=t.MUTED, wrap=600)
        win.photos = photos
