"""Release gate: accuracy on the three synthetic sets must not regress.

    python benchmarks/accuracy/release_check.py [work_dir]

Generates the sets (once), runs ../../src like the app does, and fails when any
set has a wrong-spot click or its accuracy falls below the v61 baseline.
"""
import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, 'src')
EDITOR = os.path.join(ROOT, 'docs', 'editor.png')
WORK = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), 'image-macro-accuracy')
# Measured for v61 on 2026-12-12 (330 cases each; v60 was 303/296/291). Allow one case of noise.
BASELINE = {'set1': 312, 'set2': 299, 'set3': 298}
SETS = {'set1': 'make_dataset.py', 'set2': 'make_holdout.py', 'set3': 'make_final.py'}

sys.path.insert(0, HERE)
failed = False
for name, maker in SETS.items():
    data = os.path.join(WORK, name)
    if not os.path.exists(os.path.join(data, 'cases.json')):
        subprocess.run([sys.executable, os.path.join(HERE, maker), data, EDITOR], check=True)
    raw = os.path.join(WORK, f'{name}_current.json')
    subprocess.run([sys.executable, '-I', os.path.join(HERE, 'run_version.py'), SRC, data, raw], check=True)
    subprocess.run([sys.executable, '-I', os.path.join(HERE, 'retry8.py'), SRC, data, raw], check=True)
    cases = {c['id']: c for c in json.load(open(os.path.join(data, 'cases.json'), encoding='utf-8'))}
    from score import outcome, final  # noqa: E402  (score.py runs nothing on import with no argv)
    rows = json.load(open(raw.replace('.json', '_b8.json')))
    tally = {}
    for r in rows:
        o = outcome(cases[r['id']], final(r)); tally[o] = tally.get(o, 0) + 1
    ok = tally.get('OK', 0)
    bad = tally.get('WRONG', 0) > 0 or ok < BASELINE[name]
    failed |= bad
    print(f"{name}: {ok}/{len(rows)} correct, wrong {tally.get('WRONG',0)}, negatives clicked {tally.get('FP',0)}"
          f" -> {'FAIL' if bad else 'pass'} (baseline {BASELINE[name]})")
sys.exit(1 if failed else 0)
