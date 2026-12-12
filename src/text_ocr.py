"""Windows built-in OCR (Windows.Media.Ocr) for text-shaped targets.

Pixels cannot separate a label re-rendered at another DPI from a label with one
changed character. Reading the text can. Everything here fails soft: without
the OCR runtime or a language pack, read() returns None and callers fall back
to pixel matching only.
"""
import asyncio, re, threading
import cv2
import numpy as np

_engine = None
_lock = threading.Lock()
_ready = None


def _load():
    global _engine, _ready
    if _ready is not None:
        return _ready
    try:
        from winrt.windows.media.ocr import OcrEngine
        _engine = OcrEngine.try_create_from_user_profile_languages()
        if _engine is None:
            langs = list(OcrEngine.available_recognizer_languages)
            _engine = OcrEngine.try_create_from_language(langs[0]) if langs else None
        _ready = _engine is not None
    except Exception:
        _ready = False
    return _ready


def available():
    return _load()


def _bitmap(rgb):
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
    from winrt.windows.storage.streams import DataWriter
    bgra = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2BGRA)
    writer = DataWriter()
    writer.write_bytes(bgra.tobytes())
    return SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8,
                                                  bgra.shape[1], bgra.shape[0], BitmapAlphaMode.PREMULTIPLIED)


async def _recognize(bitmap):
    return await _engine.recognize_async(bitmap)


def normalize(text):
    return re.sub(r'[\s\.,:;·…\'"`|_\-]+', '', text or '').lower()


def read_lines(rgb, upscale=None):
    """Return [(text, (x,y,w,h), words)] in rgb coordinates, words = [(text, box)].
    None if OCR is unavailable."""
    if not _load():
        return None
    h, w = rgb.shape[:2]
    if h < 4 or w < 4:
        return []
    factor = upscale or (1. if h >= 40 else 2.)
    # Windows OCR rejects images over 10000 px per side.
    factor = min(factor, 9000 / max(w, h))
    image = rgb if factor == 1 else cv2.resize(rgb, (round(w*factor), round(h*factor)), interpolation=cv2.INTER_CUBIC)
    with _lock:
        try:
            result = asyncio.run(_recognize(_bitmap(image)))
        except Exception:
            return None

    def scaled(r):
        return (round(r.x/factor), round(r.y/factor), round(r.width/factor), round(r.height/factor))
    lines = []
    for line in result.lines:
        words = [(wd.text, scaled(wd.bounding_rect)) for wd in line.words]
        if not words:
            continue
        x0 = min(b[0] for _, b in words); y0 = min(b[1] for _, b in words)
        x1 = max(b[0]+b[2] for _, b in words); y1 = max(b[1]+b[3] for _, b in words)
        lines.append((line.text, (x0, y0, x1-x0, y1-y0), words))
    return lines


def read_text(rgb, target=48):
    """Normalized text of a small patch (a label), or None if OCR is unavailable.
    target: the height, in pixels, the patch's text is enlarged to."""
    if not _load():
        return None
    pad = max(6, rgb.shape[0]//3)
    border = np.median(np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]), axis=0)
    padded = cv2.copyMakeBorder(np.ascontiguousarray(rgb), pad, pad, pad, pad, cv2.BORDER_CONSTANT,
                                value=[int(v) for v in border])
    factor = max(1., min(6., target / max(8, rgb.shape[0])))
    lines = read_lines(padded, factor)
    if lines is None:
        return None
    return normalize(''.join(t for t, _, _ in lines))
