"""Easy keyboard and mouse input for the editor (next update, F3).

Mixed into the App like the other editor parts. The key dialog collects keys
only while it has the keyboard focus; its buttons take no focus, so clicking
them is never collected. The result is a 'key' step for one plain key (as
before) or a 'record' step whose events the existing player replays.
"""
import tkinter as tk

import core
import dialogs
import key_input as ki
import message_box as messagebox
import ui_theme as t

FONT = '맑은 고딕'
MOUSE_KINDS = (('left', '왼쪽 클릭'), ('right', '오른쪽 클릭'), ('middle', '가운데 클릭'),
               ('double', '더블 클릭'), ('move', '마우스 이동'), ('drag', '드래그'), ('wheel_up', '휠 위로'),
               ('wheel_down', '휠 아래로'))


def _number(text, low, high, integer=False):
    value = int(text) if integer else float(text)
    if not low <= value <= high:
        raise ValueError
    return value


class QuickInputUI:
    # -- keys -------------------------------------------------------------------
    def key_dialog(self, at=None, replace=None):
        """'직접 입력' of keys: single key, 'together' (Q + E) or 'in order'
        (Q → E), with hold time, repeats and interval."""
        win, body, foot = dialogs.form(self, '키 입력')
        win.unbind('<Escape>')          # Esc can be one of the keys
        before = replace_keys(replace)
        dialogs.words(body, '키보드에서 원하는 키를 누르세요. 여러 개를 누르면 차례로 모여요.', fg=t.MUTED, pady=(0, t.px(10)))
        shown = tk.StringVar(value='키를 기다리는 중')
        collector = [ki.KeyCollector(before['mode'])]
        for k in before['keys']:
            collector[0].press(k)
            collector[0].release(k)
        if before['keys']:
            shown.set(collector[0].text())

        order = []                      # the keys in order with what is in it twice: '동시에' keeps each only once

        def switch(value):
            keys = list(collector[0].keys)
            if value == 'chord':
                order[:] = keys
            elif list(dict.fromkeys(order)) == keys:
                keys = list(order)
            collector[0] = ki.KeyCollector(value)
            for k in keys:
                collector[0].press(k)
                collector[0].release(k)
            refresh()
            gap_line(value)
            win.focus_set()
        mode = t.Segment(body, (('chord', '동시에'), ('sequence', '순서대로')), before['mode'], switch, width=210)
        for b in mode.buttons.values():
            b.configure(takefocus=0)
        mode.pack(fill='x')
        area = tk.Label(body, textvariable=shown, bg=t.TINT, fg=t.ACCENT, font=t.font(20, True), pady=t.px(16), wraplength=t.px(420), cursor='hand2')
        area.pack(fill='x', pady=t.px(10))
        area.bind('<Button-1>', lambda _: win.focus_set())         # after a time was typed: keys again
        full = dialogs.words(body, '', 13, fg=t.RED)
        full.pack_forget()
        grid = tk.Frame(body, bg=t.WHITE)

        def unfold():
            grid.pack(fill='x', pady=(t.px(6), 0))
            more.pack_forget()
        more = t.Btn(body, '누르는 시간과 반복 정하기', unfold, 'ghost', height=34, size=14, pad=6)
        more.configure(takefocus=0)
        more.pack(anchor='w')
        if before.get('repeat', 1) > 1 or 'hold' in before and before['hold'] != .05:
            unfold()
        fields, lines = {}, {}
        for row, (name, text, default, unit) in enumerate((('hold', '누르는 시간', '0.05', '초'), ('gap', '키 사이 간격', '0.1', '초'),
                                                           ('repeat', '반복 횟수', '1', '회'), ('interval', '반복 사이 간격', '0.1', '초'))):
            field, lines[name] = dialogs.line(grid, row, text, f'{before[name]:g}' if name in before else default, unit=unit)
            fields[name] = (field.var, field.entry)

        def gap_line(value):
            for w in lines['gap']:
                w.grid() if value == 'sequence' else w.grid_remove()
        gap_line(before['mode'])
        entries = {entry for _, entry in fields.values()}

        def refresh():
            shown.set(collector[0].text() or '키를 기다리는 중')
            if len(collector[0].keys) < ki.MAX_KEYS:
                full.pack_forget()
            for b in clears:                # nothing to take away yet: they say so by being pale (12-27)
                b.set(state='normal' if collector[0].keys else 'disabled')
        clears = []

        def press(e):
            name = ki.key_name(e.keysym, e.keycode)
            if e.widget in entries:
                if name in ('enter', 'esc'):            # done with the number
                    win.focus_set()
                    return 'break'
                if e.state & 4 or len(name) != 1 or not name.isalpha():
                    return None
                win.focus_set()                         # a letter is no number: it is a key again (12-27)
            if len(collector[0].keys) >= ki.MAX_KEYS and name not in collector[0].held:
                full.configure(text=f'키는 {ki.MAX_KEYS}개까지 넣을 수 있어요. 더 필요하면 단계를 하나 더 만드세요.')
                full.pack(fill='x', after=area)
            collector[0].press(name)
            refresh()
            return 'break'

        def release(e):
            if e.widget in entries:
                return None
            collector[0].release(ki.key_name(e.keysym, e.keycode))
            return 'break'

        def act(fn):
            fn()
            refresh()
            win.focus_set()

        def done():
            keys = list(collector[0].keys)
            if not keys:
                messagebox.showinfo('키 입력', '키를 하나 이상 누르세요.', parent=win)
                return
            try:
                hold = _number(fields['hold'][0].get(), 0, 3600)
                gap = _number(fields['gap'][0].get(), 0, 3600)
                repeat = _number(fields['repeat'][0].get(), 1, ki.MAX_REPEAT, integer=True)
                interval = _number(fields['interval'][0].get(), 0, 3600)
            except ValueError:
                messagebox.showerror('키 입력', '시간은 0~3,600초, 반복은 1~1,000회로 입력하세요.', parent=win)
                return
            win.destroy()
            self.add_keys(keys, mode.value, hold=hold, gap=gap, repeat=repeat, interval=interval,
                          at=at, replace=replace)
        for text, fn in (('마지막 키 삭제', lambda: act(collector[0].delete_last)), ('모두 삭제', lambda: act(collector[0].clear))):
            clears.append(t.Btn(foot, text, fn, height=38))
            clears[-1].pack(side='left', padx=(0, t.px(8)))
        refresh()
        dialogs.buttons(win, foot, '확인', done)
        for b in foot.pack_slaves():
            b.configure(takefocus=0)
        for entry in entries:
            entry.bind('<KeyPress>', press)
        win.bind('<KeyPress>', press)
        win.bind('<KeyRelease>', release)
        win.focus_set()
        return win, collector

    def add_keys(self, keys, mode, *, hold=.05, gap=.1, repeat=1, interval=.1, at=None, replace=None):
        """One step for the collected keys. A single key pressed once stays a
        plain 'key' step (as before); everything else is a 'record' step."""
        keys = ki.ordered(keys, mode)
        plain = sum(k not in ki.MODIFIER_ORDER for k in keys)
        if (mode == 'chord' or len(keys) == 1) and plain <= 1 and repeat == 1:
            # One key, or modifiers + one key (Ctrl + S): the old 'key' step,
            # or the old 'hold' step when it is held (as the old dialog did).
            # .05 s is what a plain key is held (core_input); another time is kept (12-26: under .45 it was dropped).
            kind = 'key' if abs(hold - .05) < 1e-6 else 'hold'
            values = dict(kind=kind, name=core.KINDS[kind], key='+'.join(keys),
                          seconds=round(hold, 3) if kind == 'hold' else 0)
        else:
            values = dict(kind='record', name=ki.step_name(keys, mode, repeat, hold),
                          events=ki.events_for(keys, mode, hold=hold, gap=gap, repeat=repeat, interval=interval),
                          key_input=dict(mode=mode, keys=keys, hold=hold, gap=gap, repeat=repeat, interval=interval))
        if replace:
            target = next((e['target'] for e in replace.get('events') or () if e.get('target')), None)
            if replace['kind'] == 'record' and target:
                # A recorded key press aimed at one window keeps its window.
                if 'events' not in values:
                    values = dict(kind='record', name=ki.step_name(keys, mode, repeat, hold),
                                  events=ki.events_for(keys, mode, hold=hold, gap=gap, repeat=repeat,
                                                       interval=interval))
                values['events'][0]['target'] = target
            values.setdefault('events', [])
            drop = () if 'key_input' in values else ('key_input',)        # the old keys would be read again
            self.change(replace, drop=drop, **values)
            return replace
        s = core.step(values['kind'])
        s.update(values)
        self.insert(s, at)
        return s

    # -- image combination group (F1) ----------------------------------------------
    def combo_dialog(self, at=None, replace=None, preset=None, end_of=None):
        """The condition page in this window; None when something on another
        page is unfinished."""
        from condition_page import ConditionPage
        if not self.editable() or not self.inspector.commit() or not self.leave_page():
            return None
        if replace or end_of:
            self.selected = {(replace or {}).get('id') or end_of}
        else:
            at = self.insertion() if at is None else at
        page = ConditionPage(self.page_box, self, at, replace, preset, end_of)
        self.open_page(page)
        return page

    def register_images_only(self, parent=None):
        """Image files registered for combination groups only: no image step
        is made (asset only). True when at least one was added."""
        from tkinter import filedialog
        from error_report import report
        from image_files import IMAGE_TYPES, file_row
        paths = filedialog.askopenfilenames(parent=parent or self, title='조건에 쓸 이미지 파일', filetypes=[
            ('이미지', ' '.join('*.' + x for x in IMAGE_TYPES)), ('모든 파일', '*.*')])
        added = 0
        for path in paths or ():
            try:
                row = file_row(path)
                self.snapshot()
                self.asset(**row)
                added += 1
            except Exception as error:
                messagebox.showerror('이미지 등록', report('이미지 등록', error), parent=parent or self)
        if added:
            self.dirty = True
            self.render()
        return added > 0

    # -- mouse ------------------------------------------------------------------
    def mouse_dialog(self, at=None, replace=None):
        """Mouse actions on one screen: kind, position (typed or picked on
        the screen), count, interval, wheel amount, drag end."""
        win, body, foot = dialogs.form(self, '마우스 직접 입력')
        grid = tk.Frame(body, bg=t.WHITE)
        fields, lines = {}, {}
        for row, (name, text, default, unit) in enumerate((
                ('x', '가로 위치', '0', ''), ('y', '세로 위치', '0', ''), ('x2', '끝 가로 위치', '200', ''), ('y2', '끝 세로 위치', '200', ''),
                ('scroll', '휠 칸 수', '3', '칸'), ('count', '반복 횟수', '1', '회'), ('interval', '반복 간격', '0.1', '초'))):
            fields[name], lines[name] = dialogs.line(grid, row, text, default, unit=unit)

        def needed(value):
            """Only the lines this action uses."""
            use = dict(wheel_up=('x', 'y', 'scroll'), wheel_down=('x', 'y', 'scroll'), drag=('x', 'y', 'x2', 'y2'), move=('x', 'y')).get(
                value, ('x', 'y', 'count', 'interval'))
            for name, parts in lines.items():
                for w in parts:
                    w.grid() if name in use else w.grid_remove()
        kind = t.Segment(body, MOUSE_KINDS, 'left', needed, columns=4)
        kind.pack(fill='x', pady=(0, t.px(12)))
        grid.pack(fill='x')
        needed('left')

        def pick():
            from screen_ui import hide, select_screen
            hide(win)

            def picked(frame, origin, points, path=None):
                (x, y), b = points
                for name, value in zip(('x', 'y', 'x2', 'y2'), (x, y, *b) if kind.value == 'drag' else (x, y)):
                    fields[name].var.set(str(value))
                win.deiconify()
            select_screen(self, 'drag' if kind.value == 'drag' else 'point', picked, win.deiconify)
        t.Btn(body, '화면에서 고르기', pick, height=36).pack(anchor='w', pady=(t.px(8), 0))

        def done():
            try:
                raw = {k: v.var.get() for k, v in fields.items()}
                if kind.value.startswith('wheel'):      # the direction has its own name, the number is how far
                    raw['scroll'] = raw['scroll'].strip().lstrip('+-')
                    raw['scroll'] = ('-' if kind.value == 'wheel_down' else '') + raw['scroll']
                values = mouse_values('scroll' if kind.value.startswith('wheel') else kind.value, raw)
            except ValueError as error:
                messagebox.showerror('마우스 직접 입력', str(error) or '값을 확인하세요.', parent=win)
                return
            win.destroy()
            if replace:
                self.change(replace, **values)
            else:
                s = core.step(values['kind'])
                s.update(values)
                self.insert(s, at)
        dialogs.buttons(win, foot, '확인', done)
        return win

    def wheel_dialog(self, at=None, replace=None):
        """12-24: which way and how far first, then the place by one click. The
        wheel was turned over the picture of the screen and only Enter took it:
        a click, which every other choice of a place takes, did nothing."""
        turned = sum(e.get('dy', 0) for e in replace['events'] if e['type'] == 'scroll') if replace and replace.get('events') else -3
        win, body, foot = dialogs.form(self, '휠 굴리기')
        way = t.Segment(body, (('down', '아래로'), ('up', '위로')), 'up' if turned > 0 else 'down', height=42, size=15)
        way.pack(fill='x', pady=(0, t.px(10)))
        grid = tk.Frame(body, bg=t.WHITE)
        grid.pack(fill='x')
        field, _ = dialogs.line(grid, 0, '얼마나', str(max(1, min(100, abs(turned)))), unit='칸')
        dialogs.words(body, '다음을 누르면 화면이 나와요. 굴릴 곳을 한 번 클릭하면 끝나요.', 13, fg=t.MUTED, pady=(t.px(8), 0))
        note = dialogs.words(body, '', 13, fg=t.RED, pady=(t.px(2), 0))

        def done(_=None):
            try:
                n = _number(field.var.get(), 1, 100, True)
            except ValueError:
                field.bad()
                note.configure(text='1부터 100까지의 정수를 적어 주세요.')
                return
            up = way.value == 'up'
            win.destroy()
            self.pick_motion('scroll', at=at, replace=replace, delta=n if up else -n)
        dialogs.buttons(win, foot, '다음', done)
        field.entry.bind('<Return>', done)
        field.entry.select_range(0, 'end')
        field.entry.focus_set()
        return win

    # -- mouse path cards (F4) ------------------------------------------------------
    def path_split(self, s):
        """Split a path card at a point given as % of its length in time."""
        import path_group
        percent = dialogs.ask(self, '경로 나누기', '경로의 몇 % 지점에서 나눌까요?', 50, 1, 99, whole=True)
        if percent is None:
            return

        def fn():
            items, i, step = self.locate(s['id'])
            a, b = path_group.split(step, path_group.nearest_index(step, percent / 100))
            b['id'] = core.step('record')['id']
            items[i:i + 1] = [a, b]
        self.edit(fn)

    def path_merge(self, ids):
        """Merge the selected path cards that follow each other in one list."""
        import path_group

        def fn():
            entries = [self.locate(uid) for uid in ids]
            items = entries[0][0]
            order = sorted(e[1] for e in entries)
            if any(e[0] is not items for e in entries) or order != list(range(order[0], order[0] + len(order))):
                raise ValueError('같은 목록에서 이어지는 마우스 경로를 고르세요.')
            merged = path_group.merge([items[i] for i in order])
            items[order[0]:order[-1] + 1] = [merged]
            return merged
        self.edit(fn, lambda merged: [merged['id']])


