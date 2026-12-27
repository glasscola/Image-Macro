"""v69: a node's own mouse ('노드마다 따로': the user keeps the real mouse).

Windows has one real pointer, so nodes that use it can only go one after
another and take it from the user. A NodeMouse never touches it: it posts the
click, the wheel or the character to the window under its own point. Each node
has one, so nodes in different windows act at the same time
(input_gate.WindowGates keeps one order inside each window).

What a posted input cannot do is refused before anything is sent
(DirectInputUnavailable: only that node's run fails, with the reason):
- held keys, a drag recorded together with keys, shortcuts other than copy, paste, cut, undo and select
  all, Hangul typed through the IME of a recording;
- text and keys anywhere but in the field this node clicked itself: nothing
  goes to 'whatever has the focus', which here belongs to the user;
- windows known to drop posted input (WPF, UWP, WinUI, Tk) and menus;
- a point on a title bar or border, a window that does not answer, and a
  window behind a disabled one.
A posted click has no receipt: a program that reads the real pointer or the
key state itself (many games) can ignore it. A drag is never posted: it is
done with the real mouse, lent for that moment (input_gate.RealMouse). The next step's own search shows
that, as after every click.
"""
import ctypes
import re
import threading
import time
from ctypes import wintypes as w
from functools import lru_cache

import elevation
import win_input
from automation_errors import DirectInputUnavailable, ElevatedWindow, Halt, InputBlocked

