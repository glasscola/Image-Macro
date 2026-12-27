"""Keyboard and mouse through the Win32 API only (ctypes), in place of pynput
(LGPL-3.0) so the paid build carries no LGPL code (2026-12-22).

Kept identical to what pynput did, because saved projects hold its key names:
- key names (Key enum order, so the same name wins for a shared vk)
- extended-key flags, VkKeyScan for characters, UNICODE input when a
  character needs Shift or has no key
- characters seen by the keyboard hook come from the active layout with the
  Shift/Ctrl/Alt state (Ctrl+A gives chr(1), as before)
- wheel steps of 120, x1/x2 buttons, injected events passed on.
"""
import collections
import ctypes
import enum
import itertools
import threading
from ctypes import wintypes as w

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', w.LONG), ('dy', w.LONG), ('mouseData', w.DWORD), ('dwFlags', w.DWORD),
                ('time', w.DWORD), ('dwExtraInfo', ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', w.WORD), ('wScan', w.WORD), ('dwFlags', w.DWORD), ('time', w.DWORD),
                ('dwExtraInfo', ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [('uMsg', w.DWORD), ('wParamL', w.WORD), ('wParamH', w.WORD)]


class _U(ctypes.Union):
    _fields_ = [('mi', MOUSEINPUT), ('ki', KEYBDINPUT), ('hi', HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', w.DWORD), ('u', _U)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
WHEEL_DELTA = 120

user32.SendInput.argtypes = (w.UINT, ctypes.c_void_p, ctypes.c_int)
user32.SendInput.restype = w.UINT
user32.MapVirtualKeyW.argtypes = (w.UINT, w.UINT)
user32.MapVirtualKeyW.restype = w.UINT
user32.MapVirtualKeyExW.argtypes = (w.UINT, w.UINT, w.HKL)
user32.MapVirtualKeyExW.restype = w.UINT
user32.VkKeyScanW.argtypes = (w.WCHAR,)
user32.VkKeyScanW.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetKeyboardLayout.argtypes = (w.DWORD,)
user32.GetKeyboardLayout.restype = w.HKL
user32.ToUnicodeEx.argtypes = (w.UINT, w.UINT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, w.UINT, w.HKL)
user32.GetWindowThreadProcessId.argtypes = (w.HWND, ctypes.c_void_p)
user32.GetWindowThreadProcessId.restype = w.DWORD
user32.GetForegroundWindow.restype = w.HWND
user32.GetCursorPos.argtypes = (ctypes.POINTER(w.POINT),)
user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)


def send(*items):
    arr = (INPUT * len(items))(*items)
    return user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))


# ----- mouse ----------------------------------------------------------------
class Button(enum.Enum):
    """(up flag, down flag, mouseData) as pynput.mouse.Button."""
    unknown = None
    left = (0x0004, 0x0002, 0)
    middle = (0x0040, 0x0020, 0)
    right = (0x0010, 0x0008, 0)
    x1 = (0x0100, 0x0080, 1)
    x2 = (0x0100, 0x0080, 2)


class Mouse:
    @property
    def position(self):
        p = w.POINT()
        return (p.x, p.y) if user32.GetCursorPos(ctypes.byref(p)) else None

    @position.setter
    def position(self, pos):
        user32.SetCursorPos(int(pos[0]), int(pos[1]))

    def scroll(self, dx, dy):
        if dy:
            send(INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, ctypes.c_uint32(int(dy * WHEEL_DELTA)).value,
                                                     MOUSEEVENTF_WHEEL, 0, 0))))
        if dx:
            send(INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, ctypes.c_uint32(int(dx * WHEEL_DELTA)).value,
                                                     MOUSEEVENTF_HWHEEL, 0, 0))))


NOTCH_GAP = .005


def notches(turn):
    """A turn of the wheel as the wheel itself tells it, one notch after
    another (12-24: 30 notches in one message moved a web page by 723 of
    3,000 pixels, 10 by as many; browsers limit what one message moves)."""
    one = 1 if turn > 0 else -1
    whole = int(abs(turn))
    return [one] * whole + ([turn - one * whole] if abs(turn) > whole else [])


