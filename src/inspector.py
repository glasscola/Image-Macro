"""The settings panel on the right: what is chosen, in both views.

One step, several steps (only ticked fields are written), a display group, or
(nothing chosen) the tab itself; while a run goes on, its state. A number or a
text is taken over with Enter or on leaving the field; a wrong one stays in
the field with the reason, and nothing else can be chosen until it is right
(commit)."""
from contextlib import nullcontext
import re
import tkinter as tk
from pathlib import Path

import combo
import core
import dialogs
import desktop
import editor_model as em
import key_input as ki
import key_node
import loop_end
import path_group
import picture_first
import search_scope
import ui_theme as t
from at_once import held

REPEATS = (('once', '한 번'), ('visible', '보이는 동안 반복'))
WAITS = (('forever', '나타날 때까지'), ('limit', '시간 제한'), ('once', '한 번만 확인'))
BUTTONS = (('left', '왼쪽'), ('right', '오른쪽'), ('middle', '가운데'))
CLICK_NAME = re.compile(r'(왼쪽|오른쪽|가운데|더블) 클릭( · \d+회)?')      # as mouse_values names one
SAME = object()


def repeat_of(s):
    return 'visible' if s.get('repeat_while_visible') else 'once'


def wait_of(s):
    if s.get('image_mode') == 'once':
        return 'once'
    return 'forever' if s.get('wait_forever') else 'limit'


WAIT_VALUES = dict(forever=dict(wait_forever=True, image_mode='wait'), limit=dict(wait_forever=False, image_mode='wait'),
                   once=dict(wait_forever=False, image_mode='once'))


