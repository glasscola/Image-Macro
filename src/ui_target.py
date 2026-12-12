"""Find a target by what the program says it is (Windows UI Automation).

Most ordinary programs describe their controls to Windows: a button named
"저장", a tab named "설정", with an exact rectangle. When the user captures an
image on such a control, its name and kind are stored with the step. At run
time the control is looked up by that description first; pictures are not
compared, so the screen's scale, theme, hover state or blur do not matter.

Used only when every check holds; otherwise the image search runs as before:
  - registration: the control under the selection is interactive, named and
    about the size of the selection. When several controls share its kind and
    name (a "삭제" button on every row), its place among them and the name of
    the group it sits in are stored too (at most MAX_SAME of them);
  - run time: the same control is picked out again: the only one, or the only
    one in a group of that name, or the one at the same place among the same
    number of look-alikes. It must be on screen, enabled, not covered by
    another window, and (with color matching) the same colors as the image.
Web pages in Edge and Chrome describe their buttons and links the same way;
their lookups start from the page itself rather than the whole browser.
Games and pages drawn as one picture describe nothing; they keep using the
image search automatically.

Asking another program can block while that program does not respond. Every
call therefore runs on one worker thread and is given up after a short time
(LOOKUP_TIMEOUT); while that worker is still stuck, lookups are skipped and
the image search is used.
"""
import queue
import ctypes
import os
import threading
import time

user32 = ctypes.windll.user32

INTERACTIVE = {
    50000: 'button', 50002: 'checkbox', 50003: 'combobox', 50004: 'edit', 50005: 'hyperlink',
    50007: 'listitem', 50011: 'menuitem', 50013: 'radiobutton', 50019: 'tabitem',
    50024: 'treeitem', 50031: 'splitbutton', 50006: 'image', 50020: 'text', 50025: 'custom',
    50026: 'group', 50033: 'pane',
}
# Kinds a user clicks on purpose; the others only count when their size
# matches the selection closely (an icon, a label drawn as text).
CLICKABLE = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50019, 50024, 50031}
SLOW_FIND = .35
MAX_SAME = 40
DOCUMENT = 50030
LOOKUP_TIMEOUT = .3
DESCRIBE_TIMEOUT = 2.0
COM_TIMEOUT_MS = 1000

_jobs = queue.Queue()
_busy = threading.Event()
_worker = None
_worker_lock = threading.Lock()


def _loop():
    while True:
        fn, box, done = _jobs.get()
        try:
            box['value'] = fn()
        except Exception as error:
            box['error'] = error
        finally:
            _busy.clear()
            done.set()


def run(fn, timeout):
    """fn() on the UI Automation worker; None when it fails, or when it takes
    longer than timeout (the worker then finishes it in the background)."""
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = threading.Thread(target=_loop, daemon=True, name='Image Macro controls')
            _worker.start()
        if _busy.is_set():
            return None
        _busy.set()
    box, done = {}, threading.Event()
    _jobs.put((fn, box, done))
    if not done.wait(timeout):
        return None
    return box.get('value')

_local = threading.local()
_disabled = False


def _api():
    if getattr(_local, 'uia', None) is None:
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass
        try:
            from comtypes.gen import UIAutomationClient as U  # bundled with the app
        except ImportError:
            comtypes.client.GetModule('UIAutomationCore.dll')
            from comtypes.gen import UIAutomationClient as U
        _local.U = U
        try:
            uia = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
            # Windows waits up to 20 s for a program that does not answer.
            uia.ConnectionTimeout = COM_TIMEOUT_MS
            uia.TransactionTimeout = COM_TIMEOUT_MS
        except Exception:
            uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        _local.uia = uia
    return _local.uia, _local.U


def available():
    global _disabled
    if _disabled:
        return False
    if threading.current_thread() is not _worker:
        ready = run(available, DESCRIBE_TIMEOUT)
        return bool(ready)
    try:
        _api()
        return True
    except Exception:
        _disabled = True
        return False


def _rect(element):
    r = element.CurrentBoundingRectangle
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def _top(hwnd):
    return user32.GetAncestor(hwnd, 2)


class _Point(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


def _covered(hwnd, rect):
    """Another window lies over the control's centre."""
    x, y, w, h = rect
    window = user32.WindowFromPoint(_Point(int(x + w / 2), int(y + h / 2)))
    return not window or _top(window) != _top(hwnd)


def _condition(uia, U, spec):
    parts = [uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, spec['type'])]
    if spec.get('name'):
        parts.append(uia.CreatePropertyCondition(U.UIA_NamePropertyId, spec['name']))
    if spec.get('aid'):
        parts.append(uia.CreatePropertyCondition(U.UIA_AutomationIdPropertyId, spec['aid']))
    condition = parts[0]
    for part in parts[1:]:
        condition = uia.CreateAndCondition(condition, part)
    return condition


def _root(hwnd, spec):
    uia, U = _api()
    root = uia.ElementFromHandle(hwnd)
    if spec.get('web'):
        page = root.FindFirst(U.TreeScope_Descendants,
                              uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, DOCUMENT))
        if page is not None:
            return page
    return root


