# Image Macro - Handover

Updated: 2026-12-12

## Current state

- Repository: `https://github.com/glasscola/Image-Macro`
- Working folder: `E:\Codex\Codex\2026-11-17\rlg\work\github-image-macro`
- Branch: `main`
- HEAD: `ae83d142acd7034afc361eb8c5aaed2a4ef7abf8` (2026-11-25), `Release v59 without moving-target video recognition`
- Latest GitHub release checked on 2026-12-12: `v59`, published 2026-11-24. Asset: `ImageMacro-v59-Windows-x64.zip`.
- The working tree was clean before this handover was added.
- Product: Windows desktop image-based automation. Users capture target images and associate mouse or keyboard actions; tabs can be monitored independently.
- Existing documented direction: make it clear which image is being awaited and why an action has not run; search area, match criteria, and waiting behavior are important controls. This is context from the existing Obsidian project note, not approval of a new feature or roadmap.

## This handover update

- User asked that updates, changes, and direction be recorded as handover notes in both Obsidian and project files.
- No application code, product behavior, or release was changed in this task. This file and the linked Obsidian notes are the changes.
- Baseline validation before the documentation-only edits: `python -m unittest discover -s src -q` — 149 tests passed, 0 failures.
- No build or deployment was performed.
- Made persistent: a Claude Code project memory now requires a dated entry in both handover locations after every update, change, or direction decision; `E:\obsidian\00_AI\AI_MASTER.md` now links to the Obsidian handover note.

## 2026-12-12 · Accuracy measurement and fix prototype (not applied)

- Request: accuracy has dropped; measure and verify with a comparison table, propose improvements, propose new/changed features.
- Start: main `ae83d14` (v59); only untracked `HANDOVER.md`.
- Method: offline benchmark, 330 cases × 2 sets (second set uses other seeds). Same `search_regions` call as the app (quick then full pass, fast=True, default scales, threshold .9); `incomplete` retried at budget 8. Versions v16, v22, v25, v42, v58, v59 exported with `git archive`. See `benchmarks/accuracy/README.md`.
- Results: set 1 correct v16 80.6% → v42 77.6% → v59 78.2%; set 2 v16 83.9% → v59 80.0%. Regression starts at v42 (icons improved, text buttons regressed).
- Causes: (1) `contradicts_silhouette` (added in v42) rejects correct DPI-re-rendered / blurred / JPEG buttons; `match()` alone found 7 of 8. (2) No color check: grayscale correlation and glyph silhouettes match same-shape, different-color buttons/icons at score 1.0 (14/58 negative screens clicked).
- Prototype (scratch only): Lab chroma check inside candidate resolution (thresholds from measured gap: true ≤10.6/9.3, wrong ≥12.5/15.5) + stroke comparison with 2 px tolerance (hole-count check kept). Set 1 88.8%, set 2 86.1%; wrong clicks 8→1; negatives clicked 14→5. All 149 unit tests pass. Patch: `benchmarks/accuracy/prototype-color-and-glyph.patch` (applies cleanly to HEAD).
- Files: added `benchmarks/accuracy/` (untracked). No app source change, no commit, build or release.
- Not verified: real DPI/game/video screens, live polling latency, multi-monitor.
- Open issues: 80% re-rendered buttons still missed (8), inner-content changes in editor crops still clicked (4–5), repeated rows can resolve to another card.
- Next (user decision): apply the prototype as v60? Which feature candidate to build (diagnostic view / uniqueness check at registration / per-image color option)?

## 2026-12-12 · Decision: no failure reasons in the release UI

- Decided by user: the release build must not newly display recognition failure reasons or error codes ("색이 다름", "후보 여러 개", similarity scores). Feature candidate B (diagnostic view) is dropped.
- Kept: the safety rule (do not click when uncertain); the UI only shows the waiting state.
- Open: whether to remove the reason text v59 already shows (card wait text, the caption under "프로그램이 읽은 화면", similarity score while waiting).

## 2026-12-12 · v60: accuracy fixes, window scope, capture check

- Request: implement all 12 proposed updates; aim for 100 % accuracy.
- Branch `v60-accuracy` from `ae83d14` (v59).
- Changes: color check in candidate resolution (`recognition.py`); relaxed per-character glyph check for rescaled text (`recognition_silhouette.py`); interior re-check for pose candidates, failed ones still count as rivals; failure reasons removed from the UI (`core.public_failure`, `app.py`); capture-time similarity check (`capture_check.py`); window-scoped search (`window_scope.py`, `Runner.area`, `WindowMissing`); per-image `color_match` option; project fields `color_match`, `window`, `window_scope` (old files load with defaults); title v60; README.
- Tests: 160 unit tests pass (new: `test_accuracy.py`, `test_capture_check.py`). Synthetic sets v59→v60: 80.0→91.8 %, 81.5→89.7 %, unseen set 3 77.6→88.2 %; wrong-spot clicks 7/1/7→0/0/0. Real monitors (150 %/125 %), 72 captures: v59 clicked 28/48 lookalike screens and found 6/12 on the other-DPI monitor; v60 72/72. Built exe starts (title "Image Macro v60"). Details: `benchmarks/accuracy/README.md`; gate: `benchmarks/accuracy/release_check.py`.
- Benchmark definition fixes (applied to every version): text-replacing decoys, identical duplicates count as correct, no invisible icons.
- Not 100 %: one changed jamo in re-rendered text is not separable from pixels (needs OCR); some blurred/JPEG icons and repeated rows stay missed/ambiguous (no wrong click).
- Caution: with no target on screen the full pass takes ~709 ms (v59 107 ms); same speed when the target is visible. Stage consolidation done only as a first step (shared color gate and rival rule).
- Release: `dist/ImageMacro-v60-Windows-x64.zip` (78 MB) built. Merge, push and GitHub release pending user confirmation.
- Next: OCR-based text confirmation, stage consolidation step 2, real-click measurement.

## Working agreement for future changes

For each application update, append a dated entry here and to `E:\obsidian\00_AI\Image Macro 인수인계.md`. Record:

1. Starting state and user request.
2. Change, rationale, and affected files.
3. Branch, commit, version, and build/release status.
4. Test commands, conditions, expected results, and actual results.
5. Unverified items, known issues, and cautions.
6. Next steps and any decisions still needed.

Keep proposals distinct from user-approved decisions. Do not infer a feature or change direction from this handover alone; ask when a decision would materially affect behavior or scope.

## Next step

No implementation task is specified yet. On the next requested update, inspect the current branch and working tree first, confirm the requested behavior and scope, implement and validate it, then append results to both handover locations.

## Obsidian links

- `E:\obsidian\00_AI\Image Macro 인수인계.md`
- `E:\obsidian\AI 개발\Image Macro.md`