def replace_keys(s):
    """What the key dialog starts with when it changes a step: its keys,
    mode and times (a recorded press of keys keeps its keys)."""
    if not s:
        return dict(mode='chord', keys=[])
    if s.get('key_input'):
        return dict(s['key_input'])
    if s['kind'] in ('key', 'hold'):
        keys = [k for k in s['key'].split('+') if k]
        return dict(mode='chord', keys=keys, **({'hold': s['seconds']} if s['kind'] == 'hold' else {}))
    keys = []
    for e in s.get('events') or ():
        if e.get('type') == 'key' and e.get('down') and e['key'] not in keys:
            keys.append(e['key'])
    return dict(mode='chord', keys=keys)


# A step's search area (search_scope.apply writes these).
from combo_check import SCOPE_KEYS  # noqa: F401  (one copy, T86)
KIND_COMBO = 'combo'


# Moved to combo_check (T83): judging logic, used by condition_page without the dialogs.
from combo_check import limited_hold, test_combo_now  # noqa: E402,F401


def mouse_values(kind, raw):
    """Step fields for a mouse action from the dialog's texts."""
    try:
        x = _number(raw['x'], -30000, 30000, True)
        y = _number(raw['y'], -30000, 30000, True)
    except ValueError:
        raise ValueError('위치는 -30,000~30,000 정수예요.') from None
    if kind in ('left', 'right', 'middle', 'double'):
        try:
            count = _number(raw['count'], 1, 100, True)
            interval = _number(raw['interval'], 0, 60)
        except ValueError:
            raise ValueError('횟수는 1~100, 간격은 0~60초예요.') from None
        button = 'left' if kind == 'double' else kind
        if kind == 'double' and count > 1:
            # Two close together, then the pause: as clicks in a row they were 2 x count single ones (T133).
            press = lambda down, wait: dict(type='mouse', x=x, y=y, button='left', down=down, delay=wait)
            return dict(kind='record', name=f'더블 클릭 · {count}회', events=[
                e for n in range(count) for e in (press(True, interval if n else 0), press(False, .02), press(True, .05), press(False, .02))])
        clicks = 2 if kind == 'double' else count
        label = {'left': '왼쪽 클릭', 'right': '오른쪽 클릭', 'middle': '가운데 클릭', 'double': '더블 클릭'}[kind]
        return dict(kind='point', name=label + (f' · {count}회' if count > 1 else ''), x=x, y=y, button=button,
                    clicks=clicks, interval=.05 if kind == 'double' else interval)
    if kind == 'move':
        return dict(kind='record', name='마우스 이동', events=[dict(type='move', x=x, y=y, delay=0)])
    if kind == 'scroll':
        try:
            amount = _number(raw['scroll'], -100, 100, True)
        except ValueError:
            raise ValueError('휠 칸은 -100~100이에요.') from None
        if amount == 0:
            raise ValueError('휠 칸은 0이 아니어야 해요.')
        return dict(kind='record', name=f'{"아래" if amount < 0 else "위"}로 {abs(amount)}칸 스크롤',
                    events=[dict(type='move', x=x, y=y, delay=0), dict(type='scroll', x=x, y=y, dx=0, dy=amount, delay=.05)])
    if kind == 'drag':
        try:
            x2 = _number(raw['x2'], -30000, 30000, True)
            y2 = _number(raw['y2'], -30000, 30000, True)
        except ValueError:
            raise ValueError('드래그 끝 좌표를 확인하세요.') from None
        return dict(kind='drag', name='드래그', x=x, y=y, x2=x2, y2=y2, seconds=.3)
    raise ValueError('마우스 동작 종류 오류')
