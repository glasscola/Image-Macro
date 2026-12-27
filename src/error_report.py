"""What the user sees when something fails, and the local record behind it.

The screen shows a short Korean sentence saying what to check, never an error
number or Python's internal text. The details (type, message, call stack) go
to a small rotating log on this computer only:
    %LOCALAPPDATA%\\ImageMacro\\logs\\error.log  (1 MB, 3 files kept)
Nothing is sent anywhere. Screen images and typed text are not written.
"""
import logging
import logging.handlers
import errno
import json
import os
import re
import threading
import traceback
from pathlib import Path

from automation_errors import CaptureError, ElevatedWindow, InputBlocked, NoWindowForKeys, PointerMoved, TargetUnavailable, WindowMissing

_HANGUL = re.compile('[가-힣]')
_CODES = re.compile(r'\s*\((?:오류|error|errno|code)?\s*-?\d+(?:/\d+)?\)', re.IGNORECASE)
_INTERNAL = (KeyError, TypeError, AttributeError, IndexError, NameError, ZeroDivisionError,
             AssertionError, UnboundLocalError, RecursionError)
GENERIC = '잘 되지 않았어요. 다시 시도해 주세요.'      # what to do, never that something was written down (12-24)

_lock = threading.Lock()
_logger = None


def folder():
    base = os.environ.get('LOCALAPPDATA') or str(Path.home())
    path = Path(base) / 'ImageMacro' / 'logs'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_logger():
    global _logger
    with _lock:
        if _logger is None:
            logger = logging.getLogger('imagemacro.errors')
            logger.propagate = False
            logger.setLevel(logging.INFO)
            try:
                handler = logging.handlers.RotatingFileHandler(
                    folder() / 'error.log', maxBytes=1024 * 1024, backupCount=2, encoding='utf-8', delay=True)
                handler.setFormatter(logging.Formatter('%(asctime)s %(threadName)s %(message)s'))
                logger.addHandler(handler)
            except OSError:
                logger.addHandler(logging.NullHandler())
            _logger = logger
        return _logger


def log_error(where, error=None):
    """Write the details of an error to the local log. Never raises."""
    try:
        if error is None:
            text = traceback.format_exc()
        else:
            text = ''.join(traceback.format_exception(type(error), error, error.__traceback__))
        _get_logger().error('%s\n%s', where, text.rstrip())
    except Exception:
        pass


def _own_text(error):
    """Our own Korean message without numbers, or '' for system/internal text."""
    text = str(error).strip()
    if not text or not _HANGUL.search(text) or re.search(r'WinError|Errno|Traceback', text):
        return ''
    return _CODES.sub('', text)


def public_message(error):
    """The sentence the user sees for an error."""
    if isinstance(error, (CaptureError, TargetUnavailable)) and _own_text(error):
        return _own_text(error)
    if isinstance(error, TimeoutError) and _own_text(error):
        return _own_text(error)
    if isinstance(error, WindowMissing):
        return '누르거나 입력할 창을 찾을 수 없어요. 창이 열려 있는지 확인하세요.'
    if isinstance(error, CaptureError):
        return '화면을 읽을 수 없어요. 잠금 화면이나 보안 화면이 떠 있지 않은지 확인하세요.'
    if isinstance(error, ElevatedWindow):
        return ('누르거나 입력할 창이 관리자 권한으로 실행 중이라 입력을 보낼 수 없어요. '
                'Image Macro도 마우스 오른쪽 버튼 → "관리자 권한으로 실행"으로 여세요.')
    if isinstance(error, NoWindowForKeys):
        return '키를 받을 창이 없어 누르지 않았어요. 키를 받을 창을 한 번 누른 뒤 실행하세요.'
    if isinstance(error, InputBlocked):
        return ('마우스·키보드 입력이 막혔어요. 관리자 권한으로 실행된 프로그램이나 '
                '잠금 화면이 막고 있을 수 있어요.')
    if isinstance(error, PointerMoved):
        return '마우스가 움직여서 클릭하지 않았어요.'
    if isinstance(error, TargetUnavailable):
        return '누르거나 입력할 창이 다른 창에 가려져 있거나 지금은 쓸 수 없어요.'
    if isinstance(error, PermissionError):
        return '파일에 접근할 권한이 없어요. 다른 폴더를 고르거나 파일이 열려 있지 않은지 확인하세요.'
    if isinstance(error, (FileNotFoundError, IsADirectoryError)):
        return '파일을 찾을 수 없어요.'
    if isinstance(error, (json.JSONDecodeError, UnicodeDecodeError)):
        return '작업 파일이 손상되었거나 Image Macro 파일이 아니에요.'
    if isinstance(error, MemoryError):
        return '메모리가 부족해요. 다른 프로그램을 닫고 다시 시도하세요.'
    if isinstance(error, _INTERNAL):
        return GENERIC
    if isinstance(error, OSError):
        full = error.errno == errno.ENOSPC or getattr(error, 'winerror', None) in (39, 112)
        return '디스크에 남은 공간이 없어요. 공간을 비우거나 다른 드라이브에 저장하세요.' if full else GENERIC
    return _own_text(error) or GENERIC


def report(where, error):
    """Log the details and return the sentence to show."""
    log_error(where, error)
    return public_message(error)