user32 = ctypes.WinDLL('user32', use_last_error=True)
_P = ctypes.POINTER(w.POINT)
for _name, _args, _result in (
        ('WindowFromPoint', [w.POINT], w.HWND),
        ('ChildWindowFromPointEx', [w.HWND, w.POINT, w.UINT], w.HWND),
        ('RealChildWindowFromPoint', [w.HWND, w.POINT], w.HWND),
        ('GetDesktopWindow', [], w.HWND),
        ('GetAncestor', [w.HWND, w.UINT], w.HWND),
        ('ScreenToClient', [w.HWND, _P], w.BOOL),
        ('PhysicalToLogicalPointForPerMonitorDPI', [w.HWND, _P], w.BOOL),
        ('GetWindowDpiAwarenessContext', [w.HWND], ctypes.c_void_p),
        ('GetAwarenessFromDpiAwarenessContext', [ctypes.c_void_p], ctypes.c_int),
        ('SetThreadDpiAwarenessContext', [ctypes.c_void_p], ctypes.c_void_p),
        ('IsWindow', [w.HWND], w.BOOL),
        ('IsWindowVisible', [w.HWND], w.BOOL),
        ('IsWindowEnabled', [w.HWND], w.BOOL),
        ('IsWindowUnicode', [w.HWND], w.BOOL),
        ('GetClassNameW', [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
        ('GetClassLongPtrW', [w.HWND, ctypes.c_int], ctypes.c_size_t),
        ('GetWindowLongPtrW', [w.HWND, ctypes.c_int], ctypes.c_ssize_t),
        ('GetWindowRect', [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL),
        ('GetWindowThreadProcessId', [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
        ('GetKeyboardLayout', [w.DWORD], w.HKL),
        ('GetDoubleClickTime', [], w.UINT),
        ('PostMessageW', [w.HWND, w.UINT, w.WPARAM, w.LPARAM], w.BOOL),
        ('SendMessageTimeoutW', [w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT,
                                 ctypes.POINTER(ctypes.c_size_t)], ctypes.c_ssize_t)):
    _function = getattr(user32, _name)
    _function.argtypes, _function.restype = _args, _result


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [('size', w.DWORD), ('flags', w.DWORD), ('active', w.HWND), ('focus', w.HWND),
                ('capture', w.HWND), ('menu', w.HWND), ('move', w.HWND), ('caret', w.HWND), ('rect', w.RECT)]


user32.GetGUIThreadInfo.argtypes = [w.DWORD, ctypes.POINTER(_GuiThreadInfo)]

GA_PARENT, GA_ROOT, GA_ROOTOWNER = 1, 2, 3
WM_NCHITTEST, HTTRANSPARENT, HTCLIENT = 0x84, -1, 1
WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x100, 0x101, 0x102
WM_MOUSEMOVE, WM_MOUSEWHEEL, WM_MOUSEHWHEEL = 0x200, 0x20A, 0x20E
CS_DBLCLKS, ES_READONLY, ES_MULTILINE = 0x8, 0x800, 0x4
ANSWER_MS = 200          # a window that takes longer than this to answer is not clicked
SAME_PLACE = 4           # px between a press and its release that still are one click
LONG_PRESS = 1.5         # s: a recorded press held longer means something else than a click
FOCUS_WAIT = .3          # s for the focus to move after a Tab
# A posted Enter, Esc or space becomes its character only when the window reads
# it, at the end of the window's queue: what is posted right after it would
# come first. The next input of this mouse waits this long after one.
KEY_SETTLE = .05
BUTTONS = {              # down, up, double, wParam while down
    'left': (0x201, 0x202, 0x203, 0x1), 'right': (0x204, 0x205, 0x206, 0x2),
    'middle': (0x207, 0x208, 0x209, 0x10), 'x1': (0x20B, 0x20C, 0x20D, 0x10020), 'x2': (0x20B, 0x20C, 0x20D, 0x20040)}
# Windows that are known not to act on posted input (or to act wrongly).
DEAF = re.compile(r'^(hwndwrapper\[|applicationframewindow$|windows\.ui\.|winuidesktop|microsoft\.ui\.|xaml_|inputsite'
                  r'|tktoplevel$|tkchild$|#32768$)', re.I)
FIELDS = re.compile(r'^(edit|richedit\w*|windowsforms10\.(edit|richedit)\w*\..*|t[a-z0-9]*(edit|memo)|scintilla'
                    r'|thunder\w*textbox)$', re.I)
CONTROLS = re.compile(r'^(button|combobox|combolbox|listbox|syslistview32|systreeview32|systabcontrol32|msctls_\w+'
                      r'|windowsforms10\.(button|combobox|listbox|syslistview32|systreeview32)\w*\..*|t\w*(button|combobox|listbox))$',
                      re.I)
KEYS = {'enter', 'tab', 'esc', 'backspace', 'delete', 'insert', 'home', 'end', 'page_up', 'page_down', 'up', 'down',
        'left', 'right', 'space', *(f'f{i}' for i in range(1, 13) if i != 10)}
MODIFIERS = {'ctrl', 'shift', 'alt', 'alt_gr', 'cmd', 'cmd_l', 'cmd_r'}
EDITING = {'c': (0x301, 0, 0), 'v': (0x302, 0, 0), 'x': (0x300, 0, 0), 'z': (0x304, 0, 0), 'a': (0xB1, 0, -1)}

# One click is three messages in a row: no other node's come between them.
_post_lock = threading.Lock()


def refuse(reason):
    return DirectInputUnavailable(f'노드마다 따로 쓰는 마우스 · {reason}')


def class_of(hwnd):
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, name, len(name))
    return name.value


def owner_of(hwnd):
    return user32.GetAncestor(hwnd, GA_ROOTOWNER) or user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def focus_of(hwnd):
    """The control of that window's program that has the keys now, or None."""
    info = _GuiThreadInfo(size=ctypes.sizeof(_GuiThreadInfo))
    thread = user32.GetWindowThreadProcessId(hwnd, None)
    return info.focus if user32.GetGUIThreadInfo(thread, ctypes.byref(info)) else None


def window_at(x, y):
    """The program window at a point (its lane in WindowGates), or None."""
    hwnd = user32.WindowFromPoint(w.POINT(int(x), int(y)))
    return owner_of(hwnd) if hwnd else None


def _pack(x, y):
    return ctypes.c_int32((int(y) & 0xFFFF) << 16 | int(x) & 0xFFFF).value


def points_in(hwnd, x, y):
    """((screen x, y), (client x, y)) of a physical screen point as the
    window itself counts them (a window without its own DPI support counts
    in smaller units on a scaled monitor)."""
    context = user32.GetWindowDpiAwarenessContext(hwnd)
    screen = w.POINT(int(x), int(y))
    old = None
    if user32.GetAwarenessFromDpiAwarenessContext(context) != 2:
        if not user32.PhysicalToLogicalPointForPerMonitorDPI(hwnd, ctypes.byref(screen)):
            raise refuse('창의 화면 배율을 확인할 수 없어 입력하지 않았어요.')
        old = user32.SetThreadDpiAwarenessContext(context)
    try:
        client = w.POINT(screen.x, screen.y)
        if not user32.ScreenToClient(hwnd, ctypes.byref(client)):
            raise refuse('클릭할 창이 닫혔어요.')
    finally:
        if old:
            user32.SetThreadDpiAwarenessContext(old)
    return (screen.x, screen.y), (client.x, client.y)


def _hit(hwnd, point):
    """WM_NCHITTEST of the window at a point; None: it does not answer."""
    out = ctypes.c_size_t()
    if not user32.SendMessageTimeoutW(hwnd, WM_NCHITTEST, 0, _pack(*point), 2, ANSWER_MS, ctypes.byref(out)):
        return None
    return ctypes.c_int32(out.value & 0xFFFFFFFF).value


def _behind_disabled(root, point):
    """The point lies on a disabled window (a dialog of it is open), which
    WindowFromPoint passes by: the window it named is the one behind."""
    top = user32.ChildWindowFromPointEx(user32.GetDesktopWindow(), point, 1 | 4)
    if not top or top == root or user32.IsWindowEnabled(top):
        return False
    cloaked = w.DWORD()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(w.HWND(top), 14, ctypes.byref(cloaked), 4)
    return not cloaked.value


class Aim:
    """Where one input will go: checked, nothing sent yet."""
    __slots__ = ('hwnd', 'kind', 'x', 'y', 'screen', 'client')

    def __init__(self, hwnd, kind, x, y, screen, client):
        self.hwnd, self.kind, self.x, self.y, self.screen, self.client = hwnd, kind, x, y, screen, client


def aim(x, y):
    """The window that takes a click at this screen point, or the reason why
    it cannot be clicked without the real mouse."""
    x, y = int(x), int(y)
    hwnd = user32.WindowFromPoint(w.POINT(x, y))
    if not hwnd:
        raise refuse('그 자리에 클릭할 창이 없어요.')
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    if elevation.higher(root):
        raise ElevatedWindow('관리자 권한 창 · 노드마다 따로 쓰는 마우스')
    if DEAF.match(class_of(root)) or DEAF.match(class_of(hwnd)):
        raise refuse('이 프로그램은 따로 쓰는 마우스의 클릭을 받지 않아요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.')
    if _behind_disabled(root, w.POINT(x, y)):
        raise refuse('창에 다른 대화상자가 열려 있어 누를 수 없어요.')
    for _ in range(8):
        screen, client = points_in(hwnd, x, y)
        hit = _hit(hwnd, screen)
        if hit is None:
            raise refuse('창이 응답하지 않아 누르지 않았어요.')
        if hit != HTTRANSPARENT:
            break
        # A label or a group box lets the click through to what is under it.
        parent = user32.GetAncestor(hwnd, GA_PARENT)
        if not parent or hwnd == root:
            raise refuse('그 자리는 클릭을 받지 않아요.')
        _, inner = points_in(parent, x, y)
        child = user32.RealChildWindowFromPoint(parent, w.POINT(*inner))
        hwnd = child if child and child != hwnd else parent
    if hit != HTCLIENT:
        raise refuse('창 제목줄이나 테두리는 따로 쓰는 마우스로 누를 수 없어요.')
    kind = class_of(hwnd)
    if DEAF.match(kind):
        raise refuse('이 프로그램은 따로 쓰는 마우스의 클릭을 받지 않아요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.')
    return Aim(hwnd, kind, x, y, screen, client)


class _Pointer:
    """`.position` as Runner reads it: this node's own point, or None."""
    position = None


class NodeMouse:
    """The same names desktop.Input has, for one node."""
    buttons = win_input.Button

    def __init__(self, label='1', show=None):
        self.label = label
        self.show = show              # show((label, x, y, what)): where this mouse is, for the screen
        self.mouse = _Pointer()
        self.stop = None
        self.held, self.held_buttons = {}, set()       # never anything: nothing is really held
        self.field = None             # the window this node clicked last: its text and keys go there
        self.moved_on = False         # it pressed Tab: the field is the one with the focus now
        self.pressed = None           # a recorded press waiting for its release
        self.mods = set()
        self.last = None              # last click, for a double click
        self.shown_at = 0.
        self.settled = 0.             # when a posted Enter has surely been read

    def stopped(self):
        left = self.settled - time.monotonic()
        if left > 0:
            time.sleep(left)
        if self.stop is not None and self.stop.is_set():
            raise Halt()

    def tell(self, what):
        if self.show is not None and self.mouse.position:
            self.shown_at = time.monotonic()
            self.show((self.label, *self.mouse.position, what))

    def move_to(self, x, y):
        self.mouse.position = (int(x), int(y))
        if time.monotonic() - self.shown_at >= .05:
            self.tell('move')

    def release(self):
        """Nothing is ever held down: a press not yet sent is dropped."""
        self.pressed = None
        self.mods.clear()

    # -- sending -------------------------------------------------------------
    @staticmethod
    def post(hwnd, message, wparam, lparam):
        if not user32.PostMessageW(hwnd, message, wparam, lparam):
            raise InputBlocked(f'메시지 전달 실패 · Windows 오류 {ctypes.get_last_error()}')

    def click(self, at, button):
        down, up, double, flag = BUTTONS[button]
        now, where = time.monotonic(), _pack(*at.client)
        last = self.last
        again = (last is not None and last[:2] == (at.hwnd, button)
                 and max(abs(at.x - last[2]), abs(at.y - last[3])) <= SAME_PLACE
                 and (now - last[4]) * 1000 <= user32.GetDoubleClickTime()
                 and user32.GetClassLongPtrW(at.hwnd, -26) & CS_DBLCLKS)
        with _post_lock:
            self.stopped()
            self.post(at.hwnd, WM_MOUSEMOVE, 0, where)
            self.post(at.hwnd, double if again else down, flag, where)
            try:
                self.post(at.hwnd, up, flag & ~0xFFFF, where)
            except InputBlocked:
                time.sleep(.01)                       # never a button left down
                self.post(at.hwnd, up, flag & ~0xFFFF, where)
        self.last = None if again else (at.hwnd, button, at.x, at.y, now)
        self.field, self.moved_on = at.hwnd, False
        self.mouse.position = (at.x, at.y)
        self.tell('click')

    def wheel(self, at, dx, dy):
        for message, turn in ((WM_MOUSEWHEEL, dy), (WM_MOUSEHWHEEL, dx)):
            if turn:
                self.stopped()
                self.post(at.hwnd, message, (int(turn * win_input.WHEEL_DELTA) & 0xFFFF) << 16, _pack(*at.screen))
        self.mouse.position = (at.x, at.y)
        self.tell('scroll')

    # -- text and keys ---------------------------------------------------------
    def window_center(self):
        """Middle of the window its keys go to (the run scope), or None."""
        r = w.RECT()
        if not self.field or not user32.IsWindow(self.field):
            return None
        if not user32.GetWindowRect(user32.GetAncestor(self.field, GA_ROOT), ctypes.byref(r)):
            return None
        return (r.left + r.right) // 2, (r.top + r.bottom) // 2

    def focused(self):
        return focus_of(self.field)

    def follow_focus(self):
        """After its own Tab: the field is the one that got the focus."""
        end = time.monotonic() + FOCUS_WAIT
        while time.monotonic() < end:
            self.stopped()
            got = self.focused()
            if got and got != self.field and owner_of(got) == owner_of(self.field):
                self.field, self.moved_on = got, False
                return
            time.sleep(.01)
        raise refuse('Tab 뒤에 어느 칸인지 확인할 수 없어 입력하지 않았어요.')

    def key_target(self, *, text):
        """The field for text or a key, checked now; raises the reason."""
        if not self.field:
            raise refuse('이 노드가 먼저 클릭한 칸이 없어 입력할 곳을 알 수 없어요.')
        if not user32.IsWindow(self.field):
            raise refuse('클릭했던 칸이 닫혀 입력하지 않았어요.')
        if self.moved_on:
            self.follow_focus()
        root = user32.GetAncestor(self.field, GA_ROOT)
        if not user32.IsWindowVisible(self.field) or not user32.IsWindowEnabled(self.field) \
                or not user32.IsWindowEnabled(root):
            raise refuse('클릭했던 칸을 지금은 쓸 수 없어요.')
        if elevation.higher(root):
            raise ElevatedWindow('관리자 권한 창 · 노드마다 따로 쓰는 마우스')
        kind = class_of(self.field)
        field = bool(FIELDS.match(kind))
        if not field and (text or not CONTROLS.match(kind)):
            raise refuse('이 칸에는 글자나 키를 직접 보낼 수 없어요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.')
        if field and not kind.lower().startswith('scintilla') and user32.GetWindowLongPtrW(self.field, -16) & ES_READONLY:
            raise refuse('읽기 전용 칸이라 입력하지 않았어요.')
        return self.field

    def character(self, hwnd, character):
        if ord(character[0]) > 0x7F and not user32.IsWindowUnicode(hwnd):
            raise refuse('이 칸은 한글을 직접 받지 못해요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.')
        self.stopped()
        data = character.encode('utf-16le')
        for i in range(0, len(data), 2):
            self.post(hwnd, WM_CHAR, data[i] | data[i + 1] << 8, 1)

    def named(self, hwnd, name):
        field = FIELDS.match(class_of(hwnd))
        lines = field and user32.GetWindowLongPtrW(hwnd, -16) & ES_MULTILINE or class_of(hwnd).lower() == 'scintilla'
        if field and (name == 'backspace' or name == 'enter' and lines):
            self.stopped()
            self.post(hwnd, WM_CHAR, 8 if name == 'backspace' else 13, 1)      # the character itself: in order
            return
        vk, extended = win_input.KEYS[name]
        scan = win_input.user32.MapVirtualKeyW(vk, 0) << 16 | (1 << 24 if extended else 0)
        self.stopped()
        self.post(hwnd, WM_KEYDOWN, vk, 1 | scan)
        self.post(hwnd, WM_KEYUP, vk, ctypes.c_int32(0xC0000001 | scan).value)
        self.moved_on = name == 'tab'
        self.settled = time.monotonic() + KEY_SETTLE


@lru_cache(maxsize=8)
def _layout(hkl):
    return win_input.Layout(hkl)


def plan_key(names):
    """What a key or chord becomes: ('named', key), ('char', c), ('edit',
    message) or None when it cannot be sent without the real keyboard."""
    from desktop import Input
    names = [n if n.startswith('vk:') else Input.ALIASES.get(n, n) for n in names]
    names = [win_input.SPECIAL.get(int(n[3:]), n) if n.startswith('vk:') else n for n in names]
    names = [Input.ALIASES.get(n, n) for n in names]
    mods, keys = {n for n in names if n in MODIFIERS}, [n for n in names if n not in MODIFIERS]
    if len(keys) != 1:
        return None
    key = keys[0]
    if key.startswith('vk:'):
        try:
            key = _layout(win_input.foreground_layout()).char(int(key[3:]), ('shift' in mods, False, False)) or ''
        except (OSError, ValueError):
            key = ''
        if mods <= {'shift'}:
            return ('char', key) if key.isprintable() and key else None
    if not mods:
        if key in KEYS:
            return 'named', key
        return ('char', key) if len(key) == 1 and key.isprintable() else None
    if mods == {'shift'} and len(key) == 1 and key.isalpha():
        return 'char', key.upper()
    if mods == {'ctrl'} and key.lower() in EDITING:
        return 'edit', EDITING[key.lower()]
    return None


NO_KEY = '이 키 조합은 따로 쓰는 마우스로 보낼 수 없어요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.'
NO_DRAG = '키와 함께 녹화한 드래그는 실제 마우스가 필요해요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.'

NO_HOLD = '키를 누르고 있기는 실제 키보드가 필요해요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.'


def press_keys(runner, mouse, names):
    plan = plan_key(names)
    if plan is None:
        raise refuse(NO_KEY)
    what, value = plan
    hwnd = mouse.key_target(text=what != 'named')
    if what == 'named' and value == 'space' and FIELDS.match(class_of(hwnd)):
        what, value = 'char', ' '
    count(runner)
    if what == 'char':
        mouse.character(hwnd, value)
    elif what == 'named':
        mouse.named(hwnd, value)
    else:
        mouse.stopped()
        mouse.post(hwnd, *value)
    mouse.tell('key')


def check_path(events):
    """A recorded path is played whole or not at all: what cannot be sent is
    found before its first event."""
    at = down = None
    mods = set()
    for e in events:
        place = e.get('anchor') or {}
        if 'dx' in place:
            at = ('window', place['dx'], place['dy'])
        elif 'x' in e and 'y' in e:
            at = ('screen', e['x'], e['y'])
        if down is not None and (at[0] != down[0] or max(abs(at[1] - down[1]), abs(at[2] - down[2])) > SAME_PLACE):
            raise refuse(NO_DRAG)
        if e['type'] == 'mouse':
            if e['down']:
                if down is not None or at is None:
                    raise refuse(NO_DRAG if at else '녹화에 클릭 위치가 없어요.')
                down = at
            else:
                down = None
        elif e['type'] == 'key':
            if e.get('korean_mode'):
                raise refuse('녹화한 한글 입력은 따로 쓰는 마우스로 보낼 수 없어요. 글자 입력 단계를 쓰세요.')
            name = key_name(e)
            if name in MODIFIERS:
                (mods.add if e['down'] else mods.discard)(name)
            elif e['down'] and plan_key([*mods, name]) is None:
                raise refuse(NO_KEY)


def needs_real(events):
    """A recorded path that drags and presses no key: done with the real mouse, lent for as long as it takes
    (input_gate.RealMouse). Keys go to the window in front, which is the user's: such a path is still refused."""
    if any(e['type'] == 'key' for e in events):
        return False
    try:
        check_path(events)
    except DirectInputUnavailable as error:
        return str(error).endswith(NO_DRAG)
    return False


def cannot(s):
    """Why this step can never be done without the real mouse, or ''."""
    try:
        if s['kind'] == 'hold':
            return NO_HOLD
        if s['kind'] == 'key' and plan_key(s['key'].split('+')) is None:
            return NO_KEY
        if s['kind'] == 'record' and not needs_real(s['events']):
            check_path(s['events'])
    except DirectInputUnavailable as error:
        return str(error).split(' · ', 1)[-1]
    return ''


def first_impossible(steps):
    """(step id, reason) of the first step that is on and cannot be done, or None."""
    for s in steps:
        if not s.get('enabled', True):
            continue
        reason = cannot(s)
        if reason:
            return s['id'], reason
        for branch in ('children', 'otherwise'):
            found = first_impossible(s.get(branch) or ())
            if found is not None:
                return found
    return None


def key_name(e):
    """The name of a recorded key ('ctrl' for either side; 'vk:N' for a letter)."""
    from desktop import Input
    name = f'vk:{e["vk"]}' if 'vk' in e else e['key']
    if name.startswith('vk:'):
        name = win_input.SPECIAL.get(int(name[3:]), name)
    return Input.ALIASES.get(name, name)


def count(runner):
    runner.sent_inputs = getattr(runner, 'sent_inputs', 0) + 1


def window_of(runner, kind, args):
    """The program window an input goes to (its lane), or None."""
    if kind in ('click', 'configured_click', 'drag'):
        return window_at(*args[:2])
    if kind == 'event' and args[0]['type'] != 'key':
        e = args[0]
        if e.get('anchor'):
            from screen_ui import find_window
            return owner_of(find_window(e['anchor']))
        return window_at(e['x'], e['y']) if 'x' in e and 'y' in e else None
    mouse = runner.input
    if kind == 'scroll' and mouse.mouse.position:
        return window_at(*mouse.mouse.position)
    return owner_of(mouse.field) if mouse.field and user32.IsWindow(mouse.field) else None


def send_direct(runner, kind, args, revalidate=None):
    """One input of a node with its own mouse (Runner._send_input). It is
    counted as sent only once its target passed every check."""
    mouse = runner.input
    mouse.stop = runner.cancel
    if kind in ('click', 'configured_click'):
        x, y = args[:2]
        button, clicks, interval = args[2:5] if kind == 'configured_click' else ('left', 1, 0)
        runner.atomic = getattr(runner, 'atomic', 0) + 1
        try:
            for i in range(clicks):
                if i:
                    runner.sleep(runner.paced(interval))
                    runner.check()
                    if revalidate is not None:
                        x, y = revalidate()
                while runner.wait_for_pointer_target(x, y) and revalidate is not None:
                    x, y = revalidate()
                runner.check(False)
                runner.guard_scope('click', (x, y))
                at = aim(x, y)
                if not i:
                    count(runner)
                mouse.click(at, button)
        finally:
            runner.atomic -= 1
    elif kind == 'text':
        hwnd = mouse.key_target(text=True)
        count(runner)
        for character in args[0]:
            runner.check(False)
            hwnd = mouse.key_target(text=True)       # after a pause it may be gone
            runner.guard_focus(kind)
            if character in '\r\n\t':
                mouse.named(hwnd, 'tab' if character == '\t' else 'enter')
            else:
                mouse.character(hwnd, character)
        mouse.tell('text')
    elif kind == 'key':
        press_keys(runner, mouse, args[0].split('+'))
    elif kind == 'scroll':
        turn_wheel(runner, mouse, mouse.mouse.position, 0, args[0])
    elif kind == 'event':
        send_event(runner, mouse, args[0])
    else:
        raise refuse(NO_DRAG if kind == 'drag' else NO_HOLD)


def turn_wheel(runner, mouse, point, dx, dy):
    if not point:
        raise refuse('이 노드의 마우스가 아직 창 위에 없어 스크롤할 곳을 알 수 없어요.')
    runner.wait_for_pointer_target(*point)
    runner.guard_point('scroll', *point)
    at = aim(*point)
    count(runner)
    steps = [(0, n) for n in win_input.notches(dy)] + [(n, 0) for n in win_input.notches(dx)]
    for index, step in enumerate(steps):
        if index:
            time.sleep(win_input.NOTCH_GAP)
            paused = runner.paused_time
            runner.check(False)
            if runner.paused_time != paused:         # another window may be there now
                runner.wait_for_pointer_target(*point)
                now = aim(*point)
                if now.hwnd != at.hwnd:
                    raise refuse('스크롤하던 창이 바뀌어 남은 스크롤을 보내지 않았어요.')
                at = now
            runner.guard_point('scroll', *point)
        mouse.wheel(at, *step)


def send_event(runner, mouse, e):
    """One event of a recorded path. A press waits for its release and then
    goes out as one click; the path itself was checked first (check_path)."""
    if e['type'] == 'key':
        name = key_name(e)
        if name in MODIFIERS:
            (mouse.mods.add if e['down'] else mouse.mods.discard)(name)
        elif e['down']:
            press_keys(runner, mouse, [*mouse.mods, name])
        return
    acts = e['type'] == 'scroll' or e['type'] == 'mouse'
    guard = runner.wait_for_pointer_target if acts else None
    if e.get('anchor'):
        from screen_ui import resolve
        point = resolve(e['anchor'], acts, wait_if_covered=guard)
        runner.guard_scope('click', point)
    elif 'x' in e and 'y' in e:
        point = (e['x'], e['y'])
        if guard is not None:
            guard(*point)
    else:
        point = mouse.mouse.position
    if point:
        mouse.move_to(*point)
    if e['type'] == 'scroll':
        turn_wheel(runner, mouse, point, e.get('dx', 0), e['dy'])
    elif e['type'] == 'mouse' and e['down']:
        at = aim(*point)
        mouse.pressed = (at, e['button'], time.monotonic(), runner.paused_time)
    elif e['type'] == 'mouse' and mouse.pressed is not None:
        (at, button, since, paused), mouse.pressed = mouse.pressed, None
        now = aim(*point)
        if now.hwnd != at.hwnd or max(abs(now.x - at.x), abs(now.y - at.y)) > SAME_PLACE:
            raise refuse(NO_DRAG)
        if time.monotonic() - since - (runner.paused_time - paused) > LONG_PRESS:
            raise refuse('길게 누르기는 실제 마우스가 필요해요. 클릭하는 마우스를 ‘내 마우스로’ 바꿔 실행하세요.')
        count(runner)
        mouse.click(now, button)