class Inspector(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=t.WHITE)
        self.app = app
        self.job = self.key = None
        self.named = {}
        self.fields = []               # [(entry, take)] numbers and texts not taken over yet
        self.advanced = False
        self.collecting = None         # the key box that has the keyboard
        self.bulk = {}
        head = tk.Frame(self, bg=t.WHITE)
        head.pack(fill='x', padx=(t.px(20), t.px(8)), pady=(t.px(16), t.px(2)))
        self.title = tk.Label(head, bg=t.WHITE, fg=t.INK, font=t.font(19, True), anchor='w', width=1)
        self.title.pack(side='left', fill='x', expand=True)
        self.fold_button = t.Btn(head, '접기', lambda: app.fold_panel(False), 'ghost', height=32, size=14, pad=8, tip='설정 접기')
        self.fold_button.pack(side='right')
        # P1-04: the help on the window itself, as in the approved design (F1 too).
        self.help = t.Btn(head, '도움말', lambda: app.toggle_help('panel'), 'ghost', height=32, size=14, pad=8)
        self.help.pack(side='right')
        self.scroll = t.Scroll(self)
        self.scroll.pack(fill='both', expand=True)

    # -- when to draw ------------------------------------------------------------------------
    def refresh(self, now=False):
        """Soon, once, however many changes asked for it."""
        if now:
            if self.job:
                self.after_cancel(self.job)
            self.draw()
        elif self.job is None:
            self.job = self.after_idle(self.draw)

    def draw(self):
        self.job = None
        if self.app.panel_shown:
            with held(self):            # it was empty for .1 s at every change (12-26)
                self.fill()

    def fill(self):
        app = self.app
        where = self.scroll.canvas.yview()[0]
        focus = self.focus_name()
        for w in self.scroll.body.winfo_children():
            w.destroy()
        self.fields, self.collecting, self.photos, self.named = [], None, [], {}
        self.box = tk.Frame(self.scroll.body, bg=t.WHITE)
        self.box.pack(fill='x', padx=(t.px(20), t.px(12)), pady=(t.px(8), t.px(24)))
        entries = em.index(app.tab_steps)
        chosen = [entries[u].step for u in em.in_order(entries, app.selected)]
        page = app.page_name()
        if app.runner and page != 'preview':
            key = ('run',)
            self.draw_run()
        elif page and hasattr(app.page, 'side'):
            key = ('page', page)
            app.page.side(self)
        elif len(chosen) > 1:
            key = ('many', tuple(s['id'] for s in chosen))
            if key != self.key:
                self.bulk = {}
            self.draw_many(chosen)
        elif chosen:
            key = ('step', chosen[0]['id'])
            self.draw_step(chosen[0])
        elif app.group_shown:
            key = ('group', app.group_shown)
            self.draw_group(app.group_shown)
        else:
            self.key = None     # nothing chosen: this side is closed (editor_shell.fit_panel)
            return
        if key == self.key:
            self.scroll.update_idletasks()
            self.scroll.canvas.yview_moveto(where)
            if focus in self.named:
                self.named[focus].focus_set()
        else:
            self.scroll.canvas.yview_moveto(0)
        self.key = key

    def focus_name(self):
        try:
            now = self.focus_get()
        except KeyError:
            return None
        return next((k for k, w in getattr(self, 'named', {}).items() if w is now), None)

    def focus_first(self):
        for w in self.walk(self.box):
            if isinstance(w, (t.Btn, t.Toggle, tk.Entry)) and str(w.cget('state')) == 'normal':
                w.focus_set()
                return

    def walk(self, w):
        for c in w.winfo_children():
            yield c
            yield from self.walk(c)

    def listening(self):
        """Keys are being collected: a hotkey pressed now belongs to them."""
        return self.collecting is not None

    def commit(self):
        """Take over what was typed. False: it is wrong and stays in place."""
        for entry, take in list(self.fields):
            if entry.winfo_exists() and take() is False:
                self.after_idle(lambda e=entry: e.winfo_exists() and e.focus_set())
                return False
        return True

    # -- pieces ------------------------------------------------------------------------------------
    def label(self, text, size=14, bold=False, fg=None, pady=(0, 0), wrap=True, parent=None):
        w = tk.Label(parent or self.box, text=text, bg=t.WHITE, fg=fg or t.INK, font=t.font(size, bold), anchor='w', justify='left',
                     wraplength=t.px(292) if wrap else 0)
        w.pack(fill='x', pady=tuple(t.px(n) for n in pady))
        return w

    def rule(self):
        tk.Frame(self.box, bg=t.LINE, height=1).pack(fill='x', pady=t.px(14))

    def heading(self, text):
        """P1-04: a small title over a few rows (언제 끝낼지, 저장할 파일 …)."""
        return self.label(text, 16, True, pady=(4, 4))

    def summary(self, *lines):
        """P1-04: the box at the top that says what the chosen thing does
        now, in words made from its own settings. The first line is bold."""
        lines = [q for q in lines if q]
        if not lines:
            return None
        box = t.Box(self.box, 1, t.SUMMARY_BG, t.SUMMARY_EDGE, 9)
        box.pack(fill='x', pady=(t.px(2), t.px(12)))
        for n, text in enumerate(lines):
            tk.Label(box.inner, text=text, bg=t.SUMMARY_BG, fg=t.ACCENT if not n else t.SUMMARY_INK, font=t.font(14, not n),
                     anchor='w', justify='left', wraplength=t.px(266)).pack(
                fill='x', padx=t.px(14), pady=(t.px(11) if not n else 0, t.px(11) if n == len(lines) - 1 else t.px(2)))
        return box

    def row(self, text, parent=None):
        line = tk.Frame(parent or self.box, bg=t.WHITE)
        line.pack(fill='x', pady=t.px(5))
        if text:
            tk.Label(line, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14)).pack(side='left')
        return line

    def button(self, text, fn, icon=None, kind='plain', parent=None, **look):
        """A button as wide as the panel."""
        b = t.Btn(parent or self.box, text, lambda: self.commit() and fn(), kind, width=look.pop('width', 296), height=look.pop('height', 42),
                  state='normal' if self.app.editable() else 'disabled', **look)
        b.pack(pady=t.px(5), anchor='w')
        return b

    def menu(self, text, value, choices, name=None, parent=None, width=178):
        """A named value with a menu. choices() -> [(label, command, on, chosen)]."""
        line = self.row(text, parent)
        b = t.Btn(line, value, None, kind='select', width=width, height=38, anchor='w', size=14,
                  state='normal' if self.app.editable() else 'disabled')
        b.configure(command=lambda: self.commit() and self.app.popup_menu(b, choices()))
        b.pack(side='right')
        self.named[name or text] = b
        return b

    def toggle(self, text, value, fn, hint='', parent=None):
        line = self.row(text, parent)
        def flipped(on):
            if self.commit():       # what was typed above is kept
                fn(on)
            else:
                w.value = not on
                w.paint()
        w = t.Toggle(line, value, flipped, text=text, width=178 if t.text_width(text, t.px(14)) < t.px(108) else 116, state='normal' if self.app.editable() else 'disabled')
        w.pack(side='right')
        self.named[text] = w
        if hint:
            self.label(hint, 12, fg=t.MUTED, parent=parent)
        return w

    def number(self, text, value, low, high, fn, unit='', whole=False, parent=None, width=8):
        """fn(number) is called when a right number was typed."""
        line = self.row(text, parent)
        if unit:
            tk.Label(line, text=unit, bg=t.WHITE, fg=t.MUTED, font=t.font(13)).pack(side='right', padx=(t.px(6), 0))
        field = t.Field(line, f'{value:g}' if type(value) is float else str(value), width, justify='right')
        field.pack(side='right')
        note = tk.Label(parent or self.box, bg=t.WHITE, fg=t.RED, font=t.font(12), anchor='w')
        kept = [field.var.get()]

        def take(_=None):
            text_now = field.var.get().strip()
            if text_now == kept[0]:
                field.bad(False)
                note.pack_forget()
                return True
            try:
                n = int(text_now) if whole else float(text_now)
                if not low <= n <= high:
                    raise ValueError
            except ValueError:
                field.bad()
                note.configure(text=f'{low:g}~{high:g}{unit} 사이 {"정수" if whole else "숫자"}를 적으세요.')
                note.pack(fill='x', after=line)
                return False
            kept[0] = text_now
            field.bad(False)
            note.pack_forget()
            fn(n)
            return True
        self.entry(text, field, take, kept)
        return field

    def entry(self, name, field, take, kept=None):
        e = field.entry
        e.bind('<Return>', lambda _: (take(), 'break')[1])
        e.bind('<FocusOut>', lambda _: self.winfo_exists() and take(), add='+')
        if kept is not None:
            def back(_):
                field.var.set(kept[0])
                take()
                return 'break'
            e.bind('<Escape>', back)
        if not self.app.editable():
            e.configure(state='disabled')
        self.fields.append((e, take))
        self.named[name] = e

    def string(self, text, value, fn, limit=32, check=None):
        self.label(text, pady=(6, 4))
        field = t.Field(self.box, value, 10)
        field.pack(fill='x')
        note = tk.Label(self.box, bg=t.WHITE, fg=t.RED, font=t.font(12), anchor='w')
        kept = [value]

        def take(_=None):
            now = field.var.get()
            if now == kept[0]:
                field.bad(False)
                note.pack_forget()
                return True
            if not now.strip() or len(now) > limit:
                field.bad()
                note.configure(text=f'1~{limit}자로 적으세요.')
                note.pack(fill='x', after=field)
                return False
            kept[0] = now
            note.pack_forget()
            fn(now.strip() if limit <= 40 else now)
            return True
        self.entry(text, field, take, kept)
        return field

    def picture(self, uid, height=150, hit=None):
        """A registered picture on a checkered ground."""
        w, h = t.px(296), t.px(height)
        c = tk.Canvas(self.box, width=w, height=h, bg=t.WHITE, highlightthickness=1, highlightbackground=t.EDGE)
        c.pack(anchor='w', pady=(0, t.px(6)))
        c.create_image(0, 0, anchor='nw', image=t.PICTURES.get(('check', w, h), lambda: t.draw_checker(w, h, t.px(8))))
        photo = self.app.thumb(uid, (256, height - 36), 1.6) if uid in self.app.project['images'] else None
        if photo:
            c.create_image(w / 2, h / 2, image=photo)
        else:
            c.create_text(w / 2, h / 2, text='이미지를 선택하세요', font=t.font(14), fill=t.RED)
        return c, photo

    # -- one step --------------------------------------------------------------------------------------
    def step_summary(self, s):
        """The words of the summary box for one step (P1-04), or ()."""
        app, kind = self.app, s['kind']
        acts = em.summary(s)
        if kind == 'image':
            name = app.caption(s)[0]
            return (f'‘{name}’ 이미지를 찾으면 ' + ', '.join(acts) if acts else f'‘{name}’ 이미지를 찾기만 해요',)
        if key_node.is_node(s):
            return app.caption(s)
        if kind == 'loop':
            on = sum(1 for c in s['children'] if c['enabled'])
            title, desc = app.caption(s)
            return title, f'{on}단계 실행 · {len(s["children"]) - on}단계 건너뜀'
        if kind == 'area':
            return em.area_words(s), ('맞으면 ' + ', '.join(acts) if acts else '맞으면 다음 단계로')
        if kind == 'snap':
            cfg = s.get('snap') or {}
            marks = [app.image_name(m) for m in cfg.get('markers') or ()]
            seen = f'‘{", ".join(marks)}’ 이미지가 보이고 ' if marks else ''
            return (f'{seen}화면이 {cfg.get("stable", .5):g}초간 멈추면 한 장 저장',)
        return ()

    def draw_step(self, s):
        kind = s['kind']
        self.summary(*self.step_summary(s))
        if kind in em.RECOGNISE:
            self.title.configure(text='이미지 설정')
            self.draw_image(s)
        elif em.keys_of(s) and not any(e.get('target') for e in s.get('events') or ()) or kind in ('key', 'hold'):
            self.title.configure(text='키 입력')
            self.draw_keys(s)
        elif path_group.is_path(s):
            self.title.configure(text='마우스 경로')
            self.draw_path(s)
        else:
            names = {'click': '찾은 위치 클릭', 'delay': '기다리기', 'text': '글자 입력', 'loop': '반복', 'value_set': '횟수 세기',
                     'value_if': '횟수 조건', 'combo': '조건', 'point': '마우스 클릭', 'drag': '드래그', 'scroll': '휠', 'record': '녹화한 입력',
                     'break': '반복 끝내기', 'continue': '다음 반복으로', 'stop': '실행 끝내기',
                     'area': '화면 변화 조건', 'snap': '화면 저장'}
            self.title.configure(text='키보드 노드' if key_node.is_node(s) else '마우스 동작' if kind == 'record' and em.mouse_words(s) else names.get(kind, '단계 설정'))
            getattr(self, 'draw_' + kind, self.draw_plain)(s)
        self.rule()
        self.common(s)

    def common(self, s):
        self.toggle('이 단계 실행', s['enabled'], lambda on: self.app.toggle_steps({s['id']}))
        self.number('시작 전 기다림', float(round(s.get('before', 0), 3)), 0, 3600, lambda n: self.app.change(s, before=n), '초')
        line = self.row('')
        t.Btn(line, '이 단계만 시험', lambda: self.commit() and self.app.test_one(s['id']), 'plain', tip='클릭 없이 이 단계만 시험해요', width=178, height=38, size=14,
              state='normal' if self.app.editable() else 'disabled').pack(side='left')
        t.Btn(line, '삭제', self.app.delete, 'danger', width=104, height=38, size=14, pad=10,
              state='normal' if self.app.editable() else 'disabled').pack(side='right')

    def draw_image(self, s):
        app = self.app
        asset = app.project['images'].get(s['image'])
        self.picture(s['image'])
        self.button('다시 캡처' if asset else '이미지 캡처', lambda: app.capture_target(replace=s))
        if asset:
            self.label(asset.get('name') or '이미지', 13, fg=t.MUTED, pady=(0, 6))
        else:
            self.button('파일에서 선택', lambda: app.import_images(replace=s))
        if s['kind'] == 'image' and not s['children'] and app.editable():
            self.button('찾은 위치 클릭 추가', lambda: app.add_detected_click(s))
        child = next((c for c in core.walk(s['children']) if c['kind'] == 'click' and c.get('source') == s['id']), None)
        if child is not None:
            self.button('클릭 위치 바꾸기', lambda: app.select([child['id']]), height=38, size=14)
        if asset:
            self.way(s, asset)
        self.scope([s])
        if s['kind'] == 'image':
            acts = s.get('image_action') == 'click' or any(c['enabled'] for c in s['children'])      # nothing to do: nothing to repeat
            choices = lambda: [(text, lambda k=key: app.change(s, repeat_while_visible=k == 'visible'), key == 'once' or acts, key == repeat_of(s))
                               for key, text in REPEATS]
            self.menu('반복', dict(REPEATS)[repeat_of(s)], choices)
        self.rule()
        b = t.Btn(self.box, '고급 설정', self.unfold, 'field', height=38, size=15, bold=True, pad=4, anchor='w', width=296,
                  badge='접기' if self.advanced else '펼치기', badge_color=t.NAVY)
        b.pack(anchor='w')
        self.named['고급'] = b
        if self.advanced:
            self.draw_advanced(s, asset)

    def way(self, s, asset):
        """What of the picture is looked for; changed where it can be seen."""
        from capture_page import CHOICES, OLD_TEXT
        now = 'text' if asset.get('mode') == 'text' else 'cut' if asset.get('mask') or asset.get('alpha') else 'whole'
        self.menu('찾는 방법', next((name for key, name, *_ in CHOICES if key == now), OLD_TEXT), lambda: [
            (f'{name} · {words}', lambda k=key: self.app.edit_mask(s, k), True, key == now) for key, name, words, *_ in CHOICES])

    def unfold(self):
        self.advanced = not self.advanced
        self.refresh(now=True)

    def draw_advanced(self, s, asset):
        app = self.app
        if s['kind'] in ('image', 'wait'):
            def choices():
                return [(text, lambda k=key: app.change(s, **WAIT_VALUES[k]), key != 'once' or s['kind'] == 'image', key == wait_of(s))
                        for key, text in WAITS]
            self.menu('기다리기', dict(WAITS)[wait_of(s)], choices)
            if wait_of(s) == 'limit':
                self.number('최대', float(s['timeout']), .1, 3600, lambda n: app.change(s, timeout=n), '초')
            if wait_of(s) != 'forever' and not s['otherwise'] and not s.get('retry_count'):
                self.failure(s, '못 찾으면')
        if s['kind'] == 'image':
            def again(on):
                app.edit(lambda: em.look_again(app.step_of(s['id'])[1]) and None if on else em.disconnect(app.project, app.active_tab, s['id'], 'again'))
            self.toggle('없으면 다시 찾기', bool(s.get('retry_count')), again)
            if s.get('retry_count'):
                self.number('다시 찾는 횟수', s['retry_count'], 1, 1000, lambda n: app.change(s, retry_count=n), '회', whole=True)
                self.number('다시 찾기 전 기다림', float(s.get('retry_wait', 1.)), 0, 3600, lambda n: app.change(s, retry_wait=n), '초')
            if s.get('repeat_while_visible'):
                self.toggle('다음 이미지가 보이면 넘어가기', bool(s.get('advance_on_next')), lambda on: app.change(s, advance_on_next=on))
        self.number('일치 기준', round(s['threshold'] * 100, 1), 1, 100, lambda n: app.change(s, threshold=n / 100), '%')
        self.label('높을수록 더 똑같아야 찾아요. 90%가 기본이에요.', 12, fg=t.MUTED)
        self.number('연속 확인', s['stable'], 1, 100, lambda n: app.change(s, stable=n), '회', whole=True)
        self.label('이 횟수만큼 잇달아 찾아야 찾은 것으로 봐요. 보통은 1회면 돼요.', 12, fg=t.MUTED)
        self.toggle('색까지 일치', s.get('color_match', True), lambda on: app.change(s, color_match=on))
        if asset and asset.get('strict'):       # only where it was switched on before
            self.toggle('크기와 색이 똑같을 때만', True, lambda on: app.set_strict(s, on))
        if app.tab_options.get('board') and any(q is s for q in app.tab_steps):
            self.board(s)
        if not asset:
            return
        n = len(s.get('alternates') or ())
        self.menu('다른 모양', f'{n}개' if n else '없음', lambda: [
            ('다른 모양 추가… (마우스를 올린 상태 등)', lambda: app.add_alternate(s), n < 8, False),
            ('다른 모양 모두 지우기', lambda: app.change(s, alternates=[]), n > 0, False)])
        self.menu('기준점', '있음' if s.get('anchor') else '없음', lambda: [
            ('기준점 지정… (옆에 있는 글자·아이콘)', lambda: app.set_anchor(s), True, False),
            ('기준점 해제', lambda: app.change(s, anchor=None), bool(s.get('anchor')), False)])
        uses = len({u['id'] for _, u, _ in em.usage(app.project, s['image'])})
        self.menu('이미지 바꾸기', f'{uses}곳에서 사용' if uses > 1 else '선택…', lambda: [
            ('파일로 교체…', lambda: app.import_images(replace=s), True, False),
            ('저장된 이미지로…', lambda: app.choose_asset(s, 'image'), True, False),
            ('이 단계만 따로 복사', lambda: app.edit(lambda: em.own_image(app.project, app.step_of(s['id'])[1]) and None), uses > 1, False)])
        line = self.row('')
        t.Btn(line, '이미지 분석', lambda: app.image_advice_dialog(s), 'plain', width=144, height=38, size=14,
              state='normal' if app.editable() else 'disabled').pack(side='left')
        t.Btn(line, '지금 찾아보기', lambda: app.test_step(s), 'plain', width=144, height=38, size=14,
              state='normal' if app.editable() else 'disabled').pack(side='right')

    def board(self, s):
        """Watch tab: which card goes first, when it may act again."""
        app = self.app
        now = s.get('priority', 5)
        names = {1: '1 (가장 먼저)', 5: '5 (기본)', 9: '9 (나중)'}
        self.menu('우선순위', names.get(now, str(now)), lambda: [
            (names.get(n, str(n)), lambda v=n: app.change(s, priority=v), True, n == now) for n in range(1, 10)])
        if s['kind'] == 'image':
            rearm = s.get('rearm', 'disappear')
            self.menu('다시 하는 때', '시간마다' if rearm == 'interval' else '다시 나타나면', lambda: [
                ('사라졌다 다시 나타나면', lambda: app.change(s, rearm='disappear'), True, rearm != 'interval'),
                ('보이는 동안 시간마다', lambda: app.change(s, rearm='interval', rearm_seconds=float(s.get('rearm_seconds', 5.))), True, rearm == 'interval')])
            if rearm == 'interval':
                self.number('간격', float(s.get('rearm_seconds', 5.)), .1, 3600, lambda n: app.change(s, rearm_seconds=n), '초')

    def scope(self, steps):
        s = steps[0]
        self.menu('찾을 범위', search_scope.label(s), lambda: self.app.scope_entries(steps), name='찾을 범위')

    def draw_click(self, s):
        app = self.app
        origin = app.step_of(s['source'])
        image = origin[1]['image'] if origin else ''
        self.label('이미지 위에서 클릭할 곳을 찍으세요.', 13, fg=t.MUTED, pady=(0, 6))
        c, photo = self.picture(image, 170)
        if photo:
            w, h = photo.width(), photo.height()
            x0, y0 = t.px(296) / 2 - w / 2, t.px(170) / 2 - h / 2

            def mark():
                c.delete('spot')
                x, y = x0 + s['offset'][0] * w, y0 + s['offset'][1] * h
                r = t.px(7)
                c.create_line(x0, y, x0 + w, y, fill=t.WHITE, tags='spot')
                c.create_line(x, y0, x, y0 + h, fill=t.WHITE, tags='spot')
                c.create_oval(x - r, y - r, x + r, y + r, fill=t.WHITE, outline=t.ACCENT, width=t.px(2), tags='spot')
                c.create_line(x - r, y, x + r, y, fill=t.ACCENT, width=t.px(2), tags='spot')
                c.create_line(x, y - r, x, y + r, fill=t.ACCENT, width=t.px(2), tags='spot')

            def pick(e):
                if app.editable():
                    app.change(s, offset=[round(min(1, max(0, (e.x - x0) / w)), 3), round(min(1, max(0, (e.y - y0) / h)), 3)])
            c.bind('<Button-1>', pick)
            c.configure(cursor='crosshair')
            mark()
        low, high = (round(v * 100) for v in core.OFFSET_RANGE)
        self.number('가로 위치', round(s['offset'][0] * 100, 1), low, high, lambda n: app.change(s, offset=[n / 100, s['offset'][1]]), '%')
        self.number('세로 위치', round(s['offset'][1] * 100, 1), low, high, lambda n: app.change(s, offset=[s['offset'][0], n / 100]), '%')
        self.label('0~100%는 이미지 안이에요. 100보다 크거나 0보다 작게 적으면 이미지 옆을 눌러요.', 13, fg=t.MUTED, pady=(0, 6))
        if s['offset'] != [.5, .5]:
            self.button('가운데로', lambda: app.change(s, offset=[.5, .5]), height=36, size=14)
        self.mouse_button(s)

    def mouse_button(self, s):
        app = self.app
        names = dict(BUTTONS)
        # (what the program called it follows what it is now: '왼쪽 클릭' stood there for a right one, 12-27)
        change = lambda **v: app.change(s, **v, **({'name': core.KINDS['point']} if s['kind'] == 'point' and CLICK_NAME.fullmatch(s['name']) else {}))
        self.menu('마우스 버튼', names.get(s['button'], desktop.MOUSE_BUTTON_LABELS.get(s['button'], s['button'])), lambda: [
            (text, lambda k=key: change(button=k), True, s['button'] == key) for key, text in desktop.MOUSE_BUTTON_LABELS.items()])
        self.number('클릭 횟수', s['clicks'], 1, 100, lambda n: change(clicks=n), '회', whole=True)
        if s['clicks'] > 1:
            self.number('클릭 간격', float(s['interval']), 0, 60, lambda n: app.change(s, interval=n), '초')

    def draw_keys(self, s):
        KeyBox(self, s)

    def draw_path(self, s):
        app = self.app
        w, h = t.px(296), t.px(170)
        c = tk.Canvas(self.box, width=w, height=h, bg=t.WHITE, highlightthickness=1, highlightbackground=t.EDGE)
        c.pack(anchor='w', pady=(0, t.px(8)))
        c.create_image(w / 2, h / 2, image=app.path_thumb(s, (294, 168)))
        seconds = path_group.duration(s['events']) / path_group.speed_of(s)
        points = sum('x' in e for e in s['events'])
        self.label(f'초록 점에서 빨간 점까지 {seconds:.1f}초 동안 움직여요' if points > 1 else '이곳으로 바로 움직여요', 13, fg=t.MUTED, pady=(0, 6))
        self.number('재생 속도', float(path_group.speed_of(s)), path_group.SPEED_RANGE[0], path_group.SPEED_RANGE[1], lambda n: app.change(s, speed=round(n, 2)), '배속')
        self.button('화면에서 다시 그리기', lambda: app.pick_motion('point_move', replace=s), height=38, size=14)
        if points > 1:
            self.button('경로 나누기', lambda: app.path_split(s), height=38, size=14)
        self.button('화면에서 위치 보기', lambda: app.preview_positions(s, None), height=38, size=14)
        self.button('다시 녹화', lambda: app.record_again(s['id']), height=38, size=14)

    def draw_record(self, s):
        app = self.app
        if sum(e['type'] == 'move' for e in s['events'][:4]) > 1:       # a drag: the way that was drawn
            c = tk.Canvas(self.box, width=t.px(296), height=t.px(150), bg=t.WHITE, highlightthickness=1, highlightbackground=t.EDGE)
            c.pack(anchor='w', pady=(0, t.px(8)))
            c.create_image(t.px(148), t.px(75), image=app.path_thumb(s, (294, 148)))
        elif s.get('preview'):
            photo = app.thumbnail(s['preview'], s['id'], (t.px(294), t.px(150)))
            if photo:
                tk.Label(self.box, image=photo, bg=t.WHITE, highlightthickness=1, highlightbackground=t.EDGE).pack(anchor='w', pady=(0, t.px(8)))
        self.label(app.caption(s)[0], 14, True)
        if s.get('window_title'):
            self.label(s['window_title'], 13, fg=t.MUTED)
        events = s['events']
        if events and all(e['type'] in ('scroll', 'move') for e in events) and any(e['type'] == 'scroll' for e in events):
            wheel = [e for e in events if e['type'] == 'scroll']
            self.number('휠 칸 (아래로는 −)', sum(e['dy'] for e in wheel), -10000, 10000, lambda n: app.change(
                s, events=[e for e in events if e['type'] != 'scroll'] + [dict(wheel[0], dy=n)],
                name=f'{"아래" if n < 0 else "위"}로 {abs(n)}칸 스크롤'), '칸', whole=True)
            self.button('방향과 굴릴 곳 다시 정하기', lambda: app.pick_motion('scroll', replace=s), height=38, size=14)
        buttons = [e for e in events if e['type'] == 'mouse']
        if len(buttons) == 2:
            kind = 'drag' if any(e['type'] == 'move' for e in events) else 'point'
            self.button('화면에서 다시 그리기' if kind == 'drag' else '화면에서 다시 찍기', lambda: app.pick_motion(kind, replace=s), height=38, size=14)
            if kind == 'point':
                self.button('이미지로 클릭', lambda: app.click_by_image(s), height=38, size=14)
        if any('x' in e for e in events):
            self.button('화면에서 위치 보기', lambda: app.preview_positions(s, None), height=38, size=14)
        self.button('다시 녹화', lambda: app.record_again(s['id']), height=38, size=14)

    def draw_point(self, s):
        app = self.app
        self.number('가로 좌표', s['x'], -30000, 30000, lambda n: app.change(s, x=n), whole=True)
        self.number('세로 좌표', s['y'], -30000, 30000, lambda n: app.change(s, y=n), whole=True)
        self.button('화면에서 찍기', lambda: app.pick_place(s), height=38, size=14)
        self.mouse_button(s)

    def draw_drag(self, s):
        app = self.app
        for text, key in (('시작 가로', 'x'), ('시작 세로', 'y'), ('끝 가로', 'x2'), ('끝 세로', 'y2')):
            self.number(text, s[key], -30000, 30000, lambda n, k=key: app.change(s, **{k: n}), whole=True)
        self.number('걸리는 시간', float(s['seconds']), 0, 3600, lambda n: app.change(s, seconds=n), '초')
        self.button('화면에서 다시 그리기', lambda: app.pick_motion('drag', replace=s), height=38, size=14)

    def draw_scroll(self, s):
        self.number('휠 칸 (아래로는 −)', s['scroll'], -10000, 10000, lambda n: self.app.change(s, scroll=n), '칸', whole=True)

    def draw_delay(self, s):
        app = self.app
        self.number('기다릴 시간', float(s['seconds']), 0, 3600, lambda n: app.change(s, seconds=n), '초')
        line = self.row('')
        for i, n in enumerate((.3, .5, 1., 2.)):
            t.Btn(line, f'{n:g}초', lambda v=n: app.change(s, seconds=v), kind='on' if s['seconds'] == n else 'plain', width=66, height=34,
                  size=13, state='normal' if app.editable() else 'disabled').pack(side='left', padx=(t.px(6) if i else 0, 0))

    def draw_text(self, s):
        app = self.app
        self.label('실행할 때 쓸 글자', pady=(0, 4))
        edge = tk.Frame(self.box, bg=t.EDGE, padx=1, pady=1)
        edge.pack(fill='x')
        box = tk.Text(edge, height=5, width=10, bd=0, font=t.font(14), wrap='word', padx=t.px(8), pady=t.px(6), undo=True)
        box.pack(fill='x')
        box.insert('1.0', s['text'])
        kept = [s['text']]

        def take(_=None):
            now = box.get('1.0', 'end-1c')
            if not now and kept[0]:             # a step that writes nothing (the window for a text refuses it too, 12-27)
                box.insert('1.0', kept[0])
                app.refuse('글자가 비어 있어서 원래 글자로 두었어요. 필요 없는 단계는 삭제하세요.')
            elif now != kept[0]:
                kept[0] = now
                app.change(s, text=now)
            return True
        box.bind('<FocusOut>', take)
        box.bind('<Control-Return>', lambda _: (take(), 'break')[1])
        if not app.editable():
            box.configure(state='disabled')
        self.fields.append((box, take))
        self.named['글자'] = box

    def draw_loop(self, s):
        """P0-02: how many rounds, and what ends the repeat."""
        if key_node.is_node(s):
            self.draw_key_node(s)
            return
        app = self.app
        said = loop_end.read(s)
        end = said[0] if said else 'combo'
        ends = (('count', '정한 횟수'), ('forever', '멈출 때까지'), ('time', '정한 시간 동안'),
                ('appear', '이미지가 보이면'), ('disappear', '이미지가 사라지면'))
        self.heading('언제 끝낼지')
        self.menu('끝내기', dict(ends).get(end, '따로 정한 조건'), lambda: [
            (text, lambda k=key: app.set_loop_end(s, k), True, end == key) for key, text in ends], width=190)
        if end == 'count':
            self.number('반복 횟수', s['count'], 1, 100000, lambda n: app.change(s, count=n), '회', whole=True)
        elif end == 'time':
            self.number('반복할 시간', float(s.get('end_seconds', 60.)), .1, 7 * 86400, lambda n: app.change(s, end_seconds=n), '초')
            self.label('시간이 되면 하던 차례의 남은 단계는 건너뛰고 다음 단계로 가요.', 13, fg=t.MUTED)
        elif end == 'forever':
            self.label(f'정지 키({app.hotkey_name("stop") if app.hotkeys is not None else "정지 버튼"})로 멈출 때까지 반복해요.', 13, fg=t.MUTED)
        if said is None:
            self.loop_condition(s)
        elif end in loop_end.STATES or said[1]:
            self.loop_pictures(s, *said)
        on = sum(1 for c in s['children'] if c['enabled'])
        self.label(f'안에 있는 단계 {len(s["children"])}개를 차례로 반복해요.' + (f' (켜진 단계 {on}개)' if on != len(s['children']) else ''),
                   13, fg=t.RED if not on else t.MUTED, pady=(6, 0))
        if end != 'count' or said[1]:
            self.loop_more(s, end)
        if s['children']:
            # P1-04 (repeat.png): each step of the loop runs or is skipped (꺼짐), in words.
            self.rule()
            self.loop_steps(s, '반복할 단계')
        self.rule()
        self.button('반복 풀기 (한 번만 실행)', lambda: app.disconnect_steps(s['id'], 'back'), height=38, size=14)

    def loop_steps(self, s, heading):
        app = self.app
        self.heading(heading)
        for c in s['children'][:30]:
            line = self.row('')                 # a switch: a blue '실행' looked like it would run, and turned the step off (12-27)
            w = t.Toggle(line, c['enabled'], text='', width=100, state='normal' if app.editable() else 'disabled')
            w.call = lambda on, u=c['id'], w=w: self.turn(w, u)
            w.pack(side='right')
            tk.Label(line, text=em.key_words(c) if em.keys_of(c) else app.caption(c)[0], bg=t.WHITE, fg=t.INK if c['enabled'] else t.OFF_INK, font=t.font(14),
                     anchor='w', width=1).pack(side='left', fill='x', expand=True)

    def turn(self, switch, uid):
        self.app.toggle_steps({uid})
        step = (self.app.step_of(uid) or (0, {}))[1]
        if switch.winfo_exists() and step:          # it stays as it was when that could not be
            switch.value = step['enabled']
            switch.paint()

    def draw_key_node(self, s):
        """A node that begins by keyboard: whose keys, how often, which."""
        app, to = self.app, s['keys_to']
        only = key_node.only_keys(s)
        if key_node.needs_window(s):
            self.heading('키를 받을 창')
            self.label(to['title'] if to else '아직 창을 고르지 않았어요.', 14, bool(to), fg=t.INK if to else t.AMBER, pady=(0, 4))
            self.button('다시 고르기' if to else '창 고르기', lambda: app.pick_key_place(lambda place: app.change(s, keys_to=place) and app.say(f'이제 ‘{place["title"][:30]}’ 창에 키를 보내요.')),
                        kind='plain' if to else 'primary', height=38, size=14)
            self.label('실행하면 고른 자리를 먼저 눌러 커서를 두고, 이 창에만 키를 보내요. 창이 닫히면 이 노드만 멈춰요.' if only else
                       '키로 시작하는 매크로라, 실행하면 고른 자리를 먼저 눌러 커서를 둬요.', 13, fg=t.MUTED, pady=(2, 0))
        else:
            self.label('매크로에 정한 자리를 차례로 눌러요. 다른 노드와 마우스를 번갈아 써요.', 13, fg=t.MUTED)
        first = self.button(picture_first.NAME, None, height=38, size=14)          # (below the fold until 12-27: two testers had to scroll)
        first.configure(command=lambda: picture_first.choose(app, s['id'], anchor=first))
        self.label('이미지가 보일 때 이 키를 누르게 바꿔요. 넣어 둔 키는 그대로 남아요.', 13, fg=t.MUTED, pady=(2, 0))
        self.rule()
        self.heading('반복')
        now = 'forever' if s.get('end') == 'forever' else 'once' if s['count'] == 1 else 'count'
        ways = (('once', '한 번', dict(end='count', count=1)), ('count', '정한 횟수', dict(end='count', count=max(2, s['count']))),
                ('forever', '멈출 때까지', dict(end='forever')))
        self.menu('반복 방식', next(text for key, text, _ in ways if key == now), lambda: [
            (text, lambda v=values: app.change(s, **v), True, key == now) for key, text, values in ways])
        if now == 'count':
            self.number('반복 횟수', s['count'], 1, 100000, lambda n: app.change(s, count=n), '회', whole=True)
        if now != 'once':
            self.number('다음 반복까지', float(s.get('keys_gap', key_node.GAP_SET)), *key_node.GAP, lambda n: app.change(s, keys_gap=n), '초')
        self.rule()
        self.loop_steps(s, '차례로 누를 것')
        if not s['children']:
            self.label('아직 없어요. 키나 글자를 넣어 주세요.', 13, fg=t.AMBER)
        add = self.button('+ 키나 글자 추가' if only else '+ 단계 추가', None, height=38, size=14, kind='plain' if s['children'] else 'primary')
        add.configure(command=lambda: self.commit() and app.add_menu(add, at=(s['children'], len(s['children'])), owner=s))

    def loop_pictures(self, s, end, pictures, match):
        """The pictures that end the repeat, each with its name and '빼기'."""
        app = self.app
        can = 'normal' if app.editable() else 'disabled'
        if end not in loop_end.STATES:          # an older work: a count that a picture may cut short
            self.label('횟수가 남아도 이 이미지가 보이면 끝내요.', 13, fg=t.MUTED, pady=(4, 0))
        for uid in pictures:
            line = self.row('')
            spot = tk.Canvas(line, width=t.px(60), height=t.px(46), bg=t.PICTURE_BG, highlightthickness=1, highlightbackground=t.EDGE)
            spot.pack(side='left')
            photo = app.thumb(uid, (52, 38)) if uid in app.project['images'] else None
            if photo:
                spot.create_image(t.px(30) + 1, t.px(23) + 1, image=photo)
            t.Btn(line, '빼기', lambda u=uid: self.commit() and app.set_loop_end(s, end, [q for q in pictures if q != u]),
                  'ghost', height=34, size=14, pad=8, state=can).pack(side='right')
            tk.Label(line, text=app.image_name(uid), bg=t.WHITE, fg=t.INK, font=t.font(14), anchor='w', width=1).pack(
                side='left', fill='x', expand=True, padx=t.px(10))
        if end not in loop_end.STATES:
            return
        if not pictures:
            self.label('어떤 이미지를 볼지 골라 주세요.', 13, fg=t.AMBER, pady=(4, 0))
        if len(pictures) < combo.MAX_CONDITIONS:
            add = self.button('+ 이미지 추가', None, height=38, size=14, kind='plain' if pictures else 'primary')
            add.configure(command=lambda: self.commit() and app.add_watch(s, add))
        if len(pictures) > 1:
            gone = '사라지면' if end == 'disappear' else '보이면'
            choices = (('all', f'모두 {gone}'), ('any', f'하나라도 {gone}'))
            self.menu('이미지가 여러 개면', dict(choices)[match], lambda: [
                (text, lambda k=key: app.set_loop_end(s, end, match=k), True, match == key) for key, text in choices], width=160)

    def loop_condition(self, s):
        """A condition of an older work that says more than the pictures do."""
        group = dict(core.step('combo'), **s['end_group'])
        self.label(combo.sentence(group, self.app.image_name), 14, pady=(4, 6))
        self.button('조건 바꾸기', lambda: self.app.combo_dialog(end_of=s['id']), height=38, size=14)

    def loop_more(self, s, end):
        """When the end is looked for, and the limits: folded, open while one is set."""
        app = self.app
        rounds, seconds = int(s.get('max_rounds', 0)), float(s.get('max_seconds', 0))
        timing = s['watch_timing']
        if rounds or seconds:
            self.label('고급 설정', 15, True, pady=(12, 2))
        else:
            b = t.Btn(self.box, '고급 설정', self.unfold, 'field', height=38, size=15, bold=True, pad=4, anchor='w', width=296,
                      badge='접기' if self.advanced else '펼치기', badge_color=t.NAVY)
            b.pack(anchor='w', pady=(t.px(8), 0))
            self.named['고급'] = b
            if not self.advanced:
                return
        if loop_end.images(s):
            names = dict(during='도중에도 계속', before='매번 시작하기 전', after='매번 끝난 뒤')
            self.menu('확인하는 때', names[timing], lambda: [
                (text, lambda k=key: app.change(s, watch_timing=k), True, timing == key) for key, text in names.items()], width=178)
        if end != 'count':
            self.number('최대 횟수 (0: 없음)', rounds, 0, 10 ** 7, lambda n: app.change(s, max_rounds=n), '회', whole=True)
            self.number('최대 시간 (0: 없음)', seconds, 0, 7 * 86400, lambda n: app.change(s, max_seconds=n), '초')

    def draw_area(self, s):
        """P1-04: areas, how many must change, and when."""
        import area_change as ac
        app = self.app
        areas = s.get('areas') or []
        can = 'normal' if app.editable() else 'disabled'
        short = {'changed': '변화', 'unchanged': '유지', 'ignore': '무시'}      # the words of em.area_words
        # P1-04 (area.png): 영역 | 조건 | 민감도, numbered as in the summary (1·3·5).
        self.heading('영역별 조건')
        table = t.Box(self.box, 1, t.WHITE, t.LINE, 9)
        table.pack(fill='x', pady=(t.px(4), t.px(6)))
        grid = table.inner
        for col, weight in ((0, 1), (1, 3), (2, 3)):
            grid.grid_columnconfigure(col, weight=weight)
        for col, text in enumerate(('영역', '조건', '민감도')):
            tk.Label(grid, text=text, bg=t.SOFT, fg=t.MUTED, font=t.font(13), anchor='w').grid(
                row=0, column=col, sticky='ew', ipady=t.px(6), padx=0)
        puts = []
        for n, a in enumerate(areas):
            a = ac.normalize_area(a)

            def put(n=n, **v):
                app.change(s, areas=[dict(q, **v) if i == n else q for i, q in enumerate(areas)])
            puts.append((put, a))
            r = 2 * n + 1
            tk.Frame(grid, bg=t.LINE, height=1).grid(row=r, column=0, columnspan=3, sticky='ew')
            tk.Label(grid, text=f'{n + 1}번', bg=t.WHITE, fg=t.INK, font=t.font(14), anchor='w').grid(
                row=r + 1, column=0, sticky='w', padx=(t.px(10), t.px(4)), pady=t.px(3))
            for col, key, names, width in ((1, 'want', ac.WANT_NAMES, 100), (2, 'sense', ac.SENSE_NAMES, 86)):
                now = a[key]
                b = t.Btn(grid, short[now] if key == 'want' else names[now], None, kind='select', width=width, height=34,
                          anchor='w', size=14, bold=key == 'want' and now != 'ignore', pad=8, state=can)
                b.configure(command=lambda b=b, put=put, key=key, names=names, now=now: self.commit() and app.popup_menu(b, [
                    ((f'{short[k]} · {text}' if key == 'want' else text), lambda k=k: put(**{key: k}), True, now == k)
                    for k, text in names.items()]))
                b.grid(row=r + 1, column=col, sticky='w', padx=(0, t.px(4)), pady=t.px(3))
                self.named[f'영역 {n + 1} {"조건" if key == "want" else "민감도"}'] = b
        self.label('유지로 정한 곳은 바뀌면 안 돼요.', 13, fg=t.MUTED, pady=(0, 4))
        self.button('영역 추가 (화면에 그리기)', lambda: app.add_area(s), height=38, size=14)
        self.rule()
        self.heading('언제 맞다고 볼지')
        match = s.get('area_match', 'all')
        self.menu('바뀌어야 할 영역', ac.MATCH_NAMES[match], lambda: [
            (text, lambda k=key: app.change(s, area_match=k, area_count=min(s.get('area_count', 1), len(areas))), True, match == key)
            for key, text in ac.MATCH_NAMES.items()])
        if match in ('atleast', 'exactly'):
            self.number('바뀌어야 하는 수', s.get('area_count', 1), 1, len(areas), lambda n: app.change(s, area_count=n), '곳', whole=True)
        timing = s.get('area_timing', 'now')
        self.menu('바뀌는 때', ac.TIMING_NAMES[timing], lambda: [
            (text, lambda k=key: app.change(s, area_timing=k), True, timing == key) for key, text in ac.TIMING_NAMES.items()])
        if timing != 'now':
            self.number('시간', float(s.get('area_within', 2.)), .1, 3600, lambda n: app.change(s, area_within=n), '초')
        self.combo_waits(s)
        # What the design leaves out is kept below, folded: each area's kind of
        # change, its name and size, and taking it out.
        self.rule()
        b = t.Btn(self.box, '영역 세부 설정', self.unfold_areas, 'field', height=38, size=15, bold=True, pad=4, anchor='w', width=296,
                  badge='접기' if getattr(self, 'area_more', False) else '펼치기', badge_color=t.NAVY)
        b.pack(anchor='w')
        self.named['영역 세부'] = b
        if not getattr(self, 'area_more', False):
            return
        for n, (put, a) in enumerate(puts):
            line = self.row(f'{n + 1}번 · {a.get("name") or a["id"]} · {a["rect"][2]}×{a["rect"][3]}')
            t.Btn(line, '빼기', lambda n=n: app.change(s, areas=[q for i, q in enumerate(areas) if i != n]) if len(areas) > 1
                  else app.refuse('영역이 하나는 있어야 해요.'), 'ghost', height=32, size=13, pad=8, state=can).pack(side='right')
            self.menu('  변화', ac.KIND_NAMES[a['kind']], lambda put=put, a=a: [
                (text, lambda k=key: put(kind=k), key != 'color', a['kind'] == key) for key, text in ac.KIND_NAMES.items()],
                name=f'영역 {n + 1} 변화')

    def unfold_areas(self):
        self.area_more = not getattr(self, 'area_more', False)
        self.refresh(now=True)

    def draw_snap(self, s):
        """P1-01: save the scene when it is ready."""
        from tkinter import filedialog
        import scene_capture
        app = self.app
        cfg = s['snap']

        def put(**v):
            found = app.step_of(s['id'])        # as it is now: a name typed just before was put back to the old one (T133)
            app.change(s, snap=dict((found[1] if found else s)['snap'], **v))
        self.heading('저장할 파일')
        self.string('이름', cfg.get('name', ''), lambda v: put(name=v[:60]), 60)
        self.menu('형식', cfg.get('fmt', 'png').upper(), lambda: [
            (f.upper(), lambda f=f: put(fmt=f), True, cfg.get('fmt', 'png') == f) for f in ('png', 'jpg', 'webp')])
        folder = cfg.get('folder') or ''
        self.label('저장 폴더 · ' + (Path(folder).name if folder else '기본 (내 PC의 ImageMacro\\captures)'), 13, fg=t.MUTED)
        self.button('저장 폴더 고르기', lambda: (lambda d: d and put(folder=d))(filedialog.askdirectory(parent=app)), height=38, size=14)
        self.rule()
        self.heading('저장 조건')
        self.number('멈춰 있어야 하는 시간', float(cfg.get('stable', .5)), 0, 60, lambda n: put(stable=n), '초')
        self.number('최대 저장 수 (0: 없음)', int(cfg.get('max_saves', 0)), 0, 100000, lambda n: put(max_saves=n), '장', whole=True)
        markers = cfg.get('markers', [])
        self.label('함께 보여야 할 이미지: ' + (', '.join(app.image_name(m) for m in markers) if markers else '없음 (바로 저장)'), 13)
        if app.has_pictures() and len(markers) < 10:
            self.button('함께 보여야 할 이미지 추가', lambda: app.library_pick('함께 보여야 할 이미지', lambda uid: put(markers=markers + [uid])),
                        height=38, size=14)
        if markers:
            self.button('함께 보여야 할 이미지 모두 빼기', lambda: put(markers=[]), height=38, size=14)
        self.label('정한 이미지가 모두 보이고 화면이 멈추면 한 장 저장해요. 반복 안에서는 반복할 때마다 한 장이에요.', 12, fg=t.MUTED)
        self.combo_waits(s)

    def failure(self, s, text):
        """P1-07: what a failed step does."""
        app = self.app
        fail = (('stop', '실행 멈추기'), ('skip', '다음 단계로'), ('retry', '다시 하기'), ('goto', '다른 단계로'), ('pause', '일시정지'))
        self.menu(text, dict(fail)[s['failure']], lambda: [
            (label, lambda k=key: app.change(s, failure=k), True, s['failure'] == key) for key, label in fail])
        if s['failure'] == 'skip':          # keys after a picture that was not found are pressed all the same
            self.label('못 찾아도 멈추지 않고 바로 뒤의 단계를 이어서 해요.' if s['kind'] in em.RECOGNISE else '실패해도 멈추지 않고 바로 뒤의 단계를 이어서 해요.', 12, fg=t.MUTED)
        if s['failure'] == 'retry':
            self.number('다시 하는 횟수', int(s.get('fail_retries', 1)), 1, 10, lambda n: app.change(s, fail_retries=n), '회', whole=True)
            self.label('입력을 이미 보낸 단계는 다시 하지 않고 멈춰요.', 12, fg=t.MUTED)
        elif s['failure'] == 'goto':
            targets = em.jump_targets(app.tab_steps, s['id'])
            chosen = next((c for c in targets if c['id'] == s.get('fail_target')), None)
            label = lambda c: f'{app.stage_numbers.get(c["id"], "")}. {app.caption(c)[0]}'[:30]
            self.menu('갈 단계', label(chosen) if chosen else '고르세요', lambda: [
                (label(c), lambda c=c: app.change(s, fail_target=c['id']), True, c is chosen) for c in targets[:40]], width=190)

    def draw_value_set(self, s):
        app = self.app
        self.string('값 이름', s['var'], lambda v: app.change(s, var=v), 40)
        self.menu('방법', core.VALUE_OPS[s['op']], lambda: [
            (text, lambda k=key: app.change(s, op=k), True, s['op'] == key) for key, text in core.VALUE_OPS.items()])
        self.number('숫자', s['amount'], -10 ** 9, 10 ** 9, lambda n: app.change(s, amount=n), whole=True, width=10)
        self.label('같은 이름의 값은 실행할 때마다 0에서 시작해요.', 12, fg=t.MUTED)

    def draw_value_if(self, s):
        app = self.app
        self.string('값 이름', s['var'], lambda v: app.change(s, var=v), 40)
        self.number('숫자', s['amount'], -10 ** 9, 10 ** 9, lambda n: app.change(s, amount=n), whole=True, width=10)
        self.menu('조건', core.VALUE_TESTS[s['test']], lambda: [
            (text, lambda k=key: app.change(s, test=k), True, s['test'] == key) for key, text in core.VALUE_TESTS.items()])

    def draw_combo(self, s):
        import combo
        app = self.app
        self.label(combo.sentence(s, app.image_name), 14, pady=(0, 8))
        self.button('조건 편집', lambda: app.combo_dialog(replace=s), 'primary')
        self.scope([s])

        self.combo_waits(s)

    def combo_waits(self, s):
        """How long a condition waits, and what then."""
        app = self.app

        def choices():
            return [(text, lambda k=key: app.change(s, wait_forever=k == 'forever'), True, (key == 'forever') == bool(s.get('wait_forever')))
                    for key, text in (('forever', '맞을 때까지'), ('limit', '시간 제한'))]
        self.menu('기다리기', '맞을 때까지' if s.get('wait_forever') else '시간 제한', choices)
        if not s.get('wait_forever'):
            self.number('최대', float(s['timeout']), .1, 3600, lambda n: app.change(s, timeout=n), '초')
            if not s['otherwise']:
                self.failure(s, '아닐 때')
        if app.tab_options.get('board') and any(q is s for q in app.tab_steps):
            self.board(s)

    def draw_plain(self, s):
        self.label(self.app.caption(s)[0], 14)

    # -- several steps ---------------------------------------------------------------------------------------
    def draw_many(self, steps):
        app = self.app
        self.title.configure(text='한꺼번에 바꾸기')
        images = [s for s in steps if s['kind'] in em.RECOGNISE]
        names = [app.caption(s)[0] for s in steps]
        self.label(', '.join(names[:8]) + (f' 외 {len(names) - 8}개' if len(names) > 8 else ''), 14, fg=t.MUTED, pady=(0, 4))
        if images:
            line = tk.Frame(self.box, bg=t.WHITE)
            line.pack(fill='x', pady=t.px(6))
            for s in images[:4]:
                photo = app.thumb(s['image'], (58, 46))
                if photo:
                    tk.Label(line, image=photo, bg=t.WHITE, width=t.px(62), height=t.px(50), highlightthickness=1,
                             highlightbackground=t.EDGE).pack(side='left', padx=(0, t.px(8)))
        if not images:
            self.label('이미지 단계가 없어 켜기·끄기와 시작 전 기다림만 바꿀 수 있어요.', 13, fg=t.MUTED)
        elif len(images) < len(steps):
            self.label(f'이미지 설정은 이미지 단계 {len(images)}개에만 적용해요.', 13, fg=t.MUTED)
        self.bulk_rows(steps, images)

    def bulk_rows(self, steps, images):
        """Only ticked rows are written. Different values show as such."""
        app, bulk = self.app, self.bulk
        fields = []

        def common(rows, get):
            values = [get(s) for s in rows]
            return values[0] if all(v == values[0] for v in values) else SAME

        def add(key, text, rows, get, choices):
            if rows:
                fields.append((key, text, rows, get, choices))
        stills = [s for s in images if s['kind'] == 'image']
        add('scope', '찾을 범위', images, lambda s: (search_scope.mode(s), s.get('monitor'), tuple(s.get('roi') or ())), None)
        add('repeat', '반복', stills, repeat_of, REPEATS)
        add('cutout', '배경 지우기', images, lambda s: bool((app.project['images'].get(s['image']) or {}).get('mask')),
            ((True, '켜기'), (False, '끄기')))
        add('wait', '기다리기', stills, wait_of, (WAITS[0], WAITS[2]))
        add('threshold', '일치 기준', images, lambda s: s['threshold'],
            ((.8, '80% · 느슨하게'), (.85, '85%'), (.9, '90% · 기본'), (.95, '95% · 엄격하게')))
        add('color_match', '색까지 일치', images, lambda s: s.get('color_match', True), ((True, '켜기'), (False, '끄기')))
        add('stable', '연속 확인', images, lambda s: s['stable'], ((1, '1회 · 기본'), (2, '2회'), (3, '3회')))
        add('scales', '찾는 크기', images, lambda s: tuple(s['scales']), (
            ((.8, .9, 1., 1.1, 1.2), '기본 (0.8~1.2배)'), ((.5, .67, .8, 1., 1.25, 1.5, 2.), '넓게 (0.5~2배)'), ((1.,), '원본 크기만')))
        if app.tab_options.get('board'):
            add('priority', '우선순위', images, lambda s: s.get('priority', 5), tuple((n, str(n)) for n in range(1, 10)))
        add('enabled', '이 단계 실행', steps, lambda s: s['enabled'], ((True, '켜기'), (False, '끄기')))
        add('before', '시작 전 기다림', steps, lambda s: round(s.get('before', 0), 3), tuple((n, f'{n:g}초') for n in (0, .2, .5, 1, 2, 5, 10)))
        for key, text, rows, get, choices in fields:
            line = tk.Frame(self.box, bg=t.WHITE)
            line.pack(fill='x', pady=t.px(5))
            on = key in bulk
            tick = tk.Button(line, image=t.check_picture(on), text=text, bd=0, bg=t.WHITE, activebackground=t.WHITE, cursor='hand2',
                             highlightthickness=0, relief='flat')
            tick.pack(side='left')
            self.named['tick ' + key] = tick
            tk.Label(line, text=text, bg=t.WHITE, fg=t.INK if on else t.MUTED, font=t.font(14)).pack(side='left', padx=t.px(8))
            now = common(rows, get)
            if key == 'scope':
                label = bulk[key][0] if on else '서로 다름' if now is SAME else search_scope.label(rows[0])
            else:
                label = dict(choices).get(bulk[key] if on else now, '서로 다름' if now is SAME else f'{now:g}초' if key == 'before' else str(now))

            def choose(value, key=key):
                bulk[key] = value
                self.refresh(now=True)

            def flip(key=key, now=now, choices=choices, rows=rows):
                if key in bulk:
                    del bulk[key]
                elif key == 'scope':
                    bulk[key] = ('전체 화면', dict(kind='all'))
                else:
                    bulk[key] = now if now in dict(choices) else choices[0][0]
                self.refresh(now=True)
            tick.configure(command=flip)
            b = t.Btn(line, label, None, kind='select', width=150, height=36, anchor='w', size=13, state='normal' if on else 'disabled')
            if key == 'scope':
                b.configure(command=lambda b=b, rows=rows: app.popup_menu(b, app.scope_choices(rows, lambda name, v: choose((name, v), 'scope'))))
            else:
                b.configure(command=lambda b=b, key=key, choices=choices: app.popup_menu(b, [
                    (name, lambda v=value, k=key: choose(v, k), True, bulk.get(key) == value) for value, name in choices]))
            b.pack(side='right')
            self.named['value ' + key] = b
        self.button(f'{len(steps)}개에 적용', lambda: self.apply_many(steps, images, stills), kind='primary', height=46, size=15).set(
            state='normal' if bulk and app.editable() else 'disabled')
        if len(images) > 1:
            self.similar(images)

    def apply_many(self, steps, images, stills):
        """All ticked fields at once: one undo."""
        app, bulk = self.app, dict(self.bulk)
        if 'enabled' in bulk and app.in_off_group(steps):
            return
        made = app.prepare_cutouts(images, bulk['cutout']) if 'cutout' in bulk else {}
        if made is None:
            return

        def fn():
            entries = em.index(app.tab_steps)
            live = lambda rows: [entries[s['id']].step for s in rows]
            for key, value in bulk.items():
                if key == 'scope':
                    app.apply_scope(live(images), **value[1])
                elif key == 'repeat':
                    for s in live(stills):
                        s['repeat_while_visible'] = value == 'visible'
                elif key == 'wait':
                    for s in live(stills):
                        s.update(WAIT_VALUES[value])
                elif key == 'cutout':
                    app.apply_cutouts(live(images), made, value)
                else:
                    for s in live(steps if key in ('enabled', 'before') else images):
                        s[key] = list(value) if isinstance(value, tuple) else value
        if app.edit(fn):
            app.say(f'{len(steps)}개 단계에 적용했어요. Ctrl+Z 한 번으로 되돌릴 수 있어요.')
            self.bulk = {}
            self.refresh(now=True)

    def similar(self, images):
        """Chosen pictures that look alike (checked in the background)."""
        app = self.app
        ids = sorted({s['image'] for s in images if s['image'] in app.project['images']})
        found = app.similar_pairs(ids, lambda: self.refresh())
        if not found:
            return
        edge = tk.Frame(self.box, bg=t.AMBER_EDGE, padx=1, pady=1)
        edge.pack(fill='x', pady=t.px(12))
        box = tk.Frame(edge, bg=t.AMBER_BG)
        box.pack(fill='x')
        n = len({u for pair in found for u in pair})
        tk.Label(box, text=f'비슷한 이미지 {n}개', bg=t.AMBER_BG, fg=t.INK, font=t.font(14, True)).pack(side='left', padx=t.px(12), pady=t.px(12))
        t.Btn(box, '비교', app.conflict_dialog, kind='plain', height=34, size=13).pack(side='right', padx=t.px(10))

    # -- a group, the tab, a run --------------------------------------------------------------------------------
    def draw_group(self, gid):
        app = self.app
        g = em.group_of(app.project, app.active_tab, gid)
        steps = em.members(app.project, app.active_tab, gid)
        self.title.configure(text='그룹 설정')
        self.string('이름', g['name'], lambda v: app.edit(lambda: em.group_of(app.project, app.active_tab, gid).update(name=v)))
        self.toggle('그룹 실행', em.group_on(app.project, app.active_tab, gid), lambda _: app.switch_group(gid))
        on = sum(s['enabled'] for s in steps)
        self.label(f'단계 {len(steps)}개 중 {on}개를 실행해요.\n접어 두어도 실행해요.', 13, fg=t.MUTED, pady=(4, 8))
        self.button('전체 선택', lambda: app.select_group(gid), height=40, size=14)
        self.button('미리보기', lambda: app.open_preview([s['id'] for s in steps]), height=40, size=14)
        self.button('그룹 복제', lambda: app.edit(lambda: em.copy_group(app.project, app.active_tab, gid) and None), height=40, size=14)
        self.button('그룹 풀기', lambda: app.edit(lambda: em.ungroup(app.project, app.active_tab, gid)), height=40, size=14)

    def draw_run(self):
        """The state of a run. Built once: what changes is told to its labels. (Built anew at every second and
        every step, the side was empty for .05 to .15 s each time, 12-26.)"""
        self.title.configure(text='실행 상태')
        self.run_box = box = tk.Frame(self.box, bg=t.WHITE)
        box.pack(fill='x')
        self.run_seen, self.run_there, self.run_parts = None, None, {}
        for text, color, back in (('완료', t.GREEN, t.GREEN_BG), ('확인 중', t.ACCENT, t.BLUE_BG), ('오류', t.RED, t.RED_BG)):
            line = tk.Frame(box, bg=back)
            if text != '오류':
                line.pack(fill='x', pady=t.px(4))
            tk.Label(line, text=text, bg=back, fg=color, font=t.font(15, True)).pack(side='left', padx=t.px(14), pady=t.px(9))
            self.run_parts[text] = tk.Label(line, text='0개', bg=back, fg=t.INK, font=t.font(15, True))
            self.run_parts[text].pack(side='right', padx=t.px(14))
        self.run_parts['rule'] = tk.Frame(box, bg=t.LINE, height=1)
        self.run_parts['rule'].pack(fill='x', pady=t.px(12))
        now = self.run_parts['now'] = tk.Frame(box, bg=t.WHITE)
        tk.Label(now, text='현재 단계', bg=t.WHITE, fg=t.INK, font=t.font(14, True)).pack(anchor='w', pady=(0, t.px(6)))
        edge = tk.Frame(now, bg=t.EDGE, padx=1, pady=1)
        edge.pack(fill='x')
        card = tk.Frame(edge, bg=t.WHITE)
        card.pack(fill='x')
        self.run_parts['photo'] = tk.Label(card, bg=t.WHITE)
        words = self.run_parts['words'] = tk.Frame(card, bg=t.WHITE)
        words.pack(side='left', fill='x', expand=True, padx=t.px(12), pady=t.px(10))
        self.run_parts['name'] = tk.Label(words, bg=t.WHITE, fg=t.INK, font=t.font(14, True), anchor='w', wraplength=t.px(170), justify='left')
        self.run_parts['name'].pack(fill='x')
        self.run_parts['state'] = tk.Label(words, bg=t.WHITE, fg=t.MUTED, font=t.font(13), anchor='w')
        self.run_parts['state'].pack(fill='x')
        tk.Label(now, text='실행하는 동안에는 단계를 바꿀 수 없어요.', bg=t.WHITE, fg=t.MUTED, font=t.font(12), anchor='w').pack(fill='x', pady=t.px(12))
        self.run_changed()

    def run_changed(self):
        """Counts and the current step of a run that goes on."""
        app = self.app
        if self.key != ('run',) and not (app.runner and self.job is None and hasattr(self, 'run_box') and self.run_box.winfo_exists()):
            return
        box = getattr(self, 'run_box', None)
        if box is None or not box.winfo_exists():
            return
        entries = em.index(app.tab_steps)
        states = [app.states[u][0] for u in entries if u in app.states]
        done, live, bad = states.count('done'), states.count('running') + states.count('paused'), states.count('error')
        now = app.current if app.current in entries else None
        seen = (done, live, bad, now, app.states.get(now), app.run_status, app.active_tab)
        if seen == self.run_seen:
            return
        self.run_seen = seen
        s = entries[now].step if now is not None else None
        image = s and (s['image'] or next((entries[u].step['image'] for u, _ in em.ancestors(entries, now) if entries[u].step['image']), ''))
        photo = app.thumb(image, (86, 50)) if image and image in app.project['images'] else None
        there = bool(bad), s is not None, photo is not None
        with nullcontext() if there == self.run_there else held(self):     # a part comes or goes: its ground was seen first
            self.tell_run(done, live, bad, s, photo)
        self.run_there = there

    def tell_run(self, done, live, bad, s, photo):
        parts = self.run_parts
        for text, n in (('완료', done), ('확인 중', live), ('오류', bad)):
            parts[text].configure(text=f'{n}개')
        self.show_part(parts['오류'].master, bad, fill='x', pady=t.px(4), before=parts['rule'])
        self.show_part(parts['now'], s is not None, fill='x')
        if s is None:
            return
        parts['photo'].configure(image=photo or '')
        parts['photo'].kept = photo
        self.show_part(parts['photo'], photo, side='left', padx=(t.px(12), 0), pady=t.px(10), before=parts['words'])
        parts['name'].configure(text=self.app.caption(s)[0])
        parts['state'].configure(text=self.app.states.get(s['id'], ('', ''))[1])

    @staticmethod
    def show_part(part, on, **place):
        if on and not part.winfo_manager():
            part.pack(**place)
        elif not on and part.winfo_manager():
            part.pack_forget()


