"""F5: recognition mode per target and the original / cut-out comparison.

The comparison searches a screen (the capture screen while registering, or a
fresh read for '지금 화면에서 다시 확인') with the registered image as it is
and with its cut-out (mask), the way the run searches (Runner.probe_one on a
fixed frame, as the batch test does). No input is ever sent. The number of
look-alikes counts places of the same size that resemble the image; a count
that reached its limit is reported as 'or more', never as exact.
"""
import cv2
import numpy as np

import core

MODES = core.CAPTURE_MODES
# image_advice.kind_of -> the mode it suggests
SUGGEST = {'text': 'text', 'button': 'button', 'icon': 'icon', 'photo': 'photo', 'plain': 'button'}
LOOK_ALIKE = .85        # TM_CCOEFF_NORMED at the registered size
COUNT_LIMIT = 20


def suggest(asset):
    """(mode, phrase read) the automatic mode recommends for a registered image."""
    from image_advice import kind_of
    from recognition_text import stable_text
    model = core.model_for(asset)
    try:
        text = stable_text(model)
    except Exception:
        text = ''
    return SUGGEST.get(kind_of(model, text=text), 'button'), read_phrase(asset, model)


def read_phrase(asset, model=None):
    """The label text in the image ('' when nothing readable), as a
    suggestion: letters on a busy background are also read alone, and what
    most readings agree on wins."""
    import text_ocr
    from recognition_text import stable_text
    model = model or core.model_for(asset)
    try:
        sure = stable_text(model)
        if sure:
            return sure
        votes = {}
        for n, pixels in enumerate([model.pixels, *letters_alone(model.pixels)]):
            for size in (36, 48, 72):
                text = text_ocr.read_text(pixels, size) or ''
                if len(text) >= 2:
                    votes.setdefault(text, []).append(n)
        if votes:                      # the picture itself counts first when two are even
            best = max(votes, key=lambda text: (len(votes[text]), -min(votes[text])))
            if len(votes[best]) >= 2:
                return best
        return text_ocr.read_text(model.pixels) or ''
    except Exception:
        return ''


def letters_alone(rgb, colors=3):
    """Pictures of the image with one of its main colors in black on white:
    in one of them the letters stand without their background."""
    pixels = np.ascontiguousarray(rgb).reshape(-1, 3).astype(np.float32)
    if len(pixels) < 60:
        return []
    cv2.setRNGSeed(1)
    how = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.)
    _, labels, _ = cv2.kmeans(pixels, colors, None, how, 2, cv2.KMEANS_PP_CENTERS)
    labels = labels.reshape(rgb.shape[:2])
    out = []
    for n in range(colors):
        mine = labels == n
        if .03 <= mine.mean() <= .6:   # letters never fill most of a label
            out.append(np.where(mine[..., None], 0, 255).astype(np.uint8).repeat(3, axis=2))
    return out


def look_alikes(screen, image, mask=None):
    """(count, complete) of alike_places()."""
    places, complete = alike_places(screen, image, mask)
    return len(places), complete


