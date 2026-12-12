"""Deterministic offline benchmark for Image Macro matching.

Builds 1920x1080 screens with one registered template under controlled
changes, plus negative screens.  Writes cases.json + PNGs.
"""
import json, os, random, sys, io
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

OUT = sys.argv[1]
EDITOR = sys.argv[2]
os.makedirs(OUT, exist_ok=True)
W, H = 1920, 1080
rng = random.Random(31337)
nrng = np.random.default_rng(31337)
FONT = "C:/Windows/Fonts/malgun.ttf"
FONTB = "C:/Windows/Fonts/malgunbd.ttf"

WORDS = ["확인", "취소", "시작하기", "다음", "저장", "보상 받기", "전투 시작", "재시도",
         "닫기", "설정", "구매", "자동 사냥", "퀘스트 완료", "건너뛰기", "OK", "Start"]
COLORS = [(52, 120, 246), (40, 167, 69), (220, 53, 69), (255, 193, 7), (108, 117, 125),
          (111, 66, 193), (23, 162, 184), (240, 240, 240)]


def font(size, bold=False):
    return ImageFont.truetype(FONTB if bold else FONT, size)


def button(text, color, scale=1.0, bold=False):
    """Render a button natively at a scale (simulates DPI re-render)."""
    fs = max(6, round(16 * scale))
    f = font(fs, bold)
    l, t, r, b = f.getbbox(text)
    pw, ph = round(18 * scale), round(9 * scale)
    w, h = r - l + 2 * pw, b - t + 2 * ph
    im = Image.new("RGB", (w, h), (30, 30, 34))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=max(2, round(6 * scale)), fill=color,
                        outline=tuple(max(0, c - 40) for c in color), width=max(1, round(scale)))
    fg = (20, 20, 20) if sum(color) > 500 else (255, 255, 255)
    d.text((pw - l, ph - t), text, font=f, fill=fg)
    return im


