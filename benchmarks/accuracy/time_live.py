import json, sys, time, statistics as st
sys.path.insert(0, sys.argv[1])
from PIL import Image
from recognition import search_regions, Model
data = sys.argv[2]
cases = json.load(open(f'{data}/truth.json', encoding='utf-8'))
T = {}
for c in cases:
    frame = Image.open(f"{data}/{c['id']}_frame.png").convert('RGB')
    model = Model(Image.open(f"{data}/{c['id']}_tmpl.png").convert('RGB'))
    regions = [dict(rect=tuple(m['rect']), dpi=m['dpi'], device=m['device']) for m in c['monitors']]
    for quick in (True, False):
        t = time.perf_counter()
        r = search_regions(frame, model, regions, tuple(c['origin']), (.8, .9, 1., 1.1, 1.2), c['source_dpi'], .9, (.5, .5), budget=1, quick=quick, fast=True)
        T.setdefault(('target' if c['kind']=='target' else 'no-target', 'quick' if quick else 'full'), []).append((time.perf_counter()-t)*1000)
for k in sorted(T): print(sys.argv[3], k, 'median %.0f ms, max %.0f ms' % (st.median(T[k]), max(T[k])))
