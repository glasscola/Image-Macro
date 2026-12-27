"""One judgement for every match (B01/B02) and result codes (D14).

Before v67 the checks that decide whether a match may be clicked lived in
several places: color in candidate resolution, the glyph check after some
stages, the text veto only at the end of a search, the interior check only for
pose candidates, and the click-time recheck applied its own subset. Here they
are one function, `judge`, used by the search (search_regions), the click-time
recheck and the registration self-check, so the three can no longer disagree.

Every recognition result also carries a stable `code` next to its Korean
`reason`. Code paths that branch on a result (changed-tile search, diagnostics,
the last-pass budget rule) read the code: rewording a message can no longer
switch an optimisation off silently (D14).
"""
import cv2
import numpy as np

from another_thing import drawn_inside, goes_on, other_color, page_differs
from known_place import another, refused_at_usual_size
from one_stroke import another_stroke
from other_sign import exchanged
from word_there import says_another

# reason text -> code. Unknown texts fall back to the status.
CODES = {
    '발견': 'found',
    '일치하는 이미지 없음': 'none',
    '추가 후보 없음': 'none_extra',
    '보완 후보 없음': 'none_extra',
    '색상 윤곽 후보 없음': 'none_extra',
    '화면에 대상의 밝기 무늬가 없음': 'none_pattern',
    '이미지가 검색 영역보다 큼': 'too_big',
    '검색 영역이 작음': 'too_small',
    '모양은 같지만 색이 다름': 'color',
    '글자 안쪽 모양이 다름': 'glyph',
    '글자가 다름': 'text',
    '글자를 읽지 못함 · 판단 보류': 'text_unread',
    '다른 글자로 읽힘 · 판단 보류': 'other_word',
    '안쪽 모양이 다름': 'interior',
    '가린 부분이 많음': 'mask_low',
    '최근 화면에서 대상이 이동하거나 사라짐': 'moved',
    '작은 이미지 위치를 다시 확인할 수 없음': 'moved',
    '글자 윤곽 위치를 다시 확인할 수 없음': 'moved',
    '글자 위치를 다시 확인할 수 없음': 'moved',
    '후보 검사 한도 도달': 'budget',
    '빠른 검색 완료 · 새 화면 확인 중': 'quick_done',
    '기본 후보 확인 · 정밀 검색 대기': 'quick_done',
    '원본 크기 검색 완료 · 다른 크기 계속 확인 중': 'quick_done',
    '정밀 검색 일부 완료 · 마지막 확인 대기': 'heavy_pending',
    '화면 전체가 같은 색이라 위치를 구분할 수 없음': 'flat_screen',
    '후보 여러 개': 'rival',
    '경쟁 후보': 'rival',
    '특징점 위치가 맞지 않음': 'feature_geometry',
    '오래된 화면': 'stale_frame',
}
STATUS_CODES = {'found': 'found', 'not_found': 'none', 'ambiguous': 'rival', 'incomplete': 'pending',
                'insufficient': 'flat_screen', 'capture_error': 'capture'}
# A finished search of these pixels that accepted nothing: the target is not
# in them (dirty_tiles: unchanged tiles stay empty).
EMPTY_CODES = {'none', 'none_extra', 'quick_done', 'heavy_pending'}


def code_for(status, reason):
    if reason in CODES:
        return CODES[reason]
    if reason and reason.endswith('후보 여러 개'):
        return 'rival'
    return STATUS_CODES.get(status, 'none')


def code_of(result):
    """The result's code ('' when found), also for results made before codes."""
    if result.get('found'):
        return ''
    return result.get('code') or code_for(result.get('status'), result.get('reason') or '')


def refused_places(result):
    """Boxes (screen coordinates) that show the same drawing as another label.
    Whoever waits for the picture to leave must not take such a place for
    'gone' when it is where the picture was clicked."""
    if result.get('refused_boxes'):
        return [tuple(b) for b in result['refused_boxes']]
    if result.get('refused_box') and code_of(result) in ('text', 'other_word'):
        return [tuple(result['refused_box'])]
    return []


def empty(result):
    return (not result.get('found') and result.get('status') in ('not_found', 'incomplete')
            and code_of(result) in EMPTY_CODES)


# -- the checks ----------------------------------------------------------------

