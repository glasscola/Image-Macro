"""What kind of picture a registered image is (text, photo, icon, button,
plain), from its pixels alone (T83: moved out of image_advice so the engine
can ask without importing the editor's advice, which imports the engine).
"""
import cv2
import numpy as np


def _measures(model):
    rgb = model.pixels
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    edges = cv2.Canny(gray, 60, 160)
    small = (rgb // 32).reshape(-1, 3)
    colors = len(np.unique(small[:, 0] * 64 + small[:, 1] * 8 + small[:, 2]))
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]).astype(int)
    border_even = float(np.mean(np.abs(border - np.median(border, axis=0)).max(1) < 18))
    chroma = float(np.mean(rgb.max(2).astype(int) - rgb.min(2)))
    inner = rgb[h // 4:h - h // 4 or None, w // 4:w - w // 4 or None].reshape(-1, 3).astype(int)
    # Background, not the object's own edge: the border color is not the
    # main color inside.
    border_apart = float(np.mean(np.abs(inner - np.median(border, axis=0)).max(1) > 40)) if inner.size else 0.
    return dict(width=w, height=h, contrast=round(float(gray.std()), 1),
                edges=round(float(edges.mean() / 255), 3), colors=colors,
                border_even=round(border_even, 2), border_apart=round(border_apart, 2), chroma=round(chroma, 1))


def _text(model):
    try:
        from recognition_text import stable_text
        return stable_text(model) or ''
    except Exception:
        return ''


def kind_of(model, m=None, text=None):
    m = m or _measures(model)
    text = _text(model) if text is None else text
    if model.flat or m['contrast'] < 6:
        return 'plain'
    if text and m['colors'] <= 40:
        return 'text'
    try:
        import recognition_photo
        detailed = recognition_photo.detailed(model)
    except Exception:
        detailed = False
    if detailed and m['colors'] > 60 and min(m['width'], m['height']) >= 40:
        return 'photo'
    if max(m['width'], m['height']) <= 64:
        return 'icon'
    return 'button'
