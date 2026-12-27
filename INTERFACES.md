# Hindsight interfaces (contract for every module)

Python package = `hindsight/` (the extension source dir, has `blender_manifest.toml`).
`hindsight/core/**` is pure Python + numpy, **never imports bpy** (testable with plain python).
`hindsight/bl/**` is the Blender layer. Relative imports only (`from ..core.types import Step`).
Optional wheels: `zstandard`, `lz4` — always guarded by `try: import ...` with a zlib fallback.

Python for tests: any interpreter with bpy installed as a module, e.g. `$BPY42_VENV/bin/python` (Python
3.11, numpy, bpy 4.2.23, zstandard, lz4) or `$BPY52_VENV/bin/python` (bpy 5.2.2). Core tests must also pass
without bpy. Test runner: `python tests/run_tests.py [pattern]` (each `tests/test_*.py` runs in its own
subprocess; a test file is a script that exits 0 on success, uses plain `assert`, and prints `PASS <name>`
per test function). Every test file starts with:

```python
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
```

so `import hindsight.core.history` works. bpy tests also `import tests.harness as H` (see harness below).
In bpy-module mode sculpt operators (brush strokes, filters, masks) CRASH headless: never call them in
tests; simulate a stroke by writing mesh attributes directly and calling `recorder.commit(obj)`.
Always end bpy tests with `H.finish()` (it flushes stdout and `os._exit(code)` — bpy segfaults on normal
interpreter exit in sculpt mode).

## 1. Shared types — `hindsight/core/types.py` (exists, owned by main session, do not edit)

Read the file. Key points:
- Channel key: `"name|DOMAIN|TYPE"`, e.g. `POSITION_KEY = "position|POINT|FLOAT_VECTOR"`.
  `CHANNEL_TYPES[TYPE] = (native numpy dtype, width, foreach prop)`. Channel values are ALWAYS flat
  native arrays of length `count*width` (float32 / int32 / int8 / bool).
- `ChannelDelta(key, idx: uint32[k] sorted unique, vals: bits[k, width], exists=(before, after), op)`,
  bits dtype = `bits_dtype(native)` (uint8 for bool/int8, uint32 for float32/int32).
  `op == ADD` (every new step): `vals = view_bits(new) - view_bits(old)` at the changed elements,
  wrapping; forward is `bits[idx] += vals`, backward `bits[idx] -= vals`.
  `op == XOR` (steps from format 1 and 2 files): `vals = old ^ new`, the same op both ways.
  Both are exact for every bit pattern (NaN payloads, -0, denormals).
- `Snapshot(counts={"POINT","EDGE","FACE","CORNER"}, arrays={key: flat native array})` — full mesh,
  includes topology arrays `EDGE_VERTS_KEY, CORNER_VERT_KEY, CORNER_EDGE_KEY, FACE_OFFSETS_KEY`
  (face_offsets length = faces + 1).
- `Step(seq, label, mode, target, time, kind=DELTA|TOPO|JOIN, deltas=[ChannelDelta], before, after, extra={})`.
  DELTA: only `deltas`. TOPO: `before`/`after` Snapshots (state before / after), `deltas` empty.
  JOIN: `before`/`after` = Snapshot of the target object before / after join, `extra["members"]`
  = list of dicts for the absorbed objects (see §7).
- `Entry(step=None, blob=None, meta=None)`: slot in a History. `.meta` dict always present
  (`seq,label,mode,target,time,kind,extra`). `.load() -> Step`, `.pack(codec)`, `.to_bytes(codec)`,
  `.nbytes()`, `.is_packed()`.
- `Settings` dataclass + module global `SETTINGS` (memory_limit_mb=4096, raw_steps=64,
  compression="auto", truncation_threshold=10, crash_recovery="INTERRUPTED").

## 2. Storage engine — `core/codec.py`, `core/delta.py`, `core/step.py`, `core/store.py`