def alike_places(screen, image, mask=None, limit=COUNT_LIMIT):
    """([boxes], complete): places on the screen at the image's own size that
    resemble it (the mask's kept part only, when given), best first."""
    hay = cv2.cvtColor(np.asarray(screen.convert('RGB')), cv2.COLOR_RGB2GRAY)
    needle = cv2.cvtColor(np.asarray(image.convert('RGB')), cv2.COLOR_RGB2GRAY)
    h, w = needle.shape
    if hay.shape[0] < h or hay.shape[1] < w or needle.std() < 1:
        return [], True
    if mask is not None:
        kept = (np.asarray(mask.convert('L')) > 127).astype(np.uint8) * 255
        scores = cv2.matchTemplate(hay, needle, cv2.TM_CCOEFF_NORMED, mask=kept)
    else:
        scores = cv2.matchTemplate(hay, needle, cv2.TM_CCOEFF_NORMED)
    scores = np.nan_to_num(scores, nan=-1., posinf=-1., neginf=-1.)
    places = []
    while len(places) < limit:
        _, best, _, (x, y) = cv2.minMaxLoc(scores)
        if best < LOOK_ALIKE:
            return places, True
        places.append((x, y, w, h))
        scores[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = -1.
    return places, False


def search_once(screen, image, mask=None, *, alpha=None, threshold=.9, color=True, mode='auto', phrase=''):
    """The run's search of this image (with this mask) on a fixed screen."""
    asset = dict(name='시험', data=core.encode_image(image))
    if mask is not None:
        asset.update(mask=core.encode_mask(mask), mask_source='manual')
    if alpha is not None:
        asset.update(alpha=core.encode_mask(alpha))
    if mode == 'text' and phrase.strip():
        asset.update(mode='text', expected_text=phrase)
    p = core.project()
    p['images']['t'] = asset
    s = dict(core.step('find'), image='t', threshold=threshold, color_match=color)
    p['steps'] = [s]
    runner = core.Runner(p, lambda *_: None, output=lambda *_: None)
    return runner.probe_one(s, exact_frame=(screen, [0, 0, screen.width, screen.height]), budget=8,
                            diagnostic=False)


def compare(screen, image, mask=None, *, alpha=None, **options):
    """Original and cut-out searched on the same screen. Returns dict(
    original, cutout (None without a mask), verdict, advice) where each side is
    dict(found, held, point, count, complete). alpha: the file's own
    transparency, which the run uses with the registered picture."""
    def side(m):
        r = search_once(screen, image, m, alpha=alpha if m is mask else None, **options)
        count, complete = look_alikes(screen, image, m)
        return dict(found=bool(r.get('found')), held=r.get('status') in ('ambiguous', 'incomplete'),
                    point=r.get('point') if r.get('found') else None, count=count, complete=complete,
                    reason=r.get('reason', ''))
    original = side(None)
    cutout = side(mask) if mask is not None else None
    a, b = original['found'], (cutout or {}).get('found', False)
    verdict = ('both' if a and b else 'original_only' if a else 'cutout_only' if b else 'neither')
    if cutout is None:
        verdict = 'found' if a else 'neither'
    used = cutout if b else original
    if used['count'] > 1 or used['held']:
        verdict += '+duplicates'
    return dict(original=original, cutout=cutout, verdict=verdict, advice=advice(verdict, used))


def advice(verdict, used):
    base = verdict.split('+')[0]
    text = {
        'both': '원본과 배경 제거본 모두 찾아요. 배경이 바뀌는 화면이면 배경 제거본이 더 안전해요.',
        'original_only': '배경 제거본은 이 화면에서 찾지 못해요. 지운 부분을 줄이거나 원본으로 두세요.',
        'cutout_only': '배경 제거본으로만 찾아요. 배경 지우기를 켠 채로 등록하세요.',
        'found': '이 화면에서 찾아요.',
        'neither': '이 화면에서 찾지 못해요. 이미지가 보이는지 확인하고, 주변 글자·테두리를 함께 넣어 다시 캡처하세요.',
    }[base]
    if verdict.endswith('+duplicates'):
        many = f"{used['count']}곳{'' if used['complete'] else ' 이상'}"
        text += f' 비슷한 곳이 {many} 있어요. 찾을 범위를 정하거나 기준점(바로 옆 글자·아이콘)을 지정하세요.'
    return text


def describe(result):
    """One line for the editor."""
    def part(name, side):
        if side is None:
            return f'{name}: 없음'
        state = '찾음' if side['found'] else ('판단 보류' if side['held'] else '못 찾음')
        many = f"{side['count']}곳{'' if side['complete'] else ' 이상'}"
        return f'{name}: {state} · 비슷한 곳 {many}'
    parts = [part('원본', result['original'])]
    if result['cutout'] is not None:
        parts.append(part('배경 제거', result['cutout']))
    return '  |  '.join(parts)
