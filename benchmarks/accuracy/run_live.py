import json, sys, time
sys.path.insert(0, sys.argv[1])
from PIL import Image
from recognition import search_regions, Model
data = sys.argv[2]
cases = json.load(open(f'{data}/truth.json', encoding='utf-8'))
tally = {}; times = []; rows = []
for c in cases:
    frame = Image.open(f"{data}/{c['id']}_frame.png").convert('RGB')
    model = Model(Image.open(f"{data}/{c['id']}_tmpl.png").convert('RGB'))
    regions = [dict(rect=tuple(m['rect']), dpi=m['dpi'], device=m['device']) for m in c['monitors']]
    t = time.perf_counter()
    for quick in (True, False):
        r = search_regions(frame, model, regions, tuple(c['origin']), (.8, .9, 1., 1.1, 1.2), c['source_dpi'], .9,
                           (.5, .5), budget=8, quick=quick, fast=True)
        if r['status'] in ('found', 'ambiguous'):
            break
    times.append((time.perf_counter() - t) * 1000)
    if c['kind'] == 'target':
        x, y, w, h = c['truth']
        ok = r['status'] == 'found' and abs(r['point'][0] - x - w/2) <= 4 and abs(r['point'][1] - y - h/2) <= 4
        o = 'OK' if ok else ('WRONG' if r['status'] == 'found' else 'MISS')
    else:
        o = 'FP' if r['status'] == 'found' else 'OK'
    same = 'same-DPI' if c['dpi'] == c['source_dpi'] else 'other-DPI'
    key = (same, c['kind']); tally.setdefault(key, {}); tally[key][o] = tally[key].get(o, 0) + 1
times.sort()
print(sys.argv[3], 'median %.0fms p95 %.0fms' % (times[len(times)//2], times[int(len(times)*.95)]))
for k in sorted(tally):
    print('  ', k, tally[k])