```python
# core/codec.py
def available() -> list[str]                    # subset of ["zstd", "lz4", "zlib", "none"], in preference order
def resolve(name: str) -> str                    # "auto" -> best available; unknown/unavailable -> "zlib"
def compress(data: bytes, codec: str = "auto", strong: bool = False) -> bytes
    # first byte = codec id: 0 none, 1 zlib(level 1), 2 lz4, 3 zstd(level 3), 4 zstd(level 19), 5 zlib(level 9)
def decompress(blob: bytes, expected: int | None = None) -> bytes
    # reads the codec id byte; with `expected`, the length is checked before any large allocation
    # and damage raises CorruptBlob (a ValueError)
def is_strong(blob) -> bool                      # already in the strong form (or stored as is)

# core/delta.py
def view_bits(arr: np.ndarray) -> np.ndarray     # flat native array -> same memory viewed as unsigned bits (bool -> uint8)
def diff(key: str, old: np.ndarray, new: np.ndarray, exists=(True, True)) -> ChannelDelta | None
    # old/new: flat native arrays of equal length (count*width). None if bit-identical and exists[0]==exists[1].
    # Missing side: pass a zeros array and exists=(False, True) etc.
def apply(arr: np.ndarray, d: ChannelDelta, forward: bool = True) -> None   # in place, see op above;
                                                 # raises ValueError for indices past the end (array untouched)
def pack_delta(d: ChannelDelta, effort: int = NORMAL) -> bytes
    # format 3 record (b"HE", see the docstring in delta.py): header + key + indices (gaps, or one run)
    # + per component a predictor tag and byte planes. effort QUICK stores values as they are (crash
    # journal, saving: main thread); NORMAL picks a predictor per component (packer thread).
    # Raises ValueError for unsorted or repeated indices.
def unpack_delta(b: bytes) -> ChannelDelta       # reads format 3 and the old b"HD" records; CorruptDelta on damage
def same_change(seen, rec, before, inverse) -> bool   # native undo/redo matching (runtime)

# core/step.py
def snapshot_to_bytes(s: Snapshot) -> bytes      # uncompressed
def snapshot_from_bytes(b: bytes) -> Snapshot
def step_to_bytes(step: Step, codec: str = "auto", effort: int = NORMAL, strong: bool = False) -> bytes
    # format 3: b"HSS3" + u32 CRC-32 + u16 header length + binary header + codec.compress(body)
def step_from_bytes(b: bytes) -> Step            # exact round trip; reads format 3 and the old b"HSS1" steps;
                                                 # CorruptStep (a ValueError) on any damage
def recompress(b: bytes) -> bytes | None         # smaller blob for the same step (strong codec, full re-pack of
                                                 # quick and old-format steps), verified with same_step
def same_step(a: Step, b: Step) -> bool

# core/store.py  — tiering + caps (operates on History objects from core/history.py, duck-typed:
#                  h.entries: list[Entry], h.cursor: int, h.drop_oldest(n) -> int)
class Packer:                                    # background thread that packs entries off the main thread;
                                                 # when idle, recompresses packed entries (throttled)
    def __init__(self, recompress_idle: bool = True): ...
    def queue_recompress(self, entries) -> None  # e.g. everything loaded from a file; steps that can't get
                                                 # smaller are skipped; wakes the worker
    def note_activity(self) -> None              # the user recorded or jumped: idle recompression waits
                                                 # USER_IDLE_S (5 s) from now
    def submit(self, entry: Entry, codec: str) -> None   # packs in a worker thread (numpy+codec only);
                                                         # swap is atomic: sets entry.blob then entry.step=None
    def drain(self, timeout: float | None = None) -> None   # wait until queue empty (used by tests / save)
    def stop(self) -> None
def enforce_tiers(histories: list, settings: Settings, packer: Packer | None = None) -> None
    # for each history: entries older than the newest `settings.raw_steps` are packed (via packer if given,
    # else synchronously).
def enforce(histories: list, settings: Settings, packer: Packer | None = None, stats: dict | None = None) -> None
    # enforce_tiers, then stats["total"] and stats["over_limit"] (past memory_limit_mb the caller warns).
    # Nothing is ever dropped (owner, 2026-12-22, #468).
def total_bytes(histories: list) -> int
```

## 2b. Data records and adapters (Step 3B)

