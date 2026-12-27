"""Full speed while a macro runs.

A macro runs while another window is in front, and Windows 11 takes a program
whose window is minimised for one that has time: on a laptop the same search
then took 17.6 ms instead of 4.7 (12-25). While anything runs it is told that
this is not so; afterwards Windows decides again.
"""
import ctypes
import threading
from ctypes import wintypes

_lock, _runs = threading.Lock(), 0


class _Throttling(ctypes.Structure):
    _fields_ = [('version', wintypes.ULONG), ('control', wintypes.ULONG), ('state', wintypes.ULONG)]


def _ask(full):
    """control 1, state 0: never slowed down; control 0: as Windows likes. (Windows 10 before 1709 knows neither.)"""
    try:
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        wish = _Throttling(1, int(full), 0)
        return bool(kernel.SetProcessInformation(kernel.GetCurrentProcess(), 4, ctypes.byref(wish), ctypes.sizeof(wish)))
    except (AttributeError, OSError):
        return False


class FullSpeed:
    """with FullSpeed(): ... ; runs beside each other share it."""
    def __enter__(self):
        global _runs
        with _lock:
            _runs += 1
            if _runs == 1:
                _ask(True)
        return self

    def __exit__(self, *_):
        global _runs
        with _lock:
            _runs -= 1
            if not _runs:
                _ask(False)
