"""Notification-area (tray) icon through the Win32 API only (ctypes), in place
of pystray (LGPL-3.0) so the paid build carries no LGPL code (2026-12-22).

Tray(icon_path, tip, items): items are (label, callback, default) tuples or
None for a separator. A left click runs the default item, a right click opens
the menu. The icon comes back by itself when Explorer restarts.
"""
import ctypes
import threading
from ctypes import wintypes as w

user32 = ctypes.WinDLL('user32', use_last_error=True)
shell32 = ctypes.WinDLL('shell32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [('style', w.UINT), ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int), ('hInstance', w.HINSTANCE), ('hIcon', w.HICON),
                ('hCursor', w.HANDLE), ('hbrBackground', w.HBRUSH), ('lpszMenuName', w.LPCWSTR),
                ('lpszClassName', w.LPCWSTR)]


class GUID(ctypes.Structure):
    _fields_ = [('a', w.DWORD), ('b', w.WORD), ('c', w.WORD), ('d', ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [('cbSize', w.DWORD), ('hWnd', w.HWND), ('uID', w.UINT), ('uFlags', w.UINT),
                ('uCallbackMessage', w.UINT), ('hIcon', w.HICON), ('szTip', w.WCHAR * 128),
                ('dwState', w.DWORD), ('dwStateMask', w.DWORD), ('szInfo', w.WCHAR * 256),
                ('uVersion', w.UINT), ('szInfoTitle', w.WCHAR * 64), ('dwInfoFlags', w.DWORD),
                ('guidItem', GUID), ('hBalloonIcon', w.HICON)]


user32.DefWindowProcW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = (ctypes.POINTER(WNDCLASSW),)
user32.RegisterClassW.restype = w.ATOM
user32.UnregisterClassW.argtypes = (w.LPCWSTR, w.HINSTANCE)
user32.CreateWindowExW.argtypes = (w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
user32.CreateWindowExW.restype = w.HWND
user32.DestroyWindow.argtypes = (w.HWND,)
user32.PostMessageW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
user32.GetMessageW.argtypes = (ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
user32.TranslateMessage.argtypes = (ctypes.POINTER(w.MSG),)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(w.MSG),)
user32.LoadImageW.argtypes = (w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT)
user32.LoadImageW.restype = w.HANDLE
user32.LoadIconW.argtypes = (w.HINSTANCE, w.LPVOID)
user32.LoadIconW.restype = w.HICON
user32.DestroyIcon.argtypes = (w.HICON,)
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.CreatePopupMenu.restype = w.HMENU
user32.AppendMenuW.argtypes = (w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR)
user32.SetMenuDefaultItem.argtypes = (w.HMENU, w.UINT, w.UINT)
user32.TrackPopupMenu.argtypes = (w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID)
user32.TrackPopupMenu.restype = ctypes.c_int
user32.DestroyMenu.argtypes = (w.HMENU,)
user32.SetForegroundWindow.argtypes = (w.HWND,)
user32.GetCursorPos.argtypes = (ctypes.POINTER(w.POINT),)
user32.RegisterWindowMessageW.argtypes = (w.LPCWSTR,)
user32.RegisterWindowMessageW.restype = w.UINT
shell32.Shell_NotifyIconW.argtypes = (w.DWORD, ctypes.POINTER(NOTIFYICONDATAW))
shell32.Shell_NotifyIconW.restype = w.BOOL
kernel32.GetModuleHandleW.argtypes = (w.LPCWSTR,)
kernel32.GetModuleHandleW.restype = w.HMODULE

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
WM_APP_TRAY = 0x8000 + 1
WM_CLOSE, WM_DESTROY, WM_NULL = 0x0010, 0x0002, 0x0000
WM_LBUTTONUP, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0205, 0x007B
MF_STRING, MF_SEPARATOR = 0x0, 0x800
TPM_RETURNCMD, TPM_RIGHTBUTTON, TPM_NONOTIFY = 0x100, 0x2, 0x80
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SM_CXSMICON, SM_CYSMICON = 49, 50
IDI_APPLICATION = 32512

_count = [0]


class Tray:
    def __init__(self, icon_path, tip, items):
        self.icon_path = str(icon_path) if icon_path else None
        self.tip = tip[:127]
        self.items = list(items)
        self.hwnd = None
        self.error = None
        self._ready = threading.Event()
        self._thread = None

    # The public names match what app_extras used from pystray.
    def run_detached(self):
        self._thread = threading.Thread(target=self._run, name='Tray', daemon=True)
        self._thread.start()
        self._ready.wait(5)
        if self.error:
            raise OSError(self.error)

    def stop(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(3)

    def _data(self):
        d = NOTIFYICONDATAW()
        d.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        d.hWnd = self.hwnd
        d.uID = 1
        d.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        d.uCallbackMessage = WM_APP_TRAY
        d.hIcon = self.hicon
        d.szTip = self.tip
        return d

    def _add(self):
        return shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._data()))

    def _menu(self):
        menu = user32.CreatePopupMenu()
        default = None
        for i, item in enumerate(self.items):
            if item is None:
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            else:
                user32.AppendMenuW(menu, MF_STRING, i + 1, item[0])
                if len(item) > 2 and item[2]:
                    default = i + 1
        if default:
            user32.SetMenuDefaultItem(menu, default, 0)
        p = w.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        # Without the foreground the menu would not close on a click elsewhere.
        user32.SetForegroundWindow(self.hwnd)
        chosen = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY,
                                       p.x, p.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)
        if chosen:
            self._call(self.items[chosen - 1])

    def _call(self, item):
        try:
            item[1]()
        except Exception:
            pass

    def _default(self):
        for item in self.items:
            if item is not None and len(item) > 2 and item[2]:
                self._call(item)
                return

    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        _count[0] += 1
        cls = f'ImageMacroTray{_count[0]}'
        explorer_back = user32.RegisterWindowMessageW('TaskbarCreated')

        def proc(hwnd, msg, wparam, lparam):
            if msg == WM_APP_TRAY:
                event = lparam & 0xFFFF
                if event == WM_LBUTTONUP:
                    self._default()
                elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._menu()
                return 0
            if explorer_back and msg == explorer_back:
                self._add()
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._data()))
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = WNDPROC(proc)
        wc = WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=cls)
        if not user32.RegisterClassW(ctypes.byref(wc)):
            self.error = f'알림 영역 창 등록 실패 · Windows 오류 {ctypes.get_last_error()}'
            self._ready.set()
            return
        # A hidden top-level window (never shown): it can take the foreground for the menu.
        self.hwnd = user32.CreateWindowExW(0, cls, 'Image Macro', 0, 0, 0, 0, 0, None, None, hinst, None)
        if not self.hwnd:
            self.error = f'알림 영역 창 만들기 실패 · Windows 오류 {ctypes.get_last_error()}'
            user32.UnregisterClassW(cls, hinst)     # review T53: nothing left behind on a retry
            self._ready.set()
            return
        self.hicon = None
        if self.icon_path:
            self.hicon = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, user32.GetSystemMetrics(SM_CXSMICON),
                                           user32.GetSystemMetrics(SM_CYSMICON), LR_LOADFROMFILE)
        own_icon = bool(self.hicon)
        if not self.hicon:
            self.hicon = user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
        if not self._add():
            self.error = f'알림 영역 아이콘 추가 실패 · Windows 오류 {ctypes.get_last_error()}'
            user32.DestroyWindow(self.hwnd)
            if own_icon:
                user32.DestroyIcon(self.hicon)
            user32.UnregisterClassW(cls, hinst)
            self.hwnd = None
            self._ready.set()
            return
        self._ready.set()
        msg = w.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if own_icon:
                user32.DestroyIcon(self.hicon)
            user32.UnregisterClassW(cls, hinst)
            self.hwnd = None
