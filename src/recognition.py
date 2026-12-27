"""Public recognition API and monitor coordinate handling."""
import threading, time
import gate
from gate import color_mismatch, interior_agrees  # noqa: F401  (kept importable from here)
import cv2
import numpy as np
from recognition_features import Model, Screen, rgb
from recognition_search import orientation_candidates, pixel_candidates
from recognition_verify import hopeful, verify
from recognition_pose import pose_candidates
from recognition_outline import outline_candidates
from recognition_silhouette import contradicts_silhouette, silhouette_candidates, verify_silhouette
from recognition_text import button_place, text_candidates, text_contradicts
import recognition_photo as photo
from another_thing import MORE, drawn_inside, goes_on, other_shape, recoloured, stroke_more
import known_place
from as_captured import as_captured, lies_there
from other_sign import exchanged
import recognition_large
import recognition_matte
VETO_TEXT = True
REFUSAL_TEXT = {'color': '모양은 같지만 색이 다름', 'glyph': '글자 안쪽 모양이 다름', 'text': '글자가 다름',
                'interior': '안쪽 모양이 다름', 'text_unread': '글자를 읽지 못함 · 판단 보류',
                'other_word': '다른 글자로 읽힘 · 판단 보류'}
NO_MATCH = dict(score=0., box=None, point=None, scale=1)
from recognition_features import at_offset
from recognition_multiscale import (background,color_boxes,compare_glyphs,glyphs,
                                    button_candidates,exact_anchors,glyph_candidates,proportional,quick_scaled_candidates,small_anchor_candidates,
                                    small_size_candidates,text_variants,tiny_pixels,tiny_size_candidates,verify_text,wide_candidates)


def scale_candidates(configured, source_dpi=96, target_dpi=96):
    scales = list(configured)
    if source_dpi:
        ratio = target_dpi/source_dpi
        scales.extend(ratio*(1+i*.025) for i in range(-2,3))
    return sorted({round(s,5) for s in scales if .2 <= s <= 4})


def _result(status, reason, best=None, second=0):
    return dict(best or dict(score=0., box=None, point=None, scale=1),
                found=status == 'found', status=status, reason=reason, second=second,
                code=gate.code_for(status, reason))


FARTHER = 8.            # so many times as far from the picture as the best place: something else


def _resolve_scored(matches, incomplete, own=None):
    """own: the registered size. A place that is the picture pixel by pixel at that size is meant, and not a smaller or
    larger drawing of it on the same monitor (12-26: a bell, and the same bell at 62 % in the menu below it). A file of
    another size is never the same pixel by pixel: there it is as good as that at a usual size, and the others are not,
    or they are many times as far from it (the one logo without its antenna)."""
    if not matches:
        if incomplete:
            return _result('incomplete', '후보 검사 한도 도달')
        return _result('not_found', '일치하는 이미지 없음')
    matches.sort(key=lambda r:r['score'], reverse=True)
    as_it_was = next((m for m in matches if own and tuple(m['box'][2:]) == tuple(own) and m['score'] >= .999), None)
    best = as_it_was or matches[0]
    resized = own and not as_it_was and best['score'] >= .998 and known_place.is_usual(own, best['box'][2:])
    x,y,w,h = best['box']
    for other in matches:
        a,b,c,d = other['box']
        if as_it_was and not .9 <= c/w <= 1.1 and best.get('monitor') == other.get('monitor'):
            continue
        if resized and (1 - other['score'] >= FARTHER * max(1 - best['score'], .0005) or best.get('monitor') == other.get('monitor')
                        and not .9 <= c/w <= 1.1 and other['score'] < best['score'] - .002 and not known_place.is_usual(own, (c, d))):
            continue
        if abs(a+c/2-x-w/2) > min(w,c)/2 or abs(b+d/2-y-h/2) > min(h,d)/2:
            if best['score'] - other['score'] <= .025:
                where = '여러 모니터에서 ' if best.get('monitor') != other.get('monitor') else ''
                return _result('ambiguous', where+'후보 여러 개', dict(best, candidates=matches), other['score'])
            break
    if incomplete:
        return _result('incomplete', '후보 검사 한도 도달', best)
    return _result('found', '발견', best)


import contextvars
_COLOR = contextvars.ContextVar('color_scope', default=None)


_FRAMES = contextvars.ContextVar('frame_cache', default=None)
_SHARED = contextvars.ContextVar('shared_frames', default=None)


from contextlib import contextmanager


@contextmanager
def shared_frames(cache=None):
    """Inside this block every search on the same frame object reuses its RGB
    array and Screen (gray, reduced and direction maps), across templates.
    Several targets watched on one frame are prepared once, not once each.
    Threads that search the same frame pass the same cache dict."""
    if cache is None and _SHARED.get() is not None:
        yield
        return
    token = _SHARED.set({} if cache is None else cache)
    try:
        yield
    finally:
        _SHARED.reset(token)


_ONCE = threading.Lock()
# Preparation done for shared frames: count and milliseconds (measurement only).
PREP_STATS = {'screens': 0, 'ms': 0.}


def _once(cache, key, make):
    """cache[key], made by make() once even when several search threads ask
    for the same frame at the same time (the others wait for it)."""
    hit = cache.get(key)
    if hit is not None:
        return hit
    with _ONCE:
        lock = cache.get(('lock', key))
        if lock is None:
            lock = cache[('lock', key)] = threading.Lock()
    with lock:
        hit = cache.get(key)
        if hit is None:
            hit = cache[key] = make()
    return hit


def _prepared(pixels):
    started = time.perf_counter()
    screen = Screen(pixels)
    PREP_STATS['screens'] += 1
    PREP_STATS['ms'] += (time.perf_counter() - started) * 1000
    return screen


def _pixels(frame):
    """RGB array of a frame, converted once per search_regions call."""
    cache = _FRAMES.get()
    if cache is None or isinstance(frame, np.ndarray):
        return frame if isinstance(frame, np.ndarray) else rgb(frame)
    return _once(cache, ('rgb', id(frame)), lambda: (frame, rgb(frame)))[1]


def shared_pixels(frame):
    """The RGB array the searches of this screen share (shared_frames), made
    once; without a shared cache, or for another mode, an array of its own."""
    cache = _SHARED.get()
    if cache is None or getattr(frame, 'mode', None) != 'RGB':
        return np.asarray(frame)
    return _once(cache, ('rgb', id(frame)), lambda: (frame, rgb(frame)))[1]


def shared_part(frame, box):
    """One part (a run scope, a card's own area) of a shared screen, cut out
    once for all its searches: their arrays and maps are shared by the image
    object, so a copy per search made each of them again (12-24: up to 17
    copies of one screen with 8 nodes under a run scope). All of it: itself."""
    if tuple(box) == (0, 0, *frame.size):
        return frame
    cache = _SHARED.get()
    if cache is None:
        return frame.crop(box)
    return _once(cache, ('part', id(frame), tuple(box)), lambda: (frame, frame.crop(box)))[1]


def _screen(frame):
    """Screen (gray, coarse and gradient maps) shared by every stage of one search."""
    cache = _FRAMES.get()
    if cache is None:
        return Screen(frame)
    return _once(cache, ('screen', id(frame)), lambda: (frame, _prepared(_pixels(frame))))[1]


def _full_box(result, model):
    x,y,w,h = result['box']
    if result.get('method')=='silhouette' and model.silhouette is not None:
        ref=model.silhouette; sx,sy=w/ref.width,h/ref.height
        return (round(x-ref.x*sx),round(y-ref.y*sy),round(model.width*sx),round(model.height*sy))
    return x,y,w,h


def _close_rival(best, others, margin=.025):
    x,y,w,h = best['box']
    for other in others:
        a,b,c,d = other['box']
        apart = abs(a+c/2-x-w/2) > min(w,c)/2 or abs(b+d/2-y-h/2) > min(h,d)/2
        if apart and other['score'] >= best['score']-margin:
            return True
    return False


def _resolve(matches, incomplete):
    scope = _COLOR.get()
    if scope is not None and matches:
        pixels, model = scope
        kept = [m for m in matches if not color_mismatch(pixels, model, _full_box(m, model))]
        if len(kept) < len(matches) and not kept:
            return _result('not_found', '모양은 같지만 색이 다름')
        matches = known_place.told_apart(kept, pixels, model)
    return _resolve_scored(matches, incomplete)


DEFAULT_SCALES = (.8,.9,1.,1.1,1.2)


def usual_sizes(configured):
    """The sizes nobody narrowed: other sizes are looked for, too. One more size (the advice for a picture without a
    known screen scale) had switched that off (12-26)."""
    return set(DEFAULT_SCALES) <= set(configured)


# A file is a half or two thirds as large on this screen (12-26: a button of 92 x 33 at 91 x 33 is .90 alike, at 92 x 33 .99).
RESCUE_SIZES = (.5,.5714,.6,2/3,.7143,.75,1.25,4/3,1.5,5/3,1.75,2)


def _outline_scan(screen,model,threshold,offset,check,budget):
    outlines, outline_limited=outline_candidates(screen,model,check,limit=20*budget)
    verified=[]
    for _,x,y,w,h in outlines:
        candidates=[]
        for width,height in dict.fromkeys((w+dx,h+dy) for dx,dy in
                                          ((0,0),(-1,0),(1,0),(0,-1),(0,1),
                                           (-1,-1),(1,1),(-2,0),(2,0))):
            sx,sy=width/model.width,height/model.height
            if abs(sx-1)<.04 or abs(sx-sy)>.04*max(sx,sy):
                continue
            check()
            pixels, gray=model.variant(width,height)
            hit=verify(screen,pixels,gray,x,y,4,threshold,True,aligned=True)
            if hit is None or hit[0]+1e-6<threshold:
                continue
            score,px,py=hit
            point=(px+at_offset(width,offset[0]),py+at_offset(height,offset[1]))
            candidates.append(dict(score=score,box=(px,py,width,height),point=point,scale=width/model.width))
        if candidates:
            verified.append(max(candidates,key=lambda r:r['score']))
    return _resolve(verified,outline_limited)


def pose_matches(items,model,offset,method=None):
    return [dict(score=score,box=(x,y,w,h),
                 point=(x+at_offset(w,offset[0]),y+at_offset(h,offset[1])),
                 scale=w/model.width, method=method) for score,x,y,w,h in items]


def silhouette_scan(pixels, model, threshold, scales, offset, check, adaptive):
    if model.silhouette is None:
        return _result('not_found','색상 윤곽 후보 없음')
    low, high = (.30, 2.5) if adaptive else (min(scales)*.95, max(scales)*1.05)
    candidates = silhouette_candidates(pixels,model.silhouette,threshold,check,low,high)
    return _resolve([silhouette_match(hit,model,offset) for hit in candidates],False)


def silhouette_match(hit,model,offset):
    score,x,y,w,h=hit
    reference=model.silhouette
    sx,sy=w/reference.width,h/reference.height
    px=at_offset(model.width,offset[0])-reference.x
    py=at_offset(model.height,offset[1])-reference.y
    return dict(score=score,box=(x,y,w,h),point=(x+round(px*sx),y+round(py*sy)),
                scale=sx,method='silhouette')