def _find_all(hwnd, spec):
    uia, U = _api()
    found = _root(hwnd, spec).FindAll(U.TreeScope_Descendants, _condition(uia, U, spec))
    return [found.GetElement(i) for i in range(found.Length)]


def _parent_name(element):
    uia, _ = _api()
    parent = uia.ControlViewWalker.GetParentElement(element)
    return ((parent.CurrentName or '') if parent is not None else '')[:80]


def pick(found, spec):
    """The stored control among the look-alikes found now, or None."""
    if len(found) == 1 and 'index' not in spec:
        return found[0]
    if 'index' not in spec or not found or len(found) > MAX_SAME:
        return None
    if spec.get('parent'):
        grouped = [element for element in found if _parent_name(element) == spec['parent']]
        if len(grouped) == 1:
            return grouped[0]
    if len(found) == spec['count']:
        return found[spec['index']]
    return None


def _is_web(element):
    uia, _ = _api()
    walker = uia.ControlViewWalker
    for _ in range(40):
        element = walker.GetParentElement(element)
        if element is None:
            return False
        kind = element.CurrentControlType
        if kind == DOCUMENT:
            return True
        if kind == 50032:  # window
            return False
    return False


def describe(x, y, box, hwnd, limit=1.5):
    """Description of the control under the selection, or None.

    box: the selected rectangle (desktop pixels); hwnd: its top-level window."""
    if not hwnd or not available():
        return None
    return run(lambda: _describe(x, y, box, hwnd, limit), DESCRIBE_TIMEOUT)


def _describe(x, y, box, hwnd, limit):
    try:
        uia, U = _api()
        element = uia.ElementFromPoint(U.tagPOINT(int(x), int(y)))
        walker = uia.ControlViewWalker
        bx, by, bw, bh = box
        chosen = None
        for _ in range(6):
            if element is None:
                break
            kind = element.CurrentControlType
            if kind in (50032,):  # window
                break
            rect = _rect(element)
            if element.CurrentProcessId == os.getpid():
                return None
            name = element.CurrentName or ''
            aid = element.CurrentAutomationId or ''
            area = max(1, rect[2] * rect[3])
            fits = (rect[0] - 2 <= x <= rect[0] + rect[2] + 2 and rect[1] - 2 <= y <= rect[1] + rect[3] + 2)
            ratio = area / max(1, bw * bh)
            if fits and (name or aid) and kind in INTERACTIVE:
                if kind in CLICKABLE and .15 <= ratio <= 8:
                    chosen = element
                    break
                if kind not in CLICKABLE and .4 <= ratio <= 2.5 and chosen is None:
                    chosen = element
            if ratio > 8:
                break
            element = walker.GetParentElement(element)
        if chosen is None:
            return None
        spec = dict(type=int(chosen.CurrentControlType), name=chosen.CurrentName or '',
                    aid=chosen.CurrentAutomationId or '')
        if _is_web(chosen):
            spec['web'] = True
        rect = _rect(chosen)
        started = time.monotonic()
        same = _find_all(hwnd, spec)
        if time.monotonic() - started > limit or not same:
            return None
        if len(same) > 1:
            if len(same) > MAX_SAME:
                return None
            places = [i for i, element in enumerate(same) if uia.CompareElements(element, chosen)]
            if len(places) != 1:
                return None
            spec.update(index=places[0], count=len(same), parent=_parent_name(chosen))
            if pick(same, spec) is None:
                return None
        ex, ey, ew, eh = rect
        if ew < 2 or eh < 2:
            return None
        # Where the selected picture sits inside the control.
        spec['frac'] = [round((bx - ex) / ew, 4), round((by - ey) / eh, 4),
                        round(bw / ew, 4), round(bh / eh, 4)]
        return spec
    except Exception:
        return None


class Finder:
    """Run-time lookups for one runner; keeps the last element of each step."""

    def __init__(self):
        self.elements = {}
        self.slow = {}

    def find(self, sid, spec, hwnd):
        """Rectangle of the picture inside the control, or None."""
        if not hwnd or not available():
            return None
        return run(lambda: self._find(sid, spec, hwnd), LOOKUP_TIMEOUT)

    def _find(self, sid, spec, hwnd):
        try:
            element = self.elements.get(sid)
            if element is not None:
                try:
                    if (element.CurrentName or '') != spec.get('name', '') or element.CurrentControlType != spec['type']:
                        element = None
                except Exception:
                    element = None
            if element is None:
                if time.monotonic() < self.slow.get(sid, 0):
                    return None
                started = time.monotonic()
                found = _find_all(hwnd, spec)
                took = time.monotonic() - started
                if took > SLOW_FIND:
                    self.slow[sid] = time.monotonic() + 2.0
                element = pick(found, spec)
                if element is None:
                    self.elements.pop(sid, None)
                    return None
                self.elements[sid] = element
            if element.CurrentIsOffscreen or not element.CurrentIsEnabled:
                return None
            ex, ey, ew, eh = _rect(element)
            if ew < 2 or eh < 2:
                return None
            fx, fy, fw, fh = spec['frac']
            box = (round(ex + fx * ew), round(ey + fy * eh), max(2, round(fw * ew)), max(2, round(fh * eh)))
            if _covered(hwnd, box):
                return None
            return box
        except Exception:
            self.elements.pop(sid, None)
            return None
