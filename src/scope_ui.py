"""Screen helpers for choosing where a step looks.

Monitor numbers are shown only while the choice is open, and a scope is shown
only when the user asks for it: nothing stays drawn on the screen. Both
windows are excluded from screen capture, so they never reach recognition.
"""
import ctypes
import tkinter as tk
from search_scope import monitor_number, ordered

user = ctypes.windll.user32
HWND_TOPMOST = -1
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0010, 0x0040


def _place(window, x, y, w, h):
    window.update_idletasks()
    hwnd = user.GetAncestor(window.winfo_id(), 2)
    if hwnd:
        user.SetWindowPos(hwnd, HWND_TOPMOST, int(x), int(y), int(w), int(h), SWP_NOACTIVATE | SWP_SHOWWINDOW)
        user.SetWindowDisplayAffinity(hwnd, 0x11)


def _panel(app, color):
    window = tk.Toplevel(app)
    window.withdraw()
    window.overrideredirect(True)
    window.attributes('-topmost', True)
    window.configure(bg=color)
    return window


def show_numbers(app, displays):
    """A large number on each monitor. Returns a function that removes them."""
    windows = []
    for m in ordered(displays):
        x, y, w, h = m['rect']
        window = _panel(app, '#14243d')
        number = monitor_number(m['device']) or len(windows) + 1
        tk.Label(window, text=str(number), bg='#14243d', fg='white',
                 font=('맑은 고딕', 54, 'bold'), padx=34, pady=6).pack()
        window.deiconify()
        window.update_idletasks()
        size = window.winfo_reqwidth(), window.winfo_reqheight()
        _place(window, x + 40, y + 40, *size)
        windows.append(window)

    def close():
        for window in windows:
            if window.winfo_exists():
                window.destroy()
    return close


def flash(app, rect, seconds=1.0, color='#ffb000', width=5):
    """Draw the scope's border for a moment, then remove it."""
    x, y, w, h = rect
    edges = [(x - width, y - width, w + 2 * width, width), (x - width, y + h, w + 2 * width, width),
             (x - width, y, width, h), (x + w, y, width, h)]
    windows = []
    for ex, ey, ew, eh in edges:
        window = _panel(app, color)
        window.deiconify()
        _place(window, ex, ey, max(1, ew), max(1, eh))
        windows.append(window)
    app.after(int(seconds * 1000), lambda: [window.destroy() for window in windows if window.winfo_exists()])
