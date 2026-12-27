"""Registered image analysis (v67 §9) and look-alike conflicts (§10).

analyze() measures one registered image and recommends settings; nothing is
changed until the user applies a recommendation. conflicts() compares the
registered images of a project with each other and lists pairs a search could
confuse (one inside the other, or the same shape), with what tells them apart.
"""
import cv2
import numpy as np

import core
from recognition import usual_sizes

KIND_TEXT = {'text': '글자', 'photo': '사진·그림', 'icon': '아이콘', 'button': '버튼·화면 요소',
             'plain': '무늬 없는 이미지'}


from image_kind import _measures, _text, kind_of   # noqa: F401  (moved, T83)


def analyze(project, step, monitors_dpi=None):
    """{'kind', 'measures', 'text', 'advice': [dict(key, text, values|action)]}.
    values: step fields to set when the user applies it; action: an editor
    action to open instead ('anchor', 'mask', 'recapture')."""
    asset = project['images'][step['image']]
    model = core.model_for(asset)
    m = _measures(model)
    text = _text(model)
    kind = kind_of(model, m, text)
    advice = []
    # F6 (benchmarks/small, 2026-12-19): searching an enlarged copy did not
    # help overall (80.2 -> 80.3 %, text worse, 3-5x the time), so nothing is
    # enlarged automatically. A capture with its surroundings did: labels
    # 8-24 px 74 -> 85 %, at 50 % display 15 -> 47 %, look-alike labels
    # 61 -> 81 %; icons of 16 px and more 87 -> 97 %. Icons of 8-12 px were
    # not helped by surroundings (61-64 %): for those a bigger capture of the
    # icon itself, or a label next to it as anchor, is advised.
    side = min(m['width'], m['height'])
    if side < 12 or (side < 24 and kind == 'text'):
        advice.append(dict(key='small', action='recapture',
                           text='이미지가 작아요. 주변 글자나 테두리가 함께 들어가도록 넓게 다시 캡처하세요.'
                                + (' 작은 글자는 화면 배율이 바뀌어 모양이 달라지면 잘못 누르지 않도록 기다려요. '
                                   '그 화면에서 캡처해 다른 모양으로 추가해도 돼요.' if kind == 'text' else '')
                           if kind == 'text' or side >= 12 else
                           '아주 작은 아이콘이에요. 화면 배율을 높여 크게 다시 캡처하거나, 옆에 있는 글자를 기준점으로 지정하세요.'))
    if kind == 'plain':
        advice.append(dict(key='anchor', action='anchor',
                           text='무늬가 거의 없어 다른 곳과 헷갈릴 수 있어요. 옆에 있는 글자·아이콘을 기준점으로 지정하세요.'))
    if m['border_even'] >= .85 and m['border_apart'] >= .6 and asset.get('mask') is None \
            and kind in ('icon', 'photo') \
            and min(m['width'], m['height']) >= 16:
        advice.append(dict(key='mask', action='mask',
                           text='가장자리가 한 가지 색이에요. 배경이 바뀌는 화면이면 배경 지우기를 하면 더 잘 찾아요.'))
    if step.get('threshold', .9) < .8:
        advice.append(dict(key='threshold', values=dict(threshold=.9),
                           text='일치 기준이 낮아 비슷한 다른 곳을 누를 수 있어요. 기준을 90%로 올려요.'))
    if not step.get('color_match', True) and m['chroma'] > 25:
        advice.append(dict(key='color', values=dict(color_match=True),
                           text='색이 있는 이미지예요. ‘색까지 일치’를 켜서 색만 다른 버튼과 구별해요.'))
    source = asset.get('dpi') or 96
    for dpi in sorted(set(monitors_dpi or ())):
        ratio = round(dpi / source, 2)
        scales = list(step.get('scales') or [1.])
        # (with the usual sizes the search tries this one by itself)
        if abs(ratio - 1) >= .05 and not usual_sizes(scales) and all(abs(s - ratio) > .04 for s in scales):
            advice.append(dict(key=f'dpi{dpi}', values=dict(scales=sorted(set(scales + [ratio]))),
                               text=f'배율 {round(dpi / 96 * 100)}% 화면에서는 {ratio}배 크기로 보여요. '
                                    f'찾는 크기에 {ratio}배를 추가해요.'))
    if kind == 'text' and not step.get('roi') and not step.get('window'):
        advice.append(dict(key='scope', action='scope',
                           text='글자 이미지는 같은 글자가 화면 여러 곳에 있을 수 있어요. 찾을 창이나 영역을 정하세요.'))
    return dict(kind=kind, kind_text=KIND_TEXT[kind], measures=m, text=text, advice=advice)


# -- look-alike conflicts (§10) ------------------------------------------------
def _gray(model):
    return cv2.cvtColor(model.pixels, cv2.COLOR_RGB2GRAY)


def _inside(small, large):
    """Best match of the smaller image inside the larger at its own size and
    a few nearby sizes: (score, box in the larger image)."""
    best = (-1., None)
    sh, sw = small.shape
    for scale in (1., .9, 1.1, .8, 1.25):
        w, h = round(sw * scale), round(sh * scale)
        if w < 6 or h < 6 or w > large.shape[1] or h > large.shape[0]:
            continue
        t = cv2.resize(small, (w, h), interpolation=cv2.INTER_AREA) if scale != 1 else small
        if t.std() < 2:
            continue
        r = cv2.matchTemplate(large, t, cv2.TM_CCOEFF_NORMED)
        _, score, _, at = cv2.minMaxLoc(r)
        if score > best[0]:
            best = (float(score), (at[0], at[1], w, h))
    return best


