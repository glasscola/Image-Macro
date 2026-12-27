"""The input gate shared by tabs and by the cards of a watch board.

One input at a time; one card's actions as one bundle; at a safe wait the
bundle may give way to a waiting card and takes its turn back before its
next input (12-22, complex 20-node check).
"""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as w
from threading import Condition, Lock
from time import monotonic, sleep
import weakref

import front_window
from automation_errors import Halt


class InputGate:
    """One input at a time across tabs (E11: by priority). Waiting inputs go
    in priority order (1 first), equal priorities in arrival order. A tab
    replaying a recorded gesture keeps its turn until the gesture ends
    (Runner.gesture_held), so another tab never cuts into a drag or a held key.
    A waiting input gains one priority step per AGING seconds, so a low
    priority tab is delayed, never starved."""
    AGING = 2.0
    def __init__(self):
        self.condition = Condition()
        self.waiters = []
        self.seq = 0
        # 12-22 (P0, input bundles): the tab whose card is acting holds the
        # gate from the card's first input to its last; its own inputs pass,
        # every other tab waits. Before, the turn was one input long, so tab
        # B's click and key could land between tab A's click and key.
        self.owner = None
        # v69 (P0): the single turn being used now. The turn's ticket stays in
        # the line, but a caller of better priority (or one that has aged)
        # that came meanwhile was 'first' at once and sent its input into the
        # middle of a drag or a recorded path.
        self.turning = None
        # v68 (P0, rows top first): cards handed over together reserve their
        # place in the order the board chose (upper row first), so the thread
        # that happens to start first cannot go before. A reservation lapses
        # after RESERVE s: a card busy with a wait before its first input
        # never holds the others.
        self.reserved = {}
        # 12-23 (P0-07): when a bundle began (its place in the order). A card
        # that gave way during its wait takes its turn back with this place,
        # not a new one at the end of the line: with 20 cards a card in the
        # middle of its actions queued behind every card that started since,
        # and its next input came after its screen had moved on (N12, N19).
        self.started = {}

    RESERVE = .3

    def _order(self, t):
        return (t[0] - (monotonic() - t[2]) / self.AGING, t[1])

    def reserve(self, owner, priority):
        with self.condition:
            self._drop_reservation(owner)
            self.seq += 1
            now = monotonic()
            ticket = (float(priority), self.seq, now, now + self.RESERVE)
            self.reserved[id(owner)] = ticket
            self.waiters.append(ticket)

    def release(self, owner):
        """A reservation not used (the card ended without an input)."""
        with self.condition:
            if self._drop_reservation(owner):
                self.condition.notify_all()

    def _drop_reservation(self, owner):
        ticket = self.reserved.pop(id(owner), None)
        if ticket is not None and ticket in self.waiters:
            self.waiters.remove(ticket)
        return ticket

    def _someone_waits(self):
        """T10: a card or tab really waiting for the turn; a reservation of a
        card that has not asked yet does not make a bundle give its turn away."""
        return any(len(w) <= 3 for w in self.waiters)

    def _first(self):
        now = monotonic()
        for ticket in [w for w in self.waiters if len(w) > 3 and w[3] <= now]:
            self.waiters.remove(ticket)
            for key, held in list(self.reserved.items()):
                if held is ticket:
                    del self.reserved[key]
        return min(self.waiters, key=self._order)

    def _wait(self, cancel, priority, owner=None, resume=None):
        """Wait until it is this caller's turn (gate free, first in order);
        on return the condition is held and the ticket is still listed.
        resume: (seq, time) of the bundle this caller is in the middle of."""
        held = self._drop_reservation(owner) if owner is not None else None
        if resume is not None:
            ticket = (float(priority), *resume)  # its place from the bundle's start
        elif held is not None and held[3] > monotonic():
            ticket = held[:3]                   # its reserved place in the order
        else:
            self.seq += 1
            ticket = (float(priority), self.seq, monotonic())
        self.waiters.append(ticket)
        try:
            while ((self.owner is not None or self.turning is not None or self._first() != ticket)
                   and not cancel.is_set()):
                self.condition.wait(.025)
            if cancel.is_set():
                raise Halt()
        except BaseException:
            self.waiters.remove(ticket)
            self.condition.notify_all()
            raise
        return ticket

    @contextmanager
    def turn(self, cancel, priority=5, owner=None):
        with self.condition:
            if owner is not None and self.owner is owner:
                ticket = None                      # inside its own bundle
            else:
                ticket = self.turning = self._wait(cancel, priority, owner)
        try:
            yield
        finally:
            if ticket is not None:
                with self.condition:
                    self.turning = None
                    self.waiters.remove(ticket)
                    self.condition.notify_all()

    @contextmanager
    def bundle(self, cancel, priority, owner):
        """One card's actions as one turn. Nested cards of the same tab are
        part of it."""
        entered = self.enter(cancel, priority, owner)
        try:
            yield
        finally:
            if entered:
                self.leave(owner)

    def enter(self, cancel, priority, owner):
        """Take the bundle; False when the owner has it already."""
        with self.condition:
            if self.owner is owner:
                return False
            ticket = self._wait(cancel, priority, owner)
            self.waiters.remove(ticket)
            self.owner = owner
            self.started[id(owner)] = ticket[1:3]
            return True

    def leave(self, owner):
        """The bundle ends (also one given up with give_way)."""
        with self.condition:
            if self.owner is owner:
                self.owner = None
            self.started.pop(id(owner), None)
            self.condition.notify_all()

    def boundary(self, cancel, priority, owner):
        """A safe boundary inside a bundle (between two rounds of a repeat
        group): a waiting tab goes first, then the bundle goes on. A card that
        repeats for ever never holds the other tabs for ever."""
        with self.condition:
            if self.owner is not owner or not self._someone_waits():
                return
            self.owner = None
            self.condition.notify_all()
            # A new place here, never the bundle's first one: a card that
            # repeats for ever would come first again at every round.
            ticket = self._wait(cancel, priority)
            self.waiters.remove(ticket)
            self.owner = owner
            # v69: its place is this round's from now on. With the first
            # round's place kept, a card that repeats for ever and gave way
            # inside a round came back before every other card each time.
            self.started[id(owner)] = ticket[1:3]

    def give_way(self, owner):
        """While a bundle waits (a delay, an image it waits for): let a
        waiting card or tab go. True when the bundle was given up; the owner
        takes it back with reclaim() before its next input."""
        with self.condition:
            if self.owner is not owner or not self._someone_waits():
                return False
            self.owner = None
            self.condition.notify_all()
            return True

    def reclaim(self, cancel, priority, owner):
        """Take a given-up bundle back: it waits for the turn, in the place
        its bundle had when it began (12-23)."""
        with self.condition:
            if self.owner is owner:
                return
            ticket = self._wait(cancel, priority, resume=self.started.get(id(owner)))
            self.waiters.remove(ticket)
            self.owner = owner