# ----- keyboard -------------------------------------------------------------
_EXT = True
# name: (vk, extended) in pynput's Key order (see SPECIAL for shared vks).
KEYS = dict(
    alt=(0x12, False), alt_l=(0xA4, False), alt_r=(0xA5, _EXT), alt_gr=(0xA5, False), backspace=(0x08, False),
    caps_lock=(0x14, False), cmd=(0x5B, False), cmd_l=(0x5B, False), cmd_r=(0x5C, False), ctrl=(0x11, False),
    ctrl_l=(0xA2, False), ctrl_r=(0xA3, _EXT), delete=(0x2E, _EXT), down=(0x28, _EXT), end=(0x23, _EXT),
    enter=(0x0D, False), esc=(0x1B, False),
    **{f'f{i}': (0x6F + i, False) for i in range(1, 25)},
    home=(0x24, _EXT), left=(0x25, _EXT), page_down=(0x22, _EXT), page_up=(0x21, _EXT), right=(0x27, _EXT),
    shift=(0xA0, False), shift_l=(0xA0, False), shift_r=(0xA1, False), space=(0x20, False), tab=(0x09, False),
    up=(0x26, _EXT),
    media_play_pause=(0xB3, _EXT), media_stop=(0xB2, _EXT), media_volume_mute=(0xAD, _EXT),
    media_volume_down=(0xAE, _EXT), media_volume_up=(0xAF, _EXT), media_previous=(0xB1, _EXT),
    media_next=(0xB0, _EXT), insert=(0x2D, _EXT), menu=(0x5D, False), num_lock=(0x90, _EXT),
    pause=(0x13, False), print_screen=(0x2C, _EXT), scroll_lock=(0x91, False))
SPECIAL = {}
for _name, _value in KEYS.items():
    # As in pynput's Key enum: an identical value is an alias (the first name
    # stays); a different value for the same vk replaces it.
    if _value[0] not in SPECIAL or KEYS[SPECIAL[_value[0]]] != _value:
        SPECIAL[_value[0]] = _name


def _key_input(vk, scan, flags):
    return INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))


def key_inputs(key, down):
    """INPUT records for one key: a name from KEYS, 'vk:N' or one character."""
    up = 0 if down else KEYEVENTF_KEYUP
    if isinstance(key, str) and key.startswith('vk:'):
        vk = int(key[3:])
        return [_key_input(vk, user32.MapVirtualKeyW(vk, 0), up)]
    if key in KEYS:
        vk, ext = KEYS[key]
        return [_key_input(vk, user32.MapVirtualKeyW(vk, 0), up | (KEYEVENTF_EXTENDEDKEY if ext else 0))]
    if not isinstance(key, str) or len(key) != 1:
        raise ValueError(f'알 수 없는 키: {key!r}')
    if ord(key) > 0xFFFF:
        data = key.encode('utf-16le')
        return [_key_input(0, data[i] | data[i + 1] << 8, KEYEVENTF_UNICODE | up) for i in range(0, len(data), 2)]
    res = user32.VkKeyScanW(key) & 0xFFFF
    if res != 0xFFFF and (res >> 8) & 0xFF == 0:
        vk = res & 0xFF
        return [_key_input(vk, user32.MapVirtualKeyW(vk, 0), up)]
    return [_key_input(0, ord(key), KEYEVENTF_UNICODE | up)]


def letters_change():
    """A small letter's key would come out as something else now: Caps Lock
    is on ('one' came as 'ONE', 12-24) or the field is in Hangul mode."""
    from keyboard_ime import letters_become_korean
    return bool(user32.GetKeyState(0x14) & 1) or letters_become_korean()


