# Accuracy benchmark (2026-12-12, v60)

## Results

Synthetic sets: 330 cases each, 1920x1080. Set 3 was generated only after all tuning and
used once for the final check.

| Set | Version | Correct | Wrong-spot clicks | Negative screens clicked |
|---|---|---|---|---|
| 1 | v16 / v59 / **v60** | 83.3% / 80.0% / **91.8%** | 11 / 7 / **0** | 6 / 10 / **1** of 58 |
| 2 | v16 / v59 / **v60** | 83.9% / 81.5% / **89.7%** | 5 / 1 / **0** | 4 / 4 / **1** of 58 |
| 3 (unseen) | v16 / v59 / **v60** | 82.1% / 77.6% / **88.2%** | 4 / 7 / **0** | 7 / 10 / **2** of 58 |

Real monitors (2560x1440 at 150 % and 1920x1080 at 125 %), 72 captures with the app's own
capture path, no clicks. Template registered on the 150 % monitor.

| Version | Target on same-DPI monitor | Target on other-DPI monitor | Screens with only a different-colored or different-word button |
|---|---|---|---|
| v59 | 12/12 | 6/12 | clicked 28 of 48 |
| **v60** | **12/12** | **12/12** | **clicked 0 of 48** |

Time per search on the real captures (median): target visible 44 ms (v59 36 ms);
no target, quick pass 102 ms (v59 53 ms), full pass 709 ms (v59 107 ms, which often stopped early
on a wrong match). The full pass runs on the background thread while polling.

Known limits: one changed jamo (저장/저잠) in text re-rendered at another DPI is not separable
from pixels alone; a few re-rendered buttons, blurred/JPEG icons and repeated rows are still
missed or held as ambiguous (never clicked elsewhere in these sets).

## How to run

    python benchmarks/accuracy/release_check.py [work_dir]   # release gate, all 3 sets

Manual steps:

    python make_dataset.py <dir> ../../docs/editor.png    # set 1 (make_holdout.py, make_final.py: sets 2, 3)
    git archive <commit> src | tar -x -C <versions>/<name>
    python -I run_version.py <src> <dir> res/<name>.json
    python -I retry8.py <src> <dir> res/<name>.json       # writes res/<name>_b8.json
    python score.py <dir> v59,v60 <folder with <name>.json>
    python live_capture.py <src> <out>; python -I run_live.py <src> <out> <label>   # real monitors

run_version.py calls search_regions like the app (quick pass, then full pass, fast=True,
default scales, threshold .9). retry8.py re-runs 'incomplete' results with budget 8, as the
polling loop eventually does. Outcomes: OK / WRONG (clicked elsewhere) / FP (clicked on a
negative) / MISS / AMBIG.

Test definition fixes made during the work (applied to all versions alike): crop decoys now
replace the label text (the first version only erased blank space), crops that are
pixel-identical elsewhere in the source count both copies as correct, and an icon drawn in its
own background color is no longer generated.
