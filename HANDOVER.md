# Image Macro - Handover

Updated: 2026-12-12

## 2026-12-12 · Current working copy

- Working folder: `E:\바탕화면\ai code\Image Macro` (a real folder since 2026-12-12 21:12; it replaced the junction). Open this folder in VS Code, Claude Code or Codex.
- It was copied with robocopy (1,709 files, 517 MB, 0 failed) from `E:\Codex\Codex\2026-11-17\rlg\work\github-image-macro`, including `.git`, `build` and `dist`. Branch `v63`, HEAD `36fab03`, working tree clean, `git fsck --full` passed, index identical to the old folder.
- The old folder is still on disk because the session that made the copy had it open. Do not edit it. Delete it after closing VS Code and every terminal that uses it; check first that it has no commits or edits the new folder lacks (`git status`, `git log -1`).
- Local handover: `E:\obsidian\00_AI\Image Macro 인수인계.md`. Archive inventory: `E:\obsidian\00_AI\프로젝트 보관 인수인계.md`.
- Standing rule from the user: keep the user's own edits, work only on the requested scope, run related tests (program runs on the test laptop), record changes and results in both handovers; commit, push and release only when the user asks.

## Historical baseline before the first handover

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

### 2026-12-12 — Version comparison re-measured; laptop test rig connected

- Request: compare speed and accuracy with earlier versions; review further improvements; prepare laptop verification.
- Re-measured v16/v22/v25/v42/v58/v59/v60 on the fixed synthetic sets (set1, set3; set2 for v16/v59/v60) and on the 72 real captures, sequentially on this PC.
  - Synthetic, 3 sets: v16 83.1%, v59 79.7%, v60 89.9%; wrong-spot clicks 20 / 15 / 0; negatives clicked 17 / 24 / 4 of 174.
  - Real captures: v16-v25 72/72; v42-v59 clicked 28 of 48 lookalike screens and found 6/12 on the other-DPI monitor; v60 72/72. The real-screen regression started at v42 (early stop on a near match).
  - Speed (median): target visible quick 27 ms (v16) / 37 (v59) / 44 (v60); no target full pass 651 / 107 / 712 ms. v42-v59 were fast only because they stopped early.
  - v60 remaining failures (100 of 990): re-rendered text buttons 41, repeated-region ambiguity 28, blurred/JPEG small icons 24, text decoy clicked 4, other 3.
- Proposals only (not decided): T1 OCR text confirmation (+2~4%p, confidence 6/10), T2 skip unchanged screen areas, T3 stage consolidation, T4 real-screen corpus + gate, F1 state variants, F2 anchor-relative search, F3 test-this-step, F4 fallback step. Confidence now scored 0-10 at the user's request.
- Decided by user: verification on the test laptop over Tailscale (not as a monitor). Google images rejected as test data (no ground truth/DPI/states); plan is UI Automation-based auto-collection on the laptop.
- Laptop: i5-1340P, 16 GB, 2880x1800 at 200 %, one display, no Python (ship tools as exe). OpenSSH (Win32-OpenSSH 10.4 via winget) running, firewall rule `sshd-desktop` allows only the development PC's Tailscale address, key-only login (password and keyboard-interactive off; `sshd_config.bak` kept). Key on this PC: a dedicated key under `%USERPROFILE%\.ssh` (stored there, not in any note). To turn off afterwards: `Stop-Service sshd; Set-Service sshd -StartupType Disabled; Remove-NetFirewallRule -Name sshd-desktop`.
- Release of v60 (merge, push, GitHub release) still awaits user confirmation.

### 2026-12-12 — v60 released; v61 built (OCR, learning, anchors, alternates, step test)

