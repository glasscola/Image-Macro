"""A place known to show the picture in another state, looked at again.

Waiting for '25 %' in front of a ring that counts up (video of 12-25), every
screen has a place nearly like the picture. Refusing it takes .35 to .57 s, and
25 % is there for .03 to .1 s. So the place is remembered; as long as nothing
large changed elsewhere, the next quick look asks only whether there is still
another state there (some ms). When the picture
itself is there now, pixel by pixel as it was captured, that is told at once
(as_captured); in every other case the whole look with all its checks follows.
"""
from collections import deque

import cv2
import numpy as np

import recognition_large
from another_state import another_state, apart
from another_thing import other_color, recoloured
from as_captured import as_captured
from other_sign import exchanged

STEP = 4            # every so many pixels of the screen are compared
SEEN = 12           # a pixel changed by more than this
SMALL = .2          # of the picture's short side: a smaller change elsewhere cannot have brought it (it may be half its size)
PLACES = 3
ROOM = .35          # of the picture's short side: how far off a place may be

_FOUND = deque(maxlen=6)     # (area, box in view) of pictures found lately: the next one may be the same drawing in another state


def note_found(area, box):
    if (area, box) not in _FOUND:
        _FOUND.append((area, box))


def forget(model):
    model.__dict__.pop('_known_places', None)


def remember(model, view, area, boxes):
    """After a quick look at one monitor. boxes: what it refused there at the
    last check (x, y, w, h in view); None when it found something.
    True when there are such boxes, and each shows another state."""
    known = model.__dict__.setdefault('_known_places', {})
    known.pop(area, None)
    if boxes is None or len(boxes) > PLACES:
        return False
    places = [(round(x + (w - model.width) / 2), round(y + (h - model.height) / 2)) for x, y, w, h in boxes
              if abs(w / model.width - 1) <= .02 and abs(h / model.height - 1) <= .02]
    places = [at for at in places if _around(model, view, *at)]
    settled = bool(boxes) and len(places) == len(boxes)      # else refused for another reason: nothing may change there
    if not places:
        # Where another picture was found lately this one may be shown in another
        # state, too unlike itself to be a candidate (50 % while 26 % is there).
        for where, (x, y, w, h) in reversed(tuple(_FOUND)):     # nodes look at the same time
            if where == area and .7 < w / model.width < 1.4 and .7 < h / model.height < 1.4:
                at = x + (w - model.width) // 2, y + (h - model.height) // 2
                if _around(model, view, *at):
                    places = [at]
                    break
    if len(known) >= 8:
        known.clear()
    known[area] = _dots(view), places
    return settled


def _around(model, view, x, y):
    """Whether the spot in and around this place that is nearest to the picture
    shows another state of it."""
    at = _nearest(model, view, x, y)
    return at is not None and another(model, view[at[1]:at[1] + model.height, at[0]:at[0] + model.width])


