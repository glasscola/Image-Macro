"""프로그램 설정: one small window. Three keys in one line, two choices, three
ticks with what each does under it; more about a choice is told by a tip."""
import tkinter as tk

import dialogs
import settings as stored
import ui_theme as t

KEY_WORDS = (('run', '실행'), ('stop', '정지'), ('record_end', '녹화 끝내기'))
# A choice of several is kept as the two yes-or-no values of before.
WINDOW = (('small', '창 내리기'), ('stay', '창 그대로 두기'), ('hide', '창 숨기기'))
WINDOW_SHORT = dict(small='실행하면 창 내리기', stay='실행해도 창 그대로', hide='실행하면 창 숨기기')          # on the button at the foot of the window
# Which window and when: '작게 내리기: …' alone was not understood (12-27).
WINDOW_TOLD = dict(small='실행하면 이 창이 작업 표시줄로 내려가요', stay='실행해도 이 창이 계속 보여요. 누를 곳을 가리면 치울 때까지 기다려요',
                   hide='실행하면 이 창이 사라져요. 시계 옆 아이콘을 누르면 다시 나와요')
NOTICE = (('show', '보이기'), ('sound', '소리도 내기'), ('off', '끄기'))
TICKS = (('autosave', '고치면 자동으로 저장', '한 번 저장한 작업은 고치고 5초 뒤에 저절로 저장해요. 이전 내용도 남아 있어요'),
         ('corner_stop', '마우스를 화면 모서리에 두면 정지', '0.3초 동안 두면 멈춰요'),
         ('tray_on_close', '창을 닫아도 시계 옆에 남겨 두기', '끝내려면 시계 옆 아이콘을 오른쪽 클릭하세요. 실행 중에 닫으면 실행은 멈춰요'))


def window_choice(values):
    """Hiding wins when both were on, as a run always did it."""
    return 'hide' if values['hide_while_running'] else 'stay' if values['keep_window'] else 'small'


def window_label(app):
    return WINDOW_SHORT[window_choice(app.settings)]


def window_entries(app):
    now = window_choice(app.settings)
    return [(f'{word}: {WINDOW_TOLD[key]}', lambda k=key: put_window(app, k), True, key == now) for key, word in WINDOW]


def put_window(app, choice):
    """Chosen at the foot of the window: kept at once, used from the next run on."""
    app.settings.update(hide_while_running=choice == 'hide', keep_window=choice == 'stay')
    app.save_settings()
    if choice == 'hide' and app.tray is None:
        app.start_tray()
    app.window_button.set(text=window_label(app))


def notice_choice(values):
    return 'off' if not values['notices'] else 'sound' if values['notice_sound'] else 'show'


def put_choices(values, window, notice):
    values.update(hide_while_running=window == 'hide', keep_window=window == 'stay', notices=notice != 'off', notice_sound=notice == 'sound')


def chooser(app, line, choices, now, tip=None, **look):
    """A button that shows the chosen one and opens the rest; .value."""
    names = dict(choices)
    b = t.Btn(line, names[now], None, kind='select', height=36, anchor='w', tip=tip, **look)
    b.value = now

    def put(key):
        b.value = key
        b.set(text=names[key])
    b.configure(command=lambda: app.popup_menu(b, [(word, lambda k=key: put(k), True, key == b.value) for key, word in choices]))
    return b


def open_settings(app):
    if not app.editable():
        return
    p = t.px
    win, body, foot = dialogs.form(app, '프로그램 설정')
    dialogs.words(body, '단축키', 15, True, pady=(0, p(4)))
    line = tk.Frame(body, bg=t.WHITE)
    line.pack(fill='x')
    keys = {}
    for action, word in KEY_WORDS:
        tk.Label(line, text=word, bg=t.WHITE, fg=t.INK, font=t.font(14)).pack(side='left', padx=(p(16) if keys else 0, p(6)))
        keys[action] = chooser(app, line, [(k, k.upper()) for k in stored.KEYS if k != 'f1'], app.hotkey_name(action).lower(), width=82,
                               tip='다른 프로그램을 쓰는 중에도 눌러져요')
        keys[action].pack(side='left')
    note = dialogs.words(body, '', 13, fg=t.RED, pady=(p(2), p(4)))

    def row(text, choices, now, tip):
        box = tk.Frame(body, bg=t.WHITE)
        box.pack(fill='x', pady=p(4))
        tk.Label(box, text=text, bg=t.WHITE, fg=t.INK, font=t.font(14)).pack(side='left', padx=(0, p(24)))
        b = chooser(app, box, choices, now, tip, width=176)
        b.pack(side='right')
        return b
    window = row('실행할 때 이 창', WINDOW, window_choice(app.settings), '그대로 두면 이 창이 누를 곳을 가릴 때 치울 때까지 기다려요')
    notice = row('실행이 끝나면 알림', NOTICE, notice_choice(app.settings), '화면 구석에 작게 보여요. 하던 일을 방해하지 않아요')
    ticks = {}
    for key, word, tip in TICKS:
        ticks[key] = t.Check(body, word, app.settings[key])
        ticks[key].pack(anchor='w', pady=(p(6), 0))
        # In the window, not as a tip: the tip of one line covered the next line (12-27).
        dialogs.words(body, tip, 13, fg=t.MUTED, padx=(p(32), 0), pady=0)

    def done():
        chosen = {action: b.value for action, b in keys.items()}
        if len(set(chosen.values())) != len(chosen):
            note.configure(text='단축키가 서로 겹치지 않게 골라 주세요.')
            return
        app.settings['hotkeys'] = chosen
        put_choices(app.settings, window.value, notice.value)
        app.settings.update({key: box.value for key, box in ticks.items()})
        kept = app.save_settings()
        app.notices.set_enabled(app.settings['notices'])
        app.notices.sound = app.settings['notice_sound']
        app.try_hotkeys()
        if (app.settings['tray_on_close'] or app.settings['hide_while_running']) and app.tray is None:
            app.start_tray()
        if not kept:
            app.refuse('설정을 저장하지 못했어요. 지금은 쓰지만, 다시 켜면 원래대로 돌아가요.')
        app.update_header()             # the keys are named at the foot of the window
        win.destroy()
    dialogs.buttons(win, foot, '저장', done)