- Released v60: `a2d9054` pushed to `main` (fast-forward), branch `v60-accuracy` pushed, GitHub release v60 with ImageMacro-v60-Windows-x64.zip (78,355,343 bytes, upload confirmed). Before release v60 was launched on the laptop (title "Image Macro v60", responding).
- User decisions: verification runs on the test laptop; web/Google images may be used for local measurement only (`benchmarks/local_images/`, gitignored), never committed; speed option A chosen (heavy last pass every 2 s); accuracy goal = correct or safely held, 0 wrong clicks.
- v61 changes (branch `v61`):
  - `src/text_ocr.py`, `src/recognition_text.py`: Windows OCR confirms labels re-rendered at another size; proposals from half-resolution correlation, filtered by color and fill, accepted only on exact text. Stage `text` in `search_regions` after outline; recheck path for method `text`.
  - `src/recognition.py`: final pass (`recovery='final'`) skips stages already run (identical results); per-search frame/Screen cache (`_FRAMES`); `heavy=False` stops before the final pass.
  - `src/core.py`: `HEAVY_EVERY=2.0`; poll loop runs the heavy pass at most every 2 s per step, also on an unchanged screen; `learn()` keeps the found appearance in memory (max 3 per step) and `probe_learned()` tries it first by exact pixels; step fields `alternates` (other looks, max 8) and `anchor` (image, dx, dy); `probe_near_anchor()` searches only around the landmark.
  - `src/anchor_setup.py`: anchor registration searches same row, then column, then around.
  - `src/app.py`: card menu 찾는 방법 (다른 모양 추가/지우기, 기준점 지정/해제), 지금 화면에서 찾아보기 (no click), capture dialog offers anchor selection when look-alikes exist, `--self-check <file>`, title v61. `src/capture_check.py` advice text. `ImageMacro.spec` hidden winrt imports; `src/requirements.txt` winrt packages.
  - Tests: `src/test_v61.py`; 169 unit tests pass. Learning verified only on the live desktop (570 ms first find via OCR, then 57-63 ms).
- Measurements:
  - Synthetic (330 x 3): v61 94.2 / 90.3 / 90.3 % (v60 91.8 / 89.7 / 88.2), 0 wrong clicks, negatives clicked 1/1/2; safe 99.7 / 99.7 / 99.4 %. Gate baseline raised to 310/297/297.
  - Laptop (2880x1800, 200 %, `laptop_check.py` exe, 48 cases): v60 and v61 equal accuracy, 0 wrong, 0 negatives clicked; no-target light full pass 1273 -> 484 ms; quick no-target 356 -> 321 ms; target visible 46/48 ms. v61 exe on laptop: self-check OCR true, read "저장", window title "Image Macro v61".
  - Desktop live: target visible 47 ms; no-target quick 105-113 ms; full heavy pass ~870 ms (runs every 2 s).
- Not kept: more OCR proposals (+1 case, more OCR calls on empty screens); dropping the final pass (-5 to -9 cases).
- Not done / open: 100 ms for the no-target search (laptop quick pass ~320 ms; needs a different design or accepting accuracy loss); per-case solvable/unsolvable classification of remaining failures; blur-matched comparison (deferred to v62); learning has no unit test.
- Laptop test files are in `%USERPROFILE%\ImageMacroTest` (screen captures stay there).
- Next: user confirmation to push `v61` and publish the v61 release.

### 2026-12-12 — v62 built: search scope, changed-area search, control lookup, saved surroundings

