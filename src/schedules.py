"""Runs at set times while a work is open: when, what is next, what was missed
(plain functions), and the window where they are set (mixed into App)."""
import tkinter as tk
from datetime import datetime, timedelta

import core
import dialogs
from macro_tabs import tab_count
import ui_theme as t


def schedule_label(item):
    if item['kind'] == 'daily':
        return f'매일 {item["time"]}'
    if item['kind'] == 'every':
        return f'{item["minutes"]}분마다'
    return '작업을 열 때'


def mark_of(index, item):
    return index, item['kind'], item.get('time'), item.get('minutes')


def due_schedules(items, now, marks, opened):
    """Indices of schedules that should start a run now.
    marks keeps, per schedule, what was last fired (a date or a time)."""
    due = []
    for index, item in enumerate(items):
        if not item.get('enabled', True):
            continue
        key = mark_of(index, item)
        if item['kind'] == 'daily':
            if now.strftime('%H:%M') == item['time'] and marks.get(key) != now.date():
                marks[key] = now.date()
                due.append(index)
        elif item['kind'] == 'every':
            last = marks.setdefault(key, now.timestamp())
            if now.timestamp() - last >= item['minutes'] * 60:
                marks[key] = now.timestamp()
                due.append(index)
        elif item['kind'] == 'open' and opened:
            due.append(index)
    return due


def daily_at(item, day):
    hour, minute = map(int, item['time'].split(':'))
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def missed_schedules(items, before, now, marks):
    """Indices of daily times that passed since the look at `before` without
    one at that minute (the PC slept). They are told, never run late."""
    out = []
    if before is None:
        return out
    for index, item in enumerate(items):
        if item['kind'] != 'daily' or not item.get('enabled', True):
            continue
        at = daily_at(item, now)
        if at > now:
            at -= timedelta(days=1)
        key = mark_of(index, item)
        if at <= before or now - at < timedelta(minutes=1) or marks.get(key) == at.date():
            continue
        marks[key] = at.date()
        out.append(index)
    return out


def next_schedule(items, now, marks):
    """When the next one runs, or None."""
    times = []
    for index, item in enumerate(items):
        if not item.get('enabled', True):
            continue
        if item['kind'] == 'daily':
            at = daily_at(item, now)
            times.append(at if at > now else at + timedelta(days=1))
        elif item['kind'] == 'every':
            last = marks.get(mark_of(index, item))
            start = datetime.fromtimestamp(last) if last else now
            times.append(start + timedelta(minutes=item['minutes']))
    return min(times, default=None)


def clock_words(at, now):
    """'오전 9:00', '내일 오전 9:00'."""
    day = '' if at.date() == now.date() else '내일 '
    return f'{day}{"오전" if at.hour < 12 else "오후"} {at.hour % 12 or 12}:{at.minute:02d}'