def independent_scan(screen,model,threshold,offset,check, *, wide=False):
    glyph=glyph_candidates(screen,model,threshold,check)
    if glyph:
        return _resolve(pose_matches(glyph,model,offset,'glyph'),False)
    if wide:
        candidates=small_size_candidates(screen,model,threshold,check)
        if not candidates:
            candidates=wide_candidates(screen,model,threshold,check)
        return _resolve(pose_matches(candidates,model,offset),False)
    return _result('not_found','추가 후보 없음')


def _scan(frame, model, threshold, scales, offset, check, recovery=True, adaptive=False, budget=1, repeat=True):
    """repeat=False: search_regions already ran the tiny, glyph, outline and
    broad stages on this same crop and they found nothing; skip them."""
    if model.flat:
        boxes,uniform=color_boxes(_pixels(frame),model.pixels[0,0],max(1,round((1-threshold)*85)))
        if uniform:
            return _result('insufficient','화면 전체가 같은 색이라 위치를 구분할 수 없음')
        items=[(1.,int(x),int(y),int(w),int(h)) for x,y,w,h,count in boxes
               if count>=.96*w*h and proportional(w,h,model,scales,adaptive)]
        return _resolve(pose_matches(items,model,offset),False)
    screen = _screen(frame)
    sizes = {}
    for scale in scales:
        w,h = max(4,round(model.width*scale)),max(4,round(model.height*scale))
        if w <= frame.width and h <= frame.height:
            sizes.setdefault((w,h),scale)
    if not sizes:
        return _result('not_found', '이미지가 검색 영역보다 큼')
    lo,hi,_,_ = cv2.minMaxLoc(screen.gray)
    if hi == lo and model.gray.std() >= 3:
        return _result('not_found','화면에 대상의 밝기 무늬가 없음')

    def scan(sizes, directions, native=False, broad=False):
        matches = []
        incomplete = False
        for (w,h),scale in sizes.items():
            check()
            pixels, gray = model.variant(w,h)
            if directions:
                (positions, limited), stride = orientation_candidates(screen, pixels, check,budget)
            else:
                (positions, limited), stride = pixel_candidates(screen, gray, threshold, check, native=native, broad=broad,budget=budget)
            incomplete |= limited
            seen = set()
            for x,y in hopeful(screen,gray,positions,stride,threshold):
                check()
                verified = verify(screen, pixels,gray,x*stride,y*stride,
                                  stride+2 if stride>1 else 0,threshold,(w,h)!=(model.width,model.height))
                if verified is None:
                    continue
                score,a,b = verified
                if score+1e-6 >= threshold and (a,b) not in seen:
                    seen.add((a,b))
                    # Offset=1 must stay inside the matched rectangle.
                    point = (a+at_offset(w,offset[0]), b+at_offset(h,offset[1]))
                    matches.append(dict(score=score, box=(a,b,w,h), point=point, scale=scale))
        return matches, incomplete

    def resolved(matches, limited):
        result = _resolve(matches, limited)
        if result['status']!='incomplete' or result['score']<.985:
            return result
        # Independently verify the same scale at native resolution with a
        # high candidate floor. Weak coarse peaks cannot hide exact duplicates.
        w,h=result['box'][2:]
        _,gray=model.variant(w,h)
        positions,_=pixel_candidates(screen,gray,.999,check,native=True,precise=True,budget=budget)
        strong=[]
        for x,y in positions[0]:
            pixels,gray=model.variant(w,h)
            v=verify(screen,pixels,gray,x,y,0,.985)
            if v and v[0]>=.985:
                strong.append((v[0],v[1],v[2],w,h))
        return _resolve(pose_matches(strong,model,offset),positions[1]) if strong else result

    matches, limited = scan(sizes, False)
    result = resolved(matches, limited)
    if result['status'] in ('found','ambiguous') or not recovery:
        return result
    if repeat and min(model.width,model.height)<12:
        tiny=tiny_size_candidates(screen,model,check,scales,adaptive)
        r=_resolve(pose_matches(tiny,model,offset,'tiny_rgb'),False)
        if r['status'] in ('found','ambiguous'):
            return r
    if adaptive and repeat:
        result=independent_scan(screen,model,threshold,offset,check)
        if result['status'] in ('found','ambiguous'):
            return result
    # A rescue scan uses original-pixel gradients, independent of the
    # downsampled intensity response. Reuse its maps across all scales.
    extra = dict(sizes)
    if adaptive:
        for s in RESCUE_SIZES:
            w,h = max(4,round(model.width*s)),max(4,round(model.height*s))
            if w <= frame.width and h <= frame.height:
                extra.setdefault((w,h),s)
    extra_only = {size:scale for size,scale in extra.items() if size not in sizes}
    enlarged, extra_limited = scan(extra_only, False, broad=True)
    result = resolved(enlarged, extra_limited)          # (one yellow peach among 151 red ones, from a small file, 12-26)
    if result['status'] in ('found','ambiguous'):
        return result
    if adaptive and repeat:
        result=_outline_scan(screen,model,threshold,offset,check,budget)
        if result['status'] in ('found','ambiguous'):
            return result
        extra_limited |= result['status']=='incomplete'
    if adaptive and repeat:
        result=independent_scan(screen,model,threshold,offset,check,wide=True)
        if result['status'] in ('found','ambiguous'):
            return result
    recovered, rescue_limited = scan(sizes, True)
    if recovered:
        return _resolve(matches+recovered, limited or rescue_limited)
    skipped = {size:scale for size,scale in sizes.items()
               if min(size)>=24 and screen.gray.size>500000 and (len(sizes)<=2 or threshold>=.98)}
    if skipped:
        native, native_limited = scan(skipped, False, native=True)
        return _resolve(native, native_limited)
    return _resolve(matches, limited or rescue_limited or extra_limited)


def match(frame, template, threshold=.9, scales=(1.,), offset=(.5,.5), check=None,
          *, recovery=True, adaptive=None, budget=1, color=None):
    model = template if isinstance(template, Model) else Model(template)
    if color is not None:
        token = _COLOR.set((_pixels(frame), model) if color else None)
        try:
            return match(frame, model, threshold, scales, offset, check, recovery=recovery,
                         adaptive=adaptive, budget=budget)
        finally:
            _COLOR.reset(token)
    scales = tuple(scales)
    if adaptive is None:
        adaptive = usual_sizes(scales)
    check=check or (lambda:None)
    if recovery=='tiny':
        items=tiny_size_candidates(_screen(frame),model,check,scales,adaptive)
        return _resolve(pose_matches(items,model,offset,'tiny_rgb'),False)
    if recovery=='anchors':
        found,limited=exact_anchors(frame,model,check,budget)
        return _resolve(pose_matches(found,model,offset),limited)
    if recovery=='quick_scaled':
        if min(frame.size)<4:
            return _result('not_found','검색 영역이 작음')
        if adaptive:
            scales=tuple(dict.fromkeys((1.25,.8,.5,.625,*scales,2/3,.75,1.5)))
        items,limited=quick_scaled_candidates(_screen(frame),model,scales,threshold,check)
        return _resolve(pose_matches(items,model,offset),limited)
    if recovery in ('small','wide'):
        if not adaptive or model.flat:
            return _result('not_found','추가 후보 없음')
        screen=_screen(frame)
        items=(small_size_candidates(screen,model,threshold,check) if recovery=='small'
               else wide_candidates(screen,model,threshold,check))
        return _resolve(pose_matches(items,model,offset),False)
    if recovery=='glyph':
        return (independent_scan(_screen(frame),model,threshold,offset,check)
                if adaptive and not model.flat else _result('not_found','추가 후보 없음'))
    if recovery=='outline':
        return (_outline_scan(_screen(frame),model,threshold,offset,check,budget)
                if adaptive and not model.flat else _result('not_found','보완 후보 없음'))
    if recovery=='final':
        return _scan(frame,model,threshold,scales,offset,check,True,adaptive,budget,repeat=False)
    if recovery=='silhouette' or (recovery is True and model.silhouette is not None):
        shape = silhouette_scan(_pixels(frame),model,threshold,scales,offset,check,adaptive)
        if recovery=='silhouette' or shape['status'] in ('found','ambiguous'):
            return shape
    return _scan(frame,model,threshold,scales,offset,check,recovery,adaptive,budget)


def _refused(frame, model, match, origin, color):
    """Why gate.judge refuses this place ('' when it does not; a label that
    cannot be read does not count)."""
    x, y, w, h = match['box']
    local = dict(match, box=(x - origin[0], y - origin[1], w, h))
    failed = gate.judge(_pixels(frame), model, local, color=bool(color), text=VETO_TEXT,
                        full_box=_full_box(local, model))
    return '' if failed == 'text_unread' else failed


def _other_label(boxes):
    boxes = [tuple(b) for b in boxes]
    return _result('not_found', REFUSAL_TEXT['text'], dict(refused_box=boxes[0], refused_boxes=boxes, **NO_MATCH))


def _held_label(box):
    """Letters that may be others: neither found nor absent."""
    return _result('incomplete', REFUSAL_TEXT['text_unread'], dict(refused_box=tuple(box), **NO_MATCH))


def _on_any(box, places):
    """The middle of box lies on one of the places."""
    x, y, w, h = box
    return any(a <= x + w / 2 < a + c and b <= y + h / 2 < b + d for a, b, c, d in places)


def judged(frame, model, result, origin, color, refused):
    """A found place through the judgement shared with the click-time recheck
    (gate.judge): the result itself, or what it is instead."""
    if not result.get('found'):
        return result
    pixels = _pixels(frame)
    if not getattr(model, 'expected_text', '') and as_captured(pixels, model, _full_box(
            dict(result, box=(result['box'][0]-origin[0], result['box'][1]-origin[1], *result['box'][2:])), model)):
        return result
    if result.get('method') == 'masked':
        if gate.swapped_glyph(pixels, model, result, origin):
            return _other_label([result['box'], *refused])
        return _held_label(result['box']) if gate.unsure_cut_out(pixels, model, result['box'], origin) else result
    ox, oy = origin
    x, y, w, h = result['box']
    local = dict(result, box=(x-ox, y-oy, w, h))
    full = _full_box(local, model)
    failed = gate.judge(pixels, model, local, color=bool(color), text=VETO_TEXT, full_box=full)
    if not failed and model.alpha is not None and recognition_matte.fits_better_registered(pixels, model, full, bool(color)):
        failed = 'text'
    if not failed and color and model.alpha is not None and recognition_matte.another_color(pixels, model, full):
        failed = 'color'
    if not failed:
        return result
    if result.get('method') == 'feature' and not getattr(model, 'expected_text', ''):
        there = lies_there(pixels, model, local['box'])
        if there is not None:
            return dict(result, box=(there[0]+ox, there[1]+oy, *there[2:]), scale=1.)
    # Unread text is no evidence either way: held, not absent. refused_box:
    # where something much like it is (a caller waiting for it to leave must
    # not take that for 'gone').
    if failed == 'text':
        return _other_label([result['box'], *refused])
    return _result('incomplete' if failed in ('text_unread', 'other_word') else 'not_found', REFUSAL_TEXT[failed],
                   dict(refused_box=tuple(result['box']), **NO_MATCH))


