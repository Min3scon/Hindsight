# Rust moves (#24): the plan

Owner, 2026-11-22: everything in Hindsight that does not need Blender's Python API is rewritten in Rust, after the
build tickets and before add-on testing (#15) and all optimisation. This plan splits that into moves, one sub-issue
and one pull request each. It builds on `dev/RUST_DESIGN.md` (modules, ownership, GIL rules, errors, memory
accounting) and replaces two of its conclusions: "What should not move" (the values in `Step.extra` and
`DataChange`) and "M3 revisited" (History kept in Python because a native one did not pay). The owner has since
named the history and its store, so they move, measured.

## Where it starts (`v2/11-format5`, engine 0.14.0, API 13)

Already in the engine: the delta work (diff, apply, pack, unpack, runs of steps), the codecs, the step container
(formats 1 to 4, recompress), crc32, the mesh fingerprint hasher, the data recorder's strict `same_values` (R070),
one Morph History dab (R083), Movie Mode `extents_into` (R085), and format 5's index part, step parts and
`part_salvage`. `codec.py` and `crc.py` are facades; `delta.py` and `step.py` are too, apart from the rows below. The
engine is required: no Python path ships, `native.py` raises `EngineMissing`, six abi3 wheels are in the manifest.

Still Python, and needing no Blender API:

| Where | Lines | What |
|---|---|---|
| `core/persist.py` | 1,013 | registry document, formats 1 to 4 reading and the format 4 writer, history folder reading, format 5 save and open, journal replay |
| `core/framing.py` | 613 | Movie Mode framing, besides `extents_into` |
| `core/store.py` | 403 | packer thread, tiers, caps |
| `core/history.py` | 374 | `MeshState`, `History` (cursor, goto) |
| `core/types.py` | 330 | `Step`, `ChannelDelta`, `Snapshot`, `DataChange`, `Slice`, `Entry`, keys (`Settings` stays) |
| `core/journal.py` | 273 | crash journal framing, atomic writes |
| `core/globaltl.py` | 222 | global timeline, jump planning |
| `core/registry.py`, `morph.py`, `topopack.py` | 193 | registry, morph targets, topology packing |
| `core/step.py` | part | the JSON of `extra` and the records (`_dumps`, `_enc_value`, `_dec_value`, `records_to_bytes`, `records_from_bytes`, `_extra`, the header dict of `read_header`), building the `Step` in `step_from_bytes`, `same_step` |
| `core/delta.py` | part | `as_xor`, `same_change` (undo matching) |
| `bl/datarec.py` | part | comparing recorded values (`_same_values`, `_diff`, `_data_diff`) |
| `bl/runtime.py` | part | undo matching, the kept global groups |
| `bl/scrubber.py` | part | the slider's layout, shapes and hit test |
| `bl/persistence.py` | part | the journal writer thread |
| `bl/multires.py`, `bl/morph.py`, `bl/camrig.py` | part | block hashing, morph targets, the matrix math of `_bone_scale` |

`DECISIONS.md` (the Ponytail audit) parks about 60 lines of dead code in `delta.py`, `step.py` and `types.py` until
the Rust work on those files: the move that turns each file into a facade deletes its dead code. The importer is
gone (#72), so nothing of it moves.

## Why the building waits for the owner's merge

The core files are nearly the same on every open branch, but #10 and #23 (#105, #117) and #107 (#108) change
`persist.py` and `registry.py` (#23 also `framing.py`), and the Blender layer differs a lot (#13, #23 and #110 add 584, 1,162 and 738
lines under `hindsight/`). A move built before the merge would port Python that the merge then changes, and its
oracle would be the wrong code: written twice, which the owner's rule forbids. An integration branch that merges
the whole stack would be the owner's merge in all but name. So the first move (#129) is blocked by the owner
merging the stack, in the order of the pull requests (on #24).

## Rules for every move

1. **The oracle.** The Python that moves goes to `tests/reference/` (by `git mv`, unchanged but for its imports);
   the module under `hindsight/` keeps its public names and signatures and holds no algorithm. A reference imports
   the reference copy of a moved module, never its facade, so nothing is checked against itself: the move that
   turns a module into a facade switches every reference importing it to the copy, in the same PR. 24.3 (#148) switched
   the references of `core/types.py`, `step.py`, `topopack.py`, `codec.py` and `crc.py` (`tests/reference/step.py`,
   `delta.py`, `types.py`, `framing_extents.py`, `topopack.py`, and `v1_persist.py`'s `Entry`, `step_from_bytes` and
   `SETTINGS`); 24.4 (#132) those of `core/history.py` (`v1_persist.py:224`, `:455`, `framing_extents.py:10`); 24.5a (#154) and 24.5b (#155) none (no reference imports `core/store.py`;
   its Packer is `tests/reference/store.py`'s since 24.5b); 24.6 (#134) `v1_persist.py`'s `registry.Registry` (`:225`); 24.7 (#135) none (`tests/reference/format5.py` imports the reference registry, history, types and format 1 to 4 reader); 24.8 (#136) none (`tests/reference/replay.py` imports the reference history, step, types and format 1 to 4 reader), and `persist` joins `FACADES`, `format4_writer.py`'s read of `persist.WRITER` (a name, no code) allowed by name; 24.9 (#137) none (no reference imported `core/globaltl.py`; `tests/reference/globaltl.py` holds it and `bl/runtime.py`'s kept groups), and `globaltl` joins `FACADES`; 24.10 (#138) `framing_extents.py`'s `framing` (`:9`), and `framing` and `morph` join `FACADES`; 24.11 (#139) and 24.12 (#140) none (their code left `bl/` modules and `core/delta.py`, a facade since 24.3); 24.14 (#168) none (no reference imported `bl/adapters/snapdigest.py`), and `bl.adapters.snapdigest` joins `FACADES`; 24.15 (#169) none (`tests/reference/value_walks.py` holds the five), and its five functions join `FACADE_NAMES`, single facades in modules that are not. `tests/test_core_reference.py`
   fails if a reference imports a facade (its `FACADES`, which each move adds to) and keeps failing if anything under `hindsight/` imports a reference module.
2. **Equivalence, test first.** Before the engine code: property tests (hypothesis), the corpus of real files from
   formats 1 to 5 (#129) and hostile input (cut short, flipped bytes, huge lengths, wrong types) compare engine and
   reference bit for bit: results, bytes written, exception class and message. Hostile input never crashes the
   engine or allocates past the bounds in `dev/RUST_DESIGN.md` ("Memory accounting"). One exception: where the
   reference's NaN bits are not a function of its input, a NaN is compared as NaN (`equiv.nan_as_nan`); CPython 3.13's
   `x * y` of two NaNs keeps one's bits until it specialises the line and the other's after (#138's framing).
3. **Measured, as `OPTIMISATION_LOG.md` says.** The scenarios a move touches (named in its sub-issue) are run before
   and after with `bench/ab.py` (alternating processes, at least 3 rounds, usually 5), conditions stated: sizes,
   Blender version, machine. Target: none slower or bigger beyond the A/B's noise, held memory not higher. Each ratio
   is quoted with the spread `ab.py` printed next to it. A move is not a round (it is not aimed at speed); its
   numbers go in its PR and the table below. A move slower beyond noise that profiling within the move can't fix
   goes to the owner with its numbers on its sub-issue, never merged slower silently. Losses within noise can add
   up (`commit` is a target of five moves, `jumps` of three), so 24.13 runs one `bench/ab.py` of 24.1's commit
   against the last one, with the same target and the same rule (owner point 4). No number is ever invented.
4. **One engine version per move.** API and the crate's minor version up by one, the line in `native.py` that
   says what the API added, six wheels rebuilt. The exceptions, both #144's merge: 24.6 to 24.12 (#134 to #140) were
   built and measured on 0.22.0 with no bump of their own and ship as a single engine bump, 0.23.0 and API 22 (part
   B2), one `native.py` line under API 22 naming what each move added; 24.14 (#168), 24.15 (#169), #141's two fixes
   (R090, R091) and the review's engine fixes were built and measured on 0.23.0 and ship as one more, 0.24.0 and
   API 23 (part C2), the API 23 lines naming what each added or dropped. Engine fixes that add or drop no name
   (D223's Multires digest, the non-finite check before an SVD: merge D) ship as a patch, 0.24.1 with API 23, as
   0.5.1 did. #141's last two points (`multires_stops`, R092's `scrub_fields`) were built on 0.24.1 and ship as one
   bump, 0.25.0 with API 24 (merge E). Decision 3 (#283, never drop history: `enforce_caps` and `CapsMemo` dropped,
   `enforce` only packs and reports) is 0.26.0 with API 25; its six wheels are built at the stage-2 merge.
   The split (#203) and the smaller history files (#175: step encoding 5, index format 6) change no name of the
   module and ship in the same bump.
   R116 (quick zstd at level 9, the test switch `_quick_level`) and R118 (the packer's `QUIET_MAX_STEPS`), built as
   patch 0.25.1 on their own branch, and #215's exact subnormals ship in it too: 0.25.1 was never released.
5. **As every ticket.** GIL and error rules of `dev/RUST_DESIGN.md`; full suites on Blender 4.2, 5.0, 5.1, 5.2 and
   5.3 before pushing; commit subjects end with `[skip ci]`; a draft PR into `claude/lucid-brahmagupta-9gsdsn`.
   A sub-issue that turns out bigger than one helper's context is split again before work starts.

## The moves

| Move | Sub-issue | What moves | Blocked by | Measured by | Before (24.1: min, A/A spread) |
|---|---|---|---|---|---|
| 24.1 | #129 | nothing: baseline numbers and the commit they were measured at, the corpus, the equivalence helper, four references renamed | the stack merged | full `bench/suite.py`, `held_once_mem_f5.py` | this: `bench/results/baseline_8dbb008.md` |
| 24.2 | #130, split: 24.2a #152, 24.2b #153 | `core/journal.py` with a test-only fault hook (a), the journal writer thread (b, blocked by a) | #129, #131 | `commit`, `oneoff/open_journal_ab.py` | `commit_100k` 0.6423 ms (38%) |
| 24.3 | #131, split: 24.3a #146, 24.3b #147, 24.3c #148 | `core/types.py` (not `Settings`), `core/topopack.py`, the step data's JSON and `same_step` in `core/step.py`; in three parts, each blocked by the one before: the JSON (a), the engine classes with `step_from_bytes` and `same_step` (b), `topopack.py`, the hand-off, the dead code and the references switch (c) | #129 | `commit`, `jumps`, `editmode`, held memory | `commit_100k` 0.6423 ms (38%); `jump_3000_back_100k` 56.98 ms (18%); `edit_step_100k` 40.98 ms (11%); held after open 270.8 MB, save peak 348.3 MB (working set) |
| 24.4 | #132 | `core/history.py` | #131 | `jumps`, `commit` | `jump_3000_back_100k` 56.98 ms (18%); `commit_100k` 0.6423 ms (38%) |
| 24.5 | #133, split: 24.5a #154, 24.5b #155 | `core/store.py`: the caps, the tiers and the caps memo (a), the packer as a Rust thread (b, blocked by a) | #132 | `commit` (a); `commit`, `idle`, `packer_bench.py` (b) | `commit_100k` 0.6423 ms (38%); `idle_60s_50obj` 13.01 ms (26%) |
| 24.6 | #134 | `core/registry.py`, formats 1 to 4 and the history folder in `persist.py`; the format 4 writer to `tests/reference/` | #132 | `saveload` (open), `oneoff/regload_ab.py` | `open_embed_100k_6000` 3079 ms (34%) |
| 24.7 | #135 | format 5 in `persist.py` | #134 | `saveload`, `oneoff/embed_ab.py`, `held_once_mem_f5.py` | `save_embed_100k_6000` 952.1 ms (18%); `open_embed_100k_6000` 3079 ms (34%); held after open 270.8 MB, save peak 348.3 MB (working set) |
| 24.8 | #136 | journal replay in `persist.py` | #130, #135 | `oneoff/replay_ab.py`, `open_journal_ab.py` | its one-offs only, run by the move |
| 24.9 | #137 | `core/globaltl.py`, the kept groups in `bl/runtime.py` | #132 | `draw`, `jumps`, `oneoff/groups_ab.py` | `redraw_viewport_50obj_global` 0.0906 ms (15%); `jump_3000_back_100k` 56.98 ms (18%) |
| 24.10 | #138 | `core/framing.py`, `core/morph.py`, math in `bl/morph.py`, the matrix math of `_bone_scale` in `bl/camrig.py` | #132 | `movie`, `oneoff/frame_walk.py`, `morph_*.py` | `movie_addon_ms_per_frame_100k` 0.4932 ms (11%) |
| 24.11 | #139 | comparisons in `bl/datarec.py` (not `_jump_matches`) | #131 | `datarec`, `oneoff/same_values_ab.py` | `dr_finish_move_500` 61.29 ms (14%); `dr_on_update_500` 0.1796 ms (15%) |
| 24.12 | #140 | undo matching (`bl/runtime.py`, `same_change` and `as_xor` in `core/delta.py`), slider shapes (`bl/scrubber.py`), `bl/multires.py` blocks | #132 | `commit`, `editmode`, `draw` | `commit_100k` 0.6423 ms (38%); `edit_step_100k` 40.98 ms (11%); `redraw_viewport_50obj_object` 0.0492 ms (7%) |
| 24.14 | #168 | `bl/adapters/snapdigest.py`, the .blend snapshot digest (found by 24.13's scan) | #140 | `datarec`, a one-off of `_dna_digest` over real snapshots | to be measured by the move |
| 24.15 | #169 | `same` and `_without_animated` (`bl/adapters/core.py`), `_mark_animated` (`bl/adapters/idprops.py`), `split_keys` (`bl/datarec.py`), `_since_save` (`bl/persistence.py`) (found by 24.13's scan) | #139, #140 | `datarec`, `jumps`, `saveload` | to be measured by the move |
| 24.13 | #141 | nothing: the list below made final, the engine required everywhere | #130 to #140, #168, #169 | every scenario, one `bench/ab.py` of 24.1's commit against 24.13's | all of `bench/results/baseline_8dbb008.md` |

**Measured.** 24.3a (#146; `bench/ab.py`, 5 alternating rounds, run twice, 5.3.0 module, this Windows PC, 62332d0 against 4ae6ef2): `commit_100k` 0.6335 ms, median ratio 0.95 (spread 13% / 3%; again 1.02, 4% / 17%); `jump_3000_back_100k` 56.9 ms, 0.99 (3% / 4%; again 0.99, 1% / 16%); every `commit` and `jumps` median ratio 0.95 to 1.02, inside the A/A band; the JSON over the corpus's steps 0.52 (writing), 0.43 (reading) and 0.68 (`read_header`) of before (`OPTIMISATION_LOG.md`, "Rust moves"). 24.3b (#147; the same conditions, 50d5098 (0.15.0) against 1ad083d (0.16.0)): `commit_100k` 0.6479 ms, 1.02, 1.02 (spread 7% / 7%; again 1.02, 1.00); `jump_3000_back_100k` 57.62 ms, 1.02, 1.02 (7% / 7%; again 1.01, 1.02); `edit_step_100k` 39.46 ms, 1.01, 1.00 (again 1.00, 0.95); all 26 of `commit`, `jumps` and `editmode` best times 1.00 to 1.02 (again 0.96 to 1.04), medians 0.97 to 1.05 (0.93 to 1.04), inside the A/A band; `held_once_mem_f5.py` after open 605.5 and 605.0 MB against 604.5 and 604.8 MB, save peak 693.4 and 692.1 MB against 692.2 and 693.3 MB: none slower or bigger beyond noise. 24.3c (#148; the same conditions, 294345b (0.16.0) against 3349156 (0.17.0)): `commit_100k` 0.7032 ms, 1.01, 1.00 (24% / 16%; again 1.03, 0.96); `jump_3000_back_100k` 60.6 ms, 0.99, 0.96 (34% / 9%; again 1.03, 0.99); `edit_step_300k` 119.1 ms, 0.98, 1.10 (9% / 27%; again 1.04, 1.08; a third run of `editmode` 0.98, 1.01); all 26 of `commit`, `jumps` and `editmode` best times 0.96 to 1.03 (again 0.87 to 1.04; third run 0.98 to 1.05), medians 0.88 to 1.10 (0.84 to 1.27), above the band only `edit_step_300k` (gone in the third run) and `goto_bl_1_100k` 1.27 once (spread 151% / 63%, best time 1.01); `held_once_mem_f5.py` after open 604.6 and 605.4 MB against 604.7 and 604.9 MB, save peak 693.0 and 693.9 MB against 691.8 and 693.7 MB: none slower or bigger beyond noise. 24.2a (#152; the same conditions, b98173e (0.17.0) against 04e811a (0.18.0)): `commit_100k` 0.6369 ms, best and median ratio 0.98, 0.98 (spread 17% / 4%; again 0.97, 0.95, 20% / 4%); all four of `commit` 0.91 to 1.00 (medians 0.92 to 0.99); `oneoff/open_journal_ab.py` (3,000 strokes, 5 alternating rounds, run twice) 265.2 ms, 0.96, 0.99 (13% / 11%; again 0.97, 0.97, 10% / 3%): none slower. 24.2b (#153; the same conditions, 4f4e44d (0.18.0) against 0696991 (0.19.0)): `commit_100k` 0.6281 ms, 0.99, 0.96 (59% / 5%; again 0.99, 0.98, 7% / 6%); `commit_1m` 3.841 ms, 0.96, 1.01 (34% / 6%; again 0.99, 1.00, 3% / 13%); all four of `commit` best times 0.96 to 1.02 (0.98 to 0.99), medians 0.96 to 1.07 (0.98 to 1.00), above the band only `goto_bl_1_100k` 1.07 once (35% / 8%; again 0.99); `open_journal_ab.py` 313.9 ms, 1.00, 1.02 (11% / 11%; again 0.99, 0.98, 15% / 5%): none slower beyond noise. 24.4 (#132; the same conditions, abb16a2 (0.19.0) against 3b2894a (0.20.0)): `jump_3000_back_100k` 58.37 ms, 1.01, 0.99 (2% / 4%; again 1.00, 1.00); `commit_100k` 0.6392 ms, 1.01, 1.02 (again 1.01, 1.02); every `commit` and `jumps` best time 0.98 to 1.04, but `jump_1_fwd_100k` and `jump_1_back_100k` 1.10 in both runs (26.3 to 28.9 us): slower beyond noise, for the owner on #132 (accepted provisionally by the orchestrator under the keep-working instruction). 24.5a (#154; the same conditions, 8336140 (0.20.0) against e64ba92 (0.21.0)): `commit_100k` 0.6572 ms, 1.01, 1.07 (spread 23% / 83%; again 1.03, 1.04); `commit_1m` 4.205 ms, 1.02, 0.98 (again 1.05, 0.98); all four of `commit` best times 0.97 to 1.05, medians 0.94 to 1.04 but `commit_100k`'s 1.07 once; `enforce` alone 167 us against 169 us: none slower beyond noise. 24.5b (#155; the same conditions, f71be99 (0.21.0) against 300a647 (0.22.0)): `commit_100k` 0.6185 ms, 0.96, 1.07 (spread 39% / 64%; again 1.01, 1.01); `commit_1m` 3.755 ms, 0.97, 0.95 (again 1.00, 1.01); `idle_60s_1obj` 1.02, 1.02 (again 0.99, 1.01) and `idle_60s_50obj` 1.01, 1.01 (again 1.02, 1.03); `packer_bench.py` (1,000 steps of 100k, 3 alternating rounds) the same in all three rounds (idle 19 recompressed against 18, the one more a step only the Python worker's local variable kept alive); `oneoff/packer_level_ab.py` every step recompressed to the same bytes; `held_once_mem_f5.py` (f71be99 against 97e4590) after open 603.5 and 603.6 MB against 605.2 and 604.8 MB, save peak 697.1 MB against 693.4 and 694.2 MB (678 to 698 MB over the rounds): none slower or bigger beyond noise. 24.6 (#134; the same conditions, ee6f61c (0.22.0) against b8eca73 (its own 0.22.0 build), the full suites alongside): `open_embed_100k_6000` 5789 ms, 1.01, 1.05 (spread 7% / 12%; again 1.04, 1.07); `open_embed_100k_1000` 1.02, 1.03 (again 1.01, 0.99); `oneoff/regload_ab.py` (6,000 steps of 100k) 0.76, 0.81 from the file and 0.68, 0.76 from bytes (again 0.77, 0.79 and 0.76, 0.78). The open's medians 1.05 to 1.07 in four runs come from tracemalloc, which the bench's open runs under (profiled without it: 730 to 757 ms against 745 to 836 ms): for the owner on #134. 24.7 (#135; the same conditions, 30bbdda against 13f61ce (each its own 0.22.0 build, the same but for persist5.rs), the full suites alongside): `save_embed_100k_6000` 1739 ms, 0.97, 0.96 (spread 22% / 26%; again 1.05, 0.96); `open_embed_100k_6000` 6419 ms, 1.06, 0.98 (10% / 16%; again 1.06, 1.09, 39% / 15%); the 1,000-step save and open 0.84 to 1.02; `oneoff/embed_ab.py` (a Windows copy, times only, three runs) save medians 1.38, 0.96, 1.04 and open 1.26, 1.00, 1.02 inside spreads of 25% to 83%; core only (no tracemalloc) open 0.42 to 0.81 and save 0.32 to 0.50 of before; `held_once_mem_f5.py` after open 268.4 MB against 268.4 MB, save peak 343.0 MB against 340.9 MB (A 330.5 to 342.2, B 320.8 to 344.2): none slower or bigger beyond noise. 24.8 (#136; this PC, the 5.3.0 module, df5e117 against 6c92d6c (each its own 0.22.0 build, the same but for replay.rs), 5 alternating rounds run twice, the full suites alongside): `oneoff/replay_ab.py` (a Windows copy, 3,000 strokes at 100k) 609.1 ms, 0.92, 0.99 (spread 8% / 21%; again 0.96, 1.04, 19% / 40%); `open_journal_ab.py` 585.3 ms, 0.98, 1.00 (40% / 41%; again 1.02, 0.98); core only (`oneoff/replay_core_ab.py`, 3,000 steps) 0.82, 0.96 and a join's rewrite 0.89, 0.85 (again 0.92, 0.89 and 0.88, 0.88): none slower beyond noise. 24.9 (#137; this PC, the 5.3.0 module, ee6f61c (0.22.0) against 2a87265 (its engine built locally, no version bump), `bench/ab.py` `draw` and `jumps` run twice, the PC under heavy load): `redraw_viewport_50obj_global` 0.1523 ms, 0.72, 0.92 (spread 14% / 18%; again 1.03, 1.01); `jump_3000_back_100k` 80.11 ms, 0.96, 1.00 (14% / 12%; again 0.89, 0.95); all 33 of `draw` and `jumps` medians 0.90 to 1.06 but `jump_3000_back_1m` 1.16 once (47% / 59%; again 0.96), again 0.85 to 1.09; `oneoff/groups_ab.py` (`global_groups` over 20 histories, 5 alternating rounds, run twice) 10k 14.0 ms, 0.77, 0.82 (13% / 29%; again 0.86, 0.86) and 100k 233.8 ms, 0.80, 0.72 (14% / 23%; again 0.69, 0.76): none slower beyond noise. 24.10 (#138; the same conditions, ee6f61c against 16b7382, `bench/ab.py` `movie`, 3 alternating rounds, run twice): `movie_addon_ms_per_frame_100k` 0.6103 ms, 1.01, 0.99 (9% / 7%; again 0.95, 0.89, 27% / 19%); `movie_frame_set_ms_per_frame_100k` 6.641 ms, 1.03, 1.00 (10% / 8%; again 0.97, 0.95); `oneoff/frame_walk.py` 48.6 ms against 49.4 ms (0.98, the same extents); `oneoff/morph_begin.py` the later begins 0.95, `oneoff/morph_dab.py` 0.92 to 1.11: inside the noise, as the move's target says (the engine calls the same numpy operations in the same order, which keeps the results bit for bit). 24.11 (#139; the same conditions, ee6f61c (0.22.0 as committed) against 59b0499 (the same version built locally), `bench/ab.py --only datarec` run twice): `dr_finish_move_500` 105.0 ms, 0.99, 1.04 (5% / 12%; again 0.99, 1.07); `dr_on_update_500` 0.2404 ms, 0.94, 1.02 (31% / 38%; again 0.97, 1.07); `dr_finish_nochange_500` 1.02, 1.05 (again 1.02, 0.97); `dr_prime_500` 1.04, 1.04 (again 1.08, 1.08), which runs none of the moved code (the build's A/A 1.03, 0.95); `oneoff/same_values_ab.py` 1.02, 1.03 (33% / 34%), after 59b0499 replaced a first version (308da0a) at 1.08, 1.10; the five functions alone (in one process) medians 0.68 to 0.96: none slower beyond noise. 24.12 (#140; the same conditions, 0bbb843 against 321d919, both engines built locally, each wheel given its own file name, `bench/ab.py` `commit`, `editmode` and `draw` run twice): all 13 of `draw` best times 0.91 to 1.09 and medians 0.94 to 1.08 (second run); `commit_1m` 9.578 ms, 1.19, 1.03 (105% / 185%; again 1.14, 0.52) and `edit_step_300k` 254.1 ms, 1.10, 1.05 (47% / 20%; again 1.07, 1.12) above 1.05 in both runs, where the move adds one `_apply_to_state` per step (0.8 us against 8 to 250 ms): the machine; in one process `layout` 0.69 and `pos_from_x` 1.78, `hit_test` 2.32 (0.96 to 2.22 us, 1.3 us more per mouse move over a viewport, in no group), a redraw's own share 0.25 us more against 70 to 300 us: none slower beyond noise in the scenarios. 24.14 (#168; the same conditions, 49a1291 (0.23.0 as committed) against 1b24003 (the same version built locally with `snapdigest.rs`), each wheel given its own file name): `oneoff/snapdigest_ab.py` (`_dna_digest` over 30 snapshots, 4.39 MB, 5 alternating rounds, run twice) 59.50 ms against 11.61 ms, 0.20, 0.19 (spread 22% / 9%; again 0.18, 0.18); `_dna_info` cold 0.19, 0.20 (again 0.20, 0.21); `bench/ab.py --only datarec` (3 rounds, run twice) best times 0.95 to 1.16, medians 1.00 to 1.09, `dr_finish_move_500` 1.07, 1.08 (again 0.95, 1.08), where none of the scenarios runs the moved code (counted: 0 snapshots, 0 digests): none slower beyond noise. 24.15 (#169; the same conditions, 49a1291 against the branch's own 0.23.0 build with `walks.rs`, each side its own engine on `PYTHONPATH`, `bench/ab.py` `datarec`, `jumps` and `saveload`, 3 rounds, run twice, `datarec` and `jumps` a third time, the full suites alongside): `dr_finish_move_500` 102.3 ms, 1.03, 0.97 (3% / 32%; again 1.04, 1.04; third 1.03, 1.00); `jump_3000_back_100k` 95.61 ms, 1.02, 1.03 (again 0.92, 0.95; third 1.10, 1.01); `open_embed_100k_6000` 0.97, 0.97 (again 0.96, 1.04); all 29 best times 0.86 to 1.25 and medians 0.85 to 1.31 over the runs, none above 1.05 in every run (the moved code barely runs in these groups: `_without_animated` 5 calls in all of `datarec`, none of the five in `jumps` or `saveload`); a global jump in `test_bl_t1_perf.py`'s medium scene (4 alternating processes per side, bpy 5.0) 0.95, B faster in each pair; the five alone (in one process) 0.04 to 1.00: none slower beyond noise. R090 (#141's redraw regression, v2/24-fix-redraw, `bench/ab.py --only redraw`, 49a1291 against the fix, run twice): `history.histories_key` builds `_scrub_key`'s tuple in one engine call; `redraw_viewport_50obj_global` 0.70, 0.68 (again 0.69, 0.69; 0.204 to 0.138 ms best); the four global redraws 0.62 to 0.97; against 24.1 (8dbb008) the global redraws are back (0.95 to 1.26 best, 0.98 to 1.14 median), the object-mode ones stay about 6 us (8%) over, spread over the engine calls of 24.4 to 24.12. R091 (#141's one-step jump, v2/24-fix-perf2, `bench/ab.py --only jump_1_,commit_100k`, 5 rounds, run twice): `History.goto` reads an exact History's, Entry's and MeshState's fields directly; `jump_1_fwd_100k` 0.89, 0.92 (again 0.90, 0.93; A/A 0.99 to 1.06) against 49a1291 and 0.92, 0.92 (again 0.95, 0.88) against 8dbb008; `jump_1_back_100k` 0.97, 0.93 (again 0.91, 0.89); the glue of a goto 4.23 to 4.34 us down to 2.47 to 2.53 us; `commit_100k` noise. Both measured on 0.23.0 with the fix's engine built locally; 0.24.0 ships them (rule 4). #141 owner point 7 (v2/24-multires-stops, D221's `_multires_stops` in the engine, quick `bench/ab.py` on bpy 5.3, 3 alternating rounds, fe0fded with 0.24.0 against the branch's own build): median `jump_100k_fwd` 0.85, `jump_100k_back` 0.87, `jump_1000_back` 0.81, `jump_1_fwd` 1.02 (noise). R092 to R094 (#141's object-mode redraws, v2/24-fix-objredraw): `history.scrub_fields` reads `scrub_info`'s cursor, step count and morph target in one engine call, `Registry.history_for` reads an exact dict by an exact str (0.45 to 0.20 us), `scrub_x_from_pos` and `scrub_morph_x` compute in f64 for exact numbers (0.53 to 0.25 to 0.39 us) (R092); a cached `scrub_info` reads the global setting once (5.5 to 5.05 us, R093) and skips the Movie Mode lock while global history is off (5.14 to 4.4 to 4.5 us; 24.1 5.1, R094); `bench/ab.py --only redraw`, 7 alternating rounds, run twice: the six object-mode redraws 0.97 to 0.99 and 0.97 to 1.01 best against 24.1 (8dbb008), 0.87 to 0.95 best both times against f42c6c9 (`redraw_viewport_50obj_object` 0.0551 to 0.0495 ms best); A/A 0.97 to 1.03 best, medians noise under this load (A/A 0.78 to 1.46). Both measured on 0.24.1 with the branch's engine built locally; 0.25.0 ships them (rule 4).

One helper works at a time, in this order: 24.1, 24.3, 24.2, then 24.4 to 24.13 by number (24.2 encodes steps the
engine holds, so it waits for 24.3: owner point 1). Before and after numbers per scenario are added here by each
move. A function the 24.13 scan finds with no owner becomes a new move, blocking 24.13, before 24.13 closes: it found
two, 24.14 (#168) and 24.15 (#169), built after 24.12 and before 24.13 closes. The
blockers are GitHub issue dependencies, repeated in each sub-issue's "Blocked by"; 24.1's (the owner's merge) is text
only.

## Owner points (provisional)

The review of #142 asked for design choices. These are the answers the moves follow until the owner says otherwise.

1. **Threads and the step's Python values (24.2, 24.3, 24.5).** Both helper threads encode steps: the journal
   writer runs the payload of `bl/runtime.py:210` (`step_to_bytes`, called at `bl/persistence.py:131`) and the
   packer calls `step_to_bytes` at `core/store.py:151`. That encoding includes Python JSON of `extra` and the
   records, and a Rust thread never touches a Python object (GIL rule 3). So the JSON moves into the engine in 24.3
   and runs on the main thread when a step is handed to a thread (the journal payload, `Packer.submit`); the
   threads get bytes and engine-owned arrays only. The bytes equal `_dumps` and `records_to_bytes` byte for byte,
   floats included. The runtime sets `extra` and the records before a step is pushed (`bl/runtime.py:993`,
   `bl/datarec.py:934`); a test checks that a step's bytes don't change after hand-off. This puts the JSON, not the
   delta encoding, back on the main thread that R079 took the whole record off. If `commit` then loses beyond
   noise, the fallback is a thread that takes the GIL for the JSON only, an exception to rule 3 for the owner.
2. **The journal's write faults (24.2).** Five tests reach into the Python journal: `os.fsync` patched in
   `tests/test_core_saveload_storage.py:75` and `:87` (EIO is reported, EINVAL tolerated), `j._fh` swapped for a
   failing file at `:129` and `:175` (ENOSPC inside a record keeps the records around it, a failed flush is cut
   back), `j._fh` closed at `tests/test_core_journal.py:739` (a crash). The engine gets a test-only fault hook,
   compiled in and off unless a test sets it: fail the nth write, flush or fsync with a given errno, or drop the
   file without a clean close. The five tests assert the same things through it, against the engine and the
   reference.
3. **The format 4 writer (24.6).** `registry_to_bytes`, `registry_parts` and `_hist_steps` (`core/persist.py:105`
   to `:174`) leave `hindsight/` for `tests/reference/format4_writer.py`, with its own copies of `_encode_raw`,
   `_hist_doc` and `_registry_doc` (they stay for format 5, 24.7). No engine writer: V2 writes only format 5
   (`dev/FORMAT5_V1.md`), and the writer's users are tests and benchmarks that make format 4 files
   (`tests/harness.py:200`, `tests/test_bl_audit.py:175`, `tests/test_core_saveload_storage.py:37`,
   `tests/fixtures/make_legacy_fixtures.py:141`, `bench/scenarios/oneoff/regload_ab.py:22`, `rawsave_ab.py`,
   `bench/mem_speed_core.py`), which import it from there.
4. **Losses that add up (24.1, 24.13).** 24.1 records the commit it measured. 24.13 runs `bench/ab.py --a <a
   checkout of that commit> --b <the last commit>` over every scenario of `bench/suite.py`, with a move's target
   (within noise, held memory not higher) and a move's rule: slower beyond noise goes to the owner with the numbers.

5. **CPython's messages (24.3a, 24.6; #144's review, point 6).** The engine keeps CPython's json and codec
   messages word for word, as #144 recommended: its fast path reads exact types only, and anything else and every
   error run the reference's Python with the stdlib json from inside the engine (24.3a: `native/src/stepjson.rs`),
   so the result and the exception are the reference's, per Python version (on 3.11 the engine call's own count
   against the recursion limit is given back for the fallback, so a `RecursionError` hits where it did). The cost is
   on the error path only: over the corpus's steps no stdlib json runs. If the owner lets the messages differ, the
   fallback can go and `tests/equiv.py` compares those functions' exceptions by class only.

6. **When the main thread takes the packer's results in (24.5b, #155).** The packer is a Rust thread that holds no
   Python object, so it can't set `entry.blob` itself as the Python worker did. Its results (a packed step's blob, a
   recompressed blob, an error) wait in the engine until the main thread takes them in: at every call into the
   packer (`submit`, `queue_recompress`, `pending`, `drain`, `stop`, `take_in`, and reading `packed`,
   `recompressed`, `errors` or `last_error`, which the enforce pass and the Memory panel do) and at Blender's tick
   (`runtime._maybe_pack` calls `take_in`, every 0.1 s when idle). A save drains first, as before, so it sees every
   step packed; a quit stops the packer, which packs what it was handed, then takes it in. The entries change as
   the worker changed them (`entry.step is step` checked, then the blob, `step = None`, the counters), only later:
   a packed step's raw one is held up to one tick longer. A step to recompress is handed over as its pinned blob one
   at a time, as soon as the user is idle, so the thread's own idle wait (IDLE_S, USER_IDLE_S, DUTY) is unchanged.
   The alternative, a GIL-holding callback from the thread, breaks GIL rule 3.

7. **Where glue ends (24.13, #141).** `tools/glue_scan.py` finds 133 functions under `hindsight/` that call neither
   Blender nor the engine. A function only computes, and so moves, when it walks data without Blender: a loop or
   recursion over values, keys, records or bytes (ten of them, 24.14 and 24.15). A one-line lookup, prefix test or
   formula (`codec_of`, `version_of`, `kind_of`, `owned_path`, `_movie_frames`), a single numpy or stdlib call
   (`clamp_weights`, `_same_extents`, marshal in `_pack_body`), and the add-on's own state (caches, the log, the guard,
   the slider's drag, the self-check's lines) stay: a call into the engine costs about as much as each of them, and
   the state is the add-on's, not Blender's or the history's. If the owner draws the line lower, the lines marked
   "owner point 7" in the glue list are the next move.

## What stays in Python

Final (#141). Each module stays because it needs Blender's Python API, or is glue that only calls Blender or the
engine. `tests/test_tools_glue_scan.py` fails if a module under `hindsight/` is missing here or one named here is gone.

- `hindsight/__init__.py`, `bl/__init__.py`, `bl/reg.py`, `bl/ops_core.py`, `bl/ui_panel.py`, `bl/ui_menu.py`,
  `bl/header.py`, `bl/props.py`, `bl/slider_prop.py`, `bl/prefs.py`, `bl/notice.py`: registration, operators, panels,
  menus, properties and preferences are Blender types.
- `Settings` in `core/types.py`: a dataclass, because `bl/prefs.py:37` and `bl/selfcheck.py:54` call
  `dataclasses.fields` on it.
- `bl/meshio.py`: mesh arrays are read and written with `foreach_get` and `foreach_set`.
- `bl/adapters/`, the reading in `bl/datarec.py`: RNA reads and writes of every recorded datablock. `_jump_matches`
  too: it reads each history's cursor and calls `find_object` and `mesh_fingerprint` (its `_data_diff` moved, #139).
  The snapshot digest `bl/adapters/snapdigest.py` moved (24.14, #168).
- `bl/runtime.py`: depsgraph and undo handlers, timers, mode changes, and the commit that reads Blender and calls the
  engine.
- `bl/persistence.py`: load and save handlers, the history's bytes in the .blend, file paths.
- `bl/idmap.py`: the uids live in ID properties.
- `bl/camrig.py`, `bl/movie.py`: camera and light objects, frame handlers. `_bone_scale` reads the Armature modifier
  and its pose bones (its matrix math moved, #138), `_basis_matrix` builds a `mathutils.Matrix`.
- `bl/morph.py`: the brush operator, its tool, the hit and radius under the cursor, the start and end of a stroke.
- `bl/scrubber.py`: drawing with `gpu` and `blf`, region events, `region_insets` (it walks `area.regions`).
- `bl/multires.py`: `bpy.data.libraries.write` and `load`.
- `bl/joinsep.py`, `bl/dupsep.py`, `bl/filtering.py`, `bl/cleanup.py`, `bl/selfcheck.py`, `bl/warnings.py`:
  hooks and checks on Blender's objects and operators.
- `bl/guard.py`, `bl/log.py`, `bl/ctx.py`, `bl/rigmark.py`: glue around Blender's callbacks.
- `core/enginebuild.py`: which engine may be loaded (#396).
- The facades `core/__init__.py`, `core/native.py` and, as `FACADES` in `tests/test_core_reference.py` lists them,
  `core/codec.py`, `core/crc.py`, `core/delta.py`, `core/framing.py`, `core/globaltl.py`, `core/history.py`,
  `core/journal.py`, `core/morph.py`, `core/persist.py`, `core/registry.py`, `core/step.py`, `core/store.py`,
  `core/topopack.py`, `core/types.py` (24.14 added `bl.adapters.snapdigest`), and those later moves leave: they check
  Python arguments and call the engine. `FACADE_NAMES` lists single functions that are facades in modules that are not
  (24.15: `same`, `_without_animated`, `_mark_animated`, `split_keys`, `_since_save`; #141 owner point 7: `bl.runtime._multires_stops`).

### Glue that calls neither Blender nor the engine

`tools/glue_scan.py` lists every function under `hindsight/` whose body reaches neither Blender nor the engine (its
docstring says how it decides; a call on an object it can't follow, such as `entry.history.push(...)`, doesn't count,
so some below reach the engine that way). Each is named here with its reason; `tests/test_tools_glue_scan.py` fails if
one is missing or a name here is no longer found. Owner point 7 says where glue ends.

- `core/codec.py` `available`, `codec_of`, `is_strong`: the four codec names, and the codec byte at a blob's head
  looked up in a table (owner point 7).
- `core/delta.py` `view_bits`: a numpy view of the same memory, handed to the engine (no copy, no loop).
- `core/persist.py` `NewerFormatError.__init__`: the exception's message.
- `core/step.py` `version_of`: a blob's four magic bytes compared with two constants (owner point 7).
- `bl/adapters/__init__.py` `kind_of`: a recorded path's kind by its prefix (owner point 7).
- `bl/adapters/addons.py` `_uses`, `reset`: a name looked up in the add-on's loaded-code names; the add-on table emptied and refilled from the file.
- `bl/warnings.py` `addon_off_note`: one message built from the add-on names (a join of strings).
- `bl/adapters/colls.py` `_walk_colls`: walks a Blender collection's children (`c.children`).
- `bl/adapters/core.py` `Adapter.capture`, `Adapter.write`: abstract, they raise NotImplementedError.
- `bl/adapters/core.py` `RNAAdapter.id_types`, `kind_on`: the allowlist as a tuple; a lookup in the enabled kinds.
- `bl/adapters/core.py` `_anim_base`, `_live`, `_props`: read a struct's RNA and its F-curves (`bl_rna`, `mute`,
  `group`), given as `st`, `f` and `anim`.
- `bl/adapters/core.py` `rna_batch`: marks the id frame's cache so a commit reads the Object rows at once (#18); the reading is `_read_batch`'s.
- `bl/adapters/core.py` `drop_changed_refs`: the references waiting for a deleted object (D60), kept in a dict.
- `bl/adapters/extparts.py` `_part`, `_put`, `_upd`: call one reader and log its failure.
- `bl/adapters/geometry.py` `_curve_sizes`, `_geom_print`, `_stroke_sizes`, `_write_attrs`, `_write_drawing`,
  `_write_hair`: read and write Grease Pencil, hair curves and point clouds given as `c`, `d`, `pc`
  and `owner` (`foreach_get`, `attributes.remove`, `resize`).
- `bl/adapters/idprops.py` `_own_prop`, `assignment_path`, `owned_path`: prefix tests on a property name or a
  recorded path (owner point 7).
- `bl/adapters/loose.py` `forget_snapshots`: clears its caches (file load, undo).
- `bl/adapters/materials.py` `forget_materials`, `_item_key`, `_sock_index`: clears its caches; a recorded socket's
  key; the index of a Blender socket in its node's list.
- `bl/camrig.py` `_camera_data`, `_live`, `_radius`, `_np_matrix`: set a camera's data, read a modifier's
  visibility and a curve's radius attribute, a `mathutils.Matrix` as a numpy array (given as `cd`, `m`, `data`).
- `bl/camrig.py` `_same_extents`: two extents compared with `numpy.array_equal` (owner point 7).
- `bl/cleanup.py` `describe`: the confirmation dialog's lines.
- `bl/datarec.py` `_body`, `_pack_body`: a kept body stored as marshal bytes and read back (the stdlib's C).
- `bl/datarec.py` `_jump_candidate`, `drop_undone_jumps`, `forget`: the list of Blender's undo jumps and the dirty
  set, kept between handlers.
- `bl/datarec.py` `_note_update`, `_now`, `_settle_time`: the clock that waits out a UI drag (D147).
- `bl/datarec.py` `_rt`, `adapter_ok`, `_scene_deleted`, `ref_label`: the runtime module, an adapter's guard state, the
  runtime's kept values of a scene, the sidebar's name for a waiting reference.
- `bl/dupsep.py` `_result`: an operator's result set.
- `bl/guard.py` `failed`, `last_ok`, `mark_ok`, `ok`, `on_fail`: which features failed, for the sidebar and the guard.
- `bl/idmap.py` `forget`, `frame.__enter__`, `frame.__exit__`, `frame_cache`, `in_frame`: the cache of uid lookups
  (ID properties) for one frame.
- `bl/log.py` `_emit`, `_kind`, `error`, `error_once`, `forget`, `info`, `warn`: the console log.
- `bl/meshio.py` `_buf`, `keep_buffers`: reusable numpy buffers for `foreach_get`.
- `bl/meshio.py` `_recordable`, `_write_vgroup`: a mesh attribute's type and domain; writes a vertex group (given as
  `attr` and `g`).
- `bl/meshio.py` `clamp_weights`: clips a weight array in place before `foreach_set` (numpy, owner point 7).
- `bl/meshio.py` `is_extra`, `print_algo`: prefix tests on a channel key and a stored fingerprint (owner point 7).
- `bl/morph.py` `_refuse`, `active`: the brush's last message and whether a session runs.
- `bl/movie.py` `_Proxy.__getattr__`, `_Proxy.__init__`, `_active`, `_takes_vis`: the scene's settings with some
  values overridden, Movie Mode's switch, the signature of `runtime.goto`.
- `bl/movie.py` `_movie_frames`: one formula, the frames n steps take (owner point 7).
- `bl/multires.py` `_tmp_path`: a temporary .blend for `libraries.write`.
- `bl/persistence.py` `_codec`, `_recovery`, `_drop_save_notes`, `_note`: two preferences, the sidebar's load notes.
- `bl/persistence.py` `_drain_packer`, `_take_folder_histories`: drain the engine's packer, move the engine's histories
  between registries (through `runtime.packer`, `reg` and `folder`).
- `bl/persistence.py` `_holds_history`, `_new_session`, `_same_path`, `_session_key`: which keys a Text's ID
  properties hold, the crash journal's session id, file paths.
- `core/enginebuild.py` `shipped`, `on_disk`, `check`: whether the engine on disk or in memory is this add-on's (#396): asked before the engine is loaded, so the engine can't answer it.
- `bl/prefs.py` `_root_package`: the add-on's package name.
- `bl/reg.py` `remove_keymaps`: removes keymap items (`km.keymap_items`).
- `bl/runtime.py` `_journal`: hands a record to the crash journal's hook.
- `bl/runtime.py` `_trim_fn`, `_trim_heap`: hand freed heap back to the system through libc's `malloc_trim` (#19, R117): neither Blender nor the engine, a call into the C library the process runs on.
- `bl/persistence.py` `_remove_later`, `wait_removals`: move the untitled journal out of the way and delete it on a thread (#19, R119): neither Blender nor the engine, a file deleted through the OS.
- `bl/runtime.py` `_pack_job`, `_scene_history`, `baseline_bytes`: ask the engine's mesh states and histories (through
  `st`, `h` and `_STATES`).
- `bl/runtime.py` `_restore_missing_refs`: writes waiting references back through the adapters (D57).
- `bl/runtime.py` `_shared`, `settings`, `suspended.__enter__`, `suspended.__exit__`: one kept copy of an equal
  string Blender gives, the settings, recording paused.
- `bl/scrubber.py` `_Drag.__init__`, `_colors`, `_lighten`, `_soft`, `_layout_key`, `_pref`, `counter_digits`: the
  slider's drag state, colours, preferences and counter width (its shapes run in the engine, #140).
- `bl/scrubber.py` `_forget_cache`, `_note_digits`, `_report`, `_runtime`, `draw_handler_installed`: its caches, its
  error log, the runtime module, whether its draw handler is in.
- `bl/selfcheck.py` `_check_slider`, `_check_startup`, `_clear_status`, `_package`, `_settings_lines`, `_summary`,
  `addon_version`, `summary`: the self-check's lines (guard state, start-up errors, the workspaces' status text, the
  manifest's version).
- `bl/ui_menu.py` `_rt`: the runtime module.
- `bl/ui_panel.py` `_call`, `_everything_on`, `_mb`, `_mod`, `_rt`, `_startup_errors`, `_wrapped`: the panel's calls
  into the runtime and its text.