```python
# core/types.py
DATA = "DATA"                                   # step kind with records only
MISSING                                         # a path that doesn't exist on one side
DataChange(adapter: str, target: str, changes: dict[path, (old, new)])   # JSON values, exact floats
Step.records: list[DataChange]                  # on any step kind

# core/history.py
MeshState.values: dict[(adapter, path), value]  # recorded data of the datablock
MeshState.apply_record(rec, forward) -> set     # changed keys ("@", adapter, path)

# bl/adapters/ (a package, one module per data kind; adapters.X still resolves every name)
class Adapter: id, id_types, budget_ms; capture(idb) -> {path: value}; write(idb, values, recorded)
ALLOWLIST: {ID type: ((path, "value" | "ref"), ...)}; DEPENDENTS: {path: (paths rewritten after it)}
animated_paths(idb) -> set                      # never recorded by the generic adapter
# bl/datarec.py: on_update (depsgraph), tick (boundaries), commit, write, push_undo, on_undo, prime
# bl/idmap.py: uid_of, claim (copies get a new id), find, forget
```

## 3. Restore engine — `core/history.py`

```python
class MeshState:
    """Current channel values of ONE object (the 'baseline' = what the mesh shows at the cursor)."""
    def __init__(self, counts: dict, arrays: dict): ...      # arrays: key -> flat native array (owned)
    counts: dict; arrays: dict
    def apply_delta(self, d: ChannelDelta, forward: bool) -> None
        # delta.apply in place. If key missing from arrays: create zeros of the right size first
        # (size from counts[domain]*width). After applying, if the delta's exists flag for the destination
        # side (exists[1] if forward else exists[0]) is False: remove the key from arrays and add it to
        # self.removed (set). If True: discard from self.removed.
    def set_snapshot(self, snap: Snapshot) -> None           # replace counts+arrays with copies of snap's
    def to_snapshot(self) -> Snapshot                        # deep copy
    removed: set                                             # keys that must be deleted from the mesh

class History:
    def __init__(self, uid: str, members: list[str] | None = None): ...
    uid: str; members: list[str]        # object uids sharing this timeline (>1 after a join)
    entries: list[Entry]; cursor: int   # mesh shows the state after entries[:cursor]
    enabled: bool = True                # recording on
    morph_target: int | None = None     # a cursor position, or None
    def __len__(self) -> int
    def future_count(self) -> int                            # len - cursor
    def push(self, step: Step) -> list[Entry]
        # drops entries[cursor:] (returned), appends Entry(step), cursor = len. morph_target beyond cursor -> None
    def truncate_future(self) -> list[Entry]
    def drop_oldest(self, n: int) -> int                     # remove first n entries, cursor -= n (min 0),
                                                             # morph_target shifted / None if dropped
    def delete_past(self) -> int                             # drop_oldest(cursor); returns removed count
    def reset(self) -> None                                  # entries=[], cursor=0, morph_target=None
    def goto(self, pos: int, states: dict[str, MeshState], join_hook=None) -> dict[str, set]
        # Moves the cursor to clamp(pos, 0, len). For each entry crossed (backward: entries[cursor-1] down to
        # entries[pos]; forward: entries[cursor] .. entries[pos-1]) load the step and:
        #   DELTA: states[step.target].apply_delta(d, forward) for d in step.deltas
        #   TOPO:  states[step.target].set_snapshot(step.before if backward else step.after)
        #   JOIN:  join_hook(step, forward, states) (if None, treated as TOPO on step.target)
        # Steps whose target is not in `states` are skipped silently (cursor still moves).
        # Returns {target_uid: set_of_changed_channel_keys or {"__TOPO__"}}.
        # All steps of a drag are folded into the same arrays, so the caller writes each mesh once.
    def positions_of(self, target: str) -> list[int]          # entry indices whose target == target
```

## 4. Journal and persistence — `core/journal.py`, `core/persist.py`