- Request: stop small one-by-one patches; change the approach. User decisions: keep the program size; usage (games vs. apps) is not fixed, so every new path falls back to the image search automatically; add a search scope choice (whole screen / monitor 1-2-3 / window / drawn boundary), boundary not drawn on screen after setup; verify on the laptop and report in tables.
- Changes (branch `v62`, from `v61`):
  - Search scope: `search_scope.py` (modes, monitor by device name, boundary kept relative to the window as `roi_rel`), `scope_ui.py` (monitor numbers while choosing, 1 s "범위 보기"; both excluded from capture), `app.py` (`choose_scope`, `set_scope`, `default_scope`, tab-wide "찾을 범위" button, card text "범위 ..."), `core.py` (`area`, `scoped`, `probe_other_monitors`: an automatic monitor scope also searches every monitor at most every 2 s and switches to whole screen for the run when found there). New step fields: `monitor`, `roi_rel`, `scope_auto`; tab option `search_scope`.
  - Changed-area search: `dirty_tiles.py`, `core.Runner.search_changed` (only after a "nothing here" result; partial result other than "nothing" is re-searched on the whole area).
  - Control lookup: `ui_target.py` (comtypes + UI Automation), registered in `screen_ui.select_screen` right after the overlay closes, stored as step `uia`; used first in `core.probe` / `confirm_target` (unique, on screen, enabled, not covered, colors agree); `window_scope.window_handle/handle_at/window_rect`.
  - Saved surroundings: `anchor_setup.auto_landmark`, stored as step `context` when the capture check sees look-alikes; used only when the search is ambiguous. Fix: `probe_near_anchor` now uses the full box of a landmark found by its text outline (also affected v61 anchors).
  - Text veto (`recognition_text.text_contradicts`, `stable_text`), small-label OCR retry at larger size (no measured gain, kept as harmless).
  - `ImageMacro.spec` bundles comtypes; `requirements.txt` adds comtypes; `--self-check` reports `controls`. Title "Image Macro v62". Release gate baseline 312/299/298.
- Tests: `python -m unittest discover -s src -q` -> 183 pass (new `test_v62.py`, 14 incl. learning). Benchmarks: see `benchmarks/accuracy/README.md` v62 section (909/990 vs 907, negatives clicked 4 -> 2, 0 wrong; changed-area 990/990 equal). Laptop: `laptop_check.py` and `laptop_v62.py` exes, results in `%USERPROFILE%\ImageMacroTest\p62\out`. v62 exe self-check on laptop: OCR true, read "저장", controls true.
- Build: `dist/ImageMacro-v62-Windows-x64.zip` 79,095,609 bytes (v61 78,690,066). Committed locally on `v62`; not pushed, no release.
- Open: the 100 ms target for a full-screen search while the screen keeps changing (clock changing: quick 56 ms, light 113 ms on the laptop; a first appearance still pays a whole-area confirmation); 2 negatives clicked in set 3 (text cut off, OCR cannot read the template); Explorer exposes unique descriptions for 25 of 59 controls; scope UI was checked by script, not by hand on the laptop; v61 push/release still waiting for the user.
- Next: user review of the tables; decide push/release of v61/v62.

### 2026-12-12 — Code and feature audit (no code changed)

- Request: audit all code and features for basic safety before further updates.
- Reproduced bug: multi-tab (parallel) runs drop images that only `anchor`, `context` or `alternates` reference (`parallel_run.ParallelRun.__init__` keeps only `image` and `watch`). Anchor/context steps fail with KeyError; alternates are silently ignored. Present since v61.
- Confirmed by reading code (not reproduced): pause keeps hold/drag/recorded keys and buttons pressed; status line shows raw errors (`desktop.Input.move_to` error number, KeyError text), against the "no error codes in the UI" decision; long text steps cannot be stopped mid-typing; no project backups; project images are size-checked only after decoding; changed-area baselines capped by count (about 230 MB worst case on this desktop, calculated); UI Automation calls have no timeout (Windows default transaction timeout, per documentation, up to about 20 s); closing while a run hangs never finishes; learned-look list shared between threads without a lock; no single-instance guard (two copies share F7/F10); no Tk callback error handler or local error log; recordings store typed text, passwords included, in the project; dependencies unpinned; one parallel-run test.
- Present and working: F10 global stop, atomic save, input release on run end (6 tests), GDI capture cleanup, IME messages with 25 ms timeout, display-change detection, watch-thread retry, project validation, OCR/control fallback in code, pyflakes clean except 4 unused imports, 183 unit tests.
- Next: user decides which fixes to make; v61/v62 push and release still pending.

### 2026-12-12 — v63 released (safety fixes, features, laptop verification)