class LaneBundle:
    """A node's actions as one bundle in the window it works in. The node may
    go on to another window inside it (Runner.enter_window): what ends is
    the bundle of the window it is in then."""

    def __init__(self, runner):
        self.runner = runner

    def __enter__(self):
        r = self.runner
        if r.lane_depth:
            if getattr(r, 'yielded', False):
                r.take_back(r.lane)
        elif r.lane is not None:
            r.lane.enter(r.cancel, r.gate_priority(), r)
        r.lane_depth += 1

    def __exit__(self, *_):
        r = self.runner
        r.lane_depth -= 1
        if not r.lane_depth and r.lane is not None:
            r.lane.leave(r)
            r.yielded = False


QUIET = .3          # s without a move or a key of the user before their mouse is borrowed ...
PATIENCE = 5.       # ... or after this long anyway, but never while they hold a button


class _Last(ctypes.Structure):
    _fields_ = [('size', w.UINT), ('time', w.DWORD)]


def wait_for_hand(runner):
    """12-27: not in the middle of what the user does: a drag that begins while they drag, write or move the
    mouse would tear theirs apart."""
    u, last, began = ctypes.windll.user32, _Last(ctypes.sizeof(_Last)), monotonic()
    while True:
        held = any(u.GetAsyncKeyState(key) & 0x8000 for key in (1, 2, 4, 5, 6))
        still = not u.GetLastInputInfo(ctypes.byref(last)) or ctypes.windll.kernel32.GetTickCount() - last.time & 0xffffffff >= QUIET * 1000
        reach = getattr(runner, 'reach', None)
        if not held and (still or monotonic() - began >= PATIENCE) and not (reach is not None and reach.here()):
            return
        runner.check(False)
        sleep(.02)