def color_mismatch(pixels, model, box):
    """Grayscale correlation and glyph silhouettes ignore hue: a green and a
    teal button with the same label, or a purple and a gray icon, score alike.
    Compare Lab chroma of the template and the matched area. Measured on the
    offline benchmark: true matches <= 10.6 (pixel) / 9.3 (mean color),
    wrong-colored matches >= 12.5 / 15.5."""
    x, y, w, h = box
    if w < 4 or h < 4 or x < 0 or y < 0 or y+h > pixels.shape[0] or x+w > pixels.shape[1]:
        return False
    some = slice(None, None, 2 if min(w, h) >= 160 else 1)       # of a large picture every other pixel: the same means
    patch = np.ascontiguousarray(pixels[y:y+h, x:x+w][some, some])
    ref = model.variant(w, h)[0][some, some]
    a = cv2.cvtColor(np.ascontiguousarray(ref), cv2.COLOR_RGB2LAB).astype(np.float32)[..., 1:]
    b = cv2.cvtColor(patch, cv2.COLOR_RGB2LAB).astype(np.float32)[..., 1:]
    pixel = float(np.abs(a-b).mean())
    mean = float(np.abs(a.mean(axis=(0, 1))-b.mean(axis=(0, 1))).max())
    return pixel > 11 and mean > 11 or model.alpha is None and other_color(patch, ref, None if model.mask is None else cv2.resize(
        model.mask, (w, h), interpolation=cv2.INTER_NEAREST)[some, some])


def interior_agrees(pixels, model, box, minimum=.95):
    """Independent check of a rescaled (pose) candidate on its inner 60 %.
    The pose score covers the whole box, so a similar frame elsewhere in the
    same UI can carry it. Measured: true rescaled matches >= .955 (one blurred
    outlier), similar areas of the same window .883-.942."""
    x, y, w, h = box
    if w < 10 or h < 10 or x < 0 or y < 0 or y+h > pixels.shape[0] or x+w > pixels.shape[1]:
        return True
    mx, my = w//5, h//5
    patch = cv2.cvtColor(np.ascontiguousarray(pixels[y:y+h, x:x+w]), cv2.COLOR_RGB2GRAY).astype(np.float32)
    ref = model.variant(w, h)[1].astype(np.float32)
    a = cv2.GaussianBlur(patch[my:h-my, mx:w-mx], (0, 0), 1)
    b = cv2.GaussianBlur(ref[my:h-my, mx:w-mx], (0, 0), 1)
    if b.std() >= 3 and float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]) < minimum:
        return False
    return tiles_agree(patch, ref)


def tiles_agree(patch, ref, floor=.1):
    """Every part must look alike, not only the whole: 4 x 2 tiles, each tile
    where both sides have a pattern must correlate >= floor. A crop of the same
    editor with other content (other label, other list) correlates well over
    the whole box but negatively in the changed tile. Measured on the 990
    synthetic cases: true rescaled matches >= .29 in every patterned tile,
    the two look-alike crops that were clicked -.31 and -.11."""
    h, w = ref.shape
    if w < 16 or h < 8:
        return True
    blank = 0
    for i in range(4):
        for j in range(2):
            a = patch[j*h//2:(j+1)*h//2, i*w//4:(i+1)*w//4]
            b = ref[j*h//2:(j+1)*h//2, i*w//4:(i+1)*w//4]
            # A clearly patterned part of the image that is plain on the
            # screen: the pattern is missing there (a plain strip that only
            # shares the light-over-dark layout of a photo). Two such parts
            # refuse; blur and low contrast keep far more than this.
            if b.std() >= 12 and a.std() < max(2.5, .12 * b.std()):
                blank += 1
                if blank >= 2:
                    return False
            if a.std() < 4 or b.std() < 4:
                continue
            if float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]) < floor:
                return False
    return True


def detail_agrees(patch, ref, floor=.15):
    """The fine detail must agree, not only the light and dark areas: a plain
    strip (light over dark) shares a photo's layout and passes the whole-box
    and tile scores, but its detail does not correlate. Measured on 1,178
    true rescaled photo matches: >= .20; the clicked strip .10."""
    a = patch - cv2.GaussianBlur(patch, (0, 0), 3)
    b = ref - cv2.GaussianBlur(ref, (0, 0), 3)
    if b.std() < 2 or min(ref.shape) < 8:
        return True
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]) >= floor


def empty_inside(patch, ref):
    """The middle of the registered picture has a clear pattern and the middle
    of the place has none: only the frame is alike. A photo with a white margin
    scored .904 on a plain button of its shape, and was clicked."""
    h, w = ref.shape
    if w < 10 or h < 10:
        return False
    my, mx = h // 5, w // 5

    def local(v):
        v = np.ascontiguousarray(v[my-2:h-my+2, mx-2:w-mx+2])        # (only what the middle needs)
        mean = cv2.blur(v, (5, 5))
        return np.sqrt(np.maximum(0, cv2.blur(v * v, (5, 5)) - mean * mean))[2:-2, 2:-2]
    a, b = local(patch), local(ref)
    drawn = b >= 6
    if drawn.mean() < .15:
        return False
    return float((a[drawn] < .1 * b[drawn]).mean()) > .5


# Methods whose score already compares every pixel exactly: the glyph
# silhouette check adds nothing there (and the original pipeline skipped it).
_EXACT = {'exact_rgb', 'scaled_rgb', 'tiny_rgb', 'strict', 'masked', 'matte', 'learned', 'uia'}