class Keyboard:
    CONTROL = {'\n': 'enter', '\r': 'enter', '\t': 'tab'}

    def press(self, key):
        send(*key_inputs(key, True))

    def release(self, key):
        send(*key_inputs(key, False))

    def type(self, text):
        for ch in text:
            k = self.CONTROL.get(ch, ch)
            if 'a' <= ch <= 'z' and letters_change():
                send(_key_input(0, ord(k), KEYEVENTF_UNICODE))
                send(_key_input(0, ord(k), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
                continue
            self.press(k)
            self.release(k)


# ----- low-level hooks ----------------------------------------------------------
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, w.WPARAM, w.LPARAM)
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, w.HINSTANCE, w.DWORD)
user32.SetWindowsHookExW.restype = w.HHOOK
user32.CallNextHookEx.argtypes = (w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (w.HHOOK,)
user32.GetMessageW.argtypes = (ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
user32.PostThreadMessageW.argtypes = (w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
kernel32.GetModuleHandleW.argtypes = (w.LPCWSTR,)
kernel32.GetModuleHandleW.restype = w.HMODULE
WM_QUIT = 0x0012
WM_HOOK_EVENT = 0x8000 + 0x31   # WM_APP + n: events copied in the hook, handled after it


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', w.DWORD), ('scanCode', w.DWORD), ('flags', w.DWORD), ('time', w.DWORD),
                ('dwExtraInfo', ULONG_PTR)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', w.POINT), ('mouseData', w.DWORD), ('flags', w.DWORD), ('time', w.DWORD),
                ('dwExtraInfo', ULONG_PTR)]


class _Hook:
    """One WH_*_LL hook on its own thread with a message loop.

    The hook procedure only copies the event (capture) and posts a message to
    its own thread; the callbacks run after it returns (dispatch). A slow
    callback (the recorder asks windows for their titles) then never holds up
    the whole system's input, and Windows does not drop the hook for being
    slow (LowLevelHooksTimeout). Review T53, 12-22."""
    KIND = None

    def __init__(self):
        self._thread = None
        self._tid = None
        self._ready = threading.Event()
        self._pending = collections.deque()
        self.error = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name=type(self).__name__, daemon=True)
        self._thread.start()
        if not self._ready.wait(5):
            self.error = self.error or '입력 감시 시작 시간 초과'
        if self.error:
            self.stop()
            raise OSError(self.error)

    def prepare(self):
        pass

    def capture(self, wparam, lparam):
        raise NotImplementedError

    def dispatch(self, event):
        raise NotImplementedError

    def _run(self):
        self._tid = kernel32.GetCurrentThreadId()
        try:
            self.prepare()
        except Exception:
            pass

        def proc(code, wparam, lparam):
            if code == 0:
                try:
                    self._pending.append(self.capture(wparam, lparam))
                    user32.PostThreadMessageW(self._tid, WM_HOOK_EVENT, 0, 0)
                except Exception:
                    pass  # a failing copy must never block the system's input
            return user32.CallNextHookEx(None, code, wparam, lparam)
        self._proc = HOOKPROC(proc)
        hook = user32.SetWindowsHookExW(self.KIND, self._proc, kernel32.GetModuleHandleW(None), 0)
        if not hook:
            self.error = f'입력 감시 시작 실패 · Windows 오류 {ctypes.get_last_error()}'
            self._ready.set()
            return
        self._ready.set()
        msg = w.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                while self._pending:
                    try:
                        self.dispatch(self._pending.popleft())
                    except Exception:
                        pass
        finally:
            user32.UnhookWindowsHookEx(hook)

    def stop(self):
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(2)

    def join(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout)


class KeyEvent:
    """What a keyboard callback receives: name (a KEYS name) or char, and vk.
    repeat: the key was already down (auto-repeat), read in the hook before
    the system's key state took this event in."""
    __slots__ = ('name', 'char', 'vk', 'injected', 'repeat')

    def __init__(self, name=None, char=None, vk=None, injected=False, repeat=False):
        self.name, self.char, self.vk, self.injected, self.repeat = name, char, vk, injected, repeat

    def __repr__(self):
        return f'KeyEvent({self.name or self.char!r}, vk={self.vk})'


def foreground_layout():
    return user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None))


class Layout:
    """Characters of one keyboard layout for each Shift/Ctrl/Alt state, by
    vk (as pynput: the number pad gives '1', not VK_END's scan code), made
    once per layout outside the hook procedure. ToUnicodeEx flag 4 leaves the
    kernel's key state (dead keys) as it is."""

    def __init__(self, hkl=None):
        self.hkl = foreground_layout() if hkl is None else hkl
        state = (ctypes.c_ubyte * 256)()
        out = (w.WCHAR * 5)()
        scans = [user32.MapVirtualKeyExW(vk, 0, self.hkl) for vk in range(256)]
        self.table = {}
        for shift, ctrl, alt in itertools.product((False, True), repeat=3):
            state[0x10] = 0x80 if shift else 0
            state[0x11] = 0x80 if ctrl else 0
            state[0x12] = 0x80 if alt else 0
            row = [None] * 256
            for vk, scan in enumerate(scans):
                if not scan:
                    continue
                n = user32.ToUnicodeEx(vk, scan, ctypes.byref(state), ctypes.byref(out), len(out), 4, self.hkl)
                if n != 0:
                    row[vk] = out[0]
                    if n < 0:  # dead key: clear it again
                        user32.ToUnicodeEx(vk, scan, ctypes.byref(state), ctypes.byref(out), len(out), 4, self.hkl)
            self.table[(shift, ctrl, alt)] = row

    def char(self, vk, mods=None):
        if mods is None:
            mods = tuple(bool(user32.GetAsyncKeyState(k) & 0x8000) for k in (0x10, 0x11, 0x12))
        return self.table[mods][vk] if 0 <= vk < 256 else None


