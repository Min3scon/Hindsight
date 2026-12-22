One-off A/B and profiling scripts kept because OPTIMISATION_LOG.md and its result files point at them. They are NOT part of `bench/suite.py`; each was written against an older layout
and may need small path edits. The suite's scenarios in the parent folder cover the same ground.

`embed_ab.py CODE_ROOT` (R061): Save mode Embed at 100k vertices and 6,000 steps; prints one `AB {...}` line
with the median save and open times, the .blend size and the memory peak while saving. Run it with
`<bpy python> -I bench/scenarios/oneoff/embed_ab.py CODE_ROOT`, alternating the two roots under test.

`replay_ab.py CODE_ROOT [N]` (R064): crash recovery of N (3,000) unsaved strokes at 100k vertices; prints one
`AB {...}` line with the open time, how much the process grew over the open, the history's size and how many
of its steps are decoded.

`replay_core_ab.py CODE_ROOT [N]` (24.8, #136): `persist.replay` alone, no Blender: N (3,000) journaled steps of
one history onto an empty registry, and a join's RESET with the N steps written again onto a registry holding
them; prints one `AB {...}` line with the best and median ms of 15 runs.

`rawsave_ab.py CODE_ROOT VERTICES` (R066): what a save spends building the history it writes
(`registry_parts`, tests/reference/format4_writer.py since 24.6) with the newest 64 steps of a mesh still unpacked; prints one `AB {...}` line.

`open_journal_ab.py CODE_ROOT` (R067): `replay_ab.py` with the crash recovery setting taken from `HS_RECOVERY`
(`LAST_SAVED` times an open that lets an earlier session's journal go).

`fingerprint_ab.py CODE_ROOT [K]` (R060): mesh fingerprints at 100k and 1M vertices, `runtime.saved_prints()` with K (3)
recorded 1M meshes, and opening that file (`check_outside_changes` alone and the whole open); prints one `AB {...}` line
with the engine's version. A venv holds one engine version, so put each side's own engine (its wheel unpacked) first
with PYTHONPATH (no `-I`): `PYTHONPATH=<engine folder> <bpy python> bench/scenarios/oneoff/fingerprint_ab.py CODE_ROOT`.

`topo_mem.py CODE_ROOT grid1m|remesh` (R069): a recorded mesh's baseline before and after its topology is packed.
`edit_packed.py CODE_ROOT` (R069): an Edit Mode operator with Record everything at 300k vertices, with the baseline's
topology packed and unpacked.

`groups_ab.py CODE_ROOT` (R073): the global timeline's groups built for 10,000 and 100,000 steps, the earlier
function (kept in tests/test_core_global_position.py) against the current one in one process.

`soak.py CODE_ROOT [N] [norec]` (2026-11-19): a long session (100k mesh, N strokes, jumps every 50, a save every 500),
printing the process's memory next to what the history and baselines hold every 500 strokes; `norec` makes the same
strokes without recording them.

`shapekeys.py CODE_ROOT K` (R075): Record everything on a 40k-vertex mesh with K shape keys; a slider moved and the
operator's end timed (`AB {...}` line).

`stretch_ab.py CODE_ROOT` (R076): Movie Mode's stretch estimate (`camrig._stretch`) for a 1M grid with Simple Deform.

`fp_ab.py CODE_ROOT` (R077): a 1M grid's mesh fingerprint (first and repeated) and `meshio.read_snapshot`.

`same_values_ab.py CODE_ROOT [ROUNDS]` (R070): the recorder's "nothing changed" check at 500 recorded objects, the
function before R070 (copied into the probe) against the current one, alternating in one process; prints one `AB {...}`
line with an operation that changes nothing, a move, and the time inside `_same_values`.

`diff_threads_ab.py CODE_ROOT [ROUNDS] [--inproc]` (R071): a texture paint stroke on a 2K float image and a sculpt stroke
on a 1M mesh, committed, with the time inside the engine's diff; `--inproc` alternates one thread against the engine's
own rule in one process. Put the root's engine first with PYTHONPATH.

`strong_level.py CODE_ROOT [ROUNDS]` (R072): the engine's recompress at zstd levels 19, 17, 15 and 12 (its `_strong_level`
switch) on cached 100k stroke steps, 1M strokes and 100k topology steps: CPU per step, bytes, read time.
`packer_level_ab.py CODE_ROOT` (R072): a store.Packer recompressing those stroke steps as after an open (its 1 s wait
between steps cut to 1 ms); the packer thread's CPU per step and the bytes. No Blender needed; alternate the engines.

`topo1m.py CODE_ROOT` (R079): a topology change on a saved 1M grid recorded on entering Sculpt Mode; the main thread's
time and the time until its journal record is written.
`dyn_commit.py CODE_ROOT` (R079): a Dyntopo step at about 100k triangles (a UV sphere 256 x 200 with a few
edges subdivided between steps); the median time of `runtime.commit`.

`setsnap.py CODE_ROOT` (R080): `MeshState.set_snapshot` of a 1M snapshot and what the baseline holds itself.

`morph_dab.py CODE_ROOT N [prof]` (R081): Morph History dabs on an N-vertex grid sphere (40 dabs along a path, 3 strokes,
radius about 3% of the vertices); the median time of `morph.apply_morph_at` and of `begin`.
`morph_begin.py CODE_ROOT N` (R084): the start of 10 Morph History strokes (`begin`), the first and the later ones.
`frame_walk.py CODE_ROOT N STEPS [prof]` (R085): Movie Mode's framing walk over STEPS strokes at N vertices, 3 bases;
HS_ENGINE puts an unpacked engine first on the path (both probes).
`journal_write_ab.py CODE_ROOT` (#144 review): the journal's write path as `_on_journal` runs it, with no mesh work; prints one
`AB {...}` line. Put each side's engine first with PYTHONPATH and alternate the two.