class Schedules:
    schedule_seen = None

    def forget_schedules(self):
        """Another project, or other schedules: nothing has run or was missed yet."""
        self.schedule_marks.clear()
        self.schedule_seen = None

    def planned(self):
        """The schedules of the work, also while a macro for one of its nodes is shown."""
        return (self.project if self.making is None else self.making.project).get('schedules') or []

    def check_schedules(self):
        items = self.planned()
        opened, self.project_opened = self.project_opened, False
        now, before = datetime.now(), self.schedule_seen
        self.schedule_seen = now
        for index in missed_schedules(items, before, now, self.schedule_marks):
            self.schedule_skipped(items[index], 'PC가 절전 상태였어요')
        due = due_schedules(items, now, self.schedule_marks, opened)
        self.show_next_schedule(items, now)
        for index in due[1:]:
            self.schedule_skipped(items[index], '다른 예약과 겹쳤어요')
        if due:
            self.run_schedule(items[due[0]])

    def run_schedule(self, item):
        why = ('다른 실행이 끝나지 않았어요' if self.runner else '녹화 중이에요' if self.recorder else
               '노드 안을 고치고 있어요' if self.making is not None else
               '편집 창이 열려 있어요' if not self.editable() or self.grab_current() or self.inspector.listening() or self.page is not None else '')
        if why:
            # A short interval meets a long run again and again: that is as told in the window.
            if item['kind'] != 'every' or not self.runner:
                self.schedule_skipped(item, why)
            return
        work, index = item.get('work'), None
        if work:
            index = self.scheduled_work(work)
            if index is None:
                self.schedule_skipped(item, '예약한 작업이 지워졌어요')
                return
            if not self.select_tab(index):
                self.schedule_skipped(item, '편집 중이에요')
                return
        self.say(f'예약 실행 시작 · {schedule_label(item)}')
        self.run(current_only=index is not None)
        if not self.runner:
            self.schedule_skipped(item, '실행할 단계가 없거나 설정을 확인해야 해요')

    def schedule_skipped(self, item, why):
        text = f'예약 실행을 건너뛰었어요 · {schedule_label(item)} · {why}'
        self.refuse(text)
        self.keep_record('hold', None, text)
        self.notices.show(text, 'error')

    def scheduled_work(self, key):
        return next((i for i in range(tab_count(self.project)) if self.tab_key(i) == key), None)

    def show_next_schedule(self, items=None, now=None):
        """'다음 예약 오전 9:00' in the status line, while there is one."""
        now = now or datetime.now()
        items = self.planned() if items is None else items
        at = next_schedule(items, now, self.schedule_marks)
        b = self.schedule_button
        if at is None or self.start_box.winfo_manager():
            b.pack_forget()
            return
        b.set(text='다음 예약 ' + clock_words(at, now))
        if not b.winfo_manager():
            b.pack(side='right', after=self.window_button)

    def schedule_dialog(self):
        if self.making is not None:
            self.refuse('노드를 다 고친 뒤에 할 수 있어요.')
        elif self.free():
            ScheduleWindow(self)