SMALL_LABEL_HOLD = True     # off only to measure the search without these two (benchmarks/small --raw)


def _another_there(pixels, model, box, method, color, text):
    """Another state of the drawing (a bar at 24 % for 25 %) is told in 10 ms: before the letters are compared (.4 s)."""
    if model.alpha is not None or method in _EXACT or not _inside(pixels, box):
        return ''
    if method in (None, 'pose', 'silhouette') and another(model, pixels[box[1]:box[1]+box[3], box[0]:box[0]+box[2]]):
        return 'interior'
    if model.mask is not None and method in (None, 'pose') and goes_on(pixels, box[0], box[1], cv2.resize(
            model.mask, tuple(box[2:]), interpolation=cv2.INTER_NEAREST), model.variant(*box[2:])[0]):
        return 'interior'
    return refused_at_usual_size(model, pixels, box, color, text, method in ('text', 'label'))


def judge(pixels, model, result, *, color=True, text=True, glyph=True, interior=False, full_box=None):
    """'' when the match may be used, else the code of the first failed check.

    pixels: RGB array the result's box refers to (same coordinates).
    full_box: the template's full rectangle when the result box is a part of it
    (silhouette matches); defaults to the result box.
    Order: cheapest first; every check is the one the search already applied
    somewhere before v67, with the same thresholds."""
    box = tuple(full_box or result['box'])
    method = result.get('method')
    refused = _another_there(pixels, model, box, method, color, text)
    if refused:
        return refused
    if text and method not in _EXACT:
        from recognition_text import other_glyph, same_button, same_strokes
        if same_button(pixels, model, box):
            return phrase_check(pixels, model.expected_text, box) if getattr(model, 'expected_text', '') else ''
        if other_glyph(pixels, model, box, flattened=model.alpha is not None):
            if not same_strokes(pixels, model, box):
                return 'text'
            text = False            # its strokes are the registered ones: no reading over the scene behind them
        if unsure_cut_out(pixels, model, box):
            return 'text_unread'
        if SMALL_LABEL_HOLD and model.alpha is None and model.mask is None:
            from recognition_text import unsure_small_label
            if unsure_small_label(pixels, model, box):
                return 'text_unread'
    # (after them: a label they hold is held, and one that is there to the pixel needs no more)
    if method not in _EXACT and (text and another_stroke(pixels, model, box) or _inside(pixels, box) and model.alpha is None and exchanged(
            pixels[box[1]:box[1]+box[3], box[0]:box[0]+box[2]], model.pixels, None if model.mask is None else model.mask > 127, read=method in ('text', 'label'), loose=method == 'feature')):
        return 'text'
    if method == 'feature':
        # Geometry, pixels and colors were judged inside the feature stage
        # (recognition_photo.check_geometry); the box here is only the bounding
        # box of a possibly turned quadrilateral. Features cannot tell one
        # changed letter ('READY' / 'READV', '저장' / '저장하기'): a label
        # that reads the same at three sizes must read the same where found.
        differs = text and ('text' if feature_text_differs(pixels, model, box) else
                            'other_word' if _another_word(pixels, model, box) or says_another(pixels, model, box) else '')
        if differs and not same_strokes(pixels, model, box):
            return differs
        return phrase_check(pixels, model.expected_text, box) if getattr(model, 'expected_text', '') else ''
    if color and color_mismatch(pixels, model, box):
        return 'color'
    if interior and method == 'pose' and not interior_agrees(pixels, model, box):
        return 'interior'
    if method in (None, 'pose') and _inside(pixels, box):
        x, y, w, h = box
        patch = cv2.cvtColor(np.ascontiguousarray(pixels[y:y+h, x:x+w]), cv2.COLOR_RGB2GRAY).astype(np.float32)
        ref = model.variant(w, h)[1].astype(np.float32)
        if empty_inside(patch, ref) or min(w, h) >= 80 and model.mask is None and model.alpha is None and page_differs(
                patch, ref, (w, h) != (model.width, model.height)):
            return 'interior'
        # A cut-out found with the page it was on: the inside of the thing itself must agree (12-26: the error window of
        # Windows Vista for the one of 7, whose text below the title is the same, at another size).
        if min(w, h) >= 80 and model.mask is not None and not drawn_inside(patch, ref, cv2.resize(
                model.mask, (w, h), interpolation=cv2.INTER_NEAREST) > 127):
            return 'interior'
        # A rescaled match: every patterned part must agree (tiles_agree).
        if (w, h) != (model.width, model.height) and (not tiles_agree(patch, ref) or not detail_agrees(patch, ref)):
            return 'interior'
    # 'text' matches were confirmed by reading the label (OCR): a stronger
    # check than the glyph outline, which a label drawn again at another DPI
    # fails. The search never applied the outline check to them either.
    if glyph and method not in _EXACT and method not in ('silhouette', 'text', 'label') and model.silhouette is not None:
        from recognition_silhouette import contradicts_silhouette
        if contradicts_silhouette(pixels, model, result['box']):
            return 'glyph'
    if text:
        from recognition_text import text_contradicts
        if text_contradicts(pixels, model, result):
            return 'text'
        if method not in _EXACT and method not in ('text', 'label') and (
                method is not None or tuple(box[2:]) != (model.width, model.height)) and (
                _another_word(pixels, model, box) or says_another(pixels, model, box)):
            return 'other_word'      # OCR's word alone: held, no proof that the picture is not there (T114)
    if getattr(model, 'expected_text', ''):
        return phrase_check(pixels, model.expected_text, box)
    return ''