def large_search(frame, model, regions, origin, configured, source_dpi, threshold, offset, check=None, *, color=True,
                 quick=False):
    """The stage for large pictures (recognition_large), judged here at full size.
    quick: a place whose pixels are not all the same is asked by its features at once."""
    check = check or (lambda: None)
    full, cache, found, more = _pixels(frame), _FRAMES.get(), [], False
    wide = usual_sizes(configured)
    for region in regions:
        x, y, w, h = region['rect']
        l, t = x - origin[0], y - origin[1]
        view = full[max(0, t):t+h, max(0, l):l+w]
        make = lambda: (frame, recognition_large.Look(view))
        look = (make() if cache is None else _once(cache, ('large', id(frame), l, t, w, h), make))[1]

        doubted = [] if quick and FEATURES else None
        moves = [2]

        def judge(a, b, tw, th):
            hit = at_that_size(a, b, tw, th)
            if hit is None and moves[0]:        # the likeliest places: also at the usual size nearby (63 % of a file for 67 %, 12-26)
                moves[0] -= 1
                a, b, *size = known_place.moved_to_usual_size(model, view, (a, b, tw, th))
                hit = at_that_size(a, b, *size) if size != [tw, th] else None
                return hit and (*hit, *size)
            return hit

        def at_that_size(a, b, tw, th):
            if model.mask is not None:
                pixels, _, mask = _mask_variant(model, tw, th)
                a, b = recognition_large.settled(recognition_large.apart(view, pixels, mask), a, b)
                if as_captured(view, model, (a, b, tw, th)):
                    return 1., a, b
                score = _masked_verify(view, model, a, b, tw, th, threshold, color)
                return None if score is None else (score, a, b)
            pixels, gray = model.variant(tw, th)
            a, b = recognition_large.settled(recognition_large.apart(view, pixels), a, b)
            if a < 0 or b < 0 or b+th > view.shape[0] or a+tw > view.shape[1]:
                return None
            if as_captured(view, model, (a, b, tw, th)):
                return 1., a, b
            hit = verify(Screen(np.ascontiguousarray(view[b:b+th, a:a+tw])), pixels, gray, 0, 0, 0, threshold,
                         (tw, th) != (model.width, model.height))
            return None if hit is None or hit[0] + 1e-6 < threshold else (hit[0], a, b)
        hits, limited = recognition_large.search(look, model, scale_candidates(configured, source_dpi, region['dpi']),
                                                 judge, check, wide=wide, doubted=doubted)
        more |= limited
        if len(hits) > 1 and max(h['score'] for h in hits) < .998:
            hits = known_place.told_apart([_finest(h, at_that_size) for h in hits], view, model)
        for hit in hits:
            a, b, tw, th = hit['box']
            box = a + max(l, 0) + origin[0], b + max(t, 0) + origin[1], tw, th
            known_place.note_found(_area(region, origin), hit['box'])
            found.append(dict(hit, box=box, monitor=region.get('device'), method=None if model.mask is None else 'masked',
                              large=True, point=(box[0] + at_offset(tw, offset[0]), box[1] + at_offset(th, offset[1]))))
        settled = quick and known_place.remember(model, view, _area(region, origin), None if hits else doubted)
        if doubted and not hits and not settled:
            status, best, _ = photo.locate_at(view, doubted, model, offset, color=bool(color), check=check)
            if status == 'ambiguous':
                return _result('ambiguous', '후보 여러 개')
            if best is not None:
                known_place.note_found(_area(region, origin), tuple(int(v) for v in best['box']))
                by = max(l, 0) + origin[0], max(t, 0) + origin[1]
                found.append(dict(best, large=True, monitor=region.get('device'), point=(best['point'][0] + by[0], best['point'][1] + by[1]),
                                  box=(best['box'][0] + by[0], best['box'][1] + by[1], *best['box'][2:])))
    result = _resolve_scored(found, more, (model.width, model.height))
    return result if result['status'] in ('found', 'ambiguous') else _result('incomplete', '기본 후보 확인 · 정밀 검색 대기')


def _finest(hit, at_that_size):
    """The size of a file is rounded: the thing on the screen is a pixel wider or lower than 1.5 times the file, and among
    others that are nearly it that pixel hid which one it is (12-26: the one logo without its antenna)."""
    for _ in range(2):
        a, b, w, h = hit['box']
        near = [(at_that_size(a, b, w + i, h + j), w + i, h + j) for i, j in ((0, -1), (0, 1), (-1, 0), (1, 0), (-1, -1), (1, 1))]
        best = max((v for v in near if v[0] is not None), key=lambda v: v[0][0], default=None)
        if best is None or best[0][0] <= hit['score']:
            break
        (score, a, b), w, h = best
        hit = dict(hit, score=score, box=(a, b, w, h))
    return hit


def _area(region, origin):
    return tuple(region['rect']), tuple(origin)


def _still_another(frame, model, regions, origin, offset):
    """The quick look at a large picture may stop here (known_place): True, or what is found there."""
    if not known_place.known(model, [_area(r, origin) for r in regions]):
        return False
    full = _pixels(frame)
    came = []
    for r in regions:
        x, y, w, h = r['rect']
        l, t = max(0, x-origin[0]), max(0, y-origin[1])
        there = known_place.still_another(model, full[t:y-origin[1]+h, l:x-origin[0]+w], _area(r, origin))
        if there is False:
            return False
        if there is not True:
            a, b, tw, th = there
            came.append(dict(NO_MATCH, score=1., box=(a+l+origin[0], b+t+origin[1], tw, th), scale=1., large=True, monitor=r.get('device'),
                             method=None if model.mask is None else 'masked',
                             point=(a+l+origin[0]+at_offset(tw, offset[0]), b+t+origin[1]+at_offset(th, offset[1]))))
    return True if not came else came[0] if len(came) == 1 else False


def _remember_refused(frame, model, regions, origin, box):
    """A place that was found and then refused: the next quick look asks it first (known_place)."""
    a, b, w, h = box
    for r in regions:
        x, y, rw, rh = r['rect']
        if x <= a and y <= b and a + w <= x + rw and b + h <= y + rh:
            l, t = max(0, x-origin[0]), max(0, y-origin[1])
            view = _pixels(frame)[t:y-origin[1]+rh, l:x-origin[0]+rw]
            known_place.remember(model, view, _area(r, origin), [(a-origin[0]-l, b-origin[1]-t, w, h)])
            return


def by_its_pixels(pixels, model, box):
    """'exact_rgb' or 'scaled_rgb' when every pixel there is the picture's (as
    exact_anchors and small_anchor_candidates prove it), else None."""
    from PIL import Image
    x, y, w, h = box
    patch = np.ascontiguousarray(pixels[y:y+h, x:x+w])
    if patch.shape[:2] != (h, w):
        return None
    same = (w, h) == (model.width, model.height)
    want = model.pixels if same else model.anchor_variant(w, h, Image.Resampling.LANCZOS).pixels
    return ('exact_rgb' if same else 'scaled_rgb') if cv2.norm(patch, want, cv2.NORM_INF) <= 5 else None


def _at_the_usual_size(frame, model, result, origin):
    """A low bar is as near to itself some hundredths longer: 97 % was refused as another state of itself (12-26)."""
    if model.mask is not None or model.alpha is not None or result.get('method') not in (None, 'pose'):
        return result
    x, y, w, h = result['box']
    a, b, c, d = known_place.moved_to_usual_size(model, _pixels(frame), (x-origin[0], y-origin[1], w, h))
    if (c, d) == (w, h):
        return result
    (px, py), a, b = result['point'], a+origin[0], b+origin[1]
    return dict(result, box=(a, b, c, d), scale=c/model.width, point=(a+round((px-x)*c/w), b+round((py-y)*d/h)))


def judged_large(frame, model, result, origin, color):
    """judged; a picture that is there pixel by pixel is known by that alone."""
    def proven(result):
        x, y, w, h = result['box']
        method = by_its_pixels(_pixels(frame), model, (x-origin[0], y-origin[1], w, h))
        return dict(result, method=method) if method else None
    if not result['found'] or model.mask is not None or result.get('method') == 'feature':
        return judged(frame, model, result, origin, color, [])
    result = _at_the_usual_size(frame, model, result, origin)
    first = proven(result) if tuple(result['box'][2:]) == (model.width, model.height) or result['score'] >= .999 else None
    after = judged(frame, model, first or result, origin, color, [])
    return after if after['found'] or first else proven(result) or after


