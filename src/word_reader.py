"""Reading the words of a captured picture, to propose a name or the phrase to
look for. The person sees and can correct what was read; a click is never
decided here (recognition_text.py does that with Windows' own reading).

Two PaddleOCR models (PP-OCRv5 mobile, Apache-2.0: docs/licenses/LICENSES.md),
one finding lines of text and one reading a line in Korean, English and
numbers, run by the OpenCV that is in the program anyway. Nothing leaves the PC."""
import hashlib
import re
import threading

import cv2
import numpy as np

import small_nets

SURE = .72                  # a line read with less certainty is not proposed
SIDES = (160, 320, 640, 960)            # the sizes the finding network is given
WIDTHS = (320, 640, 1280, 2560)         # and the reading one
SAME = .95                  # says(): read with this certainty or not at all
_signs, _said, _lock = None, {}, threading.Lock()


def _alphabet():
    global _signs
    if _signs is None:
        with open(small_nets.path('words.txt'), encoding='utf-8') as f:
            _signs = [''] + [line.rstrip('\n') for line in f] + [' ']
    return _signs


def _edge_color(rgb):
    ring = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
    return [int(v) for v in np.median(ring, axis=0)]


def _find(rgb):
    """Boxes (x, y, w, h) of the lines of text in a picture."""
    h, w = rgb.shape[:2]
    H, W = (next(v for v in SIDES if v >= n) for n in (h, w))
    image = cv2.copyMakeBorder(rgb, 0, H - h, 0, W - w, cv2.BORDER_REPLICATE)[..., ::-1].astype(np.float32) / 255
    data = ((image - (.485, .456, .406)) / (.229, .224, .225)).transpose(2, 0, 1)[None].astype(np.float32)
    sure = small_nets.run('words_find.onnx', data)[0, 0]
    shapes, _ = cv2.findContours(np.uint8(sure > .3), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for shape in shapes:
        x, y, bw, bh = cv2.boundingRect(shape)
        if min(bw, bh) < 3:
            continue
        inside = np.zeros((bh, bw), np.uint8)
        cv2.drawContours(inside, [shape - (x, y)], -1, 1, -1)
        if cv2.mean(sure[y:y + bh, x:x + bw], inside)[0] < .5:
            continue
        more = bw * bh * 1.6 / (2 * (bw + bh))          # the network marks the middle of a line only
        a, b = max(0, int(x - more)), max(0, int(y - more))
        c, d = min(w, int(x + bw + more + 1)), min(h, int(y + bh + more + 1))
        if c - a > 4 and d - b > 4:
            out.append((a, b, c - a, d - b))
    return out


def _read(line):
    """(words, how sure 0..1) of a picture of one line."""
    h, w = line.shape[:2]
    wide = max(16, min(WIDTHS[-1], int(np.ceil(48 * w / h))))
    image = cv2.resize(line[..., ::-1], (wide, 48), interpolation=cv2.INTER_AREA if h > 48 else cv2.INTER_CUBIC)
    data = np.zeros((1, 3, 48, next(v for v in WIDTHS if v >= wide)), np.float32)
    data[0, :, :, :wide] = ((image.astype(np.float32) / 255 - .5) / .5).transpose(2, 0, 1)
    odds, signs = small_nets.run('words_read.onnx', data)[0], _alphabet()
    best, out, sure, last, gap = odds.argmax(1), [], [], 0, 0.
    space = len(signs) - 1
    for n, k in enumerate(best):
        gap += odds[n, space]
        if k and k != last and k != space:
            if out and gap > .06:           # a narrow space is hardly ever the likeliest sign
                out.append(' ')
            out.append(signs[k] if k < len(signs) else '')
            sure.append(odds[n, k])
            gap = 0.
        last = k
    return ''.join(out).strip(), float(np.mean(sure)) if sure else 0.


def _best_read(room, x, y, w, h):
    """The line read with less and with more room around it: the surer one."""
    best = ('', 0.)
    for more in (0, .14, -.1):
        a, b = max(0, round(x - more * h)), max(0, round(y - more * h))
        part = room[b:round(y + h + more * h), a:round(x + w + more * h)]
        if min(part.shape[:2]) >= 4:
            words, sure = _read(part)
            words = re.sub(r'^[^\w\s+\-(\[<#$₩]+\s*|\s*[※•·●■▶★]+$', '', words)     # an icon read as a sign
            if words and sure > best[1]:
                best = words, sure
        if best[1] > .985:
            break
    return best


def lines(rgb):
    """[(words, how sure, box)] from top to bottom, left to right; [] when
    there is no text or the models are missing."""
    rgb = np.ascontiguousarray(rgb)
    h, w = rgb.shape[:2]
    if min(h, w) < 6:
        return []
    pad = max(8, min(h, w) // 4)
    room = cv2.copyMakeBorder(rgb, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=_edge_color(rgb))
    best, tried = [], []
    try:
        with _lock:
            for want in (64, 128, 32):          # small letters are found better enlarged, large ones made small
                k = min(4., max(.1, want / min(h, w)), SIDES[-1] / max(room.shape[:2]))
                if any(abs(k - d) < .15 * d for d in tried):
                    continue
                tried.append(k)
                seen = cv2.resize(room, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
                got = []
                for box in _find(seen):
                    x, y, bw, bh = (round(v / k) for v in box)
                    words, sure = _best_read(room, x, y, bw, bh)
                    if words and sure >= SURE:
                        got.append((words, sure, (x - pad, y - pad, bw, bh)))
                if _worth(got) > _worth(best):
                    best = got
                if best and min(sure for _, sure, _ in best) > .97:
                    break
            if not best and w >= 1.2 * h and h <= 90:           # one line fills the picture
                words, sure = _read(room[pad // 2:-(pad // 2), pad // 2:-(pad // 2)])
                if words and sure >= .85:
                    best = [(words, sure, (0, 0, w, h))]
    except (OSError, cv2.error):
        return []
    whole = [g for g in best if g[2][0] > 1 and g[2][1] > 1 and g[2][0] + g[2][2] < w - 1 and g[2][1] + g[2][3] < h - 1]
    return _ordered(whole or best)          # words the edge cuts belong to something beside it


def says(rgb, expected):
    """글자만: does this place read `expected` (text_ocr.normalize'd)? None
    when nothing can be read here. Measured on 420 labels and as many
    look-alike words (research/cutout/phrase.py, 12-24): right words accepted
    87 % and look-alikes 6 %, where Windows' reading accepted 45 % and 15 %."""
    from text_ocr import normalize
    rgb = np.ascontiguousarray(rgb)
    if min(rgb.shape[:2]) < 6:
        return None
    key = (hashlib.blake2b(rgb.tobytes(), digest_size=16).digest(), rgb.shape)
    try:
        with _lock:
            if key not in _said:
                if len(_said) > 200:
                    _said.clear()
                _said[key] = _best_read(rgb, 0, 0, rgb.shape[1], rgb.shape[0])
            words, sure = _said[key]
    except (OSError, cv2.error):
        return None
    words = normalize(words)
    return words == expected and sure >= SAME if words and sure >= SURE else None


def _worth(got):
    return sum(len(words) * (sure - .5) for words, sure, _ in got)


def _ordered(got):
    """Rows from the top; within a row from the left."""
    out = []
    for item in sorted(got, key=lambda g: g[2][1] + g[2][3] / 2):
        middle = item[2][1] + item[2][3] / 2
        if out and middle < out[-1][0][2][1] + .6 * out[-1][0][2][3]:
            out[-1].append(item)
        else:
            out.append([item])
    return [item for row in out for item in sorted(row, key=lambda g: g[2][0])]


def name(rgb, control=None, longest=24):
    """A name for the picture: its words, or what Windows calls the button
    there. '' when neither is known."""
    said = [(w, box) for w, sure, box in lines(rgb) if len(re.findall(r'\w', w)) > 1 or
            re.search(r'\w', w) and sure > .97 and box[3] > .5 * rgb.shape[0]]       # a lone sign in a picture is a badge, or misread
    if said:
        tall = max(box[3] for _, box in said)           # small print beside a title does not name it
        words = ' '.join(w for w, box in said if box[3] >= .55 * tall)
    else:
        words = (control or {}).get('name') or ''
    words = re.sub(r'\s+', ' ', words).strip(' -_.,:;|·')
    if len(words) > longest:
        words = words[:longest + 1].rsplit(' ', 1)[0][:longest]
    return words


def not_taken(name, others):
    """The name, with a number behind it when another picture has it."""
    n, out = 2, name
    while name and out in others:
        out, n = f'{name} {n}', n + 1
    return out