class ScheduleWindow:
    def __init__(self, app):
        self.app = app
        self.items = [dict(item) for item in app.project.get('schedules') or []]
        self.work = app.tab_key()
        self.win, body, foot = dialogs.form(app, '예약 실행')
        dialogs.words(body, '이 작업을 열어 둔 동안 정해진 때에 실행해요. PC가 켜져 있고 화면이 잠겨 있지 않아야 해요.\n'
                            '다른 일을 하는 중이면 건너뛰고 알려 줘요.', fg=t.MUTED)
        box = t.Box(body)
        box.pack(fill='x', pady=t.px(12))
        self.listing = tk.Listbox(box.inner, height=6, width=44, bd=0, highlightthickness=0, font=t.font(14), fg=t.INK, bg=t.WHITE,
                                  activestyle='none', selectbackground=t.TINT2, selectforeground=t.INK)
        self.listing.pack(fill='x', padx=t.px(6), pady=t.px(4))
        self.listing.bind('<<ListboxSelect>>', self.chosen)
        self.build_new(body)
        self.note = dialogs.words(body, '', 13, fg=t.RED, pady=(t.px(4), 0))
        dialogs.buttons(self.win, foot, '저장', self.done)
        self.switch = t.Btn(foot, '켜기·끄기', self.toggle, height=38)
        self.switch.pack(side='left')
        self.drop = t.Btn(foot, '삭제', self.remove, height=38)
        self.drop.pack(side='left', padx=t.px(8))
        self.kinds('daily')
        self.refresh()

    def build_new(self, body):
        app = self.app
        row = tk.Frame(body, bg=t.WHITE)
        row.pack(fill='x')
        self.kind = t.Segment(row, [('daily', '매일'), ('every', '간격'), ('open', '열 때')], 'daily', self.kinds, width=122)
        self.kind.pack(fill='x')
        if tab_count(app.project) > 1:
            line = tk.Frame(body, bg=t.WHITE)
            line.pack(fill='x', pady=(t.px(8), 0))
            tk.Label(line, text='실행할 작업', bg=t.WHITE, fg=t.INK, font=t.font(14)).pack(side='left')
            self.which = t.Btn(line, self.work_name(self.work), self.pick_work, 'select', width=220, height=36, anchor='w')
            self.which.pack(side='right')
        add = tk.Frame(body, bg=t.WHITE)
        add.pack(fill='x', pady=(t.px(8), 0))
        self.at = t.Field(add, (datetime.now() + timedelta(hours=1)).strftime('%H:00'), 7)      # (this very minute began at once, 12-27)
        self.minutes = t.Field(add, '30', 6, justify='right')

        def say(text):
            return tk.Label(add, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14))
        self.parts = dict(daily=(self.at, say('에 실행')), every=(self.minutes, say('분마다 실행')), open=(say('작업을 열면 바로 실행'),))
        self.more = t.Btn(add, '추가', self.append, height=36)
        self.offered = self.typed()

    def kinds(self, kind):
        for w in self.more.master.pack_slaves():
            w.pack_forget()
        for w in self.parts[kind]:
            w.pack(side='left', padx=(0, t.px(8)))
        self.more.pack(side='right')

    def work_name(self, key):
        index = self.app.scheduled_work(key) if key else None
        return '모든 작업' if not key else '지워진 작업' if index is None else self.app.tab_title(index)

    def pick_work(self):
        app = self.app

        def put(key):
            self.work = key
            self.which.set(text=self.work_name(key))
        keys = [app.tab_key(i) for i in range(tab_count(app.project))]
        app.popup_menu(self.which, [(self.work_name(k), lambda k=k: put(k), True, k == self.work) for k in (*keys, None)])

    def refresh(self, at=None):
        several = tab_count(self.app.project) > 1
        self.listing.delete(0, 'end')
        for item in self.items:
            name = ' · ' + self.work_name(item.get('work')) if several else ''
            self.listing.insert('end', schedule_label(item) + name + ('' if item.get('enabled', True) else ' (꺼짐)'))
        if not self.items:
            self.listing.insert('end', '등록한 예약이 없어요.')
            self.listing.itemconfigure(0, foreground=t.MUTED, selectforeground=t.MUTED, selectbackground=t.WHITE)
        if at is not None:
            self.listing.selection_set(at)
        self.chosen()

    def chosen(self, _=None):
        state = 'normal' if self.items and self.listing.curselection() else 'disabled'
        for b in (self.switch, self.drop):
            b.set(state=state)

    def typed(self):
        return self.at.var.get().strip(), self.minutes.var.get().strip()

    def append(self):
        item = dict(kind=self.kind.value, enabled=True)
        if self.work:
            item['work'] = self.work
        if item['kind'] == 'daily':
            item['time'] = self.at.var.get().strip().zfill(5)
        elif item['kind'] == 'every':
            try:
                item['minutes'] = int(self.minutes.var.get())
            except ValueError:
                item['minutes'] = 0
        try:
            core.validate_schedules(dict(schedules=self.items + [item]))
        except ValueError:
            self.note.configure(text='시각은 13:30처럼, 간격은 1~1440분으로 적어 주세요. (최대 20개)')
            return False
        if any({**old, 'enabled': True} == item for old in self.items):
            self.note.configure(text='같은 예약이 이미 있어요.')        # (추가 pressed twice, 12-27)
            return False
        self.note.configure(text='')
        self.items.append(item)
        self.offered = self.typed()
        self.refresh()
        return True

    def remove(self):
        for index in reversed(self.listing.curselection()):
            del self.items[index]
        self.refresh()

    def toggle(self):
        at = None
        for at in self.listing.curselection():
            self.items[at]['enabled'] = not self.items[at].get('enabled', True)
        self.refresh(at)

    def done(self):
        app = self.app
        n = dict(daily=0, every=1).get(self.kind.value)
        if n is not None and self.typed()[n] != self.offered[n] and not self.append():
            return                              # a time was typed and '추가' not pressed: it is meant (12-27, it was gone)
        if self.items == (app.project.get('schedules') or []):
            self.win.destroy()
            return
        app.snapshot()
        app.project['schedules'] = self.items
        app.forget_schedules()
        app.update_header()
        app.show_next_schedule()
        self.win.destroy()
