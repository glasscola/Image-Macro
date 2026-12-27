"""Screen selection and window-relative coordinates on Windows."""
import ctypes
from ctypes import wintypes as win
import gc
import os
import time
import tkinter as tk

from PIL import ImageTk
import desktop
import message_box as messagebox
from selection_capture import capture_visible_desktop
from automation_errors import TargetUnavailable
from error_report import report

user = ctypes.windll.user32
user.GetAncestor.argtypes = [win.HWND, win.UINT]
user.GetAncestor.restype = win.HWND
user.WindowFromPoint.argtypes = [win.POINT]
user.WindowFromPoint.restype = win.HWND
user.GetForegroundWindow.restype = win.HWND
user.FindWindowW.argtypes = [win.LPCWSTR, win.LPCWSTR]
user.FindWindowW.restype = win.HWND
user.GetWindowThreadProcessId.argtypes = [win.HWND,ctypes.POINTER(win.DWORD)]
user.ClientToScreen.argtypes = [win.HWND,ctypes.POINTER(win.POINT)]
user.IsWindowVisible.argtypes = [win.HWND]
user.IsIconic.argtypes = [win.HWND]
user.GetClientRect.argtypes=[win.HWND,ctypes.POINTER(win.RECT)]
user.IsWindow.argtypes = [win.HWND]
user.ShowWindow.argtypes = [win.HWND,ctypes.c_int]
user.GetDpiForWindow.argtypes = [win.HWND]
kernel=ctypes.windll.kernel32
kernel.OpenProcess.argtypes=[win.DWORD,win.BOOL,win.DWORD]
kernel.OpenProcess.restype=win.HANDLE
kernel.CloseHandle.argtypes=[win.HANDLE]
kernel.QueryFullProcessImageNameW.argtypes=[win.HANDLE,win.DWORD,win.LPWSTR,ctypes.POINTER(win.DWORD)]


def executable(pid):
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle:
        return ''
    try:
        path=ctypes.create_unicode_buffer(1024)
        size=win.DWORD(len(path))
        return path.value.lower() if kernel.QueryFullProcessImageNameW(handle,0,path,ctypes.byref(size)) else ''
    finally:
        kernel.CloseHandle(handle)
user.SetForegroundWindow.argtypes = [win.HWND]
user.GetTopWindow.argtypes = [win.HWND]
user.GetTopWindow.restype = win.HWND
user.GetWindow.argtypes = [win.HWND, win.UINT]
user.GetWindow.restype = win.HWND
user.SetWindowDisplayAffinity.argtypes = [win.HWND, win.DWORD]
user.SetWindowPos.argtypes = [win.HWND, win.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, win.UINT]


def window_info(handle):
    if not handle:
        return None
    handle = user.GetAncestor(handle, 2) or handle
    pid = win.DWORD()
    user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    title = ctypes.create_unicode_buffer(1024)
    kind = ctypes.create_unicode_buffer(256)
    user.GetWindowTextW(handle, title, len(title))
    user.GetClassNameW(handle, kind, len(kind))
    return dict(handle=handle, pid=pid.value, title=title.value, kind=kind.value)


def pointer_window(x, y):
    return window_info(user.WindowFromPoint(win.POINT(x, y)))


def root_window_at(x,y):
    hwnd=user.WindowFromPoint(win.POINT(x,y))
    return user.GetAncestor(hwnd,2) if hwnd else None


def screen_point(x, y, origin=None):
    pt = win.POINT()
    if origin is None:
        user.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    point = win.POINT(int(x), int(y))
    if not user.ClientToScreen(origin, ctypes.byref(point)):
        raise RuntimeError('기록한 창의 위치를 읽을 수 없어요.')
    return point.x, point.y


def client_size(hwnd):
    rect=win.RECT()
    if user.GetClientRect(hwnd,ctypes.byref(rect)):
        return [rect.right-rect.left,rect.bottom-rect.top]
    return None


def attach(point, window):
    if not window or not window['title'] or window['pid'] == os.getpid():
        return None
    try:
        x,y=screen_point(0,0,window['handle'])
    except RuntimeError:
        return None
    return dict(window,dx=int(point[0])-x,dy=int(point[1])-y,
                dpi=user.GetDpiForWindow(window['handle']) or 96,
                client_size=client_size(window['handle']))