```python
# core/journal.py
MAGIC = b"HSJ1"
class Journal:
    """Append-only record file. Record = MAGIC(4) | type(u8) | header_len(u32) | payload_len(u64)
       | header JSON utf-8 | payload | crc32(u32 over everything before it in the record). Little endian."""
    def __init__(self, path: str): ...            # opens/creates (parent dirs created), appends at end
    def append(self, rtype: str, header: dict, payload: bytes = b"") -> int   # returns record start offset
    def flush(self, fsync: bool = True) -> None
    def size(self) -> int                          # bytes of valid data
    def read(self, upto: int | None = None) -> list[tuple[str, dict, bytes]]
        # stops at a half-written end and at `upto` bytes; damaged bytes are passed over and come as "DAMAGED" (#646)
        # the header of a record with a payload also holds its length ("len"), which read() leaves out
    def truncate(self, size: int) -> None
    def close(self) -> None
RTYPES = {"STEP": 1, "CURSOR": 2, "TRUNC": 3, "DROP": 4, "RESET": 5, "META": 6, "SAVE": 7}
# STEP   header {"hist": uid, "at": cursor_before_push}, payload = step_to_bytes(step)
#        "op": the number of its operation (#646); with ties also "tied": [history uid (if any) and "object N" of all it leans on (parents, all that constraints, modifiers, drivers and node groups point at), "collection N" (one they point at), "data N" (a mesh with other users),
#        "op N" (an operation that changed the scene too; ties only its own steps, not a later one)], "was": what a step that ends a tie (parent, mesh, pointer, collection, deletion) tied its objects to before it, without what "tied" says; what many steps of an operation would say only its first says, the others "op N"
#        One wrong byte in it: replay builds it again from the records before it, so new fields and their order
#        belong in core.persist.replay meant() too
# CURSOR header {"hist": uid, "cursor": int}
# TRUNC  header {"hist": uid, "keep": int}          (entries[keep:] removed)
# DROP   header {"hist": uid, "n": int}             (n oldest removed)
# RESET  header {"hist": uid, "at": cursor when it was cleared (optional),
#                "mesh": {object uid: fingerprint} (optional: cleared at load, mesh changed without Hindsight)}
# META   header {"hist": uid, "members": [...], "enabled": bool, "morph_target": int|None, "objects": {...},
#                "file_at": int (optional: the file's state is this position, after a step made at load)}
# META   header {"resync": true, "ties": 1}                    (no hist: a recovered file was opened; replay starts
#                                                    its bookkeeping again here)
# META   header {"saved": {object uid: {...}}}      (no hist: recorded objects as the file holds them now)
# A mesh fingerprint (here and in the registry's "saved") is "x3:" + 32 hex digits (xxh3-128, R060); 32 hex
# digits without a tag are blake2b-128 (builds before R060) and are compared by hashing that way; another
# tag is not known to this build and never counts as a change.
# SAVE   header {"blend": path, "ties": 1}                     (marks a successful save point)
# "ties": 1 says that the steps behind it name their ties; without it damage stops every history.
def atomic_write(path: str, data: bytes) -> None   # tmp file in same dir + flush + fsync + os.replace
def atomic_write_json(path: str, obj) -> None

# core/persist.py   (operates on core.registry.Registry, see §5)
def registry_to_bytes(reg, codec: str = "auto") -> bytes      # complete compacted serialisation
def registry_from_bytes(b: bytes) -> "Registry"
def sidecar_dir(blend_path: str) -> str          # "<dir>/<blend stem>_hindsight"
# (no save_sidecar: V2 never writes a history folder, #53; tests write V1's with tests/reference/persist.py)
def load_sidecar(blend_path: str) -> "Registry | None"    # None if folder/file missing
def sidecar_missing(blend_path: str, expected: bool) -> bool   # True if expected but folder absent
def replay(reg, records: list[tuple[str, dict, bytes]]) -> int
    # applies journal records after the last SAVE onto reg (STEP: truncate hist to header["at"] then append;
    # CURSOR/TRUNC/DROP/RESET/META as above); creates histories that don't exist. Returns records applied.
    # NOTE: replay never touches meshes. The file holds the saved state, so every history comes out with
    # that state at its cursor: oldest steps the session dropped at or after it are kept (later positions
    # are shifted), a history whose session left the saved state behind (a step or TRUNC below it, a clear
    # somewhere else) stops being replayed, and a join's RESET + rewrite puts the cursor after the steps
    # that are in the file. reg.replay_report = {"stopped": {hist uid: steps left out}}  (D77 to D83)
    # (the mesh in the .blend matches the saved cursor) so the user can scrub forward to recovered steps.
```

