"""Show test images on the real monitors and capture them with the app's capture path.

Usage: python live_capture.py <src> <out_dir>
Writes frame PNGs, templates and truth.json (desktop coordinates). No clicks.
"""
import ctypes, json, os, random, sys, time
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
src, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, src)
os.makedirs(out, exist_ok=True)
import tkinter as tk
from PIL import Image, ImageTk
import desktop
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_accuracy_helpers import button, icon

monitors = desktop.monitors()
src_mon = max(monitors, key=lambda m: m['dpi'])          # register on the 150% monitor
other = [m for m in monitors if m is not src_mon]
r = random.Random(7)
WORDS = ['확인', '설정', '보상 받기', '전투 시작', '다음', '자동 사냥']
COLORS = [(52, 120, 246), (40, 167, 69), (220, 53, 69), (111, 66, 193)]
root = tk.Tk(); root.withdraw()
cases = []
trial = 0
for word in WORDS:
    for color in COLORS[:2]:
        s_scale = src_mon['dpi'] / 96
        template = button(word, color, s_scale)
        for mon in [src_mon] + other:
            for kind in ('target', 'other_color', 'other_word'):
                scale = mon['dpi'] / 96
                mx, my, mw, mh = mon['rect']
                W, H = 820, 420
                canvas = Image.new('RGB', (W, H), (32, 33, 36))
                # distractors always present
                alt = COLORS[(COLORS.index(color) + 1) % len(COLORS)]
                pieces = [button(word, alt, scale), button(WORDS[(WORDS.index(word)+1) % len(WORDS)], color, scale),
                          icon(color, scale)]
                if kind == 'target':
                    pieces.insert(0, button(word, color, scale))
                taken = []
                boxes = []
                for p in pieces:
                    for _ in range(200):
                        x, y = r.randrange(10, W - p.width - 10), r.randrange(10, H - p.height - 10)
                        if all(x+p.width+8 < a or a+c+8 < x or y+p.height+8 < b or b+d+8 < y for a, b, c, d in taken):
                            break
                    taken.append((x, y, p.width, p.height)); canvas.paste(p, (x, y)); boxes.append((x, y, p.width, p.height))
                wx, wy = mx + (mw - W)//2, my + (mh - H)//2
                win = tk.Toplevel(root); win.overrideredirect(True); win.attributes('-topmost', True)
                win.geometry(f'{W}x{H}+{wx}+{wy}')
                photo = ImageTk.PhotoImage(canvas, master=win)
                tk.Label(win, image=photo, borderwidth=0).pack()
                win.update(); ctypes.windll.dwmapi.DwmFlush(); time.sleep(.25); win.update()
                frame = desktop.capture()
                win.destroy(); root.update()
                cid = f'{trial:03d}'; trial += 1
                frame.save(f'{out}/{cid}_frame.png'); template.save(f'{out}/{cid}_tmpl.png')
                bx, by, *_ = desktop.bounds()
                truth = None
                if kind == 'target':
                    x, y, w, h = boxes[0]; truth = [wx + x, wy + y, w, h]
                cases.append(dict(id=cid, word=word, color=color, monitor=mon['device'], dpi=mon['dpi'],
                                  source_dpi=src_mon['dpi'], kind=kind, truth=truth, origin=[bx, by],
                                  monitors=monitors))
json.dump(cases, open(f'{out}/truth.json', 'w', encoding='utf-8'), ensure_ascii=False)
print(len(cases), 'captures')
