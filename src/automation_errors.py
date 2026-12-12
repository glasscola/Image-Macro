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