- Request: fix audit items 1, 2, 3, 5, 6/8, 7, 9, 10, 11, 12, 13, 15 (item 4, recording passwords, excluded by the user); add F9 run, recent files/settings, tray, schedules, run records/export, new-version notice, value steps; then the 8 extra items; verify on the laptop only; commit and release.
- Safety: `core` pause releases/re-presses held inputs (`press`, `suspend_inputs`, `resume_inputs`), `text` checks stop per character, header-only image size (`image_size`), `MAX_PROJECT_BYTES`, `.bak1..3` backups + recovery prompt in `app.read`, `DIRTY_BYTES` cap; `parallel_run` uses `core.step_images`; `error_report.py` (Korean sentence on screen, `%LOCALAPPDATA%\ImageMacro\logs\error.log`); `single_instance.py` (mutex, handoff file, second start shows window); `ui_target` worker thread with time limits; forced close after 3 s; `requirements-lock.txt`.
- Features: `app_extras.py` (settings dialog, configurable hotkeys also excluded from recordings, recent list, pystray tray, schedules `p['schedules']`, run records `logs/runs` keep 20, export, update check against GitHub releases, learned looks saved when `p['keep_learned']`), `settings.py` (`%APPDATA%\ImageMacro\settings.json`), value steps `value_set`/`value_if` (`core.VALUE_OPS/VALUE_TESTS`, `workflow_editor.value_dialog`), look-alike/web controls (`ui_target.pick`, `index/count/parent/web`), `elevation.py` + `ElevatedWindow`, saver (`stillness.py`, `Runner.saving`, skip unchanged searches, `SAVER_*`).
- Not adopted (measured): DXGI dirty rectangles (own comparison 7.7-16.7 ms per 2880x1800 frame); "confirm at the moment it appears" (no gain, one 10 s slowdown; removed).
- Bugs found by laptop runs and fixed: editor froze opening a project with a value step (label wrap feedback loop, latent since v62; labels now `width=1`); window size saved as 1x1 before mapping (now only when mapped, tiny sizes rejected on load); saver had no effect until searches were skipped on an unchanged screen; tests depended on the foreground window (elevated check now off in those tests).
- Verification (test laptop, all runs there; desktop only for builds and headless tests): see `benchmarks/accuracy/README.md` v63. 218 unit tests pass; second start 0.41 s; tray hide/show; schedule on open 2.6 s; F9/F10 via the editor's listener with a physical-key event (pynput ignores injected keys by design); frozen window 0.31-0.39 s; memory 62.2/63 MB; saver CPU 158 % -> 78 %; resolution change found 0.59-0.78 s; elevated Notepad detected and click stopped; Edge 6/6 same place 12-21 ms (alone); accuracy laptop v62 38/48 = v63 38/48, gate 312/299/298 (desktop computation).
- Release: commit `ee3a96b` on `v63`; pushed `v63` and fast-forwarded `main` (this also publishes the v61/v62 commits in history; no v61/v62 releases); tag `v63`; GitHub release v63 (Latest) with `ImageMacro-v63-Windows-x64.zip` 79,273,811 bytes, laptop self-check from the zip: OCR true, read "저장", controls true. No images committed; the ZIP holds only Tk's own logo GIFs.
- Open: Edge lookups pass the 0.3 s limit under heavy CPU load (falls back to image search); the scope UI, settings dialog and value dialog were exercised by script/tests, not by hand; laptop test task leaves an elevated Notepad if a run is interrupted (close with `taskkill /f /im notepad.exe` over SSH).
- Next: user review; decide whether to delete the merged local branches.

### 2026-12-12 — Stability check (Obsidian "코드 안정화 체크리스트"), 3 fixes, not committed

Checked v63 against the 14-item checklist on the laptop (2880x1800, 200%) with
`benchmarks/accuracy/laptop_stability.py` (run through `laptop_v63.exe --pyfile`).
Baseline: the v62 build and v62 source on the same laptop.

Results
- 01/02 start: window ready 0.60-0.80 s (v62 0.59-0.98). RAM at ready 73-75 MB, 60 s later
  80.8-82.7 MB (v62 70-71.5 / 71.7 MB, +13%, within the +15 MB limit set). No child processes.
