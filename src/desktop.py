"""Physical virtual-desktop coordinates, including negative monitor origins."""
import ctypes
from ctypes import wintypes as win
from functools import lru_cache
from PIL import ImageGrab
from automation_errors import CaptureError, InputBlocked, PointerMoved

MOUSE_BUTTON_LABELS = {
    'left': '왼쪽', 'right': '오른쪽', 'middle': '가운데',
    'x1': '뒤로 버튼', 'x2': '앞으로 버튼',
}

class _MonitorInfo(ctypes.Structure):
    _fields_ = [('size', win.DWORD), ('rect', win.RECT), ('work', win.RECT),
                ('flags', win.DWORD), ('device', win.WCHAR * 32)]


@lru_cache(maxsize=1)
def _monitor_api():
    # All recognition threads must use the same ctypes pointer types.
    callback = ctypes.WINFUNCTYPE(win.BOOL, win.HANDLE, win.HDC,
                                  ctypes.POINTER(win.RECT), win.LPARAM)
    user = ctypes.WinDLL('user32')
    enum = user.EnumDisplayMonitors
    enum.argtypes = [win.HDC, ctypes.POINTER(win.RECT), callback, win.LPARAM]
    enum.restype = win.BOOL
    info = user.GetMonitorInfoW
    info.argtypes = [win.HANDLE, ctypes.POINTER(_MonitorInfo)]
    info.restype = win.BOOL
    dpi = ctypes.WinDLL('shcore').GetDpiForMonitor
    dpi.argtypes = [win.HANDLE, ctypes.c_int, ctypes.POINTER(win.UINT), ctypes.POINTER(win.UINT)]
    dpi.restype = win.LONG
    return callback, enum, info, dpi


def monitors():
    """Read a complete, fresh display layout for this frame."""
    callback, enum, get_info, get_dpi = _monitor_api()
    items = []
    info_failed = False

    @callback
    def visit(handle, dc, rect, param):
        nonlocal info_failed
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        if not get_info(handle, ctypes.byref(info)):
            info_failed = True
            return False
        dx, dy = win.UINT(), win.UINT()
        status = get_dpi(handle, 0, ctypes.byref(dx), ctypes.byref(dy))
        r = info.rect
        items.append(dict(device=info.device, rect=[r.left, r.top, r.right-r.left, r.bottom-r.top],
                          dpi=dx.value if status == 0 and dx.value else 96))
        return True

    if not enum(None, None, visit, 0) or info_failed or not items:
        raise CaptureError('모니터 목록을 읽을 수 없어요.')
    return items

def capture_metadata(roi):
    if roi:
        x,y,w,h=roi
        for m in monitors():
            a,b,c,d=m['rect']
            if a<=x+w/2<a+c and b<=y+h/2<b+d:return dict(capture_rect=roi,dpi=m['dpi'],monitor=m['device'])
    return {}

def bounds():
    u=ctypes.windll.user32
    return tuple(u.GetSystemMetrics(i) for i in (76,77,78,79))

def capture(roi=None):
    from desktop_capture import capture_rectangle
    x,y,w,h=roi or bounds()
    try:
        frame=capture_rectangle(x,y,w,h)
        if frame.getbbox():
            return frame
    except OSError:
        pass
    return ImageGrab.grab(bbox=(x,y,x+w,y+h),all_screens=True,include_layered_windows=True)

def capture_runtime(roi=None):
    """Use a plain screen copy for continuous recognition."""
    from desktop_capture import capture_rectangle
    from screen_image import ScreenImage

    rect = roi or bounds()
    try:
        from screen_copy import SCREENS
        if SCREENS.users:                    # a run reads the screen this way already
            frame = ScreenImage(SCREENS.read(tuple(rect))[1])
            if frame.getbbox():
                return frame
    except OSError:
        pass
    try:
        frame = capture_rectangle(*rect, include_layered=False)
        if frame.getbbox():
            return frame
    except OSError:
        pass
    return capture(rect)

def local_to_screen(point,roi=None):
    x,y,_,_=roi or bounds()
    return point[0]+x,point[1]+y