def warm_large(model, configured, source_dpi, dpi, threshold, *, color=True):
    """Everything the first look at a large picture would have to prepare (its
    small copies, its word, its judgement), by finding it once on a page of its own."""
    large = recognition_large.of(model)
    if large is None:
        return
    scales = scale_candidates(configured, source_dpi, dpi)
    recognition_large.prepare(large, scales, wide=usual_sizes(configured))
    edge = 24
    page = np.full((model.height+2*edge, model.width+2*edge, 3), 128, np.uint8)
    region = dict(rect=(0, 0, page.shape[1], page.shape[0]), dpi=dpi, device='')
    from screen_image import ScreenImage
    # ... and not finding it there: what its other quick stages need was made
    # at the first real look (100 ms, and the picture came and went, 12-25).
    for there in (model.pixels, np.roll(model.pixels, model.width // 2, axis=1)[::-1]):
        page = page.copy()
        page[edge:-edge, edge:-edge] = there
        search_regions(ScreenImage(page), model, [region], (0, 0), configured, source_dpi, threshold, (.5, .5), quick=True,
                       color=color)


def search_regions(frame, template, regions, origin, configured, source_dpi,
                   threshold, offset, check=None, *, budget=1, quick=False, fast=False, color=True,
                   heavy=True, prefer=None):
    """prefer: a size the image was last found at (F01); tried first."""
    """heavy=False stops before the last rescue pass, the most expensive one;
    the polling loop runs that pass only every few seconds."""
    if not regions:
        raise RuntimeError('검색 가능한 모니터 없음')
    model = template if isinstance(template, Model) else Model(template)
    shared = _SHARED.get()
    token = _FRAMES.set(shared if shared is not None else {})
    try:
        if model.strict:
            return strict_search(frame, model, regions, origin, offset, check)
        refused = []

        def noted(result):
            # Places refused on the way are told with any 'nothing there'.
            if refused and not result.get('found') and result['status'] in ('not_found', 'incomplete') \
                    and not set(refused) <= set(result.get('refused_boxes', ())):
                result['refused_boxes'] = [tuple(b) for b in (*refused, *result.get('refused_boxes', ()))]
            return result

        def thorough():
            found = matte_search(frame, model, regions, origin, configured, source_dpi, threshold, offset,
                                 check, color=color, refused=refused, thorough=True)
            if found['status'] == 'found' and gate.swapped_glyph(_pixels(frame), model, found, origin):
                refused.append(tuple(found['box']))
                return None
            if found['status'] == 'found' and gate.unsure_cut_out(_pixels(frame), model, found['box'], origin):
                return _held_label(found['box'])
            return found if found['status'] in ('found', 'ambiguous') else None
        if model.alpha is not None:
            matte = matte_search(frame, model, regions, origin, configured, source_dpi, threshold, offset,
                                 check, color=color, quick=quick, refused=refused, prefer=prefer)
            if matte['status'] == 'found' and gate.swapped_glyph(_pixels(frame), model, matte, origin):
                return _other_label([matte['box'], *refused])
            if matte['status'] == 'found' and gate.unsure_cut_out(_pixels(frame), model, matte['box'], origin):
                return _held_label(matte['box'])
            if matte['status'] in ('found', 'ambiguous'):
                return matte
            if quick == 'proof':
                # The last look before a clicked picture counts as gone: also
                # behind a busy photo, which the quick comparison misses.
                found = thorough()
                if found is not None:
                    return found
            if refused and quick:
                return _other_label(refused)
            if quick:
                # Its own comparison covers what a quick pass looks for; the
                # flattened copy is compared by the precise pass only.
                return _result('incomplete', '기본 후보 확인 · 정밀 검색 대기')
        there = quick is True and _still_another(frame, model, regions, origin, offset)
        if there is True:
            return _result('incomplete', '기본 후보 확인 · 정밀 검색 대기')
        if there:
            known_place.forget(model)
            return _result('found', '발견', there)
        large = large_search(frame, model, regions, origin, configured, source_dpi, threshold, offset, check,
                             color=color, quick=quick is True) if recognition_large.of(model) else None
        if large is not None and (large['status'] in ('found', 'ambiguous') or quick is True):
            # A quick look at a large picture is this stage alone (12-25); what
            # it cannot see (blurred, turned, partly covered) the precise search does.
            proposed, large = large, judged_large(frame, model, large, origin, color)
            if quick is True and proposed['found'] and not large['found']:
                _remember_refused(frame, model, regions, origin, proposed['box'])
            refused += [tuple(b) for b in large.get('refused_boxes', ())]
            if quick is True and large['status'] == 'incomplete':
                # The very same pixels (2 ms), and one colour on another
                # background (a digit of a video, 5 ms).
                shape = _search_regions(frame, model, regions, origin, configured, source_dpi, threshold, offset,
                                        check, quick='shape', color=color)
                shape = judged(frame, model, shape, origin, color, refused)
                large = shape if shape['status'] in ('found', 'ambiguous') else large
            if large['status'] in ('found', 'ambiguous'):
                known_place.forget(model)
            if large['status'] == 'found' and len(regions) == 1:
                l, t = (max(0, regions[0]['rect'][n] - origin[n]) + origin[n] for n in (0, 1))
                known_place.note_found(_area(regions[0], origin), (large['box'][0]-l, large['box'][1]-t, *large['box'][2:]))
            if quick is True or large['status'] in ('found', 'ambiguous'):
                return noted(large)
        if model.mask is not None and (large is None or _plain(model)):
            masked = masked_search(frame, model, regions, origin, configured, source_dpi, threshold,
                                   offset, check, color=color, wide=not quick, prefer=prefer)
            if masked['status'] == 'found' and model.alpha is not None and recognition_matte.nothing_there(
                    _pixels(frame), model, (masked['box'][0] - origin[0], masked['box'][1] - origin[1],
                                            *masked['box'][2:]), bool(color)):
                masked = _result('not_found', '일치하는 이미지 없음')
            if masked['status'] == 'found' and (_on_any(masked['box'], refused)
                                                or gate.swapped_glyph(_pixels(frame), model, masked, origin)):
                return _other_label([masked['box'], *refused])
            if masked['status'] == 'found' and gate.unsure_cut_out(_pixels(frame), model, masked['box'], origin):
                return _held_label(masked['box'])
            if masked['status'] in ('found', 'ambiguous'):
                return masked
            # Nothing on the kept pixels: the registered rectangle (with the
            # background it was captured on) may still be on screen as it was,
            # rescaled, blurred... The ordinary search below handles that the
            # way v66 did. Measured on real transparent photos: v66 66 %,
            # mask only 40 % (no rescue scales, no rivals).
        if model.alpha is not None and model.flat:
            # A white logo flattened on white is an empty picture: the ordinary
            # search would 'find' it on any empty part of a page.
            return thorough() or noted(_result('not_found', '일치하는 이미지 없음'))
        result = _search_regions(frame, model, regions, origin, configured, source_dpi, threshold, offset,
                                 check, budget=budget, quick=quick, fast=fast, color=color, heavy=heavy,
                                 prefer=prefer)
        if model.alpha is not None and result['status'] in ('not_found', 'incomplete'):
            matte = thorough()
            if matte is not None:
                return matte
        candidates = result.pop('candidates', None)
        reasons = ([_refused(frame, model, c, origin, color) for c in candidates]
                   if result['status'] == 'ambiguous' and candidates and len(candidates) <= 12 else [])
        if reasons and all(reasons):
            # Several alike places, and the judgement every single match must
            # pass refuses each of them (a landscape photo on plain stripes):
            # no reason to hold, and no proof of absence either. Held for ever,
            # a card that was clicked was never seen to leave (2026-12-19).
            labels = [tuple(c['box']) for c, why in zip(candidates, reasons) if why in ('text', 'other_word')]
            return noted(_result('incomplete', '기본 후보 확인 · 정밀 검색 대기' if quick else '후보 검사 한도 도달',
                                 dict(NO_MATCH, refused_boxes=labels)))
        if result.get('found') and _on_any(result['box'], refused):
            return _other_label([result['box'], *refused])
        if result.get('found'):
            result = _at_the_usual_size(frame, model, result, origin)
            checked = judged(frame, model, result, origin, color, refused)
            if checked is not result:
                return noted(checked)
        if result.get('found') and RIVAL_CHECK:
            rival = rival_elsewhere(frame, model, result, origin, threshold, color, check)
            if rival is not None:
                return _result('ambiguous', '경쟁 후보', result, rival)
        return noted(result)
    finally:
        _FRAMES.reset(token)


FEATURES = True
# One search area at a time (2026-12-23, memory): each needs about 400 MB while
# it runs and uses every core already: two at once took 234 ms, two in turn 146
# and 289 ms. Not the small check before a click (recheck): it never waits.
_FEATURE_TURN = threading.Lock()


def feature_region(frame, box, view, model, offset, color, check=None):
    """The feature stage on one search area; screen features once per frame
    and area (shared through the frame cache by every target: method C)."""
    cache = _FRAMES.get()
    def make():
        gray = cv2.cvtColor(np.ascontiguousarray(view), cv2.COLOR_RGB2GRAY)
        with _FEATURE_TURN:
            return frame, photo.screen_features(gray, check)
    feats = make()[1] if cache is None else _once(cache, ('features', id(frame), box), make)[1]
    status, best, second = photo.locate(view, feats, model, offset, color=bool(color))
    if status == 'found':
        return _result('found', '발견', best)
    if status == 'ambiguous':
        return _result('ambiguous', '후보 여러 개', best, second)
    return _result('not_found', '추가 후보 없음')


# Methods whose hit compares the pixels themselves: decided at once.
_DIRECT = {'exact_rgb', 'button', 'scaled_rgb', 'tiny_rgb', None}


def _same_place(a, b):
    x, y, w, h = a['box']
    p, q, c, d = b['box']
    return abs(x+w/2-p-c/2) <= max(w, c)/2 and abs(y+h/2-q-d/2) <= max(h, d)/2


def _at_its_size(result, crops, model, threshold, offset, check, budget, color):
    """The result, or the one place where the picture is as large as it was registered if that is more alike: asked
    when it was nearly found at nine tenths (a bar at 97 %, laid over its own end, 12-26)."""
    found=[]
    for region,crop in crops:
        r=match(crop,model,threshold,(1.,),offset,check,recovery=False,adaptive=False,budget=budget)
        if r['found'] and not contradicts_silhouette(crop,model,r['box']) and not (color and color_mismatch(_pixels(crop),model,r['box'])):
            (x,y,_,_),(a,b,w,h),(px,py)=region['rect'],r['box'],r['point']
            found.append(dict(r,box=(a+x,b+y,w,h),point=(px+x,py+y),monitor=region['device']))
    return found[0] if len(found)==1 and found[0]['score'] > result['score'] and _same_place(found[0],result) else result


def collect_then_decide(examine, stages):
    """Run cheap stages in order (D5). A hold ends at once; a direct pixel hit
    is decided at once (as before); an indirect hit waits for the remaining
    cheap stages: another stage finding the target elsewhere makes it a hold.
    None when no stage found anything (the caller goes on)."""
    first = None
    for stage in stages:
        r = examine(stage)
        if r['status'] == 'ambiguous':
            return r if first is None else _result('ambiguous', '후보 여러 개', first, r.get('score') or 0)
        if r['status'] != 'found':
            continue
        if first is None:
            if r.get('method') in _DIRECT:
                return r
            first = r
        elif not _same_place(first, r):
            return _result('ambiguous', '후보 여러 개', first, r.get('score') or 0)
    return first


def _search_regions(frame, model, regions, origin, configured, source_dpi,
                    threshold, offset, check=None, *, budget=1, quick=False, fast=False, color=True,
                    heavy=True, prefer=None):
    configured = tuple(configured)
    adaptive = usual_sizes(configured)
    prepared = []
    crops = {}
    full_pixels = None
    for region in regions:
        x,y,w,h = region['rect']
        ox,oy = origin
        box = (x-ox,y-oy,x-ox+w,y-oy+h)
        scales = scale_candidates(configured, source_dpi,region['dpi'])
        prepared.append((region,box,scales))

    def crop_for(box):
        # Shared across templates inside shared_frames(): the same crop object,
        # so its prepared Screen is reused too.
        cache=_FRAMES.get()
        if cache is None:
            if box not in crops:
                crops[box]=frame.crop(box)
            return crops[box]
        return _once(cache,('crop',id(frame),box),lambda:(frame,crop_shared(cache,box)))[1]

    def crop_shared(cache, box):
        # The whole screen is the frame itself, and a part of it is a view of
        # the frame's array: neither is copied again (2026-12-23, memory).
        l,t,r,b=box
        if (l,t,r,b)==(0,0,frame.width,frame.height):
            return frame
        crop=frame.crop(box)
        if 0<=l<r<=frame.width and 0<=t<b<=frame.height:
            cache[('rgb',id(crop))]=(crop,_pixels(frame)[t:b,l:r])
        return crop

    def view_screen(box, view):
        cache=_FRAMES.get()
        if cache is None:
            return Screen(view)
        return _screen(crop_for(box))      # the preparation the other stages use, not a second one

    def examine(recovery):
        nonlocal full_pixels
        found, failures = [], []
        pixels = None
        array_search = recovery in ('silhouette','fast_anchors','button','small_anchors','button_scale',
                                    'scaled_anchors','quick_scaled','text','feature','remembered')
        if array_search:
            if full_pixels is None:
                full_pixels = _pixels(frame)
            pixels = full_pixels
        for region,box,scales in prepared:
            l,t,r_,b_=box
            if full_pixels is None:
                full_pixels = _pixels(frame)
            scope_pixels = (full_pixels[t:b_,l:r_] if full_pixels is not None and 0<=l<r_<=frame.width and 0<=t<b_<=frame.height
                            else _pixels(crop_for(box)))
            token=_COLOR.set((scope_pixels, model) if color else None)
            try:
                r = examine_region(recovery, region, box, scales, pixels)
            finally:
                _COLOR.reset(token)
            r['monitor'] = region['device']
            if r['box']:
                x,y,_,_ = region['rect']
                a,b,w,h = r['box']
                px,py = r['point']
                r.update(box=(x+a,y+b,w,h),point=(x+px,y+py))
            if r.get('candidates'):
                # The same move for every place it hesitates between (the
                # matches themselves may be shared, so copies).
                x,y,_,_ = region['rect']
                r['candidates'] = [dict(c,box=(x+c['box'][0],y+c['box'][1],*c['box'][2:]),
                                        point=(x+c['point'][0],y+c['point'][1])) for c in r['candidates']]
            if r['status'] == 'ambiguous':
                return r
            (found if r['found'] else failures).append(r)
        limited = any(r['status']=='incomplete' for r in failures)
        if found:
            return _resolve(found,limited)
        return next((r for r in failures if r['status']=='incomplete'),failures[0])

    def examine_region(recovery, region, box, scales, pixels):
            if pixels is not None:
                l,t,r,b=box
                view=pixels[t:b,l:r] if 0<=l<r<=frame.width and 0<=t<b<=frame.height else _pixels(crop_for(box))
                if recovery=='quick_scaled':
                    ordered = tuple(dict.fromkeys((1.25,.8,.5,.625,*scales,2/3,.75,1.5))) if adaptive else scales
                    items,limited=quick_scaled_candidates(view_screen(box,view),model,ordered,threshold,check or (lambda:None))
                    r=_resolve(pose_matches(items,model,offset),limited)
                    if r['found'] and contradicts_silhouette(view,model,r['box']):
                        r=_result('not_found','글자 안쪽 모양이 다름')
                elif recovery=='scaled_anchors':
                    common = list(scales)
                    if adaptive or quick=='shape':
                        common = [.8,1.25] if quick else [*scales,1.25,4/3]
                        if source_dpi:
                            common.append(region['dpi']/source_dpi)
                    items,limited=small_anchor_candidates(view,model,[s for s in common if .2<=s<=4],
                                                           check or (lambda:None),budget)
                    r=_resolve(pose_matches(items,model,offset,'scaled_rgb'),limited)
                elif recovery=='button_scale':
                    items,limited=small_anchor_candidates(view,model,(1.25,),check or (lambda:None),budget)
                    r=_resolve(pose_matches(items,model,offset,'scaled_rgb'),limited)
                elif recovery=='small_anchors':
                    if min(model.width,model.height)<=26:
                        if adaptive:
                            common = {.8,1.25,1.5}
                            if source_dpi:
                                common.add(region['dpi']/source_dpi)
                        else:
                            common = scales
                    else:
                        common = (.5,1.25)
                    items,limited=small_anchor_candidates(view,model,sorted(s for s in common if .2<=s<=4),
                                                           check or (lambda:None),budget)
                    r=_resolve(pose_matches(items,model,offset,'scaled_rgb'),limited)
                elif recovery=='remembered':
                    items,limited=small_anchor_candidates(view,model,(prefer,),check or (lambda:None),budget)
                    r=_resolve(pose_matches(items,model,offset,'scaled_rgb'),limited)
                    if not r['found'] and r['status']!='ambiguous':
                        r=match(crop_for(box),model,threshold,(prefer,),offset,check,recovery=False,
                                adaptive=False,budget=budget)
                        if r['found'] and contradicts_silhouette(crop_for(box),model,r['box']):
                            r=_result('not_found','글자 안쪽 모양이 다름')
                elif recovery=='feature':
                    r=feature_region(frame,box,view,model,offset,color,check)
                elif recovery=='text':
                    items=text_candidates(view,model,scales,color_mismatch,check or (lambda:None))
                    r=_resolve(pose_matches(items,model,offset,'text'),False)
                elif recovery=='button':
                    r=_resolve_scored(pose_matches(button_candidates(view,model,check or (lambda:None)),model,offset,'button'),False)
                elif recovery=='fast_anchors':
                    candidates,limited=exact_anchors(view,model,check or (lambda:None),budget,
                                                      maximum=8000,candidate_limit=24)
                    r=_resolve(pose_matches(candidates,model,offset,'exact_rgb'),limited)
                else:
                    r=silhouette_scan(view,model,threshold,scales,offset,check or (lambda:None),adaptive)
            else:
                crop = crop_for(box)
                r = match(crop,model,threshold,scales,offset,check,recovery=recovery,adaptive=adaptive,budget=budget)
                if r['found'] and r.get('method')!='silhouette':
                    if contradicts_silhouette(crop,model,r['box']):
                        r = _result('not_found','글자 안쪽 모양이 다름')
            return r

    if quick=='shape':
        # (The same pixels with the old background too: a cut-out was just looked for on any background.)
        same=model.mask is None
        stages=('fast_anchors',)*(same and 1. in configured)+(('scaled_anchors',)*same+('silhouette',))*(model.silhouette is not None)
        return (collect_then_decide(examine,stages) if stages else None) or _result('not_found','추가 후보 없음')
    has_silhouette=model.silhouette is not None
    # Cheap stages, in the old order. D5: the first stage that finds something
    # no longer decides alone when its evidence is indirect (outline, resized
    # guesses): the remaining cheap stages run too, and a hit of another stage
    # at another place makes the result a hold instead of a click.
    cheap=[]
    if prefer and .2<=prefer<=4 and not model.flat:
        cheap.append('remembered')
    if 1. in configured and not model.flat and (fast or max(model.width,model.height)<=80):
        cheap.append('fast_anchors' if fast else 'anchors')
        if fast:
            cheap.append('button')
    # A full-pixel match at the rendered size is stronger evidence than a
    # silhouette. The latter can also match part of a striped illustration.
    if has_silhouette and min(model.width,model.height)>26:
        cheap.append('scaled_anchors')
    elif fast and quick and adaptive and 27<=model.height<=110 and 2*model.height<=model.width<=400:
        cheap.append('button_scale')
    if has_silhouette:
        cheap.append('silhouette')
    small = 4<=min(model.width,model.height)<=26
    short_text = adaptive and has_silhouette and max(model.width,model.height)<=360
    if fast and quick and not model.flat and (small or short_text):
        cheap.append('small_anchors')
    if fast and quick and not model.flat and min(model.width,model.height)>26:
        cheap.append('quick_scaled')
    decided=collect_then_decide(examine,cheap)
    if decided is not None:
        return decided
    if not quick and FEATURES and photo.detailed(model):
        # Detailed images (photos, illustrations, screens): feature matching
        # with the position check finds them rescaled, turned or partly
        # covered. Screen features are shared by every target on this frame.
        feature=examine('feature')
        if feature['status'] in ('found','ambiguous'):
            return feature
    if fast and quick and len(prepared)>1 and not model.flat and 1. in configured:
        return _result('incomplete','원본 크기 검색 완료 · 다른 크기 계속 확인 중')
    if fast and min(model.width,model.height)>=24 and (min(model.width,model.height)>=160 or len(prepared)==1):
        pose,doubtful=[],[]
        for region,box,_ in prepared:
            x,y,_,_=region['rect']
            for hit in pose_candidates(crop_for(box),model,threshold,offset,check or (lambda:None)):
                if contradicts_silhouette(crop_for(box),model,hit['box']):
                    continue
                if color and color_mismatch(_pixels(crop_for(box)),model,hit['box']):
                    continue
                a,b,w,h=hit['box']
                px,py=hit['point']
                moved=dict(hit,box=(a+x,b+y,w,h),point=(px+x,py+y),monitor=region['device'],method='pose')
                # A candidate whose interior disagrees cannot be chosen, but it still competes:
                # dropping it must not turn a close call into a confident click on the other.
                (pose if interior_agrees(_pixels(crop_for(box)),model,hit['box']) else doubtful).append(moved)
        if pose:
            result=_resolve(pose,False)
            if result['found'] and _close_rival(result,doubtful):
                return _result('ambiguous','후보 여러 개',result,result['score'])
            return result if not result['found'] or 1. not in configured or result['score'] >= .985 else _at_its_size(
                result,[(region,crop_for(box)) for region,box,_ in prepared],model,threshold,offset,check,budget,color)
        if quick and min(model.width,model.height)>=160:
            return _result('incomplete','빠른 검색 완료 · 새 화면 확인 중')
    result=examine(False)
    if result['status'] in ('found','ambiguous','insufficient'):
        return result
    if quick and fast:
        return _result('incomplete','빠른 검색 완료 · 새 화면 확인 중')
    glyph=examine('glyph') if adaptive else _result('not_found','추가 후보 없음')
    if glyph['status'] in ('found','ambiguous'):
        return glyph
    outline=examine('outline')
    if outline['status'] in ('found','ambiguous'):
        return outline
    if not model.flat:
        # Labels drawn again at another DPI: confirmed by reading the text.
        text=examine('text')
        if text['status'] in ('found','ambiguous'):
            return text
    if not quick and not model.flat and min(model.width,model.height)<12:
        tiny=examine('tiny')
        if tiny['status'] in ('found','ambiguous'):
            return tiny
    if adaptive and not quick and not model.flat:
        broad=examine('small' if min(model.width,model.height)<24 else 'wide')
        if broad['status'] in ('found','ambiguous'):
            return broad
    if quick:
        # Keep the first polling pass short. A later full pass checks
        # additional size presets and orientation candidates.
        return _result('incomplete','기본 후보 확인 · 정밀 검색 대기')
    if not heavy:
        return _result('incomplete','정밀 검색 일부 완료 · 마지막 확인 대기')
    # The stages above already covered silhouette, tiny, glyph, outline and
    # broad sizes on these crops; the last pass adds only what they did not.
    final=examine('final')
    if (final['status']=='not_found' and final.get('code')=='none'
            and outline['status']=='incomplete'):
        return _result('incomplete','후보 검사 한도 도달')
    return final


def recheck(frame, model, previous, threshold, offset, check=None, *, color=True):
    """Only search nearby pixels at the previously measured size. The same
    gates as the search: color, and the label's text for resized matches."""
    if model.strict or (model.mask is not None and previous.get('method') in ('masked', 'strict')) \
            or previous.get('method') == 'matte':
        result = masked_recheck(frame, model, previous, threshold, offset, color=color)
        if not model.strict and result.get('found') and gate.swapped_glyph(rgb(frame), model, result, (0, 0)):
            return _result('not_found', REFUSAL_TEXT['text'])
        if not model.strict and result.get('found') and gate.unsure_cut_out(rgb(frame), model, result['box']):
            return _result('not_found', REFUSAL_TEXT['text_unread'])
        return result
    result = _recheck(frame, model, previous, threshold, offset, check)
    if result['found'] and result['box']:
        # The same judgement as the search (gate.judge): color (a button
        # turned gray), glyph and text.
        # Not by its very pixels any more (exact, scaled): judged as any match (T114).
        method = result.get('method', None if previous.get('method') in ('exact_rgb', 'scaled_rgb') else previous.get('method'))
        judged = dict(result, method=method)
        failed = gate.judge(rgb(frame), model, judged, color=bool(color), text=VETO_TEXT,
                            full_box=_full_box(judged, model))
        if failed:
            return _result('not_found', REFUSAL_TEXT[failed])
    return result


def _recheck(frame, model, previous, threshold, offset, check=None):
    """Only search nearby pixels at the previously measured size."""
    x,y,w,h = previous['box']
    _,_,old_w,old_h = previous['box']
    if check:
        check()
    place=button_place(rgb(frame),model,previous['box'])
    if place:
        a,b=place; w,h=model.width,model.height
        return _result('found','발견',dict(previous,score=1.,box=(a,b,w,h),scale=1.,method='button',
                                         point=(a+at_offset(w,offset[0]),b+at_offset(h,offset[1]))))
    if previous.get('method')=='feature':
        # Same features around the previous place, same position check.
        r=gate.recheck_radius(w,h)
        left,top=max(0,x-r),max(0,y-r)
        area=rgb(frame)[top:min(frame.height,y+h+r),left:min(frame.width,x+w+r)]
        if area.shape[0]<8 or area.shape[1]<8:
            return _result('not_found','최근 화면에서 대상이 이동하거나 사라짐')
        status,best,_=photo.locate(area,photo.screen_features(cv2.cvtColor(np.ascontiguousarray(area),cv2.COLOR_RGB2GRAY)),
                                   model,offset)
        if status!='found':
            return _result('not_found','최근 화면에서 대상이 이동하거나 사라짐')
        a,b,c,d=best['box']; px,py=best['point']
        return _result('found','발견',dict(best,box=(a+left,b+top,c,d),point=(px+left,py+top)))
    if previous.get('method')=='silhouette':
        left,top=max(0,x-6),max(0,y-6)
        area=frame.crop((left,top,min(frame.width,x+w+6),min(frame.height,y+h+6)))
        scale=previous['scale']
        hit=verify_silhouette(rgb(area),model.silhouette,threshold,scale*.91,scale*1.10)
        if hit is None:
            return _result('not_found','글자 윤곽 위치를 다시 확인할 수 없음')
        score,a,b,width,height=hit
        return _resolve([silhouette_match((score,a+left,b+top,width,height),model,offset)],False)
    if previous.get('method')=='pose':
        hits=pose_candidates(frame,model,threshold,offset,check or (lambda:None),
                             local=(previous['scale'],previous.get('angle',0)))
        if model.silhouette is not None and hits:
            pixels = rgb(frame)
            hits = [hit for hit in hits if not contradicts_silhouette(pixels,model,hit['box'])]
        if hits:
            pixels = rgb(frame)
            hits = [hit for hit in hits if interior_agrees(pixels,model,hit['box'])]
        return _resolve(hits,False)
    if previous.get('method')=='label':
        # Drawn again at another size: the same box (a few pixels of slack
        # found by gray correlation) must still show the label (recognition_label).
        from recognition_label import label_agrees
        pixels=rgb(frame)
        _,needle=model.variant(w,h)
        r=4
        left,top=max(0,x-r),max(0,y-r)
        area=cv2.cvtColor(np.ascontiguousarray(pixels[top:min(frame.height,y+h+r),left:min(frame.width,x+w+r)]),
                          cv2.COLOR_RGB2GRAY)
        a,b=x,y
        if area.shape[0]>=h and area.shape[1]>=w:
            _,_,_,(dx,dy)=cv2.minMaxLoc(cv2.matchTemplate(area,needle,cv2.TM_CCOEFF_NORMED))
            a,b=left+dx,top+dy
        for bx,by in dict.fromkeys(((a,b),(x,y))):
            if label_agrees(pixels,model,(bx,by,w,h)):
                point=bx+at_offset(w,offset[0]),by+at_offset(h,offset[1])
                return _result('found','발견',dict(previous,box=(bx,by,w,h),point=point))
        return _result('not_found','최근 화면에서 대상이 이동하거나 사라짐')
    if previous.get('method')=='text':
        # Same size, a few pixels of slack: the label must still read the same.
        hits=text_candidates(rgb(frame),model,(previous['scale'],),color_mismatch,check or (lambda:None),limit=3)
        hits=[hit for hit in hits if abs(hit[3]-w)<=2 and abs(hit[4]-h)<=2]
        return _resolve(pose_matches(hits,model,offset,'text'),False)
    if previous.get('method') in ('exact_rgb','scaled_rgb'):
        reference=model.pixels
        if previous['method']=='scaled_rgb':
            from PIL import Image
            reference=model.anchor_variant(w,h,Image.Resampling.LANCZOS).pixels
        patch=rgb(frame)[y:y+h,x:x+w]
        if patch.shape==reference.shape and cv2.norm(patch,reference,cv2.NORM_INF)<=5:
            point=x+at_offset(w,offset[0]),y+at_offset(h,offset[1])
            return _result('found','발견',dict(previous,point=point))
    screen = Screen(frame)
    if previous.get('method')=='tiny_rgb':
        pixels=tiny_pixels(model,w,h)
        patch=screen.pixels[y:y+h,x:x+w]
        if patch.shape==pixels.shape and np.abs(pixels.astype(np.int16)-patch).max()<=12:
            point=x+at_offset(w,offset[0]),y+at_offset(h,offset[1])
            return _result('found','발견',dict(previous,point=point))
        return _result('not_found','작은 이미지 위치를 다시 확인할 수 없음')
    if previous.get('method')=='glyph':
        color=background(model.pixels)
        patch=screen.pixels[y:y+h,x:x+w]
        if color is not None and patch.shape[:2]==(h,w):
            score=verify_text(text_variants(model.pixels,color),patch,color,threshold)
            if score is not None:
                point=x+at_offset(w,offset[0]),y+at_offset(h,offset[1])
                return _result('found','발견',dict(previous,score=score,point=point))
        return _result('not_found','글자 위치를 다시 확인할 수 없음')
    pixels, gray = model.variant(old_w,old_h)
    resized=(w,h)!=(model.width,model.height)
    candidate=verify(screen,pixels,gray,x,y,4,threshold,resized)
    if (candidate is None or candidate[0]+1e-6<threshold) and abs(w/model.width-1)>=.04:
        candidate=verify(screen,pixels,gray,x,y,4,threshold,True,aligned=True)
    if candidate is None or candidate[0]+1e-6<threshold:
        candidate=verify(screen,pixels,gray,x,y,gate.recheck_radius(w,h),threshold,resized)
    if candidate and candidate[0]+1e-6 >= threshold:
        score,a,b = candidate
        if contradicts_silhouette(screen.pixels,model,(a,b,w,h)):
            return _result('not_found','글자 안쪽 모양이 다름')
        point = a+at_offset(w,offset[0]), b+at_offset(h,offset[1])
        return _result('found','발견',dict(score=score, box=(a,b,w,h),point=point,scale=previous['scale']))
    return _result('not_found','최근 화면에서 대상이 이동하거나 사라짐')



# --- Rival check -----------------------------------------------------------
# The stage chain returns the first stage that finds something. A stronger
# look-alike elsewhere, that only a later stage would have scored, is never
# compared. After a match, look once more at the matched size over the whole
# frame: another place that verifies about as well makes the result ambiguous
# (do not click) instead of found.
RIVAL_CHECK = True
RIVAL_MARGIN = .025
_EXACT = {'exact_rgb', 'button', 'scaled_rgb', 'tiny_rgb', 'uia', 'learned', 'feature'}


def rival_elsewhere(frame, model, result, origin, threshold, color, check=None):
    """Score of another place that matches like the result, or None."""
    if result.get('method') in _EXACT or model.flat:
        return None
    check = check or (lambda: None)
    ox, oy = origin
    x, y, w, h = _full_box(result, model)
    x, y = x-ox, y-oy
    if w < 8 or h < 8 or w > frame.width or h > frame.height:
        return None
    screen = _screen(frame)
    pixels, gray = model.variant(w, h)
    from recognition_search import flat
    if flat(gray):
        return None
    (positions, _), stride = pixel_candidates(screen, gray, threshold, check, budget=1)
    best = max(float(result.get('score') or 0), threshold)
    # A different kind of score (outline, glyph, text) is not comparable:
    # then any place that passes the pixel threshold is a rival.
    floor = best-RIVAL_MARGIN if result.get('method') in (None, 'pose') else threshold
    for px, py in positions:
        cx, cy = px*stride, py*stride
        if abs(cx-x) < w/2 and abs(cy-y) < h/2:
            continue
        check()
        hit = verify(screen, pixels, gray, cx, cy, stride+2 if stride > 1 else 1, threshold,
                     (w, h) != (model.width, model.height))
        if hit is None or hit[0] + 1e-6 < floor:
            continue
        score, a, b = hit
        if abs(a-x) < w/2 and abs(b-y) < h/2:
            continue
        if color and color_mismatch(_pixels(frame), model, (a, b, w, h)):
            continue
        return float(score)
    return None


# --- Masked and strict search ---------------------------------------------
# A mask (255 = compare, 0 = ignore) leaves the background, transparency and
# hover surroundings out of every comparison. Templates without a mask never
# come here: their results are unchanged.
MASK_FLOOR = .15
MASK_VARIANT_PIXELS = 2_000_000     # sizes of one cut-out kept ready (7 bytes a pixel)


def _mask_variant(model, w, h):
    key = (w, h)
    cache = model.__dict__.setdefault('_mask_variants', {})
    if key not in cache:
        pixels, gray = model.variant(w, h)
        mask = model.mask if (w, h) == (model.width, model.height) else \
            cv2.resize(model.mask, (w, h), interpolation=cv2.INTER_NEAREST)
        mask = (mask > 127).astype(np.uint8)*255
        # Edge pixels are blended with the old background: leave them out
        # when enough of the shape remains.
        inner = cv2.erode(mask, np.ones((3, 3), np.uint8))
        if (inner > 0).sum() >= .5*(mask > 0).sum() and (inner > 0).sum() >= 16:
            mask = inner
        # Every size tried was kept for good: 100 MB more with each run of a
        # macro with large cut-outs (12-25). Several threads: only whole pops.
        for old in list(cache):
            if sum(v[2].size for v in list(cache.values())) + mask.size <= MASK_VARIANT_PIXELS:
                break
            cache.pop(old, None)
        made = cache[key] = pixels, gray, mask
        return made
    return cache.get(key) or _mask_variant(model, w, h)


def _plain(model):
    """A cut-out in one colour: the search for large pictures compares patterns and cannot see it (12-26: a word 90 px high
    from a JPEG was not found at its own size)."""
    if '_plain' not in model.__dict__:
        _, gray, mask = _mask_variant(model, model.width, model.height)
        model.__dict__['_plain'] = bool(mask.any()) and gray[mask > 0].std() < 12
    return model.__dict__['_plain']


def _masked_score(patch_gray, gray, mask, patch=None, pixels=None):
    """Similarity of the masked pixels: zero-mean correlation when the kept
    part has a pattern; for a nearly single-colored shape (a plain icon) the
    correlation means nothing, so compare the colors directly."""
    m = mask > 0
    b = gray[m].astype(np.float32)
    if b.size < 16:
        return 0.
    if b.std() < 12:
        if patch is not None and pixels is not None:
            diff = sum(cv2.mean(cv2.absdiff(np.ascontiguousarray(patch), pixels), mask)[:3])/3
        else:
            diff = float(np.abs(patch_gray[m].astype(np.float32)-b).mean())
        return 1.-min(1., diff/85)
    a = patch_gray[m].astype(np.float32)
    a -= a.mean(); b -= b.mean()
    den = float(np.sqrt((a*a).sum()*(b*b).sum()))
    return float((a*b).sum()/den) if den > 1e-6 else 0.


def thinned(w, h):
    """Of a large picture every other pixel gives the same means and shares."""
    return slice(None, None, 2 if min(w, h) >= 160 else 1)


def _masked_color(patch, pixels, mask):
    m = mask > 0
    if m.sum() < 16:
        return False
    la = cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2LAB).astype(np.float32)
    lb = cv2.cvtColor(np.ascontiguousarray(patch), cv2.COLOR_RGB2LAB).astype(np.float32)
    a, b = la[..., 1:][m], lb[..., 1:][m]
    if float(np.abs(a-b).mean()) > 11 and float(np.abs(a.mean(0)-b.mean(0)).max()) > 11:
        return True
    # The pattern of the shape (its letters, its dark or bright parts) in
    # its own color: a mostly white logo matched on a pale area with a
    # colored bar where its grey letters are. Measured on true masked photo
    # matches: <= 15 (JPEG); the clicked bar 23.
    g = cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2GRAY).astype(np.float32)
    ink = m & (np.abs(g - np.median(g[m])) > 30)
    if ink.sum() < 16:
        return False
    return float(np.abs(la[..., 1:][ink] - lb[..., 1:][ink]).mean()) > 19