def swapped_glyph(pixels, model, result, origin):
    """other_glyph for a result that did not come through judge (cut-out images)."""
    from recognition_text import other_glyph
    x, y, w, h = result['box']
    return other_glyph(pixels, model, (x - origin[0], y - origin[1], w, h))


def unsure_cut_out(pixels, model, box, origin=(0, 0)):
    if not SMALL_LABEL_HOLD or (model.alpha is None and model.mask is None):
        return False
    from recognition_text import unsure_cut_out as unsure
    x, y, w, h = box
    local = (x - origin[0], y - origin[1], w, h)
    if unsure(pixels, model, local):
        return True
    if MASKED_SMALL_LABEL and model.mask is not None and model.alpha is None:
        # A word cut out by the editor (background removed) found at another
        # size: its strokes must line up as for any small label (P0-02,
        # 2026-12-21: 22 of 22 clicks on another word were caught by this
        # check, which did not run for cut-out pictures).
        from recognition_text import unsure_small_label
        return unsure_small_label(pixels, model, local, any_size=True)
    return False


MASKED_SMALL_LABEL = True


def text_held(result):
    """Something much like the picture is there, with letters that may be others."""
    return not result.get('found') and result.get('status') == 'incomplete' and code_of(result) in ('text_unread', 'other_word')


def phrase_check(pixels, expected, box):
    """F5 'text only': the found place must read the expected phrase (whole
    phrase, normalized). '' when it does, 'text' when it reads something else,
    'text_unread' when nothing could be read (OCR missing, too small): the
    search then holds instead of calling the target absent."""
    import small_nets
    import text_ocr
    import word_reader
    if not _inside(pixels, box) or box[2] < 4 or box[3] < 4:
        return 'text_unread'
    x, y, w, h = box
    patch = np.ascontiguousarray(pixels[y:y+h, x:x+w])
    said = word_reader.says(patch, expected)
    if said is not None:
        return '' if said else 'text'
    if small_nets.usable('words_read.onnx'):
        return 'text_unread'
    read_any = False                # without the learned reader: Windows' own
    for size in (48, 36, 72):
        read = text_ocr.read_text(patch, size)
        if read == expected:
            return ''
        read_any = read_any or bool(read)
    return 'text' if read_any else 'text_unread'


def _another_word(pixels, model, box):
    from recognition_text import reads_as_another
    return reads_as_another(pixels, model, box)


MISREAD = .8            # of the letters alike, where those of the file are too small to be read


def feature_text_differs(pixels, model, box):
    from recognition_text import stable_text
    import text_ocr
    expected = stable_text(model)
    if not expected or not _inside(pixels, box):
        return False
    x, y, w, h = box
    reads = {text_ocr.read_text(pixels[y:y+h, x:x+w], size) for size in (36, 48)}
    if expected in reads:
        return False
    if w <= 1.03 * model.width:
        return True
    # A file too small to be read says something else when it is enlarged (12-26, a notice at two thirds): what was read
    # in it is no word to hold the place to, only that it is much the same line.
    from difflib import SequenceMatcher
    owns = {text_ocr.read_text(cv2.resize(np.ascontiguousarray(model.pixels), (w, h), interpolation=way), 48)
            for way in (cv2.INTER_CUBIC, cv2.INTER_LANCZOS4, cv2.INTER_LINEAR)}
    if len(owns) > 1 or not any(owns):
        return False                # read another way each time: no word (a drawn 12 was four different ones)
    own = owns.pop()
    return own == expected or max(SequenceMatcher(None, own, v or '').ratio() for v in reads) < MISREAD


def _inside(pixels, box):
    x, y, w, h = box
    return x >= 0 and y >= 0 and x+w <= pixels.shape[1] and y+h <= pixels.shape[0]


def recheck_radius(w, h):
    """How far the click-time recheck looks around the found place: at least
    8 px, a quarter of the target's shorter side for larger targets (a list
    that scrolled a little still confirms; another row is further away)."""
    return max(8, round(.25*min(w, h)))
