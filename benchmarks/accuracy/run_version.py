"""Run one Image Macro version over the dataset. Usage: run_version.py SRC DATA OUT.json"""
import json, sys, time
src, data, out = sys.argv[1:4]
sys.path.insert(0, src)
from PIL import Image
import recognition
from recognition import search_regions, Model

LIMIT = 6.0  # seconds per search; beyond this the app would still be polling


class Timeout(Exception):
    pass


def run(frame, model, quick):
    start = time.perf_counter()

    def check():
        if time.perf_counter() - start > LIMIT:
            raise Timeout()
    regions = [dict(rect=(0, 0, frame.width, frame.height), dpi=96, device='bench')]
    try:
        r = search_regions(frame, model, regions, (0, 0), (.8, .9, 1., 1.1, 1.2), 96, .9, (.5, .5),
                           check, budget=1, quick=quick, fast=True)
        status, point, score = r['status'], r['point'], float(r.get('score') or 0)
    except Timeout:
        status, point, score = 'timeout', None, 0.
    return dict(status=status, point=list(point) if point else None, score=score,
                ms=round((time.perf_counter() - start) * 1000, 1))


cases = json.load(open(f"{data}/cases.json", encoding="utf-8"))
only = set(sys.argv[4].split(",")) if len(sys.argv) > 4 else None
results = []
for c in cases:
    if only and c['id'] not in only:
        continue
    frame = Image.open(f"{data}/{c['id']}_screen.png").convert("RGB")
    model = Model(Image.open(f"{data}/{c['id']}_tmpl.png").convert("RGB"))
    q = run(frame, model, True)
    f = run(frame, model, False)
    results.append(dict(id=c['id'], quick=q, full=f))
json.dump(results, open(out, "w"), indent=0)
print(src, len(results))
