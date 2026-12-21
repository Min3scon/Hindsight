# Baseline before optimisation (#25)

What V2 does was run end to end before the optimisation phase, at one fixed commit, and this is what passed,
what failed and why. The optimisation phase must keep every "passes" below and must not move the numbers in
"Benchmarks" the wrong way beyond the noise band.

- **Pin:** `d56babe` (`v2/15-addon-harness` when #15's work was done; the Rust rewrite #24 and its moves #129 to
  #140, #168 and #169 are ancestors). Engine `hindsight_native` 0.25.0, API 24, the committed wheel
  `cp311-abi3-win_amd64`, unpacked to a private folder on `PYTHONPATH` (never installed into the shared venvs).
- **Branch:** `v2/25-baseline` = the pin plus one test fix (3ee7934, below). No add-on code changed.
- **Machine:** Windows 10, Intel i5-10600KF (6 cores, 12 threads), 16 GB. Up to 9 other agents ran their own
  Blender suites at the same time, so the CPU sat at 100% for most of the runs: timing checks were rerun alone.
- **Date:** 2026-12-01.

## What was run

| Run | Where | Result |
|---|---|---|
| Full suites (177 files) | bpy 4.2.23, 5.0.1, 5.1.2, 5.2.2, 5.3.0 side by side (`tests/run_tests.py`; recovery_faults and t1_prop on their own, below) | every file passes on all five except the known and timing ones below |
| `test_bl_recovery_faults` | each bpy alone, in turn | 14/14 on all five |
| `test_bl_t1_prop` (property test) | three runs on each bpy | 15/15 runs pass |
| Full suites in the real binaries, in the background | Blender 5.0.1, 5.1.2, 5.2.3 (`blender -b --factory-startup --python-use-system-env`) | every file passes except the ones a real binary can't run, below |
| #15 harness (Record everything with the bundled add-ons) | bpy 4.2.23, 5.0.1, 5.1.2, 5.2.2, 5.3.0 (`tests/addon_harness.py`) | 66/66 runs pass: 14 bundled add-ons (Copy Global Transform only ships with 4.2), 0 problems |
| Window scenarios, rounds A B C D F H (`tests_ui/rounds.py --rounds ABCDFH`) | real windows of 5.0.1, 5.1.2, 5.2.3 (the zip with its committed wheels) | 103/117 runs pass on the shared machine; after the reruns, the failures left are D225, D226, D227 and Round F's beta 1 zip |
| Window scenarios outside the rounds: topo_pack, adapters, tier1, crash, crash_topo | 5.0.1, 5.1.2, 5.2.3 | 15/15 pass |
| Benchmarks | bpy 5.3.0 | below |

Not run: the UI gate under xvfb (no Linux here), and third-party add-ons in the #15 harness (each needs the owner's
approval first; the bundled ones all ran). So #25 stays open for those.

## Fixed on the way

- `test_bl_format5_damage` compared a loaded step's bytes; the packer recompresses a loaded step once Blender is
  idle for 5 s (608 to 562 bytes on a loaded PC), so the test failed when the run was slow. It now compares the
  step's data (`same_step`). Passes on 4.2, 5.0, 5.1, 5.2 and 5.3 (3ee7934).

## Failures that are not regressions

| File or run | Where | Why |
|---|---|---|
| `test_bl_metadata` (2 checks; 1 in real binaries) | everywhere | known |
| `test_bl_t1_migrate`, Round F "b1 opens and saves new files" | everywhere | known: `.tmp/old/b1.zip` (the beta 1 release zip) is not on this PC |
| bpy 5.0 exit code 3221225477 | every 5.0 file | known: bpy 5.0 crashes at exit; judged by its output, every check passed |
| `test_bench_suite` (`saveload_bench_runs_without_proc`) | real binaries | it starts `sys.executable`, which in a real binary is Blender's Python without bpy |
| `test_bl_camrig_render_proof` (`test_grease_pencil`) | real binaries | its child Blender is started without `--python-use-system-env`, so the engine isn't found there (with the add-on installed it is) |
| hypothesis, lz4, zstandard missing (23 files) | real binaries, first run | test-only packages Blender's Python doesn't have; copied from the venvs into a private folder on `PYTHONPATH`, every one of those files then passed |

### Timing checks (rerun alone)

