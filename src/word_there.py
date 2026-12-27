"""Another word at the place of the picture's, one letter apart, at another
size ('Five' for 'Fire', 'Level 8' on the tile of 'Level 3': reviewer 1,
12-26). Which letters OCR mixes up changes with the size, so one reading
proves nothing; both are read at the same size, in several ways, and only
where every reading of the picture is one word and every reading of the place
another is it another word. Measured with a word drawn again by the app at
.75 to 2 times its size and a word with a letter changed: docs/editor-checklist.md."""
import re
from collections import Counter

import cv2
import numpy as np

import text_ocr

SIZES = (36, 48, 72)
MOST_LINES = 4
LABEL = 48              # a picture up to this height is one line of text itself
LONG = 12               # letters: from here on it is a sentence, of which OCR misreads one or two in small print
ALIKE = str.maketrans('i|', 'll')                       # in a sentence never told apart by OCR alone ('Appiication', 12-26)
IN_A_WORD = str.maketrans('1058', 'losb')               # nor a digit it sees between two letters ('t0 stop')



def _spots(model):
    """[(x, y, w, h)] of the lines of text in the picture; kept with it."""
    known = getattr(model, '_word_spots', None)
    if known is not None:
        return known
    H, W = model.height, model.width
    out = []
    if H >= 8 and W >= 8 and not model.flat and model.alpha is None and text_ocr.available():
        if H <= LABEL and model.mask is None:
            out = [(0, 0, W, H)]
        else:
            lines = text_ocr.read_lines(np.ascontiguousarray(model.pixels), 2. if H < 400 else None)
            if lines is None:
                return []               # no answer this time: not kept
            for said, (x, y, w, h), _ in lines:
                if len(_plain(said)) < 2 or h < 6:
                    continue
                pad = max(2, round(.35 * h))
                l, t, r, b = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
                if model.mask is None or bool((model.mask[t:b, l:r] > 127).all()):
                    out.append((l, t, r - l, b - t))
    model._word_spots = out[:MOST_LINES]
    return model._word_spots


def _plain(said):
    return re.sub(r'[^0-9a-z가-힣]', '', (said or '').lower())


def _guessed(said):
    """Letters of another writing among the Korean or Latin ones ('카彦7' for '고르기', 12-26): OCR did not know them."""
    return any(c.isalpha() and _plain(c) == '' for c in said or '')


def _differs(own, said):
    """Another word, or the same sentence with a letter misread? (The letters are as _plain gives them.)"""
    if min(len(own), len(said)) < LONG:
        return own != said
    own, said = (re.sub(r'(?<=[a-z])[1058](?=[a-z])', lambda digit: digit[0].translate(IN_A_WORD), v).translate(ALIKE) for v in (own, said))
    return own != said


def _one_word(ways):
    """What is read there, if it is the same word each time and each way ('' if not, or if OCR only guessed; None: no answer)."""
    word = ''
    for way in ways:
        for size in SIZES:
            read = text_ocr.read_text(np.ascontiguousarray(way), size)
            if read is None:
                return None
            said = '' if _guessed(read) else _plain(read)
            if len(said) < 2 or word and said != word:
                return ''
            word = said
    return word


def _again(patch):
    """The same place a little softer, and larger: a word misread by chance is read another way then."""
    h, w = patch.shape[:2]
    return cv2.GaussianBlur(patch, (3, 3), .6), cv2.resize(patch, (round(1.3 * w), round(1.3 * h)), interpolation=cv2.INTER_LINEAR)


def reads_alike(patch, model):
    """Whether the place reads as the picture: what is read there most often was read in the picture too, and the other
    way round. The picture is read at its own size and brought to that of the place, for OCR misreads the same letters at
    the same size. Measured on 1,368 words drawn again and as many with one letter changed (12-26): 1,186 and 85 are
    taken; one reading of each, with the letters OCR mixes up made one, took 1,152 and 451."""
    h, w = patch.shape[:2]
    cache = model.__dict__.setdefault('_alike_reads', {})
    own = cache.get((w, h))
    if own is None:
        if len(cache) >= 32:
            cache.clear()
        file = np.ascontiguousarray(model.pixels)
        own = _counted([file, *(cv2.resize(file, (w, h), interpolation=way) for way in (cv2.INTER_CUBIC, cv2.INTER_LINEAR))])
        if own:
            cache[w, h] = own           # (nothing read: perhaps no answer)
    there = _counted([np.ascontiguousarray(patch)])
    return bool(own and there) and there.most_common(1)[0][0] in own and own.most_common(1)[0][0] in there


def _counted(ways):
    said = _said(ways)
    if any(map(_guessed, said)):            # what OCR did not know is no word: read a little softer and larger as well
        said = [v for v in said + _said(_again(ways[0])) if not _guessed(v)]
    return Counter(said)


def _said(ways):
    said = [text_ocr.read_text(way, size) for way in ways for size in (*SIZES, *(80,) * (way.shape[0] < 24))]
    return [v for v in said if v and len(v) > 1]


def says_another(pixels, model, box):
    """Every reading of a line of the picture is one word, and every reading of its place another."""
    x, y, w, h = box
    if min(x, y) < 0 or y + h > pixels.shape[0] or x + w > pixels.shape[1] or not model.width or not model.height:
        return False
    fx, fy = w / model.width, h / model.height
    cache = model.__dict__.setdefault('_word_reads', {})
    if len(cache) > 64:
        cache.clear()
    for spot in _spots(model):
        l, t, sw, sh = spot
        size = max(4, round(sw * fx)), max(4, round(sh * fy))
        own = cache.get((spot, size))
        if own is None:
            file = np.ascontiguousarray(model.pixels[t:t + sh, l:l + sw])
            ways = [cv2.resize(file, size, interpolation=way) for way in (cv2.INTER_CUBIC, cv2.INTER_LINEAR)]
            own = _one_word(ways)
            again = own and _one_word(_again(ways[0]))
            if own is None or again is None:
                continue                # not kept: asked again the next time
            own = cache[(spot, size)] = own if again == own else ''
        if not own:
            continue
        a, b = x + round(l * fx), y + round(t * fy)
        there = pixels[b:b + size[1], a:a + size[0]]
        if there.shape[:2] != size[::-1]:
            continue
        said = _one_word([there])
        if said and _differs(own, said) and _one_word(_again(np.ascontiguousarray(there))) == said:
            return True
    return False