## 5. Registry — `core/registry.py` (main session)

```python
class Registry:
    histories: dict[str, History]       # by history uid
    by_object: dict[str, str]           # object uid -> history uid
    next_seq: int
    use_global: bool; preserve_modes: bool
    def new_seq(self) -> int
    def history_for(self, obj_uid: str) -> History | None
    def create(self, obj_uid: str) -> History
    def remove_object(self, obj_uid: str) -> None
    def all(self) -> list[History]
# global timeline (core/globaltl.py, P3)
def global_groups(reg, visible: set[str] | None = None) -> list[list[tuple[int, str, int]]]   # one list of (seq, hist_uid, entry_index) per operation, in order of first step
def global_position(reg, visible=None) -> int                  # number of applied entries in global order prefix
def plan_global_goto(reg, g: int, visible=None) -> dict[str, int]   # hist_uid -> cursor for global position g
```

## 6. Blender runtime API — `hindsight/bl/runtime.py` (main session). UI modules call ONLY these.

```python
def reg() -> Registry
def settings() -> Settings
def obj_uid(obj, create: bool = False) -> str | None     # stable id stored in obj["_hindsight_uid"]
def find_object(uid: str)                                 # bpy object or None
def history_of(obj) -> History | None                     # None if none / excluded by collection filter
def is_excluded(obj) -> bool                              # collection filtering
def is_recording(obj) -> bool
def scrub_info(context) -> dict | None   # {"pos": int, "len": int, "cap": int, "global": bool,
                                         #  "locked": bool (movie mode), "morph_target": int|None} for the
                                         #  scrubber of the active object (or global timeline); None = hide
def goto(context, pos: int, final: bool = True) -> None   # move the active timeline (object or global) to pos;
                                                          # final=False during a drag (fast refresh only)
def step(context, delta: int) -> bool                      # +1 / -1; False if nothing to step
def set_global(context, on: bool) -> None
def set_preserve_modes(context, on: bool) -> None
def set_morph_target(context) -> None
def delete_past(context, obj) -> int
def reset_history(context, obj) -> None        # current mesh = new start
def reset_all(context) -> None
def turn_off(context, obj) -> None             # pause, keep steps
def turn_on(context, obj) -> None              # resume; changes made while off become one step / new start
def reset_and_turn_off(context, obj) -> None   # delete history, stop recording permanently (until Turn On)
def memory_stats() -> dict   # {"total_bytes", "ram_bytes", "steps", "objects", "active_bytes", "active_steps"}
def warnings_for(context, obj) -> list[tuple[str, str]]   # (severity "ERROR"|"WARNING"|"INFO", text)
def tag_redraw_all() -> None
```

Scene properties (`bl/props.py`, main session): `scene.hindsight` (HINDSIGHT_PG_scene):
`use_global: Bool`, `preserve_modes: Bool(True)`, `movie_mode: Bool`, `movie_step: Int ("Step", animatable)`,
`frames_per_step: Int (default 2, min 1)`, `filter_mode: Enum('NONE','BLACKLIST','WHITELIST')`,
`filter_collections: Collection of HINDSIGHT_PG_coll_item(collection: Pointer(Collection))`, `filter_index: Int`.