def find_window(anchor):
    hwnd = anchor['handle']
    live = window_info(hwnd)
    if not live or not all(live[k] == anchor[k] for k in ('pid','kind')):
        hwnd = user.FindWindowW(anchor['kind'], anchor['title'])
        if not hwnd and anchor.get('exe'):
            candidates=[]
            callback_type=ctypes.WINFUNCTYPE(win.BOOL,win.HWND,win.LPARAM)
            @callback_type
            def collect(h,_):
                if user.IsWindowVisible(h):
                    info=window_info(h)
                    if info['title'] and info['kind']==anchor['kind'] and executable(info['pid'])==anchor['exe']:
                        candidates.append(h)
                return True
            user.EnumWindows(collect,0)
            if len(candidates)>1:
                raise RuntimeError(f'대상 창이 여러 개예요 · 클릭 위치를 다시 지정하세요 · {anchor["title"]}')
            hwnd=candidates[0] if candidates else None
        if not hwnd:
            raise TargetUnavailable(f'기록한 창을 열어 주세요 · {anchor["title"]}')
    if not user.IsWindowVisible(hwnd):
        raise TargetUnavailable(f'기록한 창을 화면에 표시해 주세요 · {anchor["title"]}')
    return hwnd


def focus_window(target):
    hwnd=find_window(target)
    if user.IsIconic(hwnd):
        user.ShowWindow(hwnd,9)
    if user.GetForegroundWindow()!=hwnd:
        user.SetForegroundWindow(hwnd)
    if user.GetForegroundWindow()!=hwnd:
        raise TargetUnavailable(f'기록한 창을 활성화해 주세요 · {target["title"]}')


def resolve(anchor,require_visible=True,*,activate=False,wait_if_covered=None):
    hwnd=find_window(anchor)
    if activate:
        if user.IsIconic(hwnd):
            user.ShowWindow(hwnd,9)
        if user.GetForegroundWindow()!=hwnd:
            user.SetForegroundWindow(hwnd)
    ratio=(user.GetDpiForWindow(hwnd) or 96)/anchor.get('dpi',user.GetDpiForWindow(hwnd) or 96)
    # Some windows retain their physical size across a DPI change. Apply
    # DPI scaling only when the window itself resized in the same proportion.
    previous=anchor.get('client_size')
    current=client_size(hwnd)
    if not previous or not current or any(abs(after-max(1,before)*ratio)>max(3,before*.05)
                                           for before,after in zip(previous,current)):
        ratio=1
    try:
        point=screen_point(round(anchor['dx']*ratio),round(anchor['dy']*ratio),hwnd)
    except RuntimeError as error:
        raise TargetUnavailable(str(error)) from error
    if wait_if_covered is not None:
        wait_if_covered(*point)
    hit = pointer_window(*point)
    if require_visible and (not hit or hit['handle'] != hwnd):
        raise TargetUnavailable(f'기록한 위치가 다른 창에 가려져 있어요 · {anchor["title"]}')
    return point


def exclude(widget, value=True):
    widget.update_idletasks()
    hwnd = user.GetAncestor(widget.winfo_id(), 2)
    return bool(user.SetWindowDisplayAffinity(hwnd, 0x11 if value else 0))


def hide(window):
    """Off the screen at once. Windows lets a window fade away, and what is
    read from the screen meanwhile still shows it (12-25): no fading for this
    one, and for what belongs to it."""
    put, handles = ctypes.windll.dwmapi.DwmSetWindowAttribute, []
    try:
        for w in (window, *(w for w in window.winfo_children() if isinstance(w, tk.Toplevel))):
            handles.append(win.HWND(user.GetAncestor(w.winfo_id(), 2)))
        for h in handles:
            put(h, 3, ctypes.byref(ctypes.c_int(1)), 4)
        window._root().after(900, lambda: [put(h, 3, ctypes.byref(ctypes.c_int(0)), 4) for h in handles])
    except (AttributeError, OSError, tk.TclError):
        pass
    window.withdraw()