With the CPU at 100% from the other agents' suites, these failed their time limits in the shared runs and passed when run
alone (one process at a time), so they are load, not regressions:

| Check | Alone, result |
|---|---|
| `test_bl_t1_perf` | bpy 4.2.23 (557 s), 5.1.2 (523 s), 5.2.2 (655 s), 5.3.0 (853 s): 3/3; real Blender 5.1.2 (696 s) and 5.2.3 (985 s): 3/3 |
| `test_bl_tier1` | bpy 4.2, 5.0 (checks 11/11; the exit code is the known 5.0 crash), 5.1: pass |
| `test_core_hash` | bpy 5.0, 5.1 (twice): pass |
| `test_core_format5_engine` | bpy 5.2: 9/9 |
| `round_c` 10k-1000 | real 5.2.3 (1068 s): 6/6 |
| `round_b` sidebar redraw under 60 ms (Round B, size_10k and size_1m) | **still fails alone** on 5.0.1 and 5.2.3: the whole sidebar redraw in Sculpt mode takes 65 to 139 ms (5.2.3: 65 and 91 ms; 5.0.1: 89 and 139 ms), where Hindsight's own draw takes 2 to 6 ms. Object mode passes. Blender's own sidebar panels are most of that cost; kept as the number to watch, not as a Hindsight defect. |

## Found, not fixed yet (logged in DEFECTS.md)

- **D225** (Round A `lifecycle`, 5.0.1, 5.1.2, 5.2.3; S4): uninstalling through Blender's own operator on Windows
  prints `Failed to remove: ... hindsight_native.pyd ... PermissionError` because the engine is loaded in that
  process and Windows can't delete a loaded DLL; "console clean through the whole lifecycle" fails. The other 15
  checks pass (nothing of Hindsight is left in Python). New with the Rust engine (V1 had no compiled module).
  Owner to decide: accept it as Blender's (and check the file is gone at the next start) or keep the check strict.
- **D226** (Round D `round_d`, 5.0.1, 5.1.2, 5.2.3; S3, test): its V1 history folder step reads
  `hindsight_data_bin` from the history text, which format 5 saves no longer write (KeyError), so the window
  checks of a V1 history folder (missing, damaged, moved) stop there. The 35 checks before it pass; headless,
  `test_bl_v1_move_in`, `test_bl_persistence` and `test_bl_older_builds` cover V1 folders.
- **D227** (Round H `image_paint`, 5.0.1 and 5.1.2, twice; S3, test): the stroke on an image no object uses
  doesn't paint in the Image Editor there, so "an image of no object isn't recorded" can't be shown (the
  history stays at 2 steps, as it should). Passes on 5.2.3.

Since (v2/fix-d225-227): D226 and D227 were the tests' and are fixed; D225 is Blender's (B4, reproduced without
Hindsight), and Round A now checks at the next start that what Blender couldn't delete is gone.

## Benchmarks

All on bpy 5.3.0, engine 0.25.0, with the PC shared (CPU 88 to 93% busy in the memory runs), so read them with the
noise band. Raw files: `bench/results/d56babe.json` (suite), `ab_d56babe_AA.json/.md` (A/A, 5 rounds),
`held_once_mem_f5_d56babe.json`.

**Noise band (A/A: `ab.py --a . --b .`, 5 rounds, 62 scenarios).** The same code against itself moved the ratio of
medians between 0.80 and 1.13 (10th to 90th percentile 0.92 to 1.07; typical deviation 3.6%) and the ratio of minimums
between 0.68 and 1.31 (0.87 to 1.12; typical 6.3%). An optimisation round counts as a change only past about
+/-8% on the median over 5 rounds, and only when the spread beside it is smaller. Per-scenario spreads are 5 to 100%
on this machine under load.

**Suite (`bench/suite.py --label d56babe`, min / median, ms).**