- 03 100 runs: v63 working set 129.0 -> 135.8 MB (v62 125.6 -> 132.7, same slope). 300 runs:
  Python heap +0.36 MB over 250 runs (tracemalloc, no growing object); private bytes level off
  near 574-578 MB after ~200 runs; working set fell to 118 MB 60 s after the runs.
  Run time median 0.32 s, first 10 vs last 10 0.306 / 0.316 s.
- 04 idle CPU 0.99-2.5 % (v62 0.47-1.56 %), 1.2 % after 100 runs; no file written while idle.
- 05 settings/schedule/log windows 10x each: threads 2 -> 2, timers 3 -> 2, old hotkey
  listeners alive 0, one F9 = one run, one record.
- 06 F9 10x = one run; save 10x = file loads, 3 backups, no .tmp.
  FOUND: two runs ending in the same second wrote one record (name to the second). FIXED.
- 07 stop A + F9 at once: B is refused while A ends (no overwrite); next F9 runs B (완료, 횟수 = 7),
  separate records.
- 08 busy full-screen search + 1290 run requests: UI gap median 31 ms, max 45-62 ms, stop 0.10 s,
  queue empty, no extra run.
- 09 close during run: exits 0.26 s; force kill 0.39 s; restart window 1.05 / 1.26 s, 1 process,
  file free, error.log empty.
- 10 saving process killed 20x (7.5 MB file): opened 20/20; failing replace keeps old content.
  .tmp left after 4 of 20 kills (replaced by the next save).
- 11 100 runs: run records 20 (cap), error.log 0 B, %TEMP% +0.
- 12 broken file, damaged file with backup, missing image -> retry, failing save -> retry,
  elevated window -> retry once it is gone: all recover without restart.
  FOUND: broken JSON showed the generic sentence. FIXED (own sentence).
  FOUND: update check always fails (HTTP 404) because the repository is private; the message
  wrongly said to check the internet. FIXED (server-answer message). Making the repo public or
  another release feed is the user's decision.
- 13 projects written by v60/v61/v62 source open, keep step kinds, re-save and reopen
  (5 kinds each: their validate refused the all-kinds sample).
- Unit tests on the laptop: 221 pass (3 new).

Changed: src/app_extras.py (record names with ms and never reused; HTTPError -> own message),
src/error_report.py (damaged project sentence), src/test_v63.py (+3 tests),
benchmarks/accuracy/laptop_stability.py (new). No build, commit, push or release.

### 2026-12-12 — v64 released as one exe (privacy checked)

- Request: release as an exe, not a ZIP; leave no temporary folder after a forced close; check
  personal data (Obsidian rule) before committing and releasing.
- `ImageMacro.spec` builds one file (`dist/Image Macro.exe`, 78.96 MB). `src/unpack_cleanup.py`:
  at start (and once more 70 s later) removes `%TEMP%\_MEI*` folders of earlier Image Macro starts
  (own marker files, older than 60 s, not in use: renamed first, which Windows refuses while files
  are open); an interrupted removal (`-old`) is finished next time. Title/version v64. README updated.
- Laptop (one-file exe): self-check OCR true, read "저장", controls true; 222 unit tests pass (+1 file
  test run headless on the desktop); window ready 6.1-6.4 s (folder build 0.6-0.8 s: unpacking);
  60 s RAM 94.4-94.9 MB over 2 processes (launcher + program); idle CPU 0.26-0.99 %; second start
  exits 5.8-8.2 s; schedule on open, tray, close during run (0.86 s) pass; after killing every
  process the folder is gone from %TEMP% 68.6 s after the next start, and one normal start removed
  all 4 earlier leftovers.
- Privacy: the remote history had been rewritten without personal email (Obsidian "AI 프로그램 개발",
  2026-12-12); this work was moved onto `origin/v63` (new branch `v64`), the old local history is not
  pushed. Commits use an empty author email like the remote. Removed the laptop name, its Tailscale
  address and key file name from this file and an account-name default from
  `laptop_stability.py`. Tracked files and all 1196 exe entries / 695 bundled modules: no personal
  identifiers found. The repository is public, so the update check now reaches the release API (200).
- Release: see the GitHub release v64 (asset `Image Macro.exe`).