def _nearest(model, view, x, y):
    """The spot in and around this place that is nearest to the picture, or
    None. The place itself may be some pixels off: colours alone fit a ring at
    3 % best beside the one at 75 %."""
    kept, room = _kept(model), round(min(model.width, model.height) * ROOM)
    left, top = max(0, x - room), max(0, y - room)
    part = view[top:y + model.height + room, left:x + model.width + room]
    if part.shape[0] < model.height or part.shape[1] < model.width:
        return None
    by = STEP * 2 if min(model.width, model.height) >= 120 and model.width * model.height >= 240 * 240 else STEP
    if '_needle' not in model.__dict__:
        only = None if kept is None else np.repeat(np.uint8(_shrunk(kept, by) > 200)[..., None], 3, axis=2)
        model.__dict__['_needle'] = _shrunk(model.pixels, by), only
    needle, only = model.__dict__['_needle']
    if only is not None and not only.any():
        return None
    px, py = cv2.minMaxLoc(cv2.matchTemplate(_shrunk(part, by), needle, cv2.TM_SQDIFF, mask=only))[2]
    part = np.ascontiguousarray(part)
    x, y = recognition_large.settled(recognition_large.apart(part, model.pixels, kept), px * by, py * by, by // 2 + 2)
    if x < 0 or y < 0 or y + model.height > part.shape[0] or x + model.width > part.shape[1]:
        return None
    return left + x, top + y


def _shrunk(pixels, by):
    h, w = pixels.shape[0] // by, pixels.shape[1] // by
    return cv2.resize(pixels[:h * by, :w * by], (w, h), interpolation=cv2.INTER_AREA)


def _dots(view):
    return cv2.resize(view, (max(1, view.shape[1] // STEP), max(1, view.shape[0] // STEP)), interpolation=cv2.INTER_NEAREST)


def _kept(model):
    if model.mask is None:
        return None
    if '_kept_inside' not in model.__dict__:
        mask = np.uint8(model.mask > 127) * 255
        inner = cv2.erode(mask, np.ones((3, 3), np.uint8))
        model.__dict__['_kept_inside'] = inner if np.count_nonzero(inner) >= .5 * np.count_nonzero(mask) else mask
    return model.__dict__['_kept_inside']


def another(model, seen):
    """another_state for what a place shows; what is prepared of the picture is kept with it."""
    return another_state(seen, model.pixels, _kept(model), model.__dict__.setdefault('_states', {}))


SIZES = .5, .5714, .6, .6667, .7143, .75, .8, 1., 1.25, 1.3333, 1.5, 1.6667, 1.75, 2.
SAME = .995             # it does lie there at the size it was found at
STATES = .055           # so far off one of them a longer bar is found in place of the picture's
EVEN_SO = .015          # so little less alike at the usual size: a tile with another word lay a little better at 97 % of it
A_PIXEL = 400           # of a larger place one pixel is nothing
NEAR = .125             # so far off one of them the place may still have that size


def _more_alike(model, pixels, box, least=1):
    """_at_usual_size at that of the nearest where the picture is more alike (63 % of a file lies between 60 and 67;
    and a bar at 54 % is the one at 50 % made longer to 71 % of its file, but lies there at 67)."""
    looked = [v for v in (_at_usual_size(model, pixels, box, s, least) for s in _nearest_sizes(model, box[2])) if v is not None]
    return max(looked, key=lambda v: v[2][0][0], default=None)


def _at_usual_size(model, pixels, box, size, least=1):
    """Found some hundredths off this usual size: (how far off, how alike it is where it was found, [(how alike it is at
    that usual size, its corner, what is seen there in the picture's own size), ...], that size), or None. Looked at
    around the middle and at both corners of what was found: a longer bar is as near to the picture between its ends.
    least: up to so many pixels off it has that size."""
    x, y, w, h = box
    wide, high = round(model.width * size), round(model.height * size)
    off = max(abs(w / model.width / size - 1), abs(h / model.height / size - 1))
    if max(abs(w - wide), abs(h - high)) <= least or off > NEAR:
        return None
    if x < 0 or y < 0 or x + w > pixels.shape[1] or y + h > pixels.shape[0]:
        return None                         # partly beyond the edge of the screen (12-26: the search ended there)
    kept, own = _kept(model), (model.width, model.height)
    room = max(6, round((off + .02) * max(w, h)))
    left, top = max(0, x - room), max(0, y - room)
    area = np.ascontiguousarray(pixels[top:y + h + room, left:x + w + room])
    if area.shape[0] < high or area.shape[1] < wide:
        return None
    cost = recognition_large.apart(area, model.variant(wide, high)[0], None if kept is None else cv2.resize(kept, (wide, high), interpolation=cv2.INTER_NEAREST))
    inside = lambda v: tuple(max(0, min(most, round(at))) for at, most in zip(v, (area.shape[1] - wide, area.shape[0] - high)))
    starts = [(x - left, y - top), (x + w - wide - left, y + h - high - top)]
    small = area if size == 1. else cv2.resize(area, (max(own[0], round(area.shape[1] / size)), max(own[1], round(area.shape[0] / size))),
                                               interpolation=cv2.INTER_AREA if size > 1 else cv2.INTER_CUBIC)
    middle = _nearest(model, small, *(max(0, round(v / size)) for v in (x + (w - wide) / 2 - left, y + (h - high) / 2 - top)))
    if middle is not None:
        starts.append((middle[0] * size, middle[1] * size))
    look = lambda v: cv2.resize(np.ascontiguousarray(v), own, interpolation=cv2.INTER_AREA if v.shape[1] > own[0] else cv2.INTER_CUBIC)
    places = []
    for l, t in {inside(recognition_large.settled(cost, *inside(v), 3)) for v in starts}:
        seen = look(area[t:t + high, l:l + wide])
        places.append((_likeness(seen, model.pixels, kept), (left + l, top + t), seen))
    return off, _likeness(look(pixels[y:y + h, x:x + w]), model.pixels, kept), sorted(places, key=lambda v: -v[0]), (wide, high)


def _settled_there(here, places):
    """One of them is the place: more alike than what was found, and none of the others comes near (a longer bar lies
    as near at either end)."""
    best = places[0][0]
    return best >= here and (best >= SAME or len(places) == 1 or best - places[1][0] > .01)


def moved_to_usual_size(model, pixels, box):
    """The box of the same place at the usual size nearby, when the picture is more alike there."""
    looked = _more_alike(model, pixels, box)
    if looked is None or looked[2][0][0] <= .9 or not _settled_there(*looked[1:3]):
        return box
    return *looked[2][0][1], *looked[3]


def told_apart(matches, pixels, model):
    """The matches without those that are plainly the other thing: where a rival and the best place differ from each other,
    the picture is as the best one. The one logo without its antenna among 24 with it, from a file two thirds as large:
    .997 and .990 alike, no score tells them apart, the antenna does (12-26). Where nothing differs, both stay."""
    best = max(matches, key=lambda m: m['score'], default=None)
    if len(matches) < 2 or best['score'] < .97 or model.mask is not None or not is_usual((model.width, model.height), best['box'][2:]):
        return matches
    x, y, w, h = best['box']
    if x < 0 or y < 0 or y + h > pixels.shape[0] or x + w > pixels.shape[1] or min(w, h) < 16:
        return matches
    here, own = (cv2.GaussianBlur(np.ascontiguousarray(v), (0, 0), .8) for v in (pixels[y:y + h, x:x + w], model.variant(w, h)[0]))
    return [m for m in matches if m is best or not _another_than(pixels, m, best, here, own)]


def _another_than(pixels, rival, best, here, own):
    a, b, c, d = rival['box']
    x, y, w, h = best['box']
    if best['score'] - rival['score'] > .025 or max(abs(c - w), abs(d - h)) > 2 or abs(a - x) < w / 2 and abs(b - y) < h / 2:
        return False                        # (no rival, another size, or the same place)
    there = np.ascontiguousarray(pixels[max(0, b):b + d, max(0, a):a + c])
    if there.shape[:2] != (d, c):
        return False
    there = cv2.GaussianBlur(cv2.resize(there, (w, h), interpolation=cv2.INTER_LINEAR), (0, 0), .8)
    away = lambda one, other: cv2.absdiff(one, other).max(axis=2)
    differs = cv2.morphologyEx(np.uint8(away(here, there) > 40), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, parts, _, _ = cv2.connectedComponentsWithStats(cv2.dilate(differs, np.ones((9, 9), np.uint8)), connectivity=8)
    # In every one of the spots: something small may lie over the right one while the other has a mark more.
    spots = [(parts == n) & (differs > 0) for n in range(1, count)]
    spots = [s for s in spots if s.sum() >= 12]
    return bool(spots) and all(float(away(own, here)[s].mean()) <= .3 * float(away(own, there)[s].mean()) for s in spots)


def is_usual(own, size):
    return any(max(abs(size[k] - own[k] * s) for k in (0, 1)) <= 1.01 for s in SIZES)


def _nearest_sizes(model, width):
    return sorted(SIZES, key=lambda s: abs(width / model.width / s - 1))[:3]


def refused_at_usual_size(model, pixels, box, color=True, text=True, read=False):
    """What the checks say of the same place at the usual size nearby ('' or their code).
    A bar at 97 % made 1.025 times as long lies over the one at 100 %; and the word with a green lamp, refused at its
    size, was taken a tenth smaller, where the lamp lies beside the red one and no colour can be compared (12-26)."""
    return _refused_there(model, pixels, box, color, text, read) or (text and _another_a_pixel_off(model, pixels, box, read) and 'text' or '')


def _another_a_pixel_off(model, pixels, box, read):
    """Found one pixel narrower than it is, every sign of a word lies a little beside its own, and the one that is another
    stands out no more ('다믐' for '다음' from a file 1.5 times as large, found at 119 of 120: 12-26)."""
    if is_usual((model.width, model.height), box[2:]) and max(box[2:]) <= A_PIXEL:
        looked = _more_alike(model, pixels, box, 0)
        if looked is not None and max(abs(looked[3][0] - box[2]), abs(looked[3][1] - box[3])) <= 1 and looked[2][0][0] >= max(.8, looked[1]):
            return exchanged(looked[2][0][2], model.pixels, None if model.mask is None else model.mask > 127, looked[3][0] == model.width, read)
    return False


def _refused_there(model, pixels, box, color, text, read):
    looked = _more_alike(model, pixels, box)
    if looked is None:
        return ''
    off, here, places, (wide, _) = looked
    states = model.__dict__.setdefault('_states', {})
    same, near = (SAME, .02) if model.mask is None else (1. - (1. - SAME) / 4, .006)              # (of a cut-out little but one colour is kept)
    if off <= STATES and here < same and not ('drawing' in states and states['drawing'] is None):                # (a photo has no states)
        for alike, _, seen in places[:1] if _settled_there(here, places) else places:
            if alike >= here - near and another(model, seen):
                return 'interior'
    alike, _, seen = places[0]
    if alike < max(.8, here - EVEN_SO):
        return ''                           # it does have the size it was found at
    if color and alike >= here and (other_color(seen, model.pixels) if model.mask is None else recoloured(seen, model.pixels, model.mask)):
        return 'color'
    return 'text' if text and exchanged(seen, model.pixels, None if model.mask is None else model.mask > 127, wide == model.width, read) else ''


def _likeness(seen, pixels, kept):
    """-1 to 1. Of a cut-out how near its colours are: hardly more than one of them may be kept (a full bar)."""
    if kept is not None:
        return 1. - sum(cv2.mean(cv2.absdiff(np.ascontiguousarray(seen), np.ascontiguousarray(pixels)), mask=kept)[:3]) / 255        # (as _masked_score)
    alike = float(cv2.matchTemplate(*(cv2.cvtColor(v, cv2.COLOR_RGB2GRAY) for v in (seen, np.ascontiguousarray(pixels))),
                                   cv2.TM_CCOEFF_NORMED, mask=kept)[0, 0])
    return alike if np.isfinite(alike) else -1.


def known(model, areas):
    """Whether all of these were looked at, and one of them has such a place."""
    kept = model.__dict__.get('_known_places') or {}
    return all(a in kept for a in areas) and any(kept[a][1] for a in areas)


def still_another(model, view, area):
    """True: nothing but another state of the picture is there, as before.
    A box: the picture itself has come there (as it was captured), and nothing
    else came anywhere. False: only the whole look can tell."""
    before, places = model.__dict__['_known_places'].get(area) or (None, ())
    if before is None:
        return False
    now = _dots(view)
    if now.shape != before.shape:
        return False
    changed = cv2.compare(apart(now, before), SEEN, cv2.CMP_GT)
    for x, y in places:
        changed[max(0, y // STEP - 1):(y + model.height) // STEP + 2, max(0, x // STEP - 1):(x + model.width) // STEP + 2] = 0
    if changed.any():
        joined = cv2.dilate(changed, np.ones((3, 3), np.uint8))
        _, _, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
        if (stats[1:, 2:4].min(axis=1) * STEP >= SMALL * min(model.width, model.height)).any():
            return False
    for place in places:
        at = _nearest(model, view, *place)
        if at is None:
            return False
        box = *at, model.width, model.height
        if len(places) == 1 and as_captured(view, model, box):
            return box
        if not another(model, view[at[1]:at[1] + model.height, at[0]:at[0] + model.width]):
            return False
    return True