class KeyboardListener(_Hook):
    KIND = 13  # WH_KEYBOARD_LL
    DOWN, UP = (0x0100, 0x0104), (0x0101, 0x0105)

    def __init__(self, on_press=None, on_release=None):
        super().__init__()
        self.on_press, self.on_release = on_press, on_release
        self.layouts = {}

    def prepare(self):
        self.layout_of(foreground_layout())

    def layout_of(self, hkl):
        """The table of the layout the foreground window types with now
        (it changes with Win+Space or per window): made once per layout."""
        if hkl not in self.layouts:
            self.layouts[hkl] = Layout(hkl)
        return self.layouts[hkl]

    def capture(self, wparam, lparam):
        d = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        # The system's key state does not have this event yet: a key already
        # down is an auto-repeat (also when its key-up was never seen, e.g.
        # released in an administrator's window).
        mods = tuple(bool(user32.GetAsyncKeyState(k) & 0x8000) for k in (0x10, 0x11, 0x12))
        return (wparam, d.vkCode, d.scanCode, d.flags, mods, bool(user32.GetAsyncKeyState(d.vkCode) & 0x8000))

    def dispatch(self, event):
        wparam, vk, scan, flags, mods, repeat = event
        injected = bool(flags & 0x12)
        if vk == 0xE7:  # VK_PACKET: a typed unicode character
            key = KeyEvent(char=chr(scan), injected=injected)
        elif vk in SPECIAL:
            key = KeyEvent(name=SPECIAL[vk], vk=vk, injected=injected, repeat=repeat)
        else:
            try:
                ch = self.layout_of(foreground_layout()).char(vk, mods)
            except Exception:
                ch = None
            key = KeyEvent(char=ch, vk=vk, injected=injected, repeat=repeat)
        if wparam in self.DOWN and self.on_press:
            self.on_press(key)
        elif wparam in self.UP and self.on_release:
            self.on_release(key)


class MouseListener(_Hook):
    KIND = 14  # WH_MOUSE_LL
    CLICKS = {0x0201: (Button.left, True), 0x0202: (Button.left, False), 0x0207: (Button.middle, True),
              0x0208: (Button.middle, False), 0x0204: (Button.right, True), 0x0205: (Button.right, False)}
    X = {0x020B: True, 0x020C: False}

    def __init__(self, on_click=None, on_move=None, on_scroll=None):
        super().__init__()
        self.on_click, self.on_move, self.on_scroll = on_click, on_move, on_scroll

    def capture(self, msg, lparam):
        d = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        return msg, d.pt.x, d.pt.y, d.mouseData

    def dispatch(self, event):
        msg, x, y, data = event
        if msg == 0x0200:
            if self.on_move: self.on_move(x, y)
        elif msg in self.CLICKS:
            if self.on_click: self.on_click(x, y, *self.CLICKS[msg])
        elif msg in self.X:
            b = {1: Button.x1, 2: Button.x2}.get(data >> 16)
            if b is not None and self.on_click: self.on_click(x, y, b, self.X[msg])
        elif msg in (0x020A, 0x020E):
            step = ctypes.c_short(data >> 16).value // WHEEL_DELTA
            if self.on_scroll:
                self.on_scroll(x, y, step if msg == 0x020E else 0, step if msg == 0x020A else 0)


class HotKeys:
    """Global single-key shortcuts ({'f9': callback}) that fire when the key
    goes down, as pynput GlobalHotKeys('<f9>') did: only the shortcut's own
    keys count, so Shift+F10 still stops a run. Auto-repeat does not fire
    again; whether the key was already down is read from the system's key
    state in the hook, so a key-up the hook never saw (released in an
    administrator's window, the lock screen) cannot leave it 'held' for good
    (review T53, 12-22). The key still reaches other programs (nothing is
    swallowed). Injected input is ignored, as pynput did: a macro's own
    F7/F10 must not end a recording or stop a run."""

    def __init__(self, mapping):
        self.by_vk = {KEYS[name][0]: cb for name, cb in mapping.items()}
        self.listener = KeyboardListener(self._press, self._release)

    def _press(self, key):
        if getattr(key, 'injected', False) or getattr(key, 'repeat', False):
            return
        callback = self.by_vk.get(key.vk)
        if callback is not None:
            callback()

    def _release(self, key):
        pass

    def start(self):
        self.listener.start()

    def stop(self):
        self.listener.stop()