### 2026-12-12 — v65 built: starter exe (fast start), not released

- Report from the user: the v64 exe showed "Failed to start embedded python interpreter: Failed to
  import encodings module" on the development PC and started slowly. That PC runs Norton 360 (Defender
  passive); no Defender/Code Integrity/Smart App Control events. On the laptop (Defender) the same v64 exe
  never failed in 8 scenarios (two copies at once, second copy after 75 s, 5 quick starts, kill and
  restart x5). Most likely cause: Norton blocking or holding files the one-file exe unpacks to
  %TEMP% at every start (not reproducible without Norton).
- Change: `release/Launcher.cs` + `release/build_release.py` (C# compiler shipped with Windows, .NET
  Framework 4.x). The release exe holds the folder build as a ZIP resource; the first start unpacks it
  once to `%LOCALAPPDATA%\ImageMacro\app\<version>` (small "처음 실행 준비 중" window), later starts
  run it directly. Other versions are removed when not in use (rename first). `ImageMacro.spec`
  back to the folder build with a version resource; `unpack_cleanup` also runs in the folder build
  (removes v64 leftovers). Version v65.
- Laptop: first start 9.38 s (one time), later starts 0.74-0.90 s (v64 6.1-6.4 s), restart after
  kill 0.74 s, second start = 1 program 1 window, 5 quick first starts = 1 program, only `v65` left,
  old `v64` removed, an in-use folder kept, arguments with spaces passed (self-check OK), no _MEI
  folders, no error boxes, 223 unit tests pass.
- Not verified: behaviour under Norton (the user's PC; the app is not launched there by Claude).
  The v65 exe was copied to the user's download folder for a manual try.
- Released: commit `f070e74` on `v65` and `main`, tag `v65`, GitHub release v65 (latest) with
  `ImageMacro-v65-Windows-x64.exe` 79,275,520 bytes; public download 200. Privacy scan before release:
  diff, tracked files, launcher exe, 1185 payload files and 695 modules, release notes: none found;
  commit and tag emails empty.

### 2026-12-12 — v66 released: new-version notice removed

- Request: remove the new-version notice, then commit and release.
- Removed: `app_extras` check/result/constants/`version_number`, its menu item and settings option,
  the start-up check in `app.py`, settings keys `update_check`/`last_update_check`/`skipped_version`
  (old settings files load; the keys are ignored), 2 tests; added 1 test for old settings. The app no
  longer connects to the internet (no GitHub API address left in the bundled code). README updated.
  `laptop_stability.py` ui section no longer checks the notice. Version v66.
- Laptop: 222 unit tests pass; first start 7.74 s (one time), later 0.73-0.82 s, restart after kill
  0.76 s, second start 1 program/1 window, 5 quick first starts 1 program, old folder removed,
  in-use folder kept, self-check OK, no error boxes, no _MEI folders.
- Privacy scan before release: diff, tracked files, launcher, payload, modules, notes: none; commit and
  tag emails empty.
- Release: GitHub release v66 with `ImageMacro-v66-Windows-x64.exe`.

## Working agreement for future changes

For each application update, append a dated entry here and to `E:\obsidian\00_AI\Image Macro 인수인계.md`. Record:

1. Starting state and user request.
2. Change, rationale, and affected files.
3. Branch, commit, version, and build/release status.
4. Test commands, conditions, expected results, and actual results.
5. Unverified items, known issues, and cautions.
6. Next steps and any decisions still needed.

Keep proposals distinct from user-approved decisions. Do not infer a feature or change direction from this handover alone; ask when a decision would materially affect behavior or scope.

## Historical next step at initial setup

No implementation task is specified yet. On the next requested update, inspect the current branch and working tree first, confirm the requested behavior and scope, implement and validate it, then append results to both handover locations.

## Obsidian links

- `E:\obsidian\00_AI\Image Macro 인수인계.md`
- `E:\obsidian\AI 개발\Image Macro.md`
- `E:\obsidian\00_AI\노트북 SSH 원격 연결 방법.md` (laptop test rig over Tailscale SSH)
