class CaptureError(RuntimeError):
    """The current desktop frame or its display layout could not be read."""


class PointerMoved(RuntimeError):
    """The pointer changed before any click could be sent."""


class TargetUnavailable(RuntimeError):
    """A recorded input was blocked before it reached its target window."""


class WindowMissing(CaptureError):
    """The window an image is limited to is closed or minimized."""


class InputBlocked(RuntimeError):
    """Windows refused a mouse or keyboard input (an elevated window, the lock
    screen). The message keeps the detail for the local log only."""


class ElevatedWindow(InputBlocked):
    """The window that would get the input runs with more rights (as
    administrator); Windows would drop the input without saying so."""


class NoWindowForKeys(InputBlocked):
    """12-27: only the program itself is in front: the keys would go into it."""


class DirectInputUnavailable(RuntimeError):
    """v69: a node with its own mouse ('수동') cannot do this input without
    the real one (a drag, a window that ignores posted input, no field of
    its own). Nothing was sent: an ordinary failure of that step."""


class SafetyStop(RuntimeError):
    """v68 (T10): a stop the engine makes for safety (a step that already
    sent input is not repeated, a jump or row chain that would loop). A
    watch board whose rows only skip their run on failure still stops
    everything for it."""


class OutOfScope(RuntimeError):
    """P0-01: an input or a search would leave the project's run scope, or
    the scope's monitor or window is gone. Always stops the run; no failure
    setting can skip it."""


# The run's own control-flow exceptions (moved here from core, T83: modules
# that only raise them no longer import the engine; core re-exports them).
class Halt(Exception):
    """The run was stopped: unwinds every step, sends nothing more."""


class InputTargetChanged(Exception):
    pass


class Flow(Exception):
    def __init__(self, action, owner=None):
        self.action = action
        self.owner = owner


class ImageLeft(Exception):
    def __init__(self, image_id):
        self.image_id = image_id


class LeftBeforeInput(ImageLeft):
    """Gone before the card's first input: nothing was sent."""


class LeftAtClick(ImageLeft):
    """Gone at its own click, further on than the picture a node starts with: that step was not done, and what follows it
    must not be sent (T131, 12-27: a text went to whatever window was in front)."""
