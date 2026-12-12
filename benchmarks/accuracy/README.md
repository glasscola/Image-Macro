# Accuracy benchmark (2026-12-12, v60 and v61)

## v61 results

Same sets and scoring as below. "Safe" = correct, held or not found; nothing clicked in the wrong place.

| Set | v60 correct | **v61 correct** | Wrong-spot clicks | Negatives clicked | v61 safe |
|---|---|---|---|---|---|
| 1 | 91.8% | **94.2%** | 0 | 1 of 58 | 99.7% |
| 2 | 89.7% | **90.3%** | 0 | 1 of 58 | 99.7% |
| 3 (unseen) | 88.2% | **90.3%** | 0 | 2 of 58 | 99.4% |

All earlier versions on the same sets (3 sets: v16 83.1%, v59 79.7%, v60 89.9%, v61 91.6%):
v16/v22/v25 83.3% and 82.1% (sets 1/3), v42/v58/v59 79.4-80.0% and 77.3-77.6%.

Real captures (72, desktop): v16-v25 72/72; v42-v59 clicked 28 of 48 look-alike screens and found
6/12 targets on the other-DPI monitor; v60 and v61 72/72.

Test laptop (i5-1340P, 2880x1800 at 200 %, `laptop_check.py`, samples cut from its own screen):
v60 and v61 both 0 wrong clicks and 0 negatives clicked; every miss was a hold on a screen with
several similar places. Median times there:

| | v60 | v61 |
|---|---|---|
| Target visible, quick pass | 46 ms | 48 ms |
| No target, quick pass | 356 ms | 321 ms |
| No target, full pass the polling loop runs | 1273 ms | **484 ms** (heavy last pass every 2 s) |

What changed: OCR confirmation of re-rendered labels (+17 cases, 0 wrong), the last rescue pass no
longer repeats stages that already ran (identical results), frame conversions cached per search, and
the heaviest pass runs every 2 s while waiting. Tried and not kept: more OCR proposals (+1 case for
more OCR calls on empty screens); dropping the last pass (-5 to -9 cases, blurred and tiny icons).

Remaining misses: re-rendered labels OCR cannot confirm, blurred/JPEG 22 px icons whose shape is
gone, and repeated look-alike regions, where holding is the safe answer.

## v60 results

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
    laptop_check.exe <versions_dir> <out> [samples]     # build: PyInstaller --onedir laptop_check.py (+ winrt OCR modules); LIGHT=1 times the light full pass

run_version.py calls search_regions like the app (quick pass, then full pass, fast=True,
default scales, threshold .9). retry8.py re-runs 'incomplete' results with budget 8, as the
polling loop eventually does. Outcomes: OK / WRONG (clicked elsewhere) / FP (clicked on a
negative) / MISS / AMBIG.

Test definition fixes made during the work (applied to all versions alike): crop decoys now
replace the label text (the first version only erased blank space), crops that are
pixel-identical elsewhere in the source count both copies as correct, and an icon drawn in its
own background color is no longer generated.