| Group | Scenario | min | median |
|---|---|---|---|
| commit | commit_100k / commit_1m | 1.59 / 9.48 | 2.04 / 11.96 |
| jumps (100k) | jump_1 / 30 / 300 / 3000 forward | 0.034 / 1.29 / 10.5 / 116 | 0.035 / 1.40 / 11.6 / 129 |
| jumps (1m) | jump_1 / 30 / 300 / 3000 forward | 0.14 / 8.5 / 69.5 / 761 | 0.22 / 9.0 / 92.6 / 786 |
| drag | drag_5000 forward 100k / 1m | 200 / 1557 | 218 / 1579 |
| saveload | save / open embed, 100k, 1000 steps | 1500 / 5137 | 1503 / 5183 |
| saveload | save / open embed, 100k, 6000 steps | 1483 / 5664 | 1668 / 5847 |
| edit mode | edit_step 100k / 300k | 75 / 229 | 78 / 255 |
| step JSON | write / read / header (corpus) | 24.5 / 15.5 / 39.7 | 27.4 / 17.5 / 42.9 |
| draw | panel redraw, 1 object / 50 objects | 0.18 / 0.12 | 0.21 / 0.16 |
| movie | add-on cost per frame, 100k | 0.77 | 0.91 |
| add-on | import / register cold / register warm | 155 / 60 / 3.3 | 169 / 67 / 3.9 |
| idle | depsgraph handler, 1 / 50 objects | 14.2 / 13.3 | 15.3 / 14.0 |

The four `save_folder_*` / `open_folder_*` scenarios report "not available: no result reported" (the folder
scenarios do not run on this build); they are not part of the baseline.

**Memory (`held_once_mem_f5.py --a . --b .`, 100,000 objects, 6000 steps, 5 rounds, MB working set / private).**
Open: 270 / 603. Save peak: 348 / 691. After save: 270 / 603. Before open: 183 / 516. A and B are the same code here,
so the difference between them is the noise: 0 to 1 MB. The range across rounds of the save peak is 339 to 351 MB.

**Size of a saved history (`bench/bench_size.py`, kept out of this commit; it is from v2/175).**

| Scenario | Steps | Total bytes | Bytes per step | Save | Load |
|---|---|---|---|---|---|
| corpus_beta1_format1 | 13 | 35,092 | 2,699 | 3.9 ms | 0.3 ms |
| corpus_beta2wip_format2 | 13 | 36,317 | 2,793 | 0.2 ms | 0.2 ms |
| corpus_beta2wip_format3 | 13 | 32,977 | 2,536 | 0.2 ms | 0.4 ms |
| corpus_both | 8 | 61,376 | 7,672 | 0.3 ms | 0.3 ms |
| corpus_beta3_both | 3 | 3,540 | 1,180 | 0.2 ms | 0.2 ms |
| big_format5 | 6,000 | 8,161,718 | 1,360 | 4.3 ms | 129.0 ms |
| sculpt_100k | 99 | 2,163,309 | 21,851 | 136.1 ms | 1.5 ms |
| sculpt_remesh | 100 | 3,821,081 | 38,210 | 278.1 ms | 1.6 ms |
| sculpt_500k | 99 | 8,511,054 | 85,970 | 289.8 ms | 4.2 ms |
| timelapse | 10,000 | 13,223,705 | 1,322 | 151.1 ms | 127.9 ms |
| modelling | 300 | 12,629,571 | 42,098 | 509.9 ms | 5.9 ms |
| objects | 1,866 | 755,369 | 404 | 105.4 ms | 73.1 ms |
| hair | 120 | 50,731,542 | 422,762 | 18639.2 ms | 11.6 ms |
| multires | 24 | 81,134,009 | 3,380,583 | 952.2 ms | 13.1 ms |

Biggest per-step costs: hair (423 KB a step, save 18.6 s for 120 steps) and multires (3.4 MB a step).

## Reproducing

The scripts that ran this were small shell scripts on the PC it ran on; in short:

```
PYTHONPATH=<engine 0.25.0> <venv>/Scripts/python.exe tests/run_tests.py --skip recovery_faults --skip t1_prop
PYTHONPATH=<engine 0.25.0> <venv>/Scripts/python.exe tests/test_bl_recovery_faults.py      # alone
PYTHONPATH=<engine 0.25.0> <venv>/Scripts/python.exe tests/test_bl_t1_prop.py              # three times
PYTHONPATH=<engine 0.25.0>;<test packages> python tests/run_tests.py --blender <dir>/<version>/blender.cmd
    # blender.cmd: @"<blender.exe>" --python-use-system-env %*
python tests/addon_harness.py --blender <venv python> ... --out harness.jsonl
python tests_ui/hs_ui.py build && python tests_ui/hs_ui.py models
python tests_ui/rounds.py --pass 25 --blender all --rounds ABCDFH
```
