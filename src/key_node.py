"""A node that begins by keyboard (12-24): no picture, one window, its keys.

It is a repeat on the outside of a work of nodes with 'keys_to': the place the
user clicked once, that is the window its keys are for and the field in it
(screen_ui.attach). Without it, or once that window is closed, not one key is
sent and only this node ends.

With the real mouse and keyboard ('자동') a round is sent as one bundle, one
node at a time, and before every key the window has to be the front one; it is
brought there, and the field is clicked at the start and when another node
worked in between. With a mouse of its own ('수동') the field is clicked with
that one and the keys are posted to it; the user's keyboard stays free.

A keyboard macro that uses the mouse too ('with_mouse', 12-27) is a node as
well. A round of it is one bundle and follows the rules of the steps inside an
image node: no key goes out before a click of its own has found its place, nor
after another node worked in between. One that begins with a key has a window
to be chosen, clicked once before each round."""
import ctypes
import time
from ctypes import wintypes as w

import front_window
from automation_errors import CaptureError, Halt, InputBlocked, OutOfScope, PointerMoved, SafetyStop, TargetUnavailable

INSIDE = ('key', 'hold', 'text', 'delay', 'record')
MOUSE = ('point', 'drag', 'scroll', 'loop', 'break', 'continue', 'stop', 'value_set', 'value_if')     # and what else a macro with the mouse can hold
ELSEWHERE = {'area': '화면 변화 조건', 'snap': '화면 저장', 'break': '반복 끝내기', 'continue': '다음 반복으로'}     # told by their own name
GAP = (.1, 3600.)            # s between two rounds
GAP_SET = 1.
AGAIN = .5                   # s before a covered window is looked at again
FRONT = .3                   # s for a window to come to the front
# What ends the whole run, as for every node (watch_board.GLOBAL_FAILURES)
# but a window that is not there: that is this node's own.
ENDS_ALL = (Halt, OutOfScope, InputBlocked, CaptureError, MemoryError, SafetyStop, PointerMoved)
PLACE = ('handle', 'pid', 'dx', 'dy')

user32 = ctypes.WinDLL('user32')
user32.GetForegroundWindow.restype = w.HWND
for _name in ('IsWindow', 'IsWindowVisible', 'IsIconic', 'SetForegroundWindow'):
    getattr(user32, _name).argtypes = [w.HWND]
user32.FindWindowExW.argtypes, user32.FindWindowExW.restype = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR], w.HWND
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]


class WindowGone(TimeoutError):
    """The window its keys are for is closed or cannot be told for sure. (A
    TimeoutError is an ordinary failure whose own words the user sees.)"""


class WindowCovered(TimeoutError):
    """It is there but cannot get the keys now: another one is over it."""


def is_node(step):
    return step.get('kind') == 'loop' and 'keys_to' in step


def only_keys(step):
    return is_node(step) and not step.get('with_mouse')


def uses_mouse(step):
    """'with_mouse' also stands for a repeat among the keys: called '키와 마우스' without any mouse in it (12-27)."""
    def presses(s):
        return s['kind'] in ('click', 'point', 'drag', 'scroll') or any('x' in e for e in s.get('events') or ()) or any(
            presses(q) for q in s['children'] + s['otherwise'])
    return not only_keys(step) and any(presses(s) for s in step['children'])


def begins(steps):
    """What the first input goes to: True its own place, False wherever the keys go now, None there is none."""
    for s in steps:
        if not s['enabled']:
            continue
        kind, first = s['kind'], None
        if kind in ('point', 'drag'):
            return True
        if kind == 'record':
            e = next((e for e in s.get('events') or () if e.get('type') != 'move'), None)
            if e is not None:
                return e.get('type') == 'mouse' and bool(e.get('down')) and 'x' in e and 'y' in e
        elif kind == 'loop':
            first = begins(s['children'])
        elif kind not in ('delay', 'value_set'):
            return False
        if first is not None:
            return first
    return None


def needs_window(step):
    return only_keys(step) or begins(step['children']) is False


def strange(steps, looped=False):
    """The first step a macro with the mouse cannot hold as a node, or None: a picture, or a way out of no repeat."""
    for s in steps:
        if s['kind'] not in INSIDE + MOUSE or s['kind'] in ('break', 'continue') and not looped \
                or s['kind'] == 'loop' and (is_node(s) or s.get('watch') or s.get('end') in ('appear', 'disappear', 'combo')):
            return s
        inner = strange([*s['children'], *s['otherwise']], looped or s['kind'] == 'loop')
        if inner is not None:
            return inner
    return None