def _same(a, b):
    """Similarity of two images of about the same shape, compared at one size."""
    ha, wa = a.shape[:2]
    hb, wb = b.shape[:2]
    if abs(wa / ha - wb / hb) > .15 * max(wa / ha, wb / hb):
        return -1.
    w, h = max(8, min(wa, wb)), max(8, min(ha, hb))
    x = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    y = cv2.resize(b, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    if x.std() < 2 or y.std() < 2:
        return 1. if abs(float(x.mean()) - float(y.mean())) < 12 else 0.
    return float(np.corrcoef(x.ravel(), y.ravel())[0, 1])


CONTAINED = .9
SAME = .9


def conflicts(project, steps=None, only=None):
    """[dict(a, b, kind 'inside'|'same', score, advice)] for registered images
    a search could confuse. steps: the image steps to compare (default: all);
    only: just the pairs with this image."""
    if steps is None:
        steps = [s for s in core.walk(project['steps']) if s.get('image')]
        for tab in project.get('tabs', []):
            steps += [s for s in core.walk(tab['steps']) if s.get('image')]
    keys = []
    for s in steps:
        if s.get('image') in project['images'] and s['image'] not in keys:
            keys.append(s['image'])
    models = {k: core.model_for(project['images'][k]) for k in keys}
    names = {}
    for s in steps:
        names.setdefault(s.get('image'), s.get('name') or s.get('image'))
    found = []
    for i, ka in enumerate(keys):
        for kb in keys[i + 1:]:
            if only is not None and only not in (ka, kb):
                continue
            a, b = models[ka], models[kb]
            ga, gb = _gray(a), _gray(b)
            area_a, area_b = ga.size, gb.size
            small, large, ks, kl = (ga, gb, ka, kb) if area_a <= area_b else (gb, ga, kb, ka)
            kind, score, box = None, -1., None
            if small.shape[0] <= large.shape[0] and small.shape[1] <= large.shape[1] \
                    and small.size < .8 * large.size:
                score, box = _inside(small, large)
                if score >= CONTAINED:
                    kind = 'inside'
            if kind is None:
                score = _same(a.pixels, b.pixels)
                if score >= SAME:
                    kind = 'same'
                    ks, kl = ka, kb
            if kind is None:
                continue
            color_differs = _color_gap(models[ks], models[kl], box if kind == 'inside' else None) > 30
            found.append(dict(a=ks, b=kl, name_a=names.get(ks, ks), name_b=names.get(kl, kl), kind=kind,
                              score=round(score, 3), box=box, color_differs=color_differs,
                              advice=_conflict_advice(kind, color_differs)))
    return found


def _color_gap(a, b, box=None):
    pa = a.pixels.reshape(-1, 3).mean(0)
    pix = b.pixels
    if box is not None:
        x, y, w, h = box
        pix = pix[y:y + h, x:x + w]
    pb = pix.reshape(-1, 3).mean(0)
    return float(np.abs(pa - pb).max())


def _conflict_advice(kind, color_differs):
    out = []
    if kind == 'inside':
        out.append('작은 이미지가 큰 이미지 안에 그대로 들어 있어요. 작은 이미지를 구별되는 부분까지 '
                   '넓게 다시 캡처하거나, 기준점·영역을 정하세요. 실행 중 두 이미지가 같은 자리에서 '
                   '함께 보이면 작은 쪽은 누르지 않고 보류해요.')
    else:
        out.append('두 이미지의 모양이 거의 같아요. 서로 다른 부분(글자·아이콘)이 들어가도록 다시 캡처하거나, '
                   '찾을 영역을 나누세요.')
    if color_differs:
        out.append('색은 달라요. 두 이미지 모두 ‘색까지 일치’를 켜 두세요.')
    else:
        out.append('색도 비슷해요. ‘크기와 색이 똑같을 때만’을 켜면 구별에 도움이 돼요.')
    return out


def compare_image(project, a, b, height=120):
    """Side-by-side picture of two registered images, each enlarged to the
    same height, with a difference map when they have the same shape."""
    from PIL import Image, ImageChops
    ia = core.decode_image(project['images'][a]['data']).convert('RGB')
    ib = core.decode_image(project['images'][b]['data']).convert('RGB')

    def fit(im):
        k = height / im.height
        return im.resize((max(1, round(im.width * k)), height), Image.NEAREST)
    fa, fb = fit(ia), fit(ib)
    parts = [fa, fb]
    if abs(fa.width - fb.width) <= 2:
        diff = ImageChops.difference(fa, fb.resize(fa.size))
        parts.append(diff.point(lambda v: min(255, v * 3)))
    gap = 12
    out = Image.new('RGB', (sum(p.width for p in parts) + gap * (len(parts) + 1), height + 2 * gap), 'white')
    x = gap
    for p in parts:
        out.paste(p, (x, gap))
        x += p.width + gap
    return out
