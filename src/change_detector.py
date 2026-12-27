"""Batch detection of new images in the changed parts of a screen.

The watch board searched every card on its own: each card's search looked at
the part of the screen changed since its last empty search and, after any hit,
at the whole screen again. With 50 cards a new button was looked for 50 times
over growing areas (2026-12-19 profile, 50 cards: 74 ms per card search, a
card searched again only every 1.4 s) and the loop's own 'hint' compared all
cards with every change on the loop thread (up to 0.3 s per screen, holding
every click back).

Here one detector thread takes the newest screen and the union of the calm
changes since its last look. Each changed part is compared with the previous
screen the detector looked at, pixel by pixel, which gives the boxes of the
objects that changed. Every waiting card is compared once with each object:
at the size the box implies when its shape fits the card's image (a button
shown 1.25 times larger is found at once), and around the part at the sizes
already known on this screen (1 and the learned sizes) for changes smaller
than the object (a label redrawn on a button).

A candidate becomes a result only through the same judgement as the card
search: the local recheck (pixels, color, glyph, text) and the whole-screen
rival check at the matched size. Two places for one card, a masked, strict,
text-only or anchored card, and anything not verified is left to the card's
own search: this only adds found results and never says an image is absent.
"""
import time

import cv2
import numpy as np

from dirty_tiles import TILE

SNAP = .03            # fitting sizes this close to 1 are the registered size
COLOR_CHECKS = 6      # places checked for color per card and job (best first)

JOB_BUDGET = .06          # s of comparing per job; parts not reached wait for the next screen
MAX_CHANGED = .35         # more of the screen changed than this: left to the card searches
CANDIDATE_FLOOR = .12     # a candidate may score this far under the card's threshold (verified after)
SAME_PLACE = 8            # px: two hits closer than this are one place
PLACE_LEAD = .02          # cards verified at one place: those this close to the best score there
SHAPE = .07               # box and image width/height ratios this close: the box may be the image
OBJECT_PAD = 4            # px around an object box for the comparison
MIN_OBJECT = 6            # px: smaller changed boxes are not objects


class OverBudget(Exception):
    pass


class Card:
    """What the detector needs of one waiting card (copied on the loop thread)."""
    __slots__ = ('key', 'image', 'model', 'threshold', 'offset', 'color', 'scales', 'area')

    def __init__(self, key, image, model, threshold, offset, color, scales, area):
        self.key, self.image, self.model = key, image, model
        self.threshold, self.offset, self.color = threshold, offset, color
        self.scales, self.area = scales, area


def score_map(gray, needle):
    from recognition_search import flat
    if flat(needle):
        return 1 - cv2.matchTemplate(gray, needle, cv2.TM_SQDIFF_NORMED)
    return cv2.matchTemplate(gray, needle, cv2.TM_CCOEFF_NORMED)


def parts_of(tiles, width, height):
    """Changed parts as pixel rectangles (l, t, r, b), smallest first."""
    count, _, boxes, _ = cv2.connectedComponentsWithStats(tiles.astype(np.uint8), connectivity=8)
    parts = []
    for x, y, w, h, area in boxes[1:count]:
        parts.append((int(area), (int(x) * TILE, int(y) * TILE, min(width, int(x + w) * TILE),
                                  min(height, int(y + h) * TILE))))
    # Small parts first: an image that appeared is a small part; a large
    # part (a redrawn panel) is costly and waits its turn behind them.
    parts.sort(key=lambda p: p[0])
    return [p for _, p in parts]


