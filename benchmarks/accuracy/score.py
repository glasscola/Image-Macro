import json, sys, statistics as st
from collections import defaultdict, Counter
def at(point, box):
    x, y, w, h = box
    tol = max(3, .15 * min(w, h))
    return point and abs(point[0] - (x + w / 2)) <= tol and abs(point[1] - (y + h / 2)) <= tol


def outcome(c, r):
    s, p = r['status'], r['point']
    if c['expect'] == 'none':
        return 'FP' if s == 'found' else 'OK'
    if c['expect'] == 'dup_decoy':
        return 'FP' if s == 'found' and at(p, c['truth'][0]) else 'OK'
    if s == 'found':
        return 'OK' if any(at(p, b) for b in c['truth']) else 'WRONG'
    if s == 'ambiguous':
        return 'OK' if c['expect'] == 'double' else 'AMBIG'
    return 'MISS'  # not_found / incomplete / timeout


def final(r):
    return r['quick'] if r['quick']['status'] in ('found', 'ambiguous') else r['full']



if __name__ == '__main__':
    data = sys.argv[1]; versions = sys.argv[2].split(","); res = sys.argv[3] if len(sys.argv) > 3 else "res"
    cases = {c['id']: c for c in json.load(open(f"{data}/cases.json", encoding="utf-8"))}


    table = {}
    for v in versions:
        rows = json.load(open(f"{res}/{v}.json"))
        per = defaultdict(Counter); kind = defaultdict(Counter); grp = defaultdict(Counter); ms = []
        for r in rows:
            c = cases[r['id']]; f = final(r); o = outcome(c, f)
            per['all'][o] += 1; kind[c['kind']][o] += 1; grp[c['group']][o] += 1
            ms.append(r['quick']['ms'] + (0 if f is r['quick'] else r['full']['ms']))
            table.setdefault(r['id'], {})[v] = (o, f['status'])
        pos = sum(1 for r in rows if cases[r['id']]['expect'] not in ('none','dup_decoy'))
        neg = len(rows) - pos
        a = per['all']
        print(f"\n## {v}: correct {a['OK']}/{len(rows)} ({a['OK']/len(rows):.1%}) | WRONG click {a['WRONG']} | FP(negative clicked) {a['FP']}/{neg} | MISS {a['MISS']} | AMBIG {a['AMBIG']} | safe (correct or held, nothing wrong clicked) {(len(rows)-a['WRONG']-a['FP'])/len(rows):.1%} | median {st.median(ms):.0f}ms p95 {sorted(ms)[int(.95*len(ms))]:.0f}ms")
        print("   by kind: " + " | ".join(f"{k} {kind[k]['OK']}/{sum(kind[k].values())}" for k in kind))
        print("   by group: " + " | ".join(f"{k} {grp[k]['OK']}/{sum(grp[k].values())}" for k in sorted(grp)))
        print("   errors by kind: " + " | ".join(f"{k}:{dict((o,n) for o,n in kind[k].items() if o!='OK')}" for k in kind if kind[k]['OK'] < sum(kind[k].values())))

    if len(versions) > 1:
        a, b = versions[-2], versions[-1]
        print(f"\n## changes {a} -> {b}")
        for i, vs in table.items():
            if vs[a][0] != vs[b][0]:
                c = cases[i]; print(f"  {i} {c['name']:<8} {c['kind']:<9} {vs[a]} -> {vs[b]}")