def when_gone(app, area, then, longest=.6):
    """then() as soon as the hidden windows have left the screen: the place
    where they stood no longer changes. A video behind them ends the wait
    after `longest` seconds."""
    from desktop_capture import capture_rectangle
    began, before = time.monotonic(), None

    def look():
        nonlocal before
        try:
            for _ in range(2):
                ctypes.windll.dwmapi.DwmFlush()
            now = capture_rectangle(*area).tobytes() if area else b''
        except Exception:
            now = None                      # not readable: the longest wait
        if now is not None and now == before or time.monotonic() - began > longest:
            then()
            return
        before = now
        app.after(25, look)
    app.after(40, look)


def shown_area(window):
    """The part of the monitors this window covers, or None."""
    x, y, w, h = desktop.bounds()
    left, top = max(x, window.winfo_rootx()), max(y, window.winfo_rooty())
    right, low = min(x + w, window.winfo_rootx() + window.winfo_width()), min(y + h, window.winfo_rooty() + window.winfo_height())
    return (left, top, right - left, low - top) if window.winfo_viewable() and right - left > 1 and low - top > 1 else None


TRACED = ('drag', 'path')      # what is drawn with the button held


def select_screen(app, mode, callback, cancelled=lambda: None):
    """callback(...) with what was chosen; cancelled() after Esc or an error."""
    area = shown_area(app)
    hide(app)
    app.update_idletasks()

    def start():
        try:
            x, y, w, h = desktop.bounds()
            displays = desktop.monitors()
            frame = capture_visible_desktop((x, y, w, h), displays)
        except Exception as err:
            app.deiconify()
            messagebox.showerror('화면 선택', report('화면 선택', err), parent=app)
            cancelled()
            return
        overlay = tk.Toplevel(app)
        overlay.withdraw()
        overlay.overrideredirect(True)
        overlay.geometry(f'{w}x{h}+0+0')
        overlay.attributes('-topmost', True)
        overlay.configure(cursor='crosshair')
        canvas = tk.Canvas(overlay, highlightthickness=0, cursor='crosshair')
        canvas.pack(fill='both', expand=True)
        overlay.photos = []
        for monitor in displays:
            mx,my,mw,mh=monitor['rect']
            left,top=mx-x,my-y
            tile=frame.crop((left,top,left+mw,top+mh))
            photo=ImageTk.PhotoImage(tile,master=overlay)
            overlay.photos.append(photo)
            canvas.create_image(left,top,image=photo,anchor='nw')
        overlay.update_idletasks()
        start_point = None
        marker = None
        drag_path = []
        drawn = []              # x, y, x, y … of the line on the screen
        drag_started = 0

        def xy():
            px, py = screen_point(0, 0)
            return px-x, py-y

        from pointer_hint import Hint
        hint = Hint(canvas,mode,[(a-x,b-y,a-x+c,b-y+d) for a,b,c,d in (m['rect'] for m in displays)] or [(0,0,w,h)])
        hint.follow(*xy())
        canvas.bind('<Motion>',lambda _:hint.follow(*xy()))

        def down(_):
            nonlocal start_point, marker, drag_started
            hint.hide()
            start_point = xy()
            canvas.delete('pick')
            if mode == 'image':
                marker = canvas.create_rectangle(*start_point,*start_point,outline='#0F5CE8',width=3,tags='pick')
            elif mode in TRACED:
                drag_path.clear()
                drawn[:] = start_point
                drag_started = time.monotonic()
                marker = canvas.create_line(*start_point,*start_point,fill='#0F5CE8',width=4,arrow='last',
                                            capstyle='round',joinstyle='round',tags='pick')
                r = 7                       # where the way begins
                canvas.create_oval(start_point[0]-r,start_point[1]-r,start_point[0]+r,start_point[1]+r,
                                   fill='#169650',outline='white',width=2,tags='pick')

        def move(_):
            if marker and start_point is not None:
                px,py=xy()
                if mode in TRACED:          # the way as it is drawn, not a straight line
                    if abs(px-drawn[-2])+abs(py-drawn[-1])>=2:
                        drawn.extend((px,py))
                        canvas.coords(marker,*(drawn if len(drawn)>=4 else (*drawn,px,py)))
                    elapsed=time.monotonic()-drag_started
                    if not drag_path or elapsed-drag_path[-1][1]>=.016:
                        drag_path.append(((px+x,py+y),elapsed))
                else:
                    canvas.coords(marker,*start_point,px,py)

        def finish(_=None):
            if _ is None or start_point is None:
                overlay.destroy()
                app.deiconify()
                cancelled()
                return
            end = xy()
            a, b = start_point, end
            if mode == 'image':
                x0,x1 = sorted((max(0,min(w,v)) for v in (a[0],b[0])))
                y0,y1 = sorted((max(0,min(h,v)) for v in (a[1],b[1])))
                if min(x1-x0,y1-y0)<4:
                    return
                result = (frame.crop((x0,y0,x1,y1)),(x0+x,y0+y,x1-x0,y1-y0))
                cx, cy = x+(x0+x1)//2, y+(y0+y1)//2
                try:
                    from window_scope import describe, handle_at, rect_of
                    handle = handle_at(cx, cy)
                    window, around = (describe(handle), rect_of(handle)) if handle else (None, None)
                except Exception:
                    handle = window = around = None
                overlay.destroy()
                control = None
                if handle:
                    # Asked now: the overlay is gone and this app is still hidden.
                    try:
                        from ui_target import describe as describe_control
                        control = describe_control(cx, cy, result[1], handle)
                    except Exception:
                        control = None
                # The capture dialog checks the new image against this screen.
                app.last_selection = dict(frame=frame, origin=(x,y), displays=displays,
                                          rect=result[1], window=window, control=control, window_rect=around, handle=handle)
                app.deiconify()
                callback(*result)
                app.last_selection = None   # a picture of all monitors: only who took it keeps it
            else:
                if mode == 'drag' and max(abs(b[0]-a[0]),abs(b[1]-a[1])) < 4:
                    canvas.delete('pick')       # only a click: a drag from a place to itself was made of it (12-27)
                    hint.follow(*b)
                    return
                overlay.destroy()
                points = [(p[0]+x,p[1]+y) for p in (a,b)]
                try:
                    if mode in TRACED:
                        drag_path.append((points[-1],time.monotonic()-drag_started))
                        callback(frame,(x,y),points,path=drag_path)
                    else:
                        callback(frame,(x,y),points)
                finally:
                    app.deiconify()         # whatever went wrong: the windows never stay away (T133)

        canvas.bind('<Button-1>',down)
        canvas.bind('<B1-Motion>',move)
        canvas.bind('<ButtonRelease-1>',finish)
        overlay.bind('<Escape>',lambda _:finish())
        overlay.deiconify()
        overlay.update_idletasks()
        hwnd = user.GetAncestor(overlay.winfo_id(),2)
        # Place above other always-on-top windows as well as normal windows.
        if not hwnd or not user.SetWindowPos(hwnd,-1,x,y,w,h,0x0050):
            overlay.destroy()
            app.deiconify()
            messagebox.showerror('화면 선택','선택창을 화면 맨 위에 표시할 수 없어요.',parent=app)
            return
        user.SetForegroundWindow(hwnd)
        overlay.focus_force()
        overlay.grab_set()

        # New topmost windows can appear after selection begins. Only raise
        # this overlay while its own modal grab is active; never take focus
        # back from the user's other applications.
        raise_timer = None

        def keep_above():
            nonlocal raise_timer
            raise_timer = None
            if overlay.grab_current() != overlay:
                return
            ahead=user.GetTopWindow(None)
            while ahead and ahead!=hwnd and not user.IsWindowVisible(ahead):
                ahead=user.GetWindow(ahead,2)
            if ahead and ahead!=hwnd:
                user.SetWindowPos(hwnd,-1,0,0,0,0,0x0013)
            raise_timer = overlay.after(90,keep_above)

        def stop_raising(event):
            if event.widget != overlay:
                return
            if raise_timer is not None:
                overlay.after_cancel(raise_timer)
            overlay.photos.clear()          # as large as all monitors: not left until Python tidies up by itself
            app.after(400, gc.collect)

        overlay.bind('<Destroy>', stop_raising, add='+')
        raise_timer = overlay.after(90,keep_above)

    when_gone(app, area, start)
