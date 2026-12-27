"""Keys wait for the window that was just clicked (12-24, long flows).

A click brings its window to the front a little later (1-5 ms, sometimes 28 ms
here) and for a moment Windows names no front window at all. Keys sent at once
got lost (half of them when windows took turns) or stopped the run as 'outside
the run scope'."""
import ctypes
import os
import time
from ctypes import wintypes as w

WAIT = .3                    # s: longer than any change of windows seen
STEP = .002
NEVER_IN_FRONT = 0x08000000  # WS_EX_NOACTIVATE: an on-screen keyboard, a tool bar
user32 = ctypes.WinDLL('user32')
user32.GetForegroundWindow.restype = w.HWND
user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [w.POINT], w.HWND
user32.GetAncestor.argtypes, user32.GetAncestor.restype = [w.HWND, w.UINT], w.HWND
user32.IsWindowVisible.argtypes = user32.SetForegroundWindow.argtypes = [w.HWND]
user32.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]


def program(hwnd):
    """The window a dialog or a part of a window belongs to."""
    return user32.GetAncestor(hwnd, 3) or user32.GetAncestor(hwnd, 2) or hwnd


def clicked(x, y):
    """The window a click at this point is for, read before the click; None:
    it does not come to the front."""
    hwnd = user32.WindowFromPoint(w.POINT(int(x), int(y)))
    if not hwnd or user32.GetWindowLongW(user32.GetAncestor(hwnd, 2) or hwnd, -20) & NEVER_IN_FRONT:
        return None
    return hwnd


def settled(hwnd):
    """The clicked window is in front, or is gone; None: any window is."""
    front = user32.GetForegroundWindow()
    if not front:
        return False
    return hwnd is None or program(front) == program(hwnd) or not user32.IsWindowVisible(hwnd)


def wait(hwnd, check, limit=WAIT):
    """Until settled, at most limit seconds; what is in front then is judged
    by the checks after it. check: stops or pauses the run."""
    until = time.monotonic() + limit
    while not settled(hwnd):
        if time.monotonic() >= until:
            return False
        time.sleep(STEP)
        check()
    return True


def now():
    return user32.GetForegroundWindow()


def give_back(hwnd, due, limit=.1):
    """12-27: the window the user wrote in is in front again after a node borrowed the mouse: the press had
    brought its own window there, and the user's next key went to it. due: (the pressed window, when). What
    came up by itself meanwhile (a question of the program) stays."""
    pressed = due and due[0]
    if not hwnd or not pressed or program(hwnd) == program(pressed) or not user32.IsWindowVisible(hwnd):
        return False
    until = time.monotonic() + limit
    while now() in (hwnd, None) and time.monotonic() < until:
        time.sleep(STEP)
    front = now()
    return bool(front and front != hwnd and program(front) == program(pressed) and user32.SetForegroundWindow(hwnd))


# -- the window the user wrote in before the program came to the front (12-27) ---------------------------------------
# 'Run' is pressed in the program's own window, so that window is in front then: with '실행해도 창 그대로' every key
# went into the program itself and the run ended as '완료'. The same after 일시정지 and 계속 were pressed there.
SHELL = ('Shell_TrayWnd', 'Shell_SecondaryTrayWnd', 'Progman', 'WorkerW', 'XamlExplorerHostIslandWindow', 'ForegroundStaging',
         'MultitaskingViewFrame', 'TopLevelWindowForOverflowXamlIsland', 'NotifyIconOverflowWindow')      # the task bar and what belongs to it
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.IsIconic.argtypes = [w.HWND]
last = None                 # the window that was in front before the program's own
watched = False             # the program looks (app.poll); without it nothing here acts


def own(hwnd):
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def look():
    """Many times a second while the program is open: which window is in front."""
    global last, watched
    watched = True
    front = now()
    if front and front != last and not own(front):
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(front, name, 64)
        if name.value not in SHELL:
            last = front


def before_program():
    """That window, if it can still take keys."""
    return last if last and user32.IsWindowVisible(last) and not user32.IsIconic(last) else None


def hand_back():
    """The user's window in front instead of the program's; True when the program is not in front (any more)."""
    front = now()
    if not watched or not front or not own(front):
        return True
    to = before_program()
    if to is None:
        return False
    user32.SetForegroundWindow(to)
    until = time.monotonic() + WAIT
    while (front := now()) is None or own(front):
        if time.monotonic() >= until:
            return False
        time.sleep(STEP)
    return True