class Reach:
    """12-27 (P0): a run with the user's own mouse took it back just as they had come to 일시정지 or 정지, so
    their press went into another window and the run went on. While the user brings the pointer to these buttons
    the run waits, as in a pause; one that only lies there (as after 실행) holds nothing up for longer than STAY."""
    STAY, SAME = 2., 6          # s without a move; px that are no move

    def __init__(self, area):
        self.user = ctypes.WinDLL('user32')
        self.user.WindowFromPoint.argtypes, self.user.WindowFromPoint.restype = [w.POINT], w.HWND
        self.user.IsChild.argtypes = [w.HWND, w.HWND]
        self.area = area                    # the window (HWND) that holds the buttons
        self.at, self.since = None, 0.
        self.lain = self.pointer()          # where it has lain long enough

    def pointer(self):
        point = w.POINT()
        return (point.x, point.y) if self.user.GetCursorPos(ctypes.byref(point)) else None

    def over(self, at):
        window = self.user.WindowFromPoint(w.POINT(*at))
        return bool(window) and (window == self.area or bool(self.user.IsChild(self.area, window)))

    def pressed(self):
        return bool(self.user.GetAsyncKeyState(1) & 0x8000)

    def here(self):
        at = self.pointer()
        if at is None or not self.over(at):
            self.at = self.lain = None
            return False
        now, held = monotonic(), self.pressed()
        if self.lain is not None and not held and max(abs(at[0] - self.lain[0]), abs(at[1] - self.lain[1])) <= self.SAME:
            return False
        if at != self.at or held:
            self.at, self.since, self.lain = at, now, None
        if now - self.since < self.STAY:
            return True
        self.lain = at
        return False


def let_hand_first(run, area):
    """The user's way to the buttons in this window (HWND) goes before the inputs of the run, all of its tabs."""
    reach = Reach(area)
    for one in getattr(run, 'runners', {0: run}).values():
        one.reach = reach


class RealMouse:
    """12-27 (a mouse for each node): what no program takes from a posted message, a drag, is done with the user's
    real mouse, by one node at a time and with every check of a run that uses it. The other nodes click on in
    their windows meanwhile. Afterwards the pointer is back where the user had it."""

    def __init__(self, runner):
        self.runner = runner
        self.turn = None

    def __enter__(self):
        from desktop import Input
        r = self.runner
        gates = r.input_gate or getattr(r, 'card_gate', None)
        if isinstance(gates, WindowGates):
            self.turn = gates.real.turn(r.cancel, r.gate_priority())
            self.turn.__enter__()
        try:
            real = Input()
            real.stop = r.cancel
            wait_for_hand(r)
            self.before, self.front = tuple(real.mouse.position), front_window.now()
        except BaseException:
            self.done()
            raise
        self.own, r.input, r.manual, r.borrowed = r.input, real, False, True

    def done(self):
        if self.turn is not None:
            self.turn.__exit__(None, None, None)

    def __exit__(self, kind, *_):
        r = self.runner
        real, own = r.input, self.own
        try:
            last = tuple(real.mouse.position)
            real.release()
            if kind is None:
                real.mouse.position = self.before
                front_window.give_back(self.front, r.__dict__.pop('front_due', None))
        finally:
            r.input, r.manual, r.borrowed = own, True, False
            own.field = own.last = None         # another place may have the keys now: it clicks a field again first
            self.done()
        own.mouse.position = last


class WindowGates:
    """v69, '수동' (every node has its own mouse): one gate per window. Nodes
    at work in different windows never wait for each other; in one window
    they still go one after another, the upper row first. A window is its
    root owner, so a dialog belongs to its program's window. The gates are
    held by the nodes using them only (none piles up over a long run)."""

    def __init__(self):
        self.lock = Lock()
        self.gates = weakref.WeakValueDictionary()
        # 12-27: a drag needs the one real mouse (RealMouse): one node at a time, the others go on with theirs.
        self.real = InputGate()

    def of(self, window):
        with self.lock:
            gate = self.gates.get(window)
            if gate is None:
                gate = InputGate()
                self.gates[window] = gate
            return gate