KEY_GAP = {62: 34, 46: 34, 36: 24, 28: 18, 20: 16, 17: 13}        # the size of the drawn keys: the room for + or → between two


def key_lines(words, wide, room, high):
    """(size, [[word, ...], ...]): the keys as large as all of them fit, in one line if they can (12-26: of W A S D
    the first was left out without a word). wide(word, size): the width of a drawn key."""
    for most in (1, len(words)):
        for size, gap in KEY_GAP.items():
            if size == 62 and len(words) > 2 or most == 1 and size < 36:
                continue
            lines, x = [[]], 0
            for word in words:
                w = wide(word, size) + gap        # with the sign after it
                if lines[-1] and x + w > room:
                    lines.append([])
                    x = 0
                lines[-1].append(word)
                x += w
            if len(lines) <= most and len(lines) * (size + 8) - 8 <= high and all(wide(word, size) <= room for word in words):
                return size, lines
    return size, lines


class KeyBox:
    """Keys are collected while the box has the keyboard; nothing changes in
    the project before 적용 (or leaving a number field below)."""

    def __init__(self, panel, s):
        from quick_input_ui import replace_keys
        self.panel, self.app, self.s = panel, panel.app, s
        self.before = replace_keys(s)
        self.mode = self.before['mode']
        self.collector = ki.KeyCollector(self.mode)
        self.load(self.before['keys'])
        can = self.app.editable()
        self.seg = t.Segment(panel.box, (('chord', '동시에'), ('sequence', '순서대로')), self.mode, self.switch, width=144, height=40, size=15)
        self.seg.pack(anchor='w', pady=(0, t.px(12)))
        self.canvas = c = tk.Canvas(panel.box, width=t.px(294), height=t.px(170), bg=t.PICTURE_BG, highlightthickness=t.px(2), takefocus=1,
                                    highlightbackground=t.EDGE, highlightcolor=t.ACCENT, cursor='hand2')
        c.pack(anchor='w')
        c.bind('<Button-1>', lambda _: can and c.focus_set())
        c.bind('<FocusIn>', lambda _: self.listen(True))
        c.bind('<FocusOut>', lambda _: self.listen(False))
        if can:
            c.bind('<KeyPress>', self.press)
            c.bind('<KeyRelease>', self.release)
        line = tk.Frame(panel.box, bg=t.WHITE)
        line.pack(fill='x', pady=t.px(10))
        self.again = t.Btn(line, '다시 입력', self.restart, 'plain', width=142, height=42, size=15, state='normal' if can else 'disabled')
        self.again.pack(side='left')
        self.ok = t.Btn(line, '적용', self.take_all, kind='primary', width=142, height=42, size=15)
        self.ok.pack(side='right')
        panel.named['키'] = c
        self.times = dict(hold=.05, gap=.1, repeat=1, interval=.1)
        self.times.update({k: self.before[k] for k in self.times if k in self.before})
        take = lambda key: lambda n: (self.times.__setitem__(key, n), self.apply())
        panel.number('누르는 시간', float(self.times['hold']), 0, 3600, take('hold'), '초')
        if self.mode == 'sequence':
            panel.number('키 사이 간격', float(self.times['gap']), 0, 3600, take('gap'), '초')
        panel.number('반복', self.times['repeat'], 1, ki.MAX_REPEAT, take('repeat'), '회', whole=True)
        if self.times['repeat'] > 1:
            panel.number('반복 사이', float(self.times['interval']), 0, 3600, take('interval'), '초')
        panel.fields.append((c, self.leave))        # after the numbers: they take the keys along
        self.draw()

    def load(self, keys):
        for k in keys:
            self.collector.press(k)
            self.collector.release(k)

    def switch(self, mode):
        keys = list(self.collector.keys)
        self.touched = True
        self.mode = mode
        self.collector = ki.KeyCollector(mode)
        self.load(keys)
        self.draw()

    def listen(self, on):
        self.panel.collecting = self if on else None
        self.draw()

    def restart(self):
        self.collector.clear()
        self.canvas.focus_set()
        self.draw()

    def press(self, e):
        if self.again_wanted():
            self.collector.clear()
        self.touched = True
        self.collector.press(ki.key_name(e.keysym, e.keycode))
        self.draw()
        return 'break'

    def again_wanted(self):
        """The first key after the box was opened replaces what it showed."""
        first = not getattr(self, 'typed', False)
        self.typed = True
        return first and self.collector.keys == list(self.before['keys'])

    def release(self, e):
        self.collector.release(ki.key_name(e.keysym, e.keycode))
        return 'break'

    def changed(self):
        return list(self.collector.keys) != list(self.before['keys']) or self.mode != self.before['mode']

    def leave(self):
        """Another step or button: keys typed here are taken over as any other value (12-27: they were gone without a word)."""
        if getattr(self, 'touched', False) and self.collector.keys and self.changed() and not getattr(self, 'applied', False):
            self.apply()
        return True

    def take_all(self):
        """적용: with the numbers typed below, which had not been left yet (T133: they were lost)."""
        self.applied = False
        if self.panel.commit() and not self.applied:
            self.apply()

    def apply(self):
        if not self.collector.keys:
            self.app.refuse('키를 하나 이상 누르세요.')
            return
        self.applied = True
        self.app.add_keys(list(self.collector.keys), self.mode, replace=self.s, **self.times)

    def draw(self):
        c = self.canvas
        if not c.winfo_exists():
            return
        c.delete('all')
        w, h = t.px(294), t.px(170)
        keys = self.collector.keys
        words = [em.key_text(k) for k in keys]
        size, lines = key_lines(words, lambda word, size: t.keycap(word, size).width() / t.px(1), 274, 118)
        gap, high, left = t.px(KEY_GAP[size]), t.px(size + 8), len(keys)
        for row, line in enumerate(lines):
            caps = [t.keycap(word, size) for word in line]
            x = (w - sum(k.width() for k in caps) - gap * (len(caps) - 1)) / 2
            y = h * .42 + (row - (len(lines) - 1) / 2) * high
            for cap in caps:
                c.create_image(x, y, image=cap, anchor='w')
                x += cap.width()
                left -= 1
                if left:
                    c.create_text(x + gap / 2, y, text='+' if self.mode == 'chord' else '→', font=t.font(22 if size > 40 else 14), fill=t.INK)
                x += gap
        listening = self.panel.collecting is self
        text = ('누른 키가 여기에 표시돼요' if listening else '여기를 누르고 키를 입력하세요')
        c.create_text(w / 2, h * .82, text=text, font=t.font(14), fill=t.ACCENT if listening else t.MUTED)
        self.ok.set(state='normal' if self.app.editable() and keys and self.changed() else 'disabled')


def ask_seconds(app, title, value):
    return dialogs.ask(app, title, '시간 (초)', value, 0, 3600)
