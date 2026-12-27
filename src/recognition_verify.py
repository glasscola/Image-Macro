"""Resolve candidate coordinates and verify original screen pixels."""
import cv2
import numpy as np
from recognition_search import flat, response
from recognition_outline import aligned_detail


FEW = 32                 # places: fewer are checked one by one
PER_MEGAPIXEL = 50       # places a megapixel of screen from which one comparison of all is cheaper
SLACK = .02              # far above the rounding between the large and the small comparison


def lowest(threshold):
    """The correlation below which verify turns a place down at once."""
    return max(.40, threshold-.15)


def hopeful(screen, target, positions, stride, threshold):
    """The positions verify would not turn down at its first comparison, found
    by one comparison of the whole screen instead of one a place (12-24: 1,550
    small calls for an absent picture on a busy screen; with 8 cards at work
    each waited for the interpreter: .3 s became 1.2 s). It only leaves out
    what verify refuses: what stays is verified as before."""
    if stride < 2 or len(positions) < max(FEW, PER_MEGAPIXEL*screen.gray.size/1e6) or flat(target):
        return positions
    radius = stride+2
    best = cv2.dilate(response(screen.gray, target), np.ones((2*radius+1, 2*radius+1), np.uint8))
    at = np.minimum(np.asarray(positions)*stride, (best.shape[1]-1, best.shape[0]-1))
    keep = best[at[:, 1], at[:, 0]] >= lowest(threshold)-SLACK
    return [place for place, stays in zip(positions, keep) if stays]


def verify(screen, pixels, target, x, y, radius, threshold, resized=False, *, aligned=False):
    h, w = target.shape
    fh, fw = screen.gray.shape
    left, top = max(0, x-radius), max(0, y-radius)
    right, bottom = min(fw, x+w+radius), min(fh, y+h+radius)
    if right-left < w or bottom-top < h:
        return None
    scores = response(screen.gray[top:bottom,left:right], target)
    _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
    x, y = left+dx, top+dy
    if score < (max(.40, threshold-.28) if aligned else lowest(threshold)):
        return None
    patch = screen.pixels[y:y+h,x:x+w]
    if aligned and resized and score < threshold:
        score=aligned_detail(target,screen.gray[y:y+h,x:x+w],threshold)
        if score is None:
            return None
        ref=pixels.mean(axis=(0,1))
        actual=patch.mean(axis=(0,1))
        if np.max(np.abs((ref-ref.mean())-(actual-actual.mean()))) > 30:
            return None
        return float(score),x,y
    if flat(target):
        # Equal-luminance colors still carry information. Check all channels.
        score = 1 - float(np.abs(pixels.astype(np.float32)-patch).mean())/85
    else:
        # A separate local check prevents the frame around a button from
        # covering up a missing or different glyph inside it.
        inner = (slice(h//5, h-h//5), slice(w//5, w-w//5))
        interior = target[inner]
        if min(interior.shape) >= 4 and interior.std() >= 6:
            local = float(response(screen.gray[y:y+h,x:x+w][inner], interior)[0,0])
            if local < max(.55, threshold-(.22 if resized else .12)):
                return None
        local_patch = screen.gray[y:y+h,x:x+w]
        tile_w,tile_h = max(6,w//8),max(6,h//3)
        for yy in range(h//5,h-h//5-tile_h+1,max(1,tile_h//2)):
            for xx in range(w//10,w-w//10-tile_w+1,max(1,tile_w//2)):
                a = target[yy:yy+tile_h,xx:xx+tile_w]
                if a.std() < 12:
                    continue
                b = local_patch[yy:yy+tile_h,xx:xx+tile_w]
                if float(response(b,a)[0,0]) < (.40 if resized else .83):
                    return None
        if resized and score < threshold:
            # Keep the native checks above. The additional correlation tolerates
            # fractional stroke shifts when an app renders at a different DPI.
            a = cv2.GaussianBlur(target,(5,5),.95)
            b = cv2.GaussianBlur(local_patch,(5,5),.95)
            score = max(score,float(response(b,a)[0,0]))
        # Hue is checked independently; global brightness can change.
        ref, actual = (np.array(cv2.mean(np.ascontiguousarray(v))[:3]) for v in (pixels, patch))
        if np.max(np.abs((ref-ref.mean())-(actual-actual.mean()))) > 30:
            return None
    if min(w,h)<12 and (score<.978 or np.abs(pixels.astype(np.int16)-patch).mean()>8):
        return None
    if resized and 12<=min(w,h)<24 and np.abs(pixels.astype(np.int16)-patch).mean()>23:
        return None
    return float(score), x, y
