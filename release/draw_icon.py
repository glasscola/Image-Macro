"""Draws src/image-macro.ico: a picture and a pointer on blue. The program's own
drawing (12-27), so its origin is on record: docs/licenses/LICENSES.md."""
from pathlib import Path

from PIL import Image, ImageDraw

SIZES = (16, 24, 32, 48, 64, 128, 256)
BLUE, LINE, SUN, POINTER, EDGE = (36, 79, 208), (255, 255, 255), (184, 214, 255), (214, 230, 255), (18, 52, 140)


def drawing(size):
    """In a square of 100, drawn eight times as large and made small. Small ones have thicker lines and no sun."""
    k = size * 8 / 100
    small = size <= 24
    im = Image.new('RGBA', (size * 8, size * 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    at = lambda *xy: [v * k for v in xy]
    wide = 9 if small else 6 if size <= 48 else 5
    d.rounded_rectangle(at(1, 1, 99, 99), 22 * k, fill=BLUE)
    left, top, right, low = (14, 18, 86, 78) if small else (18, 21, 82, 75)
    d.rounded_rectangle(at(left, top, right, low), 9 * k, outline=LINE, width=round(wide * k))
    if not small:
        d.ellipse(at(29, 31, 40, 42), fill=SUN)
    hills = [(left + 4, 64), (39, 46), (50, 58), (64, 43), (right - 4, 58)]
    points = [tuple(at(*p)) for p in hills]
    d.line(points, fill=LINE, width=round(wide * k), joint='curve')
    for x, y in points[1:-1]:
        r = wide * k / 2
        d.ellipse((x - r, y - r, x + r, y + r), fill=LINE)
    tip = [(60, 60), (91, 73), (77, 78), (71, 92)]
    d.polygon([tuple(at(*p)) for p in tip], fill=POINTER)
    d.line([tuple(at(*p)) for p in (*tip, tip[0], tip[1])], fill=EDGE, width=round(3 * k), joint='curve')
    return im.resize((size, size), Image.LANCZOS)


if __name__ == '__main__':
    pictures = [drawing(size) for size in SIZES]
    pictures[-1].save(Path(__file__).parents[1] / 'src' / 'image-macro.ico', sizes=[(s, s) for s in SIZES], append_images=pictures[:-1])