def nodes(steps):
    return [s for s in steps if s['enabled'] and is_node(s)]


def fits(step):
    """Only keys, text and waits: nothing that goes to a place on the screen."""
    if step['kind'] not in INSIDE or step.get('children') or step.get('otherwise'):
        return False
    return step['kind'] != 'record' or all(e.get('type') == 'key' and not e.get('target') for e in step.get('events') or ())


def wrong(step):
    """What is not right about this node, or ''. Not having a window yet is no
    mistake while it is being made (missing)."""
    if step['kind'] != 'loop' or step.get('otherwise') or step.get('end', 'count') not in ('count', 'forever') or step.get('watch'):
        return '키보드 노드 설정 오류'
    if type(step.get('with_mouse', False)) is not bool:
        return '키보드 노드 설정 오류'
    if step.get('with_mouse'):
        odd = strange(step['children'])
        if odd is not None:
            if odd['kind'] in ELSEWHERE:
                return f'‘{ELSEWHERE[odd["kind"]]}’ 단계는 노드에 넣을 수 없어요.'
            return '이미지로 시작하지 않는 노드에는 이미지를 넣을 수 없어요. 이미지를 맨 앞으로 옮겨 주세요.'
    elif not all(fits(s) for s in step['children']):
        return '키보드 노드에는 키, 글자, 기다리기만 넣을 수 있어요.'
    gap = step.get('keys_gap', GAP_SET)
    if type(gap) not in (int, float) or not GAP[0] <= gap <= GAP[1]:
        return '반복 간격은 0.1~3,600초예요.'
    to = step['keys_to']
    if to is not None and not (isinstance(to, dict) and all(type(to.get(k)) is int for k in PLACE)
                               and all(isinstance(to.get(k), str) and to[k] for k in ('title', 'kind'))):
        return '키를 받을 창 설정 오류'
    return ''


def missing(step):
    return '' if step['keys_to'] or not needs_window(step) else '키를 받을 창을 골라 주세요.'


def window_of(target):
    """The one window meant by a stored place; WindowGone when it is closed or
    several could be meant."""
    from screen_ui import find_window
    try:
        hwnd = find_window(target)
    except TargetUnavailable:
        raise WindowGone(f'키를 받을 창이 열려 있지 않아요 · {target["title"]}') from None
    except RuntimeError as error:
        raise WindowGone(str(error)) from None
    if hwnd != target['handle']:            # opened anew: by its title, which two windows can have
        found, after = 0, None
        while found < 2 and (after := user32.FindWindowExW(None, after, target['kind'], target['title'])):
            found += bool(user32.IsWindowVisible(after))
        if found > 1:
            raise WindowGone(f'같은 이름의 창이 여러 개라 키를 보내지 않았어요. 창을 다시 골라 주세요 · {target["title"]}')
    return hwnd


def bring_front(hwnd, check):
    """True once it is the front window itself (not a dialog over it)."""
    if user32.GetForegroundWindow() == hwnd:
        return True
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    until = time.monotonic() + FRONT
    while user32.GetForegroundWindow() != hwnd:
        if time.monotonic() >= until:
            return False
        check(False)
        time.sleep(front_window.STEP)
    return True