def icon(kind, color, scale=1.0):
    s = max(8, round(22 * scale))
    im = Image.new("RGB", (s, s), (245, 245, 245))
    d = ImageDraw.Draw(im)
    m = max(1, round(3 * scale))
    if kind == 0:
        d.ellipse((m, m, s - m - 1, s - m - 1), fill=color)
        d.line((s // 2, m * 2, s // 2, s - 2 * m), fill=(255, 255, 255), width=max(1, round(2 * scale)))
    elif kind == 1:
        d.polygon([(s // 2, m), (s - m - 1, s - m - 1), (m, s - m - 1)], fill=color)
    elif kind == 2:
        d.rectangle((m, m, s - m - 1, s - m - 1), outline=color, width=max(1, round(2 * scale)))
        d.line((m, m, s - m - 1, s - m - 1), fill=color, width=max(1, round(2 * scale)))
    else:
        d.rectangle((m, s // 3, s - m - 1, s - m - 1), fill=color)
        d.rectangle((s // 3, m, 2 * s // 3, s // 3), fill=color)
    return im


def texture(seed, w, h):
    g = np.random.default_rng(seed)
    base = g.random((h // 8 + 2, w // 8 + 2, 3)).astype(np.float32)
    big = np.array(Image.fromarray((base * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC), np.float32)
    big += g.normal(0, 10, big.shape)
    return Image.fromarray(np.clip(big, 0, 255).astype(np.uint8))


def desktop(seed, editor, exclude=None):
    """A busy screen: panels, many decoy buttons/icons, a photo texture, the editor."""
    r = random.Random(seed)
    im = Image.new("RGB", (W, H), (32, 33, 36))
    d = ImageDraw.Draw(im)
    for _ in range(6):
        x, y = r.randrange(0, W - 300), r.randrange(0, H - 200)
        d.rectangle((x, y, x + r.randrange(200, 600), y + r.randrange(120, 400)),
                    fill=tuple(r.randrange(20, 90) for _ in range(3)))
    im.paste(texture(seed, 420, 300), (r.randrange(0, W - 420), r.randrange(0, H - 300)))
    for _ in range(40):
        wd, co = r.choice(WORDS), r.choice(COLORS)
        if exclude and exclude[0] == "button" and (wd, co) == exclude[1][:2]:
            continue
        b = button(wd, co)
        im.paste(b, (r.randrange(0, W - b.width), r.randrange(0, H - b.height)))
    for _ in range(25):
        k, co = r.randrange(4), r.choice(COLORS)
        if exclude and exclude[0] == "icon" and (k, co) == exclude[1][:2]:
            continue
        ic = icon(k, co)
        im.paste(ic, (r.randrange(0, W - ic.width), r.randrange(0, H - ic.height)))
    for _ in range(30):
        d.text((r.randrange(0, W - 200), r.randrange(0, H - 30)), r.choice(WORDS) + " " + str(r.randrange(999)),
               font=font(r.choice([12, 14, 18])), fill=(200, 200, 200))
    if editor is not None:
        e = editor.resize((editor.width // 2, editor.height // 2), Image.LANCZOS)
        im.paste(e, (W - e.width - 10, H - e.height - 10))
    return im


def degrade(img, kind):
    if kind == "bright":
        return ImageEnhance.Brightness(img).enhance(1.12)
    if kind == "noise":
        a = np.asarray(img, np.float32) + nrng.normal(0, 5, (img.height, img.width, 3))
        return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if kind == "jpeg":
        buf = io.BytesIO(); img.save(buf, "JPEG", quality=70); buf.seek(0)
        return Image.open(buf).convert("RGB")
    if kind == "blur":
        return img.filter(ImageFilter.GaussianBlur(0.8))
    return img


def free_spot(occupied, w, h, r):
    for _ in range(500):
        x, y = r.randrange(0, W - w), r.randrange(0, H - h)
        if all(x + w + 4 < a or a + c + 4 < x or y + h + 4 < b or b + d + 4 < y for a, b, c, d in occupied):
            return x, y
    raise RuntimeError("no spot")


editor = Image.open(EDITOR).convert("RGB")
cases = []
SCALES = {"exact": 1.0, "scale80": .8, "scale125": 1.25, "scale150": 1.5}
DEGR = ["bright", "noise", "jpeg", "blur"]


def add(name, screen, template, truth, group, kind, expect):
    sid = f"{len(cases):04d}"
    screen.save(f"{OUT}/{sid}_screen.png")
    template.save(f"{OUT}/{sid}_tmpl.png")
    cases.append(dict(id=sid, name=name, group=group, kind=kind, expect=expect, truth=truth))


# ---------- Group A: synthetic buttons / icons (natively re-rendered at scale) ----------
targets = []
for i in range(10):
    targets.append(("button", (rng.choice(WORDS), rng.choice(COLORS), i % 3 == 0)))
for i in range(6):
    color = rng.choice(COLORS)
    # A (240,240,240) icon on its (245,245,245) tile has no visible shape.
    targets.append(("icon", (i % 4, (108, 117, 125) if color == (240, 240, 240) else color)))

for ti, (tk, args) in enumerate(targets):
    make = (lambda s, a=args: button(a[0], a[1], s, a[2])) if tk == "button" else (lambda s, a=args: icon(a[0], a[1], s))
    tmpl = make(1.0)
    for kind in list(SCALES) + DEGR + ["absent", "decoy", "double"]:
        r = random.Random(299991 + ti * 100 + len(kind))
        base = desktop(ti * 7 + 150001, editor, (tk, args))
        # Remove accidental exact copies of the target from the background.
        if tk == "button":
            words_ok = True
        occ = []
        truth = None
        if kind in SCALES:
            t = make(SCALES[kind])
            x, y = free_spot(occ, t.width, t.height, r)
            base.paste(t, (x, y)); truth = [[x, y, t.width, t.height]]
            screen = base; expect = "found"
        elif kind in DEGR:
            x, y = free_spot(occ, tmpl.width, tmpl.height, r)
            base.paste(tmpl, (x, y)); truth = [[x, y, tmpl.width, tmpl.height]]
            screen = degrade(base, kind); expect = "found"
        elif kind == "absent":
            screen = base; expect = "none"
        elif kind == "decoy":
            # Same style, different content: a near-duplicate that must not be clicked.
            if tk == "button":
                other = next(w for w in WORDS if w != args[0] and len(w) == len(args[0])) \
                    if any(w != args[0] and len(w) == len(args[0]) for w in WORDS) else args[0] + "!"
                t = button(other, args[1], 1.0, args[2])
            else:
                t = icon((args[0] + 1) % 4, args[1])
            x, y = free_spot(occ, t.width, t.height, r)
            base.paste(t, (x, y)); screen = base; expect = "none"
        else:  # double
            x, y = free_spot(occ, tmpl.width, tmpl.height, r); occ.append((x, y, tmpl.width, tmpl.height))
            x2, y2 = free_spot(occ, tmpl.width, tmpl.height, r)
            base.paste(tmpl, (x, y)); base.paste(tmpl, (x2, y2))
            truth = [[x, y, tmpl.width, tmpl.height], [x2, y2, tmpl.width, tmpl.height]]
            screen = base; expect = "double"
        add(f"{tk}{ti}", screen, tmpl, truth, "A_ui", kind, expect)

# ---------- Group B: crops of the real editor screenshot (whole window rescaled) ----------
crops = []
gray = np.asarray(editor.convert("L"), np.float32)
tries = 0
while len(crops) < 10 and tries < 2000:
    tries += 1
    w, h = rng.choice([(40, 40), (90, 30), (140, 36), (200, 60), (120, 120)])
    x, y = rng.randrange(0, editor.width - w), rng.randrange(0, editor.height - h)
    patch = gray[y:y + h, x:x + w]
    if patch.std() < 25:
        continue
    if any(abs(x - a) < 60 and abs(y - b) < 60 for a, b, *_ in crops):
        continue
    crops.append((x, y, w, h))

import cv2


def duplicates(cx, cy, cw, ch):
    """Other places in the editor that are pixel-identical to the crop (repeated rows)."""
    g = cv2.cvtColor(np.asarray(editor), cv2.COLOR_RGB2GRAY)
    t = g[cy:cy + ch, cx:cx + cw]
    sc = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
    out = []
    ys, xs = np.where(sc >= .95)
    for x, y in sorted(zip(xs.tolist(), ys.tolist()), key=lambda p: -sc[p[1], p[0]]):
        if abs(x - cx) < cw // 2 and abs(y - cy) < ch // 2:
            continue
        if any(abs(x - a) < cw // 2 and abs(y - b) < ch // 2 for a, b in out):
            continue
        diff = np.abs(np.asarray(editor)[y:y + ch, x:x + cw].astype(int) - np.asarray(editor)[cy:cy + ch, cx:cx + cw]).mean()
        if diff < 4:
            out.append((x, y))
    return out


def replace_text(e, cx, cy, cw, ch):
    """Decoy: the label inside the crop is replaced by different text (meaningful change)."""
    e = e.copy()
    a = np.asarray(e)[cy:cy + ch, cx:cx + cw]
    g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    lum = np.median(g)
    ink = (g < lum - 60) | (g > lum + 60)
    d = ImageDraw.Draw(e)
    if ink.sum() >= 20:
        ys, xs = np.where(ink)
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max(), ys.max()
        bg = tuple(int(v) for v in np.median(a[~ink], axis=0))
        fg = tuple(int(v) for v in a[ink][np.argmax(np.abs(g[ink].astype(int) - int(lum)))])
        d.rectangle((cx + x0, cy + y0, cx + x1, cy + y1), fill=bg)
        f = font(max(8, int((y1 - y0 + 1) * .8)), True)
        d.text((cx + x0, cy + y0), "취소함" if x1 - x0 > 30 else "취", font=f, fill=fg)
    else:
        e.paste(Image.fromarray(a[:, ::-1].copy()), (cx, cy))
    return e


for ci, (cx, cy, cw, ch) in enumerate(crops):
    tmpl = editor.crop((cx, cy, cx + cw, cy + ch))
    dups = duplicates(cx, cy, cw, ch)
    for kind in list(SCALES) + DEGR + ["absent", "decoy"]:
        r = random.Random(1000 + ci * 10 + len(kind))
        base = desktop(160500 + ci, None)
        truth = None
        s = SCALES.get(kind, 1.0)
        if kind == "absent":
            screen = base; expect = "none"
        else:
            e = editor if s == 1 else editor.resize((round(editor.width * s), round(editor.height * s)),
                                                     Image.LANCZOS)
            if kind == "decoy":
                e = replace_text(e, cx, cy, cw, ch)
            ex, ey = r.randrange(0, W - e.width), r.randrange(0, H - e.height)
            base.paste(e, (ex, ey))
            truth = [[ex + round(px * s), ey + round(py * s), round(cw * s), round(ch * s)]
                     for px, py in [(cx, cy)] + dups]
            screen = degrade(base, kind) if kind in DEGR else base
            if kind == "decoy":
                expect = "none" if not dups else "dup_decoy"
            else:
                expect = "double" if dups else "found"
        add(f"crop{ci}", screen, tmpl, truth, "B_editor", kind, expect)

# ---------- Group C: photo/texture patches ----------
for pi in range(6):
    src = texture(29000 + pi, 400, 300)
    w, h = rng.choice([(64, 64), (100, 80), (150, 120)])
    x0, y0 = rng.randrange(0, 400 - w), rng.randrange(0, 300 - h)
    tmpl = src.crop((x0, y0, x0 + w, y0 + h))
    for kind in list(SCALES) + DEGR + ["absent"]:
        r = random.Random(3000 + pi * 10 + len(kind))
        base = desktop(170800 + pi, editor)
        s = SCALES.get(kind, 1.0)
        if kind == "absent":
            add(f"photo{pi}", base, tmpl, None, "C_photo", kind, "none"); continue
        p = src if s == 1 else src.resize((round(400 * s), round(300 * s)), Image.LANCZOS)
        ex, ey = r.randrange(0, W - p.width), r.randrange(0, H - p.height)
        base.paste(p, (ex, ey))
        truth = [[ex + round(x0 * s), ey + round(y0 * s), round(w * s), round(h * s)]]
        add(f"photo{pi}", degrade(base, kind) if kind in DEGR else base, tmpl, truth, "C_photo", kind, "found")

json.dump(cases, open(f"{OUT}/cases.json", "w"), ensure_ascii=False, indent=0)
print(len(cases), "cases")