def _with_its_page(patch, pixels, mask):
    """The place is as it was captured, the page around the cut-out too. A pale thing hardly differs from that page: how
    near is asked by how far the thing itself is from it (a longer pale bar was taken for it, 12-26)."""
    around = mask == 0
    if not around.any() or around.all():
        return False
    apart = np.abs(pixels[~around].astype(np.int16) - np.int16(np.median(pixels[around], axis=0))).max(axis=1).mean()
    return np.mean(np.abs(patch.astype(np.int16) - pixels).max(axis=2) <= np.clip(apart / 3, 3, 24)) >= .98


def _masked_verify(full, model, x, y, w, h, threshold, color):
    pixels, gray, mask = _mask_variant(model, w, h)
    if x < 0 or y < 0 or y+h > full.shape[0] or x+w > full.shape[1]:
        return None
    patch = full[y:y+h, x:x+w]
    score = _masked_score(cv2.cvtColor(np.ascontiguousarray(patch), cv2.COLOR_RGB2GRAY), gray, mask,
                          patch, pixels)
    if score + 1e-6 < threshold or known_place.another(model, patch) or (
            known_place.refused_at_usual_size(model, full, (x, y, w, h), color)):
        return None
    if exchanged(patch, model.pixels, model.mask > 127):
        return None
    if goes_on(full, x, y, mask, pixels):
        return None
    if not _outline_contrast(full, x, y, mask, pixels) and not (
            score >= .95 and (_pattern_proves(cv2.cvtColor(np.ascontiguousarray(patch), cv2.COLOR_RGB2GRAY), gray, mask) or
                              # what was around it when it was captured is there too: a pale bar on a white page
                              _with_its_page(patch, pixels, mask))):
        return None
    if not _shape_agrees(full, model, x, y, w, h, pixels, gray, mask) or other_shape(patch, pixels, mask):
        return None
    if color:
        some = thinned(w, h)
        if _masked_color(patch[some, some], pixels[some, some], mask[some, some]) or recoloured(patch, pixels, mask):
            return None
    m = mask > 0
    own, own_gray, own_mask = _mask_variant(model, model.width, model.height)
    if not drawn_inside(cv2.cvtColor(np.ascontiguousarray(patch), cv2.COLOR_RGB2GRAY), own_gray, own_mask) or (
            stroke_more(patch, own, own_mask) >= MORE):
        return None
    if min(w, h) < 24 and np.abs(pixels.astype(np.int16)[m]-patch[m]).mean() > 12:
        return None
    return score