class KeyNode:
    """Mixed into a node's own run state (watch_board.KeyRun)."""
    window = place = None         # the window's handle, and the place in it
    mark = focus = None           # inputs sent in the whole run after its last one; the control that had the keys then
    aimed = False                 # its field was clicked in this run
    mouse = False                 # its macro uses the mouse: the rules of an image node's steps

    def act_keys(self, step):
        """The whole life of the node, on a thread of its own."""
        rounds = step['count'] if step.get('end', 'count') == 'count' else None
        done = 0
        self.own_step = step['id']
        self.window = self.mark = self.focus = None
        self.aimed = False
        self.mouse, window = not only_keys(step), needs_window(step)
        try:
            self.sleep(self.paced(step.get('before', 0)))
            while rounds is None or done < rounds:
                if done:
                    self.sleep(self.paced(step.get('keys_gap', GAP_SET)))
                self.check(False)
                if window:
                    self.find(step)
                    self.enter_field()
                try:
                    with self.input_bundle():
                        if self.mouse:             # whoever had the keys last, it was not this round
                            self.disturbed, self.aimed = True, False
                        if self.output is None and window:
                            self.aim()             # nothing of this round is sent yet: a covered window is waited for
                        covered = None
                        self.emit('iteration', (step['id'], done + 1, rounds or 0))
                        self.execute(step['children'])
                except WindowCovered as error:
                    covered = error
                if covered is not None:
                    self.report_wait(step['id'], 0, 'target_unavailable', str(covered))
                    self.sleep(AGAIN)
                    covered = None
                    continue
                done += 1
        except ENDS_ALL:
            raise
        except Exception as error:
            from error_report import report
            text = report('키보드 노드', error)
            self.emit('log', f'{step["name"]} · 이 노드만 멈춤 · {text}')
            self.emit('step_error', (step['id'], f'이 노드만 멈췄어요 · {error}'))
            return False
        self.emit('step_done', step['id'])
        return True

    def find(self, step):
        """Its window, the same one for the whole run."""
        if self.output is not None:
            return
        if self.window is None:
            if not step['keys_to']:
                raise WindowGone(missing(step))
            from screen_ui import window_info
            self.window = window_of(step['keys_to'])
            self.place = dict(step['keys_to'], handle=self.window, pid=window_info(self.window)['pid'])
        elif not user32.IsWindow(self.window):
            raise WindowGone(f'키를 받을 창이 닫혔어요 · {self.place["title"]}')

    def may_give_way(self, step):
        """While it waits another node may act: its window and field are
        checked again before the next key."""
        return super().may_give_way(step) if self.mouse else step['kind'] == 'delay'

    def give_way(self):
        if self.window and not self.mouse and not self.manual and not getattr(self, 'yielded', False):
            import node_mouse
            self.focus = node_mouse.focus_of(self.window)
        super().give_way()

    def enter_window_of(self, kind, args):
        if self.mouse:
            super().enter_window_of(kind, args)
        else:
            self.enter_field()

    def enter_field(self):
        if self.by_window() and self.window:
            import node_mouse
            self.enter_window(node_mouse.owner_of(self.window))

    def send_input(self, kind, *args, **options):
        if self.output is None and not self.mouse:
            self.aim()
        super().send_input(kind, *args, **options)
        self.mark = getattr(self.gate(), 'sent', None)

    def aim(self):
        """The next key can only go to its window, or an error says why not."""
        if not user32.IsWindow(self.window):
            raise WindowGone(f'키를 받을 창이 닫혔어요 · {self.place["title"]}')
        import node_mouse
        if self.manual:
            field = self.input.field
            if self.mouse or not (field and user32.IsWindow(field) and node_mouse.owner_of(field) == node_mouse.owner_of(self.window)):
                self.click_field()
            return
        front = bring_front(self.window, self.check)
        alone = self.mark == getattr(self.gate(), 'sent', None)
        if front and self.aimed and (alone or self.focus and node_mouse.focus_of(self.window) == self.focus):
            self.disturbed = False
            return
        if self.gesture_held or getattr(self, 'atomic', 0):
            raise WindowCovered('키를 누르는 중에 창이 바뀌어 멈췄어요.')
        self.click_field()
        if not bring_front(self.window, self.check):
            raise WindowCovered(f'창을 앞으로 가져올 수 없어 기다려요 · {self.place["title"]}')
        self.aimed, self.disturbed = True, False
        # This click is its own: without the mark the first key of a round clicked
        # the field again, a double click that selects the text in it (12-24).
        self.mark = getattr(self.gate(), 'sent', None)

    def click_field(self):
        """WindowCovered while another window is over the place."""
        from screen_ui import resolve
        try:
            spot = lambda: resolve(self.place)
            super().send_input('configured_click', *spot(), 'left', 1, 0, revalidate=spot, retry_pointer=self.own_step)
        except TargetUnavailable:
            raise WindowCovered(f'키를 받을 자리가 다른 창에 가려져 기다려요 · {self.place["title"]}') from None

    def guard_focus(self, kind):
        """Before every character and key: still the front window?"""
        super().guard_focus(kind)
        if self.output is None and not self.mouse and not self.manual and kind != 'configured_click' and self.window \
                and not bring_front(self.window, self.check):
            raise WindowCovered(f'다른 창이 앞을 가려 입력을 멈췄어요 · {self.place["title"]}')
