"""Direct key input (next update, F3): collect keys in a dialog and turn them
into the same recorded events the recorder makes ('record' steps), so playback,
pause/resume and release on stop are the existing ones (replay_events).

Modes:
- 'chord'    Q then E (even if Q was released before E) -> Q + E pressed
             together: Q down, E down, (hold), E up, Q up.
- 'sequence' Q -> E, each pressed and released, with a gap; Q -> Q allowed.
             A key held down (keyboard auto-repeat) counts once.
- 'text'     handled elsewhere (the existing text step types a string).
Keys are collected only while the dialog has the keyboard focus (Tk bindings),
so clicking its buttons is never recorded.
"""
MODES = ('chord', 'sequence')
MODIFIER_ORDER = ('ctrl', 'shift', 'alt', 'cmd')
NAMES = {'Return': 'enter', 'BackSpace': 'backspace', 'Escape': 'esc', 'Prior': 'page_up',
         'Next': 'page_down', 'space': 'space', 'plus': 'vk:187', 'KP_Enter': 'enter',
         'Caps_Lock': 'caps_lock', 'Print': 'print_screen', 'Scroll_Lock': 'scroll_lock',
         'Num_Lock': 'num_lock', 'Shift_L': 'shift', 'Shift_R': 'shift', 'Control_L': 'ctrl',
         'Control_R': 'ctrl', 'Alt_L': 'alt', 'Alt_R': 'alt', 'Win_L': 'cmd', 'Win_R': 'cmd'}
SPECIAL = {'left', 'right', 'up', 'down', 'delete', 'insert', 'home', 'end', 'tab'}
MAX_KEYS = 32
MAX_REPEAT = 1000


def key_name(keysym, keycode=None):
    """The event key name for a Tk keysym (the names the player understands)."""
    if keysym in NAMES:
        return NAMES[keysym]
    if len(keysym) == 1:
        return keysym.lower()
    low = keysym.lower()
    if low in SPECIAL or (keysym.startswith('F') and keysym[1:].isdigit()):
        return low
    return f'vk:{keycode}' if keycode is not None else low


def label(name):
    if name.startswith('vk:'):
        return name
    return {'ctrl': 'Ctrl', 'shift': 'Shift', 'alt': 'Alt', 'cmd': 'Win', 'enter': 'Enter',
            'esc': 'Esc', 'space': 'Space'}.get(name, name.upper() if len(name) == 1 else name.title())


class KeyCollector:
    """Keys pressed in the dialog, in order, for one mode."""

    def __init__(self, mode='chord'):
        if mode not in MODES:
            raise ValueError(mode)
        self.mode = mode
        self.keys = []
        self.held = set()

    def press(self, name):
        if name in self.held:          # keyboard auto-repeat while held
            return False
        self.held.add(name)
        if len(self.keys) >= MAX_KEYS:
            return False
        if self.mode == 'chord':
            if name in self.keys:
                return False
            self.keys.append(name)
        else:
            self.keys.append(name)
        return True

    def release(self, name):
        self.held.discard(name)

    def delete_last(self):
        if self.keys:
            self.keys.pop()

    def clear(self):
        self.keys.clear()
        self.held.clear()

    def text(self):
        if not self.keys:
            return ''
        return (' + ' if self.mode == 'chord' else ' → ').join(label(k) for k in ordered(self.keys, self.mode))


def ordered(keys, mode):
    """A chord presses modifiers first (Ctrl + Shift + S however they were
    typed); a sequence keeps the typed order."""
    if mode != 'chord':
        return list(keys)
    mods = [k for k in MODIFIER_ORDER if k in keys]
    return mods + [k for k in keys if k not in MODIFIER_ORDER]


def _event(name, down, delay):
    e = dict(type='key', key=name, down=down, delay=delay)
    if len(name) == 1 and (name.isascii() and (name.isalpha() or name.isdigit())):
        # The physical key, as the recorder stores it: Q stays Q in Korean mode.
        e['vk'] = ord(name.upper())
    return e


def events_for(keys, mode, *, hold=.05, repeat=1, interval=.1, gap=.1):
    """Recorded events for the keys. hold: seconds the chord (or each key of
    a sequence) stays down; gap: seconds between keys of a sequence;
    interval: seconds between repeats."""
    if not keys:
        raise ValueError('키를 하나 이상 누르세요.')
    if mode not in MODES:
        raise ValueError('입력 방식 오류')
    for value, low, high in ((hold, 0, 3600), (interval, 0, 3600), (gap, 0, 3600)):
        if not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError('시간은 0~3,600초예요.')
    if type(repeat) is not int or not 1 <= repeat <= MAX_REPEAT:
        raise ValueError(f'반복 횟수는 1~{MAX_REPEAT}회예요.')
    keys = ordered(keys, mode)
    events = []
    for n in range(repeat):
        first_delay = 0 if n == 0 else interval
        if mode == 'chord':
            for i, k in enumerate(keys):
                events.append(_event(k, True, first_delay if i == 0 else 0))
            for i, k in enumerate(reversed(keys)):
                events.append(_event(k, False, hold if i == 0 else 0))
        else:
            for i, k in enumerate(keys):
                events.append(_event(k, True, first_delay if i == 0 else gap))
                events.append(_event(k, False, hold))
    return events


def step_name(keys, mode, repeat=1, hold=.05):
    text = (' + ' if mode == 'chord' else ' → ').join(label(k) for k in ordered(keys, mode))
    if hold >= .45 and mode == 'chord':
        text += f' · {hold:g}초 누름'
    if repeat > 1:
        text += f' · {repeat}회'
    return text