Add-on preferences (`bl/prefs.py`): class `HINDSIGHT_AP_prefs(bpy.types.AddonPreferences)`, `bl_idname = __package__`
of the extension root (`base_package` passed from `__init__`), properties (each `update=` copies into
`core.types.SETTINGS` via `bl.prefs.sync_settings(prefs)`):
`crash_recovery` Enum LAST_SAVED/INTERRUPTED ("Crash Recovery",
items "Last Saved", "Interrupted Session", default INTERRUPTED since #128), `truncation_threshold` Int 10 ("Keep later steps from": with this many later steps a change goes after them, else it replaces them),
`memory_limit_mb` Int 4096 ("Memory Limit (MB)"),
`raw_steps` Int 64 ("Uncompressed Recent Steps"), `compression` Enum AUTO/ZSTD/LZ4/ZLIB/NONE ("Compression"),
scrubber appearance: `scrub_height` Int 6 px, `scrub_margin` Int 18 px, `scrub_color` FloatVector(4, COLOR_GAMMA)
(1.0, 0.6, 0.24, 1.0), `scrub_bg_color` (0.1, 0.1, 0.1, 0.6), `scrub_show_counter` Bool True, `scrub_width_pct` Int 60.
Helpers: `def get_prefs(context=None) -> HINDSIGHT_AP_prefs | None`; `value(name, default)` (the one preference reader: `prefs.FORCE[name]` if a test set it, else the preference, else `default`); `SCRUB_DEFAULTS` (the six slider defaults above, shared with the scrubber).

Operator idnames (all `bl_idname = "hindsight.<name>"`, labels exactly as listed):
- `hindsight.step_back` "Step Back" / `hindsight.step_forward` "Step Forward" (Ctrl+Z / Ctrl+Shift+Z, `oskey` variants)
- `hindsight.scrub` modal drag (scrubber), `hindsight.goto` (prop `position`)
- History Menu `HINDSIGHT_MT_history` "History": `hindsight.toggle_global` (label "Use Global Undo History" /
  "Use Active Object Undo History" depending on state), `hindsight.toggle_preserve_modes` "Preserve Modes",
  `hindsight.set_morph_target` "Set Morph Target Here", `hindsight.morph_brush` "Morph History Brush",
  `hindsight.delete_past` "Delete Past Undo Steps", `hindsight.reset_history` "Reset Undo History",
  `hindsight.turn_off` "Turn Off Undo History", `hindsight.reset_and_turn_off` "Reset and Turn Off",
  `hindsight.turn_on` "Turn On Undo History", `hindsight.reset_all` "Reset All Objects".
- Sidebar: `VIEW3D_PT_hindsight` category "Undo History"; sub-panels: Movie Mode (header checkbox
  `movie_mode`), Scrubber, Memory, Collection Filtering, Warnings.
- Movie: `hindsight.create_time_lapse` "Create time lapse".

## 7. Join info (P3) — `Step.extra` for kind JOIN

`extra = {"members": [{"uid": str, "name": str, "matrix": [16 floats], "collections": [names],
"materials": [names], "mesh_name": str}], "map_attr": "_hs_src"}`; absorbed members' pre-join
Snapshots are stored in `extra` as Snapshot objects under key `"_snapshots"` by uid (serialised by
step_to_bytes as additional snapshot blobs).

## 8. Test harness — `tests/harness.py` (main session)

```python
def fresh() -> None                      # empty scene, register the add-on (hindsight) in bpy
def make_mesh(n_verts_approx: int = 2000, name="Obj"): -> bpy object (UV sphere-like grid), active, selected
def enter(obj, mode: str) -> None        # object.mode_set
def fake_stroke(obj, seed: int, n: int = 50, channel="position") -> None   # randomly displace n verts (or mask/fset/hide/color)
def commit(obj) -> None                  # recorder.commit(obj) — what stroke-end detection calls
def snapshot(obj) -> dict[str, np.ndarray]     # all recorded channels read from the mesh
def assert_same(a: dict, b: dict) -> None       # bit-exact compare
def finish(code=0) -> None
```

## 9. Movie Mode camera and lighting (2026-11-18)

Goal: while Movie Mode is on, Hindsight keeps its own camera with the whole model in frame, and its own
lighting, so a timelapse renders well even when the scene has no camera or light. Hindsight never moves
or deletes the user's own camera or light objects.

Behaviour (tests: tests/test_bl_camrig.py, test_bl_rig_ignored.py, test_core_framing.py, test_bl_metadata.py):
- The camera and lighting are ordinary objects linked to the scene's root collection, marked with the
  custom property `_hindsight_rig` (`bl/rigmark.py`: `RIG_PROP`, `ROLES = ("camera", "key", "fill", "rim")`,
  `role_of(ob)`, `is_rig(ob)`, `mark(ob, role)`, `unmark(ob)`). Object names: "Hindsight Camera",
  "Hindsight Key", "Hindsight Fill", "Hindsight Rim" (three sun lamps: their strength doesn't depend on
  the model's size). Created with `bpy.data` only, never `bpy.ops`.
- They exist only while Movie Mode is on (`scene.hindsight.movie_mode`) and the matching switch asks
  for them. Switching Movie Mode off removes them and makes the user's camera the scene camera again.
  #113: only Create time lapse (`hindsight.create_time_lapse`) switches Movie Mode on from the panel (the
  panel's switch can only switch it off); it keys the global history first, then adds and places them.
- Settings on `scene.hindsight` (`bl/props.py`, each calls `camrig.on_settings_changed(context)`):
  `movie_camera` (bool, default on), `movie_lighting` (bool, default on: lighting is added only while
  the scene has no light object of its own that renders), hidden `movie_view_angle` and
  `movie_view_height` (radians; set by "Use this view"; defaults 30 and 15 degrees; angle 0 = from the
  front, the model's front faces -Y; positive turns the camera toward +X), hidden `movie_prev_camera`
  (name of the scene camera that Hindsight's camera replaced; restored by name). The margin is the
  constant `camrig.MARGIN` (10% of the frame left free).
- The model = the mesh objects in the scene that have a Hindsight history; if none, every mesh object
  in the scene that renders; if none, every other object that renders except cameras, lights and
  Hindsight's own.
- Framing is exact for the mesh as it is now and for every other position of each object's own
  history (so a shape that was bigger earlier in the timelapse still fits), at the object's current
  transform. The history part is one walk that looks only at the vertices each step moves, on private
  copies (nothing is recorded, no cursor moves), cached until the history, the transform or the view
  changes (`camrig._PAST`).
- The recorder ignores marked objects: never recorded, never given `_hindsight_uid`, never in a step,
  never removed or re-created by the global history; `runtime.is_excluded` is true for them.
- A missing piece (deleted by the user, or by Blender's undo) is put back by `camrig.tick()` (its own
  timer, checked twice a second while Movie Mode is on). #113: that timer and Movie Mode's frame handler
  are added when Movie Mode first goes on (`movie.start()`: the switch's update, or loading a file saved
  with it on), never before, and stay until another file is loaded. Nothing is created while
  a render job runs or the timeline plays.
- Remove Hindsight data from this file takes the objects out too; METADATA.md lists them.

```python
# hindsight/core/framing.py  (pure numpy, no bpy; angles in radians; world = Blender: Z up, front = -Y)
def view_basis(azimuth, elevation) -> np.ndarray      # (3,3) float64, columns = camera right, up, back
def lens_tangents(lens_mm, sensor_width, sensor_height, sensor_fit, res_x, res_y, aspect_x=1.0, aspect_y=1.0)
def shrink(tan_x, tan_y, margin)                       # tangents scaled by (1 - margin)
def extents(points, basis, tan_x, tan_y) -> np.ndarray | None   # [A, B, C, D, zmin, zmax], see the docstring
def shifted(ext, offset, tan_x, tan_y)                 # extents of the same points moved by offset (camera axes)
def merge(a, b)                                        # union of two extents (None-safe)
def fit(ext, basis, tan_x, tan_y, min_distance=1e-3) -> dict | None   # location, near, far, center, depth
def bounds(points); def merge_bounds(a, b)             # min xyz, max xyz
def light_rig(basis, center, radius) -> list[dict]     # key, fill, rim: direction, location, strength, angle, color
def history_extents_multi(h, state, target_uid, bases, tans)   # (k, 6) extents over every other history position, one row per basis

# hindsight/bl/camrig.py
NAMES; MARGIN
def rig(scene) -> dict                 # role -> object, for marked objects that are in scene.objects
def model_objects(scene) -> list
def scene_has_own_light(scene) -> bool
def wanted(scene) -> set               # roles that should exist now
def ensure(scene, reframe=True) -> dict    # {"created": [...], "removed": [...], "framed": bool}
def frame(scene) -> bool               # place the camera and lighting; False when there is nothing to frame
def remove(scene) -> int               # take Hindsight's objects out, give the scene its camera back
def needs_attention(scene) -> bool
def on_settings_changed(context) -> None
def tick() -> None
def view_from_region(scene, view_rotation) -> None
# operators: hindsight.movie_frame "Frame the model", hindsight.movie_view_from_viewport "Use this view"
```