class Input:
    def __init__(self):
        # Own Win32 input (win_input.py) in place of pynput (LGPL), same key names.
        from win_input import Mouse,Keyboard,Button
        self.mouse=Mouse();self.keys=Keyboard();self.buttons=Button
        self.held={}          # held keys in the order pressed (dict, 12-22)
        self.held_buttons=set()
        # 12-22 (T60): the run's stop event. Checked right before anything is
        # pressed or moved: a stop between the runner's last check and the
        # send let one input out. Letting go is always sent.
        self.stop=None
    place=None            # 12-27: where the next press or release belongs (move_to sets it, one button change uses it)
    def stopped(self):
        stop=getattr(self,'stop',None)
        if stop is not None and stop.is_set():
            from automation_errors import Halt
            raise Halt()
    def move_to(self,x,y):
        self.place=None
        if self.mouse.position==(x,y):
            self.place=(x,y)
            return
        self.stopped()
        user32=ctypes.WinDLL('user32',use_last_error=True)
        if not user32.SetCursorPos(x,y):
            raise InputBlocked(f'커서 이동 실패 · Windows 오류 {ctypes.get_last_error()}')
        current=self.mouse.position
        if current!=(x,y):
            raise PointerMoved(f'마우스 위치 변경 · 요청 {(x,y)}, 실제 {current}')
        self.place=(x,y)

    def _button_events(self,button,states):
        """12-27: the move to its place and the press go out as one: the user moving the mouse in the
        moment between them had it pressed somewhere else (Windows puts nothing between inputs sent together)."""
        from ctypes import wintypes as w

        class MouseInput(ctypes.Structure):
            _fields_=[('dx',w.LONG),('dy',w.LONG),('data',w.DWORD),
                      ('flags',w.DWORD),('time',w.DWORD),('extra',ctypes.c_size_t)]

        class Event(ctypes.Structure):
            _fields_=[('kind',w.DWORD),('mouse',MouseInput)]

        down,up,data={self.buttons.left:(2,4,0),self.buttons.right:(8,16,0),
                      self.buttons.middle:(32,64,0),self.buttons.x1:(128,256,1),
                      self.buttons.x2:(128,256,2)}[button]
        place,self.place=self.place,None
        rows=[Event(0,MouseInput(0,0,data,down if state else up,0,0)) for state in states]
        ahead=0
        if place is not None:
            left,top,wide,high=bounds()
            if left<=place[0]<left+wide and top<=place[1]<top+high:
                ahead=1        # absolute, over all screens; the middle of the pixel, so rounding never leaves it
                rows.insert(0,Event(0,MouseInput(int((place[0]-left+.5)*65536/wide),int((place[1]-top+.5)*65536/high),0,0xC001,0,0)))
        items=(Event*len(rows))(*rows)
        user32=ctypes.WinDLL('user32',use_last_error=True)
        sent=max(0,user32.SendInput(len(rows),items,ctypes.sizeof(Event))-ahead)
        if sent:
            if states[sent-1]:
                self.held_buttons.add(button)
            else:
                self.held_buttons.discard(button)
        if sent!=len(states):
            if sent and len(states)>1:
                if user32.SendInput(1,ctypes.byref(rows[-1]),ctypes.sizeof(Event)):
                    self.held_buttons.discard(button)
            raise InputBlocked(f'클릭 입력 전달 실패 · {sent}/{len(states)}')

    def click_at(self,x,y,button):
        self.move_to(x,y)
        self.stopped()
        self._button_events(button,(True,False))

    def mouse_button(self,button,down):
        if down:
            self.stopped()
        self._button_events(button,(down,))

    def type(self,character):
        self.stopped()
        self.keys.type(character)

    ALIASES={'ctrl_l':'ctrl','ctrl_r':'ctrl','shift_l':'shift','shift_r':'shift','alt_l':'alt','alt_r':'alt','win':'cmd','esc':'esc','return':'enter','pageup':'page_up','pagedown':'page_down'}
    def key(self,name,down):
        key=name if name.startswith('vk:') else self.ALIASES.get(name,name)
        if down:
            self.stopped()
        (self.keys.press if down else self.keys.release)(key)
        if down:self.held[key]=None
        else:self.held.pop(key,None)
    def chord(self,names,down):
        """12-22 (complex 20-node check): every key of a chord in one
        SendInput, downs in order, ups reversed. Stop is checked once before:
        a stop between two downs sent Ctrl alone (down, then up at the stop),
        which reaches the window as a lone modifier (Alt or Win opens a menu)."""
        from win_input import key_inputs,send
        keys=[name if name.startswith('vk:') else self.ALIASES.get(name,name) for name in names]
        if not down:
            keys=keys[::-1]
        if down:
            self.stopped()
        items=[item for key in keys for item in key_inputs(key,down)]
        sent=send(*items)
        if down:
            for key in keys:self.held[key]=None
        elif sent==len(items):
            for key in keys:self.held.pop(key,None)
        if sent!=len(items):
            # Not all of it went out: let go of all of it; what could not be
            # let go stays listed, so release() tries again (T92).
            ups=[item for key in (keys[::-1] if down else keys) for item in key_inputs(key,False)]
            if send(*ups)==len(ups):
                for key in keys:self.held.pop(key,None)
            raise InputBlocked(f'키 입력 전달 실패 · {sent}/{len(items)}')
    def release(self):
        # Reversed: a chord's main key before its modifiers (12-22).
        for k in reversed(list(self.held)):
            try:self.keys.release(k)
            except Exception:pass
        self.held.clear()
        first_error=None
        for button in tuple(self.held_buttons):
            try:
                self.mouse_button(button,False)
            except (OSError,RuntimeError) as error:
                if first_error is None:
                    first_error=error
        if first_error is not None:
            raise first_error