def object_boxes(before, after):
    """Boxes (x, y, w, h) of what changed between two crops of one part."""
    if before is None or before.shape != after.shape:
        return []
    diff = np.any(before != after, axis=2).astype(np.uint8)
    if not diff.any():
        return []
    # Close small gaps (anti-aliased text, a thin border) so one button is one box.
    diff = cv2.dilate(diff, np.ones((3, 3), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(diff, connectivity=8)
    boxes = []
    ph, pw = diff.shape
    for x, y, w, h, _ in stats[1:count]:
        # the dilation grew each box by 1 px on every side not at the edge
        l, t = (x + 1 if x > 0 else x), (y + 1 if y > 0 else y)
        r, b = (x + w - 1 if x + w < pw else x + w), (y + h - 1 if y + h < ph else y + h)
        if r - l >= MIN_OBJECT and b - t >= MIN_OBJECT:
            boxes.append((int(l), int(t), int(r - l), int(b - t)))
    return boxes[:12]


def fitting_scale(card, w, h):
    """The size at which the card's image would be this box, or None."""
    sw, sh = w / card.model.width, h / card.model.height
    if abs(sw - sh) > SHAPE * max(sw, sh) or not .3 <= sw <= 4:
        return None
    scale = round((sw + sh) / 2, 3)
    # A box a pixel or two off the image (an edge that changed with it) is
    # the registered size: compared at 1, where a changed digit is refused
    # (2026-12-19: '작업 18' accepted '작업 10' at 1.013 as a resized match).
    return 1. if abs(scale - 1) < SNAP else scale


def label_holds(pixels, model, result, ox, oy):
    """A resized pixel match of an image with a readable label (text the
    template reads at that size) must read as that label there, digits
    included: pixels of a resized label cannot tell '18' from '10'. Images
    without readable text are not affected."""
    from recognition_label import label_agrees, template_label
    from text_ocr import missed
    x, y, w, h = result['box']
    before = missed()
    if not template_label(model, w, h):
        return missed() == before       # no answer is no 'without text': the card's own search looks (T134)
    return label_agrees(pixels, model, (x - ox, y - oy, w, h))


def best_at(gray, card, scales, deadline):
    """[(score, x, y, w, h, scale)] of the best place in gray over the sizes
    given (and a second place there if it is about as good)."""
    gh, gw = gray.shape
    top = None
    for scale in scales:
        w, h = max(4, round(card.model.width * scale)), max(4, round(card.model.height * scale))
        if w > gw or h > gh:
            continue
        if time.perf_counter() > deadline:
            raise OverBudget()
        _, needle = card.model.variant(w, h)
        scores = score_map(gray, needle)
        _, best, _, (x, y) = cv2.minMaxLoc(scores)
        if best < card.threshold - CANDIDATE_FLOOR or (top is not None and best <= top[0][0]):
            continue
        found = [(float(best), x, y, w, h, scale)]
        scores[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = -1
        _, second, _, (x2, y2) = cv2.minMaxLoc(scores)
        if second >= card.threshold - CANDIDATE_FLOOR / 2:
            found.append((float(second), x2, y2, w, h, scale))
        top = found
        if best >= min(.99, card.threshold + .04):
            break
    return top or []


def mean_chroma(rgb):
    lab = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2LAB)
    return lab.reshape(-1, 3)[:, 1:].astype(np.float32).mean(axis=0)


def mean_color_of(model):
    made = model.__dict__.get('_mean_chroma')
    if made is None:
        made = model.__dict__['_mean_chroma'] = mean_chroma(model.variant(model.width, model.height)[0])
    return made


OWNER_LEAD = .003   # (the right card led by .006-.011 in every measured case)
FAR_CHROMA = 25     # mean color this far off: gate.color_mismatch refuses it at any detail


LABEL_SHORTLIST = 8       # cards of the closest colors whose labels are read against an object


def label_card(patch, cards, w, h, deadline):
    """(card, scale) of the only card whose label this object shows, or None."""
    from recognition_label import (read, same_label, signature, signature_distance, template_label,
                                   template_signature, SIGNATURE_LIMIT)
    fits = [(c, fitting_scale(c, w, h)) for c in cards]
    fits = [(c, s) for c, s in fits if s is not None]
    if not fits:
        return None
    sig = signature(patch)
    ranked = sorted(((signature_distance(sig, template_signature(c.model)), c, s) for c, s in fits),
                    key=lambda f: f[0])
    ranked = [f for f in ranked if f[0] <= SIGNATURE_LIMIT][:LABEL_SHORTLIST]
    if not ranked:
        return None
    if time.perf_counter() > deadline:
        raise OverBudget()
    for size in (48, 36):
        # a second reading size when the first misses a digit (measured: 1 of 50)
        text = read(patch, size)
        if not text:
            continue
        same = [(c, s) for _, c, s in ranked if same_label(text, template_label(c.model, w, h))]
        if len(same) == 1:
            return same[0]
        if len(same) > 1:
            return None
    return None


def detect(image, pixels, before, tiles, origin, cards, known_scales, check, budget=JOB_BUDGET,
           deliver=None):
    """On the detector thread. image/pixels: the newest screen; before: the
    pixels of the screen the detector looked at last (or None).
    Returns (results, left_tiles, stats): results = [(card key, result)] in
    screen coordinates; left_tiles = tiles not reached within the budget.
    deliver(key, result): called for each one as soon as it is accepted."""
    from recognition import recheck, rival_elsewhere
    started = time.perf_counter()
    deadline = started + budget
    stats = dict(parts=0, objects=0, compares=0, labels=0, label_refused=0, two_places=0, behind_lead=0,
                 recheck_failed=0, outside_area=0, rival=0, accepted=0, no_fit=0, unexplained=0,
                 grown_skipped=0, other_color=0, given_up=0)
    height, width = pixels.shape[:2]
    stats['done'] = []
    if not cards or tiles is None or not tiles.any() or tiles.mean() > MAX_CHANGED:
        return [], None, stats
    ox, oy = origin
    grow_w = max(round(c.model.width * max(known_scales + (1.,))) for c in cards)
    grow_h = max(round(c.model.height * max(known_scales + (1.,))) for c in cards)
    sizes = list(dict.fromkeys((1.,) + tuple(known_scales)))
    hits = {}
    left = None
    done = []
    parts = parts_of(tiles, width, height)
    for index, (l, t, r, b) in enumerate(parts):
        try:
            check()
            stats['parts'] += 1
            # The cards whose search area meets this part.
            inside = [c for c in cards if c.area is None or
                      (c.area[0] - ox < r + grow_w and l - grow_w < c.area[0] - ox + c.area[2] and
                       c.area[1] - oy < b + grow_h and t - grow_h < c.area[1] - oy + c.area[3])]
            if not inside:
                done.append((l, t, r, b))
                continue
            # 1. objects: what changed in this part since it was last looked
            #    at, compared at the size each box implies.
            boxes = object_boxes(None if before is None else before[t:b, l:r], pixels[t:b, l:r])
            stats['objects'] += len(boxes)
            unexplained = not boxes
            for bx, by, bw, bh in boxes:
                ol, ot = max(0, l + bx - OBJECT_PAD), max(0, t + by - OBJECT_PAD)
                orr, ob = min(width, l + bx + bw + OBJECT_PAD), min(height, t + by + bh + OBJECT_PAD)
                gray = None
                boxed = False
                chroma = mean_chroma(pixels[t + by:t + by + bh, l + bx:l + bx + bw])
                for card in inside:
                    scale = fitting_scale(card, bw, bh)
                    if scale is None:
                        continue
                    if card.color and float(np.abs(mean_color_of(card.model) - chroma).max()) > FAR_CHROMA:
                        stats['other_color'] += 1
                        continue
                    if gray is None:
                        gray = cv2.cvtColor(np.ascontiguousarray(pixels[ot:ob, ol:orr]), cv2.COLOR_RGB2GRAY)
                    stats['compares'] += 1
                    found = best_at(gray, card, (scale,), deadline)
                    if found:
                        hits.setdefault(card.key, []).extend(
                            (s, x + ol, y + ot, w, h, sc, None) for s, x, y, w, h, sc in found)
                        boxed = True
                if gray is None:
                    stats['no_fit'] += 1
                if gray is not None and not boxed:
                    # Drawn again at another size: the label decides (recognition_label).
                    stats['labels'] += 1
                    label = label_card(pixels[t + by:t + by + bh, l + bx:l + bx + bw], inside, bw, bh, deadline)
                    if label is not None:
                        card, scale = label
                        hits.setdefault(card.key, []).append(
                            (card.threshold, l + bx, t + by, bw, bh, scale, 'label'))
                        boxed = True
                unexplained = unexplained or not boxed
            # 2. a change no object explains (smaller than the image, e.g. a
            #    label redrawn on a button, or a part changed before the last
            #    look): the part grown by the image size, at the known sizes.
            if unexplained:
                stats['unexplained'] += 1
                gl, gt = max(0, l - grow_w), max(0, t - grow_h)
                gr, gb = min(width, r + grow_w), min(height, b + grow_h)
                gray = cv2.cvtColor(np.ascontiguousarray(pixels[gt:gb, gl:gr]), cv2.COLOR_RGB2GRAY)
                for card in inside:
                    if card.key in hits:
                        stats['grown_skipped'] += 1
                        continue
                    stats['compares'] += len(sizes)
                    found = best_at(gray, card, sizes, deadline)
                    if found:
                        hits.setdefault(card.key, []).extend(
                            (s, x + gl, y + gt, w, h, sc, None) for s, x, y, w, h, sc in found)
            done.append((l, t, r, b))
        except OverBudget:
            left = np.zeros_like(tiles)
            rest = parts[index:]
            if not done:
                # No part finished in this job: the part that overran is
                # given up (the card searches look at every change anyway),
                # else it led every later job and nothing moved (2026-12-19
                # soak phase 3: 389 of 396 jobs handed everything back while
                # the screen changed 42 times; card searches starved).
                stats['given_up'] += 1
                done.append(rest[0])
                rest = rest[1:]
            for l2, t2, r2, b2 in rest:
                left[t2 // TILE:max(t2 // TILE + 1, b2 // TILE), l2 // TILE:max(l2 // TILE + 1, r2 // TILE)] = True
            left &= tiles
            break
    results = []
    by_key = {c.key: c for c in cards}
    # Each card's best place (two alike places: left to the card search).
    best_of = {}
    from gate import color_mismatch
    for key, found in hits.items():
        found.sort(key=lambda f: -f[0])
        card = by_key[key]
        # Gray correlation ignores hue: buttons of one style in other colors
        # score alike (.97+). As in the card search and rival_elsewhere, a
        # place of another color is no candidate and no rival (2026-12-19:
        # with several buttons in one job every card was 'two places').
        kept, checked, unsure = [], 0, False
        for f in found:
            if kept and f[0] < kept[0][0] - .03:
                break
            if card.color and f[6] is None:
                if checked == COLOR_CHECKS:
                    unsure = True       # close places left unchecked: not alone
                    break
                checked += 1
                if color_mismatch(pixels, card.model, f[1:5]):
                    stats['other_color'] += 1
                    continue
            kept.append(f)
        if not kept:
            continue
        best = kept[0]
        # A place another card fits better is that card's (buttons of one style
        # and color score .97+ on each other); whether this one is alone on
        # the whole screen is still checked before it is accepted.
        rivals = [f for f in kept[1:] if (abs(f[1] - best[1]) > SAME_PLACE or abs(f[2] - best[2]) > SAME_PLACE)
                  # (never for label matches: they skip that check)
                  and not (f[6] is None and best[6] is None and any(
                      k != key and g[0] > f[0] + OWNER_LEAD and all(abs(g[i] - f[i]) <= SAME_PLACE for i in (1, 2, 3, 4))
                      for k, other in hits.items() for g in other))]
        if rivals or unsure:
            stats['two_places'] += 1
            continue
        best_of[key] = best
    # At one place only the cards scoring within PLACE_LEAD of the best one
    # there are verified (buttons of one style all pass the candidate floor;
    # at the registered size the right card scored first in every measured
    # case, 50 of 50, by .006-.011): best first, the rest of the place is
    # skipped once one is accepted.
    places = []
    for key, best in sorted(best_of.items(), key=lambda kv: -kv[1][0]):
        x, y, w, h = best[1:5]
        for place in places:
            px, py, pw, ph = place['box']
            if min(x + w, px + pw) - max(x, px) > .5 * min(w, pw) and min(y + h, py + ph) - max(y, py) > .5 * min(h, ph):
                place['keys'].append(key)
                break
        else:
            places.append(dict(box=(x, y, w, h), keys=[key]))
    order = []
    for place in places:
        lead = best_of[place['keys'][0]][0]
        keep = [k for k in place['keys'] if best_of[k][0] >= lead - PLACE_LEAD or best_of[k][6] == 'label']
        stats['behind_lead'] += len(place['keys']) - len(keep)
        order.append(keep)
    accepted_places = set()
    for index, keys in enumerate(order):
        for key in keys:
            if index in accepted_places:
                break
            card = by_key[key]
            best = best_of[key]
            _, x, y, w, h, scale, method = best
            margin = 8
            cl, ct = max(0, x - margin), max(0, y - margin)
            cr, cb = min(width, x + w + margin), min(height, y + h + margin)
            check()
            local = dict(box=(x - cl, y - ct, w, h), scale=scale, method=method, image=card.image,
                         score=float(best[0]))
            r = recheck(image.crop((cl, ct, cr, cb)), card.model, local, card.threshold, card.offset,
                        color=card.color)
            if not r.get('found'):
                stats['recheck_failed'] += 1
                continue
            a, b2, w2, h2 = r['box']
            px, py = r['point']
            r = dict(r, box=(a + cl + ox, b2 + ct + oy, w2, h2), point=(px + cl + ox, py + ct + oy),
                     scale=scale, method=method, image=card.image, batch=True)
            if card.area is not None:
                ax, ay, aw, ah = card.area
                if not (ax <= r['point'][0] < ax + aw and ay <= r['point'][1] < ay + ah):
                    stats['outside_area'] += 1
                    continue
            check()
            # (A label match has no pixel rival check: the pixels of a redrawn
            # image do not reach the threshold anywhere; two places in this job
            # were refused above.)
            if method is None and abs(scale - 1) >= SNAP and not label_holds(pixels, card.model, r, ox, oy):
                stats['label_refused'] += 1
                continue           # resized, and its label reads otherwise (or not at all)
            if method is None and rival_elsewhere(image, card.model, r, origin, card.threshold, card.color,
                                                  check) is not None:
                stats['rival'] += 1
                continue           # a look-alike elsewhere: the card search decides
            stats['accepted'] += 1
            results.append((key, r))
            if deliver is not None:
                deliver(key, r)
            accepted_places.add(index)
    stats['ms'] = (time.perf_counter() - started) * 1000
    stats['done'] = done
    return results, left, stats