def _pattern_proves(patch, gray, mask):
    """A large cut-out with a strong pattern of its own, on a background of
    about its colours (a pink number on pink, 12-25): its outline cannot
    stand out, but the pattern says where it is. Every part of it with a
    pattern must agree; a plain or small shape has none of this."""
    h, w = mask.shape
    keep = mask > 0
    if min(w, h) < 80 or gray[keep].std() < 25:
        return False
    parts = 0
    for i in range(4):
        for j in range(4):
            at = slice(i*h//4, (i+1)*h//4), slice(j*w//4, (j+1)*w//4)
            m = keep[at]
            if m.mean() < .25 or gray[at][m].std() < 8:
                continue
            a, b = patch[at][m].astype(np.float32), gray[at][m].astype(np.float32)
            a, b = a-a.mean(), b-b.mean()
            if float((a*b).sum()) < .8*float(np.sqrt((a*a).sum()*(b*b).sum())):
                return False
            parts += 1
    return parts >= 6


def _outline_contrast(full, x, y, mask, pixels, minimum=.5):
    """The kept shape must stand out from what is just outside it. Only the
    kept pixels are compared, so a plain shape (a white logo, a red icon)
    matches anywhere inside a large area of its color; its outline is the
    only evidence of where it is. Required: at least half of a 2 px ring just
    outside the mask differs clearly (> 40 in RGB) from the shape's colors on
    screen next to it."""
    h, w = mask.shape
    l, t = max(0, x-2), max(0, y-2)
    r, b = min(full.shape[1], x+w+2), min(full.shape[0], y+h+2)
    # The ring may run 2 px past the box: work on a box grown by 2 px.
    big = np.zeros((h+4, w+4), np.uint8)
    big[2:2+h, 2:2+w] = mask
    ring = (cv2.dilate(big, np.ones((5, 5), np.uint8)) > 0) & (big == 0)
    area = full[t:b, l:r]
    ring = ring[t-(y-2):t-(y-2)+area.shape[0], l-(x-2):l-(x-2)+area.shape[1]]
    inner = (big > 0)[t-(y-2):t-(y-2)+area.shape[0], l-(x-2):l-(x-2)+area.shape[1]]
    if ring.sum() < 8 or inner.sum() < 8:
        return True
    near = cv2.dilate(inner.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    edge_in = inner & ~(cv2.erode(inner.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    colors = area[edge_in] if edge_in.sum() >= 8 else area[inner]
    centre = np.median(colors, axis=0)
    outside = area[ring & near]
    if len(outside) < 8:
        return True
    differs = np.abs(outside.astype(np.float32) - np.float32(centre)).max(axis=1) > 40
    return float(differs.mean()) >= minimum


def _shape_agrees(full, model, x, y, w, h, pixels, gray, mask):
    """Second, independent look at a masked match.
    Plain shape (one color): only its outline says where it is, so the pixels
    of the shape's color on screen must form the same silhouette (IoU >= .6
    with the unshrunk mask); a large area of that color gives a low IoU.
    Patterned shape: the colors must also be close, not only correlated
    (mean difference <= 32 on the kept pixels); a correlated texture of
    another color is not the same object."""
    patch = full[y:y+h, x:x+w]
    keep = mask > 0
    if gray[keep].std() < 12:
        whole = model.mask if (w, h) == (model.width, model.height) else \
            cv2.resize(model.mask, (w, h), interpolation=cv2.INTER_NEAREST)
        whole = np.uint8(whole > 127) * 255
        colour = np.median(pixels[keep], axis=0)
        # at most 36 from it in every channel
        same = cv2.inRange(np.ascontiguousarray(patch), np.ceil(colour - 36).clip(0), np.floor(colour + 36).clip(None, 255))
        union = cv2.countNonZero(same | whole)
        return union > 0 and cv2.countNonZero(same & whole) / union >= .6
    # Per pixel, after removing a global brightness shift: a correlation of
    # two flat parts (bright top, darker bottom) scores high on any panel edge;
    # most kept pixels must really have the template's color.
    some = thinned(w, h)
    keep = keep[some, some]
    diff = patch[some, some][keep].astype(np.int16) - pixels[some, some][keep].astype(np.int16)
    diff = diff - np.median(diff, axis=0)
    return float((np.abs(diff).max(axis=1) <= 48).mean()) >= .8


def _shrunk_by(view, w, h):
    return 1 if view[0]*view[1] <= 500000 or min(w, h) < 24 else min(8, max(2, min(w, h)//32))


def _masked_peaks(view, pixels, mask, limit=12, level=45.):
    """Candidate positions (x, y) of a masked template in an RGB view: lowest
    mean squared color difference over the kept pixels (a correlation is
    meaningless for a plain shape: every flat area scores 1). Large views are
    searched at half size first."""
    h, w = mask.shape
    count = max(1, int((mask > 0).sum()))
    factor = _shrunk_by(view.shape, w, h)
    if factor > 1:
        small = cv2.resize(view, (view.shape[1]//factor, view.shape[0]//factor), interpolation=cv2.INTER_AREA)
        needle = cv2.resize(pixels, (w//factor, h//factor), interpolation=cv2.INTER_AREA)
        hole = cv2.resize(mask, (w//factor, h//factor), interpolation=cv2.INTER_NEAREST)
        if (cv2.resize(mask, (w//factor, h//factor), interpolation=cv2.INTER_AREA) >= 250).sum() < .7*(hole > 0).sum():
            # Thin lines at an odd place are mixed with what lies behind them at
            # half size: more places are looked at; the full size decides as ever.
            limit, level = limit*2, level*1.6
        count = max(1, int((hole > 0).sum()))
        scores = cv2.matchTemplate(np.ascontiguousarray(small), np.ascontiguousarray(needle), cv2.TM_SQDIFF,
                                   mask=cv2.merge([hole]*3))
    else:
        scores = cv2.matchTemplate(np.ascontiguousarray(view), np.ascontiguousarray(pixels), cv2.TM_SQDIFF,
                                   mask=cv2.merge([mask]*3))
    scores = np.nan_to_num(scores, nan=np.inf, posinf=np.inf) / (3*count)
    out = []
    for _ in range(limit):
        low, _, (px, py), _ = cv2.minMaxLoc(scores)
        if not np.isfinite(low) or low > level*level:
            break
        rx, ry = max(1, w//(4*factor)), max(1, h//(4*factor))
        scores[max(0, py-ry):py+ry+1, max(0, px-rx):px+rx+1] = np.inf
        out.append((px*factor, py*factor))
    return out


def _masked_snap(full, pixels, mask, x, y, radius=6):
    """Best position near (x, y) by masked color difference: correlation
    peaks of a plain shape are broad, the color difference is sharp."""
    h, w = mask.shape
    l, t = max(0, x-radius), max(0, y-radius)
    area = full[t:min(full.shape[0], y+h+radius), l:min(full.shape[1], x+w+radius)]
    if area.shape[0] < h or area.shape[1] < w:
        return x, y
    if min(w, h) >= 80:                     # (every pixel of a large one at 169 places took .1 s, for each size and candidate)
        cost = recognition_large.apart(area, pixels, mask)
        most = area.shape[1]-w, area.shape[0]-h
        _, dx, dy = min((cost(a, b), a, b) for a in range(0, most[0]+1, 2) for b in range(0, most[1]+1, 2))
        dx, dy = recognition_large.settled(cost, dx, dy, 3)
        return l+dx, t+dy
    scores = cv2.matchTemplate(np.ascontiguousarray(area), np.ascontiguousarray(pixels), cv2.TM_SQDIFF,
                               mask=cv2.merge([mask]*3))
    _, _, (dx, dy), _ = cv2.minMaxLoc(np.nan_to_num(scores, nan=np.inf))
    return l+dx, t+dy


def _nested(a, b):
    small, large = sorted((a, b), key=lambda v: v[2]*v[3])
    x, y, w, h = small
    p, q, c, d = large
    return abs(x-p) < w//2 and abs(y-q) < h//2 or x >= p-3 and y >= q-3 and x+w <= p+c+3 and y+h <= q+d+3


WIDE_MASKED = (.5, .625, .6667, .75, 1.25, 1.3333, 1.5, 1.75, 2.)


LOW, NEARLY = 48, .15     # a thin word up to this height ... at least so near to the threshold


def _masked_nearby(full, model, box, threshold, color):
    """(_masked_verify there or None, the box). A file and what was cut out of it are rounded to whole pixels: a word of
    thin strokes 30 px high at two thirds lies there at 29 or 31 (.93 alike, and .85 at 30: 'Share', 12-26)."""
    score = _masked_verify(full, model, *box, threshold, color)
    x, y, w, h = box
    if score is not None or h > LOW or (w, h) == (model.width, model.height):
        return score, box
    gray = cv2.cvtColor(np.ascontiguousarray(full[max(0, y-2):y+h+3, max(0, x-2):x+w+3]), cv2.COLOR_RGB2GRAY)
    left, top = max(0, x-2), max(0, y-2)

    def alike(at):
        a, b, c, d = at
        there = gray[b-top:b-top+d, a-left:a-left+c]
        own, own_gray, own_mask = _mask_variant(model, c, d)
        return _masked_score(there, own_gray, own_mask, full[b:b+d, a:a+c], own) if there.shape == (d, c) else 0.
    here = alike(box)
    if not threshold-NEARLY <= here < threshold:
        return None, box
    near = [(a, b, w+i, h+j) for i in (0, -1, 1) for j in (0, -1, 1) if i or j for a in (x, x-1, x+1) for b in (y, y-1, y+1)
            if a >= 0 and b >= 0]
    best = max(near, key=alike)
    return (_masked_verify(full, model, *best, threshold, color), best) if alike(best) >= threshold else (None, box)


def masked_search(frame, model, regions, origin, configured, source_dpi, threshold, offset,
                  check=None, *, color=True, wide=False, prefer=None):
    """wide: also the rescue sizes of the ordinary search (default scales only).
    prefer: the size it, or another picture of this screen, was last found at."""
    check = check or (lambda: None)
    full = _pixels(frame)
    found = []
    for region in regions:
        rx, ry, rw, rh = region['rect']
        l, t = rx-origin[0], ry-origin[1]
        view = full[t:t+rh, l:l+rw]
        scales = scale_candidates(configured, source_dpi, region['dpi'])
        if wide and usual_sizes(configured):
            scales = sorted(set(scales) | set(WIDE_MASKED))
        for scale in {*scales, prefer} if prefer else scales:
            size = w, h = max(4, round(model.width*scale)), max(4, round(model.height*scale))
            if w > rw or h > rh or min(w, h) < 8:
                continue
            check()
            pixels, gray, mask = _mask_variant(model, w, h)
            if (mask > 0).sum() < 24:
                continue
            for px, py in _masked_peaks(view, pixels, mask):
                ax, ay = _masked_snap(full, pixels, mask, l+px, t+py, max(6, _shrunk_by(view.shape, *size)+2))
                score, (ax, ay, w, h) = _masked_nearby(full, model, (ax, ay, *size), threshold, color)
                if score is None:
                    continue
                bx, by = ax-l+rx, ay-t+ry
                # The same place at several sizes: the likeliest, of equal ones the largest (a bar in two colours is as
                # like itself at half its size, 12-26).
                same = [f for f in found if _nested(f['box'], (bx, by, w, h))]
                if any(f['score'] > score+.003 or f['score'] >= score-.003 and f['box'][2] >= w for f in same):
                    continue
                found = [f for f in found if f not in same]
                found.append(dict(score=score, box=(bx, by, w, h), scale=scale, method='masked',
                                  point=(bx+at_offset(w,offset[0]), by+at_offset(h,offset[1])),
                                  monitor=region.get('device')))
    return _resolve_scored(found, False)


def strict_search(frame, model, regions, origin, offset, check=None, tolerance=8):
    """Original size only, every compared pixel within tolerance, one place only."""
    check = check or (lambda: None)
    full = _pixels(frame)
    mask = model.mask if model.mask is not None else np.full((model.height, model.width), 255, np.uint8)
    m = mask > 0
    ref = model.pixels.astype(np.int16)
    hits = []
    for region in regions:
        rx, ry, rw, rh = region['rect']
        l, t = rx-origin[0], ry-origin[1]
        view = full[t:t+rh, l:l+rw]
        if model.width > rw or model.height > rh:
            continue
        check()
        scores = cv2.matchTemplate(np.ascontiguousarray(view), model.pixels, cv2.TM_SQDIFF, mask=cv2.merge([mask]*3))
        limit = float(m.sum())*3*tolerance*tolerance
        ys, xs = np.where(scores <= limit)
        for py, px in zip(ys[:200], xs[:200]):
            patch = view[py:py+model.height, px:px+model.width].astype(np.int16)
            if np.abs(patch-ref)[m].max() <= tolerance:
                bx, by = rx+int(px), ry+int(py)
                if not any(abs(bx-a) < model.width//2 and abs(by-b) < model.height//2 for _, a, b in hits):
                    hits.append((1., bx, by))
    if len(hits) > 1:
        return _result('ambiguous', '후보 여러 개', dict(score=1., box=(hits[0][1], hits[0][2], model.width, model.height),
                                                     point=None, scale=1), 1.)
    if not hits:
        return _result('not_found', '일치하는 이미지 없음')
    _, x, y = hits[0]
    w, h = model.width, model.height
    return _result('found', '발견', dict(score=1., box=(x, y, w, h), scale=1., method='strict',
                                        point=(x+at_offset(w,offset[0]), y+at_offset(h,offset[1]))))


def matte_search(frame, model, regions, origin, configured, source_dpi, threshold, offset, check=None,
                 *, color=True, quick=False, refused=None, thorough=False, prefer=None):
    """Pictures registered with their transparency (recognition_matte).
    quick: the usual sizes only; thorough: also behind a busy photo (slow)."""
    def scales(region):
        out = scale_candidates(configured, source_dpi, region['dpi'])
        if not quick and not thorough and usual_sizes(configured):
            out = sorted(set(out) | set(WIDE_MASKED))
        return sorted({*out, prefer} if prefer else out, key=lambda s: abs(s - 1))

    def point(box, offset):
        x, y, w, h = box
        return x + at_offset(w, offset[0]), y + at_offset(h, offset[1])
    result = _resolve_scored(recognition_matte.search(
        _pixels(frame), model, regions, origin, scales, threshold, offset, point=point,
        check=check, color=color, quick=not thorough, cache=_FRAMES.get(), refused=refused), False)
    result.pop('candidates', None)
    return result


def masked_recheck(frame, model, previous, threshold, offset, *, color=True, radius=None):
    """Nearby only, at the previous size, with the same mask gates."""
    x, y, w, h = previous['box']
    radius = radius or gate.recheck_radius(w, h)
    full = rgb(frame)
    l, t = max(0, x-radius), max(0, y-radius)
    area = full[t:min(full.shape[0], y+h+radius), l:min(full.shape[1], x+w+radius)]
    if area.shape[0] < h or area.shape[1] < w:
        return _result('not_found', '최근 화면에서 대상이 이동하거나 사라짐')
    if model.strict:
        if (w, h) != (model.width, model.height):
            return _result('not_found', '최근 화면에서 대상이 이동하거나 사라짐')
        mask = model.mask if model.mask is not None else np.full((h, w), 255, np.uint8)
        scores = cv2.matchTemplate(np.ascontiguousarray(area), model.pixels, cv2.TM_SQDIFF, mask=cv2.merge([mask]*3))
        _, _, (dx, dy), _ = cv2.minMaxLoc(scores)
        a, b = l+dx, t+dy
        m = mask > 0
        if np.abs(full[b:b+h, a:a+w].astype(np.int16)-model.pixels.astype(np.int16))[m].max() > 8:
            return _result('not_found', '최근 화면에서 대상이 이동하거나 사라짐')
        score = 1.
    elif previous.get('method') == 'matte':
        hit = recognition_matte.again(full, model, (x, y, w, h), threshold, radius, color)
        if hit is None:
            return _result('not_found', '최근 화면에서 대상이 이동하거나 사라짐')
        score, (a, b, w, h) = hit
    else:
        pixels, gray, mask = _mask_variant(model, w, h)
        a, b = _masked_snap(full, pixels, mask, x, y, radius)
        score = _masked_verify(full, model, a, b, w, h, threshold, color)
        if score is None:
            return _result('not_found', '최근 화면에서 대상이 이동하거나 사라짐')
    point = (a+at_offset(w,offset[0]), b+at_offset(h,offset[1]))
    return _result('found', '발견', dict(previous, score=score, box=(a, b, w, h), point=point))
