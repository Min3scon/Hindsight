"""Hindsight runtime: recorder (stroke detection, capture), playback and the API used by the UI."""
from __future__ import annotations

import contextlib
import os
import struct
import sys
import time

import bpy
import numpy as np
from bpy.app.handlers import persistent

from ..core import delta as D, globaltl, store, topopack
from ..core.delta import view_bits
from ..core.history import History, MeshState, WrongBase
from ..core.registry import Registry, new_uid
from ..core.step import SNAPSHOTS_KEY, WALL, is_unknown, is_wall, old_size, step_from_bytes, step_to_bytes, unpacked_size, with_encoding
from ..core.store import Packer
from ..core.types import (
    DataChange, JOURNAL_CODEC, SETTINGS, Entry, Snapshot, Step, DATA, DELTA, JOIN, TOPO, CHANNEL_TYPES, split_key, key_width,
    key_dtype,
)
from . import adapters, addresses, datarec, filtering, guard, idmap, log, meshio, multires, rigmark
from .prefs import value as _pref
from . import warnings as _warn
from .selfcheck import flash_status
from .ctx import active_object as _ctx_active

UID_PROP = "_hindsight_uid"
RECORD_MODES = ("SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT", "TEXTURE_PAINT")
TRACK_MODES = ("SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT", "TEXTURE_PAINT", "EDIT")
DEBOUNCE = 0.15
def texture_on() -> bool:
    """Record texture painting (preference, off by default)."""
    return bool(_pref("record_texture_painting", False))


DYNTOPO_TRIS_MAX = 200_000  # D145: a Dyntopo stroke's step holds the whole mesh (LIMITS-A 1.5: about 250 ms
                            # per stroke at 100k triangles, 1.4 s and 32 to 64 MB at 1M)


def dyntopo_on() -> bool:
    """Record Dyntopo (preference, off by default)."""
    return bool(_pref("record_dyntopo", False))


def dyntopo_active(obj) -> bool:
    """obj is in Sculpt Mode with Dyntopo on (the flag reads False outside Sculpt Mode)."""
    return getattr(obj, "mode", None) == "SCULPT" and bool(getattr(obj, "use_dynamic_topology_sculpting", False))


def dyntopo_recorded(obj) -> bool:
    """D145: Dyntopo strokes are steps: Record Dyntopo is on and the mesh (as last written back) has at
    most DYNTOPO_TRIS_MAX faces. Otherwise Dyntopo pauses recording, as before."""
    return (dyntopo_active(obj) and dyntopo_on() and obj.data is not None
            and len(obj.data.polygons) <= DYNTOPO_TRIS_MAX)


_DYN_LAST: dict = {}     # uid -> Dyntopo was on when the object's state was last read or committed
_DYN_WANT: dict = {}     # uid -> Dyntopo on or off after the jump being written (_dyn_at)


def _dyn_at(h, pos: int) -> bool:
    """Whether Dyntopo was on at history position pos: each step committed with Dyntopo on (or just
    turned off) holds extra["dyn"] = [before, after] (D145); no record means off."""
    with contextlib.suppress(Exception):
        if pos > 0:
            d = (h.entries[pos - 1].meta.get("extra") or {}).get("dyn")
            return bool(d and d[1])
        if h.entries:
            d = (h.entries[0].meta.get("extra") or {}).get("dyn")
            return bool(d and d[0])
    return False


def _flush_dyntopo(obj) -> bool:
    """Write Dyntopo's own mesh (a BMesh while sculpting) back to obj.data, so it can be read."""
    try:
        with suspended():
            bpy.ops.ed.flush_edits()
        return True
    except Exception as e:
        log.error_once(("dyntopo_flush", str(e)), f"could not read the Dyntopo mesh: {e}", e)
        return False


_PAUSED: set = set()      # D153: uids in a Dyntopo visit that pauses recording (the baseline before it is kept)
DYNTOPO_VISIT_LABEL = "Dyntopo"


def _keep_paused_baseline(obj, uid, st) -> bool:
    """D153: Dyntopo pauses recording (Record Dyntopo off, or more than DYNTOPO_TRIS_MAX faces). The baseline
    from before the visit is kept, so the visit becomes one step when it ends (end_paused); reading the
    mesh again here, as before, left the history's earlier steps to be applied to another mesh."""
    if not dyntopo_active(obj) or st is None or not st.counts:
        return False
    h = _REG.history_for(uid)
    if h is None or not h.entries or not h.enabled:
        return False
    _PAUSED.add(uid)
    return True


def end_paused(now: bool = False) -> None:
    """D153: a paused Dyntopo visit that has ended (Dyntopo off, Sculpt Mode left) becomes its step; with now
    (before a jump or a save), also one still going on: its mesh is written back first, and the rest of the
    visit is the next step."""
    for uid in list(_PAUSED):
        ob = find_object(uid)
        if ob is None:
            _PAUSED.discard(uid)
            continue
        if dyntopo_active(ob) and not now:
            continue
        if stroke_running():
            continue
        commit(ob, label=DYNTOPO_VISIT_LABEL, mode="SCULPT", full=True, _pause_end=True)
        _PAUSED.discard(uid)


def _mode_recorded(mode) -> bool:
    return mode in RECORD_MODES and (mode != "TEXTURE_PAINT" or texture_on())

_REG = Registry()
_STATES: dict = {}          # object uid -> MeshState (what the mesh shows at the cursor)
_DIRTY: dict = {}           # object uid -> time of last geometry update
_STROKE_SEEN: set = set()   # object uids changed while a stroke operator was running
_TRACK = {"name": None, "uid": None, "mode": None}
_SUSPEND = [0]
IN_HANDLER = [False]          # True while Movie Mode applies a step from a frame-change handler
_WAITS: dict = {}             # uid -> (state, timer): written by the timer; until then the mesh on screen isn't its place's
_LAST_UNDO_MATCH = [0.0]
# Objects whose next commit may be a Blender undo/redo landing on a recorded neighbour. Set by the
# undo_post/redo_post handler. Without it, a change that happens to reverse the previous step
# (fill a mask, then clear it) would be mistaken for an undo and not recorded.
_NATIVE_PENDING: set = set()
# Objects whose mesh Hindsight has written since they entered their current mode. Blender's own
# sculpt undo doesn't know about those writes: undoing past one re-applies stale stroke data on
# top of the jumped-to mesh. For these objects Ctrl+Z never falls back to Blender's undo, and a
# Blender undo that lands outside the history is put back (see commit()).
_WROTE: set = set()
NATIVE_UNDO_TEXT = ("Blender's own undo can't go back past a history jump in Sculpt or Vertex Paint "
                    "Mode, so it was reversed. Use Ctrl+Z or the slider")
NATIVE_UNDO_EDIT_TEXT = ("Blender's own undo went to an Edit Mode state that isn't next to this object's "
                         "place in its history (with Global Undo off a history jump isn't on Blender's "
                         "undo), so it was reversed. Use the slider")


def mark_written(obj) -> None:
    uid = obj_uid(obj)
    if uid is not None:
        _WROTE.add(uid)


def wrote(obj) -> bool:
    return obj_uid(obj) in _WROTE
_UID_CACHE: dict = {}
_PENDING_TRUNCATE: dict = {}  # object uid -> number of future steps awaiting confirmation
missing_message = [None]      # history folder missing for this file, set by persistence
load_notes = []               # [(severity, text)] problems found while loading this file

journal_hook = None           # persistence sets: fn(rtype: str, header: dict, payload_fn or None)
packer = None


# ----------------------------------------------------------------------------- basics
def reg() -> Registry:
    return _REG


def set_registry(r: Registry) -> None:
    global _REG
    _REG = r
    MEMORY.update(estimate=0, over=False, warned=False)
    _GEN[0] += 1
    _STATES.clear()
    _OWN.clear()
    _STEPS_ON.clear()
    multires._BASE.clear()
    multires._PLAIN.clear()
    _DIRTY.clear()
    _STROKE_SEEN.clear()
    _WROTE.clear()
    _UID_CACHE.clear()
    _NATIVE_PENDING.clear()
    WEIGHTS_CLAMPED.clear()
    _TOLD[:] = "", 0.0, False       # the status bar is another one after opening a file
    _TRACK.update(name=None, uid=None, mode=None)
    with contextlib.suppress(Exception):
        datarec.forget()
        idmap.forget(session=True)


def settings():
    return SETTINGS


class suspended:
    """Context manager: ignore our own depsgraph/mode events while we write meshes."""
    def __enter__(self):
        _SUSPEND[0] += 1

    def __exit__(self, *a):
        _SUSPEND[0] -= 1


# A Python thread beside operators under temp_override crashes Blender up to 5.0 (#448): a step holding meshes (#497)
# is written on the main thread there.
MESH_STEPS_ON_MAIN = bpy.app.version < (5, 1, 0)


def step_payload(entry):
    """The journal payload of a step: a function giving its bytes, with `.size` (the step's size as it is held)
    for the journal to decide where to encode it (R079: a big step's record is encoded and written on a helper
    thread), and `.on_main` where that thread isn't safe. The step is taken now: the packer may pack the entry meanwhile."""
    st, blob = entry.step, entry.blob

    def fn():
        if blob is not None:
            return blob
        from ..core.step import step_to_bytes  # local: tests patch core.step.step_to_bytes
        return step_to_bytes(st, JOURNAL_CODEC, 0)
    fn.size = entry.nbytes()
    fn.on_main = MESH_STEPS_ON_MAIN and st is not None and bool((st.extra or {}).get("_snapshots"))
    return fn


def _journal(rtype, header, payload_fn=None):
    if journal_hook is not None:
        try:
            journal_hook(rtype, header, payload_fn)
        except Exception as e:  # never break recording because of IO
            log.error_once(("journal", str(e)), f"crash-recovery journal error: {e}", e)


_FRESH_UIDS: set = set()     # ids given out for recording that may never happen (see drop_unused_uids)


_SHARED_STR: dict = {}    # R058: one object per id, mode and label string the steps keep


def _shared(s):
    """The one kept copy of an equal string (Blender gives a new string each time an id property, an
    enum or an operator's label is read, and every step kept its own: about 150 bytes per step)."""
    if s.__class__ is not str:
        return s
    return _SHARED_STR.setdefault(s, s)


def obj_uid(obj, create: bool = False):
    if obj is None or getattr(obj, "type", None) != "MESH":
        return None
    try:
        u = obj.get(UID_PROP)
    except Exception:
        return None
    if u is not None:
        u = _shared(u)
    if u is None and create:
        u = new_uid()
        obj[UID_PROP] = u
        _FRESH_UIDS.add(u)
    if u is not None:
        idmap.note(obj, u)
    return u


def ids_in_use() -> set:
    """The ids a save may not take off for good: of a history (also an empty one), of an object switched on or
    off, of the object whose mode is being recorded now (its next stroke is compared with the state kept under
    that id), and, once something is recorded, the ids recorded data refers to."""
    used = set(_REG.everything) | set(_REG.disabled)
    for h in _REG.histories.values():
        used.update(h.members)
    if _REG.everything or _REG.disabled or any(h.entries for h in _REG.histories.values()):
        used.update(idmap._owner)
    if _TRACK["mode"] in TRACK_MODES:
        used.add(_TRACK["uid"])
    return used


def drop_unused_uids() -> int:
    """D30: entering Sculpt, Vertex Paint or Edit Mode gives an object an id so a first stroke can be
    recorded. If that visit is over and nothing uses the id (ids_in_use), take it off again, so saving a
    file without recording adds nothing to it."""
    if not _FRESH_UIDS:
        return 0
    used = ids_in_use()
    n = 0
    for ob in bpy.data.objects:
        u = ob.get(UID_PROP) if ob.library is None else None
        if u in _FRESH_UIDS and u not in used:
            del ob[UID_PROP]
            idmap.unnote(ob)
            _STATES.pop(u, None)
            n += 1
    _FRESH_UIDS.intersection_update(used)
    _UID_CACHE.clear()
    return n


def find_object(uid: str):
    if uid is None:
        return None
    name = _UID_CACHE.get(uid)
    if name is not None:
        ob = bpy.data.objects.get(name)
        if ob is not None and ob.library is None and ob.get(UID_PROP) == uid:
            return ob
    for ob in bpy.data.objects:
        if ob.type == "MESH" and ob.library is None and ob.get(UID_PROP) == uid:   # never linked data
            _UID_CACHE[uid] = ob.name
            return ob
    return None


def is_excluded(obj) -> bool:
    """Not recorded: excluded by Collection Filtering, or one of Hindsight's own Movie Mode objects."""
    try:                  # modules imported once: this runs for every object on every redraw
        if rigmark.is_rig(obj):
            return True
        return bool(filtering.is_excluded(obj, bpy.context.scene))
    except Exception:
        return False


def blocking_reason(obj):
    try:
        return _warn.blocking_reason(bpy.context, obj)
    except Exception:
        return None


def _blocking(obj) -> bool:
    try:
        return bool(_warn.blocking(bpy.context, obj))
    except Exception:
        return False


def any_uid(obj):
    """The Hindsight id of any object (obj_uid is for meshes, which the sculpt recorder handles).
    Empties and other object types have one once Record everything has recorded them."""
    u = obj_uid(obj)
    if u is None and obj is not None:
        u = idmap.uid_of(obj)
    return u


def history_of(obj):
    uid = any_uid(obj)
    if uid is None or is_excluded(obj) or getattr(obj, "library", None) is not None:
        return None                       # linked data never has a history here (D28)
    return _REG.history_for(uid)


def is_recording(obj) -> bool:
    uid = obj_uid(obj)
    if uid is None or uid in _REG.disabled:
        return False
    h = _REG.history_for(uid)
    return h is None or h.enabled


def is_paused(uid) -> bool:
    """True for an object whose steps are kept while its recording is paused: its baseline stays until what was
    changed since has its step (commit_paused)."""
    h = _REG.history_for(uid)
    return h is not None and not h.enabled and bool(h.entries)


def can_record(obj) -> bool:
    """True if the next stroke on obj would be recorded. Safe to call while drawing."""
    if obj is None or getattr(obj, "type", None) != "MESH" or not guard.ok("recorder"):
        return False
    if is_excluded(obj) or _blocking(obj):
        return False
    uid = obj_uid(obj)
    if uid is None:
        return True
    if uid in _REG.disabled:
        return False
    h = _REG.history_for(uid)
    return h is None or (h.enabled and not h.held())


def _scene_props(context=None):
    sc = (context or bpy.context).scene
    return getattr(sc, "hindsight", None)


def use_global(context=None) -> bool:
    p = _scene_props(context)
    return bool(p.use_global) if p is not None else _REG.use_global


def _movie_locked(context=None) -> bool:
    p = _scene_props(context)
    return bool(p is not None and p.movie_mode and p.use_global)


def tag_redraw_all() -> None:
    wm = bpy.context.window_manager
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type in ("VIEW_3D", "PROPERTIES"):
                area.tag_redraw()


# ----------------------------------------------------------------------------- state
def extras_on(obj) -> bool:
    """D43: vertex group weights and shape keys are part of the mesh state of objects recorded with
    Record everything."""
    try:
        return datarec.is_tracked(obj)
    except Exception:
        return False


EXTRAS_TOPO_MAX = 300_000    # D106: up to this many vertices, topology steps keep weights and shapes
_SHAPES_STALE: set = set()   # D106: uids whose kept shape keys may be older than the mesh's


def topo_extras_on(obj, any_size: bool = False) -> bool:
    """D106: an object not recorded with Record everything whose mesh has vertex groups or shape keys:
    its topology steps (remesh, decimate, ...) carry the weights and shape keys from before and after,
    so going back over one gives them back. Strokes don't (they don't change them)."""
    if extras_on(obj):
        return False
    me = getattr(obj, "data", None)
    if me is None or getattr(obj, "type", None) != "MESH":
        return False
    if not (len(getattr(obj, "vertex_groups", ())) or getattr(me, "shape_keys", None) is not None):
        return False
    return any_size or len(me.vertices) <= EXTRAS_TOPO_MAX


def refresh_extras(obj, st=None, me=None, shapes_only: bool = False) -> None:
    """D106: the state's vertex group weights and shape key positions read again (they change outside
    recorded strokes: Weight Paint, Edit Mode, shape key edits). No step: the state follows the mesh.
    shapes_only: after a stroke, which can change a shape key but never a weight (reading weights
    goes through every vertex in Python)."""
    if not topo_extras_on(obj):
        return
    st = st or _STATES.get(obj_uid(obj))
    if st is None or not st.counts:
        return
    me = me or obj.data
    if len(me.vertices) != st.counts.get("POINT", -1):
        return
    if shapes_only:
        sk = getattr(me, "shape_keys", None)
        vals = {}
        if sk is not None:
            for i, kb in enumerate(sk.key_blocks):
                pts = meshio.sk_points(kb)
                co = np.empty(len(pts) * 3, np.float32)
                pts.foreach_get("co", co)
                vals[meshio.sk_key(i, kb.name)] = co
        drop = [k for k in st.light if k.startswith(meshio.SK_PREFIX)]
    else:
        vals = meshio.read_extras(obj, me)
        drop = [k for k in st.light if meshio.is_extra(k) and not k.startswith(meshio.IMG_PREFIX)]
    for k in drop:
        del st.light[k]
    st.light.update(vals)
    _SHAPES_STALE.discard(obj_uid(obj))


def refresh_images(obj, st=None) -> None:
    """The state's image baselines (the pixels of the images a texture stroke can change), read now.
    No step: strokes are compared with this."""
    st = st or _STATES.get(obj_uid(obj))
    if st is None or not st.counts:
        return
    for k in [k for k in st.light if k.startswith(meshio.IMG_PREFIX)]:
        del st.light[k]
    for k, a in meshio.read_images(obj).items():
        st.light[k] = a.copy()


def _read_new_images(obj, st=None) -> None:
    """D142: an image the tool can paint now but that has no baseline yet (a canvas or texture node
    picked while in Texture Paint) is read as it is before it is painted. No step."""
    st = st or _STATES.get(obj_uid(obj))
    if st is None or not st.counts:
        return
    for img in meshio.paint_images(obj):
        k = meshio.img_key(img.name)
        if k not in st.light:
            a = meshio.read_images_named(obj, (img,)).get(k)
            if a is not None:
                st.light[k] = a.copy()


_PAINTING = [None]     # D142: uid of the object a texture painting stroke is running on


def _image_stroke_running() -> bool:
    with contextlib.suppress(Exception):
        for win in bpy.context.window_manager.windows:
            for op in getattr(win, "modal_operators", ()):
                if op.bl_idname == "PAINT_OT_image_paint":
                    return True
    return False


def _image_editor_images() -> set:
    """Names of the images shown in an Image Editor in Paint mode (2D texture painting)."""
    out = set()
    with contextlib.suppress(Exception):
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "IMAGE_EDITOR":
                    sp = area.spaces.active
                    if getattr(sp, "mode", None) == "PAINT" and sp.image is not None:
                        out.add(sp.image.name)
    return out


def _paint_target():
    """(object, in_mode): the mesh object a texture painting stroke changes, or (None, False). In
    Texture Paint, the active object; D144: in an Image Editor's Paint mode, the active mesh object
    in Object Mode when the image shown there is one of the images it paints."""
    if not texture_on():
        return None, False
    obj = _active()
    if obj is None or obj.type != "MESH" or is_excluded(obj):
        return None, False
    if obj.mode == "TEXTURE_PAINT":
        return obj, True
    if obj.mode == "OBJECT":
        shown = _image_editor_images()
        if shown and not shown.isdisjoint(i.name for i in meshio.paint_images(obj)):
            return obj, False
    return None, False


def _watch_image_paint() -> bool:
    """D142: painting an image sends no depsgraph update (seen in a real window), so the end of a
    texture painting stroke is seen from its operator, which the timer polls while there is a
    target (see _paint_target). True while there is one (the timer then runs faster)."""
    obj, in_mode = _paint_target()
    if obj is not None and _image_stroke_running():
        _PAINTING[0] = (obj_uid(obj, create=True), in_mode)
        return True
    held, _PAINTING[0] = _PAINTING[0], None
    if held is not None:
        uid, was_in_mode = held
        if was_in_mode:
            _DIRTY[uid] = time.time()
            _STROKE_SEEN.add(uid)      # a stroke ended: committed at once
        else:
            ob = find_object(uid)      # D144: painted in an Image Editor, the object stays in Object Mode
            if ob is not None and ob.mode == "OBJECT":
                commit(ob, label="Texture Paint", mode="TEXTURE_PAINT")
    elif obj is not None and obj_uid(obj) not in _DIRTY:
        if not in_mode:
            uid = obj_uid(obj, create=True)
            st = _STATES.get(uid)
            if st is None or not st.counts:
                ensure_state(obj, refresh=True)     # a baseline before the first stroke
        _read_new_images(obj)
    return obj is not None


def _in_edit(obj) -> bool:
    """obj's mesh is in Edit Mode, also when it is so through another object (a linked duplicate)."""
    return obj.mode == "EDIT" or getattr(obj.data, "is_editmode", False)


def read_mesh_snapshot(obj):
    """The object's mesh as a Snapshot. In Edit Mode the mesh attributes are the edit-mode layers,
    so the edit mesh is written back first and a plain copy is read instead."""
    ext = extras_on(obj)
    if not _in_edit(obj):
        return meshio.read_snapshot(obj.data, ob=obj, extras=ext)
    with suspended():
        obj.update_from_editmode()
        tmp = obj.data.copy()
    try:
        return meshio.read_snapshot(tmp, ob=obj, extras=ext)
    finally:
        with suspended():
            bpy.data.meshes.remove(tmp)


def refresh_state_any_mode(obj) -> MeshState:
    """Read the object's mesh into its state again (in Edit Mode from a copy), keeping its values."""
    if not _in_edit(obj):
        return ensure_state(obj, refresh=True, force=True)
    uid = obj_uid(obj, create=True)
    old = _STATES.get(uid)
    snap = read_mesh_snapshot(obj)
    st = MeshState(snap.counts, snap.arrays, old.values if old is not None else None)
    _STATES[uid] = st
    return st


def ensure_state(obj, refresh: bool = False, force: bool = False) -> MeshState:
    """The object's baseline; refresh reads the mesh again. Never over a change that isn't recorded: while the
    recording is paused the baseline stays, unless Hindsight itself wrote the mesh (force)."""
    uid = obj_uid(obj, create=True)
    st = _STATES.get(uid)
    if refresh and not force and st is not None and st.counts and is_paused(uid):
        return st
    if _in_edit(obj) and st is not None and st.counts:
        return st  # mesh arrays are not readable in Edit Mode; keep the pre-edit baseline
    if st is None or refresh or not st.counts:
        if dyntopo_active(obj) and not stroke_running():
            _flush_dyntopo(obj)          # D145: the mesh as Dyntopo has it, not as it was last written back
        snap = read_mesh_snapshot(obj)
        st = MeshState(snap.counts, snap.arrays, st.values if st is not None else None)
        _STATES[uid] = st
        _DYN_LAST[uid] = dyntopo_active(obj)
    return st


def _exclusion_test():
    """is_excluded for many objects in a row: the same answers, with what doesn't depend on the
    object looked up once (the slider asks for every object on every redraw in global mode)."""
    with contextlib.suppress(Exception):
        sh = filtering._scene_props(bpy.context.scene)
        if sh is None or sh.filter_mode not in ("BLACKLIST", "WHITELIST"):
            # Collection Filtering off: only Hindsight's own Movie Mode objects are left out
            def test(ob):
                try:
                    return rigmark.is_rig(ob)
                except Exception:
                    return False
            return test
    return is_excluded


def _visible_uids() -> set:
    out = set()
    excluded = _exclusion_test()
    for ob in bpy.data.objects:
        u = any_uid(ob)
        if u is not None and not excluded(ob):
            out.add(u)
    with contextlib.suppress(Exception):
        out |= {u for u in datarec.tracked_uids() if datarec._is_scene_uid(u)}
        if any(datarec._is_scene_uid(u) for u in datarec.tracked_uids()):
            # with the scene recorded, a deleted object can come back: its history stays on the
            # global timeline (so the timeline doesn't change length when objects come and go)
            for h in _REG.histories.values():
                for m in h.members:
                    if m not in out and idmap.find(m) is None:
                        out.add(m)
    return out


def prime_states() -> None:
    """Read a baseline for every object that has a history (after loading a file)."""
    for ob in bpy.data.objects:
        u = obj_uid(ob)
        if u is not None and _REG.history_for(u) is not None and ob.mode != "EDIT":
            ensure_state(ob, refresh=True)


# ----------------------------------------------------------------------------- recording
def _deltas_match(seen: Step, rec: Step, st: MeshState, inverse: bool) -> bool:
    """True if the change `seen` (diffed from `st`) is exactly `rec` undone (inverse) or redone."""
    if seen.kind != DELTA or rec.kind != DELTA or len(seen.deltas) != len(rec.deltas):
        return False
    by_key = {d.key: d for d in rec.deltas}
    for d in seen.deltas:
        e = by_key.get(d.key)
        if e is None:
            return False
        before = st.light.get(d.key)
        if before is None:
            before = np.zeros(int(st.counts[split_key(d.key)[1]]) * key_width(d.key), dtype=key_dtype(d.key))
        if not D.same_change(d, e, before, inverse):
            return False
    return True


def _inverse_matches(new: Step, old: Step, st: MeshState, inverse: bool) -> bool:
    """True if `new` (observed change, diffed from `st`) is exactly `old` undone (inverse) or redone."""
    if new.kind == DELTA:
        return _deltas_match(new, old, st, inverse)
    if new.kind == TOPO and old.kind == TOPO and old.before is not None:

        def same(s1, s2):
            if s1.counts != s2.counts:
                return False
            for k in set(s1.arrays) | set(s2.arrays):
                if k not in s1.arrays or k not in s2.arrays:
                    return False
                a, b = s1.arrays[k], s2.arrays[k]      # bit for bit, without a bytes copy of each mesh
                if a.dtype != b.dtype or not np.array_equal(view_bits(a), view_bits(b)):
                    return False
            return True
        return (same(new.after, old.before) and same(new.before, old.after)) or \
               (same(new.after, old.after) and same(new.before, old.before))
    return False


def _read_back(obj, st: MeshState) -> None:
    """D221: the state becomes the mesh as it is, in place. A Multires step's snapshot holds no mesh arrays:
    a state holding it alone can't be diffed, and a later step's deltas would land on zeros."""
    st.set_snapshot(read_mesh_snapshot(obj))
    st.removed.clear()


def _observe(obj, st: MeshState, full: bool, label: str, mode: str, me=None, deep=True):
    """Diff the mesh (or `me`, a copy of it) against the state. Returns an unsaved Step (seq=0) or None.
    With full, every attribute is compared, and the topology too (deep: see meshio.topology_equal)."""
    if multires.MR_KEY in st.light:      # D221: a Multires snapshot is no mesh to diff against
        _read_back(obj, st)
        return None
    me = me if me is not None else obj.data
    if me.is_editmode:      # open in Edit Mode (maybe through a linked copy): "position" would look deleted
        return None
    uid = obj_uid(obj)
    c = meshio.counts(me)
    ext = full and extras_on(obj)
    if c != st.counts or (full and not meshio.topology_equal(me, st.counts, st.light, deep=deep, hashes=st.topo_hashes())):
        after = meshio.read_snapshot(me, ob=obj, extras=ext or topo_extras_on(obj))
        # `before` takes the state's arrays without copying them: every caller either drops the step
        # or calls _apply_to_state, whose set_snapshot gives the state fresh arrays (never in place)
        before = dict(st.arrays)
        if not ext and uid in _SHAPES_STALE:
            # D106: strokes since the shape keys were last read: they may be older than the mesh was.
            # No shapes rather than shapes that never existed (going back rebuilds them from positions)
            before = {k: v for k, v in before.items() if not k.startswith(meshio.SK_PREFIX)}
        return Step(seq=0, label=label or "Topology Change", mode=mode, target=uid, time=time.time(),
                    kind=TOPO, before=Snapshot(dict(st.counts), before), after=after)
    # D-f: a Weight Paint stroke is a step of the vertex group weights (every group, NaN where a
    # vertex is not a member); objects recorded with Record everything read them with the rest
    wp = not ext and mode == "WEIGHT_PAINT" and len(getattr(obj, "vertex_groups", ())) > 0
    extra_vals = meshio.read_extras(obj, me) if ext else (meshio.read_weights(obj, me) if wp else {})
    if mode == "TEXTURE_PAINT" and texture_on():
        extra_vals = dict(extra_vals)
        extra_vals.update(meshio.read_images(obj))
    keys = meshio.channel_keys(me, sculpt_only=not full) + list(extra_vals)
    present = set(keys)
    for k in list(st.light):
        if k in meshio.TOPO_KEYS or k in present or (meshio.is_extra(k) and not ext):
            continue
        name = split_key(k)[0]
        if full or name in meshio.SCULPT_NAMES or split_key(k)[2] in ("FLOAT_COLOR", "BYTE_COLOR"):
            keys.append(k)
    deltas = []
    for key in keys:
        new = extra_vals.get(key) if meshio.is_extra(key) else meshio.read_channel(me, key, reuse=True)
        old = st.light.get(key)
        if new is None and old is None:
            continue
        if key.startswith(meshio.IMG_PREFIX) and (old is None or new is None or old.size != new.size):
            # no baseline for this image yet, or it was resized: take it as it is, no step
            if new is not None:
                st.light[key] = new.copy()
            continue
        name, domain, dtn = split_key(key)
        n = st.counts[domain] * CHANNEL_TYPES[dtn][1]
        native = CHANNEL_TYPES[dtn][0]
        if old is None:
            d = D.diff(key, np.zeros(n, native), new, (False, True))
        elif new is None:
            d = D.diff(key, old, np.zeros(n, native), (True, False))
        else:
            if old.size != new.size:
                continue
            d = D.diff(key, old, new, (True, True))
        if d is not None:
            deltas.append(d)
    meshio.keep_buffers(keys)
    if not deltas:
        return None
    return Step(seq=0, label=label, mode=mode, target=uid, time=time.time(), kind=DELTA, deltas=deltas)


def _apply_to_state(st: MeshState, step: Step) -> None:
    if step.kind == DELTA:
        for d in step.deltas:
            st.apply_delta(d, True)
        st.removed.clear()
    else:
        st.set_snapshot(step.after)
        st.removed.clear()


WEIGHTS_CLAMPED: set = set()  # object uids whose last restore put back weights outside 0 to 1 clamped


def _clamp_state_weights(obj, st: MeshState) -> None:
    """D43: Blender only takes weights from 0 to 1: the state keeps what Blender now holds, so the
    clamping is never recorded as a change."""
    clamped = False
    for k in list(st.light):
        if k.startswith(meshio.VG_PREFIX):
            if meshio.clamp_weights(st._ensure(k)):
                clamped = True
                st.sums.pop(k, None)
    uid = obj_uid(obj)
    if clamped:
        WEIGHTS_CLAMPED.add(uid)
    else:
        WEIGHTS_CLAMPED.discard(uid)       # the note goes when a later restore needed no clamping


def _write_state(obj, st: MeshState, keys, final: bool = True) -> None:
    mark_written(obj)
    me = obj.data
    uid = obj_uid(obj)
    dyn_now = dyntopo_active(obj)
    want = _DYN_WANT.pop(uid, None) if uid is not None else None
    want = dyn_now if want is None else (want and obj.mode == "SCULPT")
    dyn = dyn_now or want
    mr_sculpt = obj.mode == "SCULPT" and multires.active(obj)
    if st.counts and meshio.counts(me) != st.counts:
        keys = set(keys) | {"__TOPO__"}     # another mesh is on screen: its arrays don't fit, so all of it or nothing
    with suspended():
        if "__TOPO__" in keys or dyn or mr_sculpt:
            # D145: while Dyntopo is on the mesh is a BMesh that the next write-back would overwrite:
            # leave Sculpt Mode, write, come back and turn Dyntopo on again (4.2 doesn't by itself).
            # D221: a Multires object's too (leaving, Sculpt Mode writes its own copy back: a visit's step)
            if dyn and "__TOPO__" not in keys:
                keys = set(keys) | {"__TOPO__"}
            mode = obj.mode
            is_active = bpy.context.view_layer.objects.active == obj
            if mode != "OBJECT" and is_active and IN_HANDLER[0]:
                # Mode switches inside a frame/depsgraph handler crash Blender: defer to a timer.
                name = obj.name
                snap = st.to_snapshot()
                mr = st.light.get(multires.MR_KEY)
                removed = set(st.removed)

                def _later():
                    ob = bpy.data.objects.get(name)
                    try:
                        if ob is not None:
                            tmp = MeshState(snap.counts, snap.arrays)
                            tmp.removed.update(removed)
                            _write_state(ob, tmp, keys, final)
                            if mr is not None and st.light.get(multires.MR_KEY) is mr:
                                st.set_snapshot(tmp.to_snapshot())     # D221: no jump since: the mesh, read back
                                st.removed.clear()
                    finally:
                        if _WAITS.get(uid, (None, None))[1] is _later:     # no jump since
                            del _WAITS[uid]
                            datarec.refresh_mesh_users(jumped=True)        # what the jump left to it
                    return None
                uid = obj_uid(obj)
                _WAITS[uid] = (st, _later)
                bpy.app.timers.register(_later, first_interval=0.0)
                st.removed.clear()
                return
            if mode != "OBJECT" and is_active:
                if "__TOPO__" in keys and multires.MR_KEY not in st.light:
                    meshio.check_snapshot(st.to_snapshot())     # refused before the mode changes too
                bpy.ops.object.mode_set(mode="OBJECT")
            if multires.MR_KEY in st.light:
                multires.restore(obj, st.light[multires.MR_KEY])
                if is_paused(obj_uid(obj)):
                    multires.hold(obj)     # also without the modifier (applied while paused)
                me = obj.data
                _read_back(obj, st)
            elif "__TOPO__" in keys:
                meshio.write_snapshot(me, st.to_snapshot(), ob=obj)
            else:
                meshio.write_changes(me, st.arrays if any(k in meshio.TOPO_KEYS for k in keys) else st.light, keys,
                                     st.removed, ob=obj)
            if mode != "OBJECT" and is_active:
                bpy.ops.object.mode_set(mode=mode)
                d = obj.data
                if (want and obj.mode == "SCULPT" and not obj.use_dynamic_topology_sculpting
                        and len(d.loops) == 3 * len(d.polygons)):
                    # Dyntopo was on at this position (and its meshes are all triangles, so turning
                    # it on changes nothing in the mesh); 4.2 and a rewritten mesh don't by themselves
                    bpy.ops.sculpt.dynamic_topology_toggle()
                if uid is not None:
                    _DYN_LAST[uid] = dyntopo_active(obj)
            if multires.MR_KEY not in st.light and multires.active(obj) and is_paused(obj_uid(obj)):
                multires.hold(obj)         # added while paused, and this is the mesh from before it
            if obj.mode == "SCULPT" and multires.active(obj):
                multires.begin_visit(obj)
        else:
            meshio.write_changes(me, st.arrays if any(k in meshio.TOPO_KEYS for k in keys) else st.light, keys, st.removed, ob=obj)
            if obj.mode == "SCULPT" and final and _refresh_toggle():
                _sculpt_refresh(obj)
        st.removed.clear()
        _clamp_state_weights(obj, st)
        obj.update_tag()


def _refresh_toggle() -> bool:
    return bool(_pref("sculpt_refresh_toggle", False))


def _sculpt_refresh(obj) -> None:
    if bpy.app.background:
        return
    with contextlib.suppress(Exception):
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.mode_set(mode="SCULPT")


def commit_edit(obj, label: str = "Edit", deep: bool = True):
    """Edit Mode step by step (Record everything on this object): record what the operation that
    just finished changed, as one step. Without it, Edit Mode is one step per visit. deep False
    (R050, after a move, rotate or scale): the topology is compared by the element counts only."""
    if obj is None or obj.type != "MESH" or obj.mode != "EDIT":
        return None
    st = _STATES.get(obj_uid(obj))
    if st is None or not st.counts:
        return None
    with suspended():
        obj.update_from_editmode()
    return commit(obj, label=label, mode="EDIT", full=True, _edit=True, _deep=deep)


# L6: the Edit Mode cap is SETTINGS.edit_steps_max (preference "Edit Mode steps up to", default 300,000)


def _mesh_owned_elsewhere(obj) -> bool:
    try:
        return datarec.mesh_owned_elsewhere(obj)
    except Exception:
        return False


def edit_steps_on(obj) -> bool:
    try:
        return (datarec.is_tracked(obj) and adapters.kind_on("edit_steps")
                and len(obj.data.vertices) <= SETTINGS.edit_steps_max and not datarec.mesh_owned_elsewhere(obj))
    except Exception:
        return False


def _takes_strokes(o) -> bool:
    """False: commit(o) records no stroke (Multires), so a stroke on another user of its mesh would be lost."""
    return not multires.active(o) and not _blocking(o)


_STEPS_ON: dict = {}                    # seq of a step -> session_uid of the mesh it was made on
MOVED = "moved"                         # extra: this step was the first one on another mesh than the step before it


def _other_mesh_before(uid, h, me) -> bool:
    """Was uid's last step before the cursor made on another mesh than me? The steps after it go with the next stroke."""
    last = next((e for e in reversed(h.entries[:h.cursor]) if e.target == uid and e.meta.get("kind") != DATA), None)
    return last is not None and _STEPS_ON.get(last.seq, me.session_uid) != me.session_uid


def _was_elsewhere(ou, h, me) -> bool:
    """#641: does ou's history hold steps of another mesh than me? A jump over another user's stroke on me would cross
    them too, and write that mesh's shape into me: such a history takes no strokes of others."""
    return _other_mesh_before(ou, h, me) or any(
        e.target == ou and (e.meta.get("extra") or {}).get(MOVED) for e in h.entries[:h.cursor])


def _shared_owner(obj, uid):
    """D104: the object whose history records obj's mesh when obj shares it with others (a linked
    duplicate, Alt+D): the one that already has a history for it. None if obj's mesh is its own, or
    no other user of it has a history yet."""
    me = getattr(obj, "data", None)
    if me is None or me.users < 2 or getattr(obj, "library", None) is not None:
        return None
    h = _REG.history_for(uid)
    if h is not None and h.members and h.members[0] != uid:
        o = find_object(h.members[0])
        if o is not None and o.data == me and _takes_strokes(o) and not _was_elsewhere(h.members[0], h, me):
            return o, h.members[0]
    if h is not None and any(e.target == uid for e in h.entries):
        return None                       # obj records this mesh itself
    best = None
    for o in bpy.data.objects:
        if o == obj or o.type != "MESH" or o.data != me or o.library is not None:
            continue
        ou = obj_uid(o)
        ho = _REG.history_for(ou) if ou else None
        if ho is None or not ho.entries or ou in _REG.disabled or not _takes_strokes(o) or _was_elsewhere(ou, ho, me):
            continue
        key = (o.name,)
        if best is None or key < best[0]:
            best = (key, o, ou)
    return (best[1], best[2]) if best else None


# #597: a step's difference is only applied to the state it was made against. While _STATES[uid] is the mesh another
# user of it (or Blender's undo) left, the state uid's own history left at its cursor is kept here:
# uid -> (history uid, MeshState, or None: not known, the file was saved without it, session_uid of its mesh)
_OWN: dict = {}
OWN_UNKNOWN_TEXT = ("'{obj}' shares its mesh, and the file doesn't hold the shape its steps start from: they stay in the "
                    "list, but the mesh wasn't changed")


def _own_steps(uid):
    """uid's history if it holds steps of uid's mesh, else None."""
    h = _REG.history_for(uid)
    return h if h is not None and any(e.target == uid and e.meta.get("kind") != DATA for e in h.entries) else None


def _kept(uid) -> bool:
    if uid in _OWN and getattr(_own_steps(uid), "uid", None) != _OWN[uid][0]:
        del _OWN[uid]                    # reset or joined to another history since
    return uid in _OWN


def keep_own(uid) -> None:
    """Call before uid's state becomes a mesh that no step of its history made."""
    h, st = _own_steps(uid), _STATES.get(uid)
    if h is not None and st is not None and st.counts and not _kept(uid) and not datarec._of_mesh_left(h, uid):
        s = st.to_snapshot()
        ob, ptr = find_object(uid), datarec._MESH_OF.get(uid)       # Ctrl+L: ob can use another mesh by now
        me = next((m for m in bpy.data.meshes if m.as_pointer() == ptr), None) or idmap.find(st.values.get(("rna", "data"))) \
            or getattr(ob, "data", None)        # Blender's undo: ob uses the mesh of the place it went to, st is of the other
        _OWN[uid] = (h.uid, MeshState(s.counts, s.arrays), getattr(me, "session_uid", None))


def _own_here(ob, uid) -> bool:
    """Is uid's state kept, known, and of the mesh ob uses now? Only that mesh may be written with it."""
    return ob is not None and _kept(uid) and _OWN[uid][1] is not None and ob.data.session_uid == _OWN[uid][2]


def _back_to_own(uid, st) -> bool:
    """st is again what uid's history left at its cursor. False: not known."""
    own = _OWN.pop(uid)[1]
    if own is not None:
        st.set_snapshot(own.to_snapshot())
    return own is not None


def own_step(uid, st, step, observe):
    """A change of the mesh, as a step of uid's history: against the state that history is at, not the one shown."""
    if step is None or not _kept(uid):
        return step
    if _back_to_own(uid, st):
        return observe()
    _wall_off(_REG.history_for(uid), uid)
    return step


def own_state(uid):
    """The state uid's history left at its cursor, or None: not known."""
    return _OWN[uid][1] if _kept(uid) else _STATES.get(uid)


def walk_own(h, pos: int, keep: bool = True) -> None:
    """h's cursor goes to pos with Blender's undo, which wrote the meshes: the kept states go with it."""
    for m in h.members if keep else ():
        ob = find_object(m)
        if ob is not None and ob.type == "MESH" and ob.data.users > 1:
            keep_own(m)
    kept = {m: own_state(m) for m in h.members if _kept(m) and own_state(m) is not None}
    if kept and h.cursor != pos:
        loose = set(h.loose)
        with contextlib.suppress(WrongBase):
            h.goto(pos, kept, join_hook=_join_hook, final=False)
        h.loose = loose
        if h.cursor != pos:
            _OWN.update((m, (h.uid, None, None)) for m in kept)      # it stopped on the way: not known any more
    h.cursor = pos


def _shows_mesh_of(st):
    """An object that uses the mesh st's values name, or None: st is of an object that is gone."""
    me = idmap.find(st.values.get(("rna", "data"))) if st is not None and st.counts else None
    return next((o for o in bpy.data.objects if o.data == me), None) if isinstance(me, bpy.types.Mesh) else None


def _others_take(ob, uid, me=None) -> None:
    """uid's state was written to a mesh others use: they see it, and record no step for it. me: uid's object is gone."""
    me = me or ob.data
    if me is not None and (ob is None or me.users > 1):
        for o in bpy.data.objects:
            ou = any_uid(o) if o != ob and o.data == me else None
            if ou and ou in _STATES and _STATES[ou].counts:
                _take_mesh(ou, uid)


def _show_own(ob, uid, st, final: bool, meshes: dict) -> None:
    """The mesh shows what uid's history left at its cursor (st is it, after this)."""
    was = MeshState(st.counts, st.arrays)
    if not _back_to_own(uid, st):
        return
    a, b = was.arrays, st.arrays
    keys = ({k for k in b if not np.array_equal(a[k], b[k], equal_nan=False)} if was.counts == st.counts and set(a) == set(b)
            and all(a[k].shape == b[k].shape for k in b) else {"__TOPO__"})
    if keys & set(meshio.TOPO_KEYS):
        keys = {"__TOPO__"}
    if not keys:
        return
    meshes.setdefault(uid, [mesh_fingerprint(ob), None, ob.data.session_uid])
    editor = ob if ob.mode == "EDIT" else _mesh_editor(ob)
    for mode in (("OBJECT", "EDIT") if editor is not None else ("",)):
        if mode:
            with suspended(), bpy.context.temp_override(object=editor, active_object=editor):
                bpy.ops.object.mode_set(mode=mode)
        if mode != "EDIT":
            _write_state(ob, st, keys, final)
            _after_mesh_write(ob)
            _others_take(ob, uid)
            meshes[uid][1] = mesh_fingerprint(ob)


def _show_newest(uids, final: bool, meshes: dict, ends: bool) -> None:
    """After a jump, a mesh with several histories shows the newest step at their cursors (ends: only with all of
    them at their end)."""
    if not _OWN:
        return                          # only a kept state is ever shown here
    done = set()
    for uid in uids:
        ob = find_object(uid)
        if ob is None or ob.type != "MESH" or ob.data.users < 2 or ob.data.name in done:
            continue
        done.add(ob.data.name)
        best, n, end = None, 0, True
        for o in bpy.data.objects:
            u = any_uid(o) if o.data == ob.data else None
            h = _own_steps(u) if u else None
            if h is None:
                continue
            at = [(i < h.cursor, e.meta.get("seq", 0)) for i, e in enumerate(h.entries)
                  if e.target == u and e.meta.get("kind") != DATA]
            before = [s for p, s in at if p]
            key = (1, before[-1]) if before else (0, -at[0][1])
            n, end = n + 1, end and h.cursor == len(h.entries)
            best = max(best or (key, u, o), (key, u, o), key=lambda x: x[0])
        if n > 1 and (end or not ends) and _own_here(best[2], best[1]):
            _show_own(best[2], best[1], _STATES[best[1]], final, meshes)


def _own_at(h) -> int:
    """The number of the step h's cursor is after: a kept state read from a file is the one after that step."""
    return h.entries[h.cursor - 1].seq if h.cursor else 0


def _mesh_saved(name, n, mu):
    """The mesh a kept state was saved for: by its own id, or without one by its name and number of points."""
    found = [me for me in bpy.data.meshes if me.library is None and (
        idmap.uid_seen(me) == mu if mu else me.name == name and n in (None, len(me.vertices)))]
    return found[0] if len(found) == 1 else next((me for me in found if me.name == name), None)


_OWN_BLOB: list = [None, None]       # what own_to_bytes last wrote: what it was made from, and the blob (an Entry)


def own_to_bytes() -> bytes:
    """The kept states for the file, as one step blob: uid -> [history uid, _own_at, _mesh_saved's arguments]. One
    without a snapshot isn't known. Made again only when something in it changed: every save calls this."""
    saved = {me.session_uid: [me.name, None if me.is_editmode else len(me.vertices), idmap.uid_seen(me)]
             for me in bpy.data.meshes if me.library is None}
    own = {u: _OWN[u] for u in list(_OWN) if _kept(u)}
    extra = {u: [hid, _own_at(_REG.histories[hid]), saved.get(me)] for u, (hid, _st, me) in own.items()}
    states = {u: st for u, (_hid, st, _me) in own.items() if st is not None}
    # walk_own changes a kept state in place, so its contents are compared
    key = (extra, {u: (dict(st.counts), st.checksums(), {k: a.dtype.str for k, a in st.light.items()})
                   for u, st in states.items()})
    if key != _OWN_BLOB[0]:
        entry = Entry(step=Step(seq=0, label="", mode="OBJECT", target="", time=0.0, kind=DATA, extra={
            "own": extra, SNAPSHOTS_KEY: {u: st.to_snapshot() for u, st in states.items()}}))
        entry.pack()
        _OWN_BLOB[:] = key, entry
        if packer is not None and states:
            packer.queue_recompress([entry])        # smaller when the user is idle, as every full state in the list
    return _OWN_BLOB[1].to_bytes()


def _made_on(obj, uid, st):
    """[the user whose steps made the mesh obj's first mesh step is recorded on, _own_at of its history, st's sums]. The
    file has no kept state for an object without mesh steps, so the crash journal says it (#597)."""
    if obj.data.users > 1 and _own_steps(uid) is None:
        for o in bpy.data.objects:
            u = any_uid(o) if o != obj and o.data == obj.data else None
            h = _own_steps(u) if u else None
            if h is not None and h is not _REG.history_for(uid) and not _kept(u):
                return [u, _own_at(h), st.checksums()]
    return None


def _own_from_journal(made_on: dict) -> None:
    """made_on: uid -> _made_on of its first mesh step, in the order they were recorded (one can start from another)."""
    for uid, (by, seq, sums) in made_on.items():
        h, hb, ob, other = _own_steps(uid), _own_steps(by), find_object(uid), find_object(by)
        if None in (h, hb, ob, other) or h is hb or ob.data != other.data:
            continue
        first = next(i for i, e in enumerate(h.entries) if e.target == uid and e.meta.get("kind") != DATA)
        if first < h.cursor:
            continue
        src = own_state(by) if _kept(by) else ensure_state(other)
        pos = next((i for i, e in enumerate(hb.entries, 1) if e.seq == seq), None) if seq else 0
        if src is None or pos is None:
            continue
        s, was, loose = src.to_snapshot(), hb.cursor, set(hb.loose)
        st = MeshState(s.counts, s.arrays, dict(src.values))
        try:
            hb.goto(pos, {by: st}, join_hook=_join_hook, final=False)
            if hb.cursor == pos and sums.items() <= st.checksums().items():
                _OWN[uid] = (h.uid, MeshState(st.counts, st.arrays), ob.data.session_uid)
                for p in range(first + 1):          # noted there was the mesh of the save, which no step of uid starts from
                    h.sums.get(uid, {}).pop(h._id(p), None)
                h.note(uid, _OWN[uid][1])
        except Exception as e:      # as without the note: the jump asks before it writes
            log.error_once(("made_on", str(e)), f"the shape a recovered step was made on can't be made: {e}", e)
        finally:
            hb.cursor, hb.loose = was, loose


def own_after_load(saved=None, made_on=None) -> None:
    """_own_after_load, and what the crash journal says about the steps that came back."""
    _own_after_load(saved)
    _own_from_journal(made_on or {})


def _own_after_load(saved) -> None:
    """saved: own_to_bytes() of the opened file; whoever isn't in it was at the state the mesh shows. A file without
    it holds one mesh: it is the state of the user with the newest step, the others' isn't known."""
    _OWN.clear()
    if saved is not None:
        try:
            extra = step_from_bytes(saved).extra
            for u, (hid, at, mesh) in extra["own"].items():
                h, s, me = _own_steps(u), extra[SNAPSHOTS_KEY].get(u), _mesh_saved(*mesh) if mesh else None
                if h is not None and h.uid == hid:
                    known = s is not None and me is not None and at == _own_at(h)   # else the cursor isn't where it was
                    _OWN[u] = (hid, MeshState(s.counts, s.arrays) if known else None, getattr(me, "session_uid", None))
            return
        except Exception as e:
            _OWN.clear()
            log.error_once(("own", str(e)), f"the kept states of shared meshes are unreadable: {e}", e)
    by = {}
    for o in bpy.data.objects:
        u = any_uid(o) if o.type == "MESH" and o.data.users > 1 else None
        h = _own_steps(u) if u else None
        if h is not None:
            seqs = [e.meta.get("seq", 0) for e in h.entries[:h.cursor] if e.target == u and e.meta.get("kind") != DATA]
            by.setdefault(o.data.name, []).append((seqs[-1] if seqs else -1, u, h.uid))
    for users in by.values():
        for _s, u, hid in sorted(users)[:-1]:
            _OWN[u] = (hid, None, None)


def _take_mesh(uid, owner) -> None:
    """D104: uid's recorded mesh is its owner's. Its values stay its own: with one table for both, the next step of
    each object took the other's name (#500)."""
    keep_own(uid)
    mine, st = _STATES.get(uid), _STATES[owner]
    new = _STATES[uid] = MeshState(st.counts, st._arrays, mine.values if mine is not None else None)
    new._topo = st._topo


def _leave_shared(obj, uid) -> None:
    """D104: obj was in another object's history only through a shared mesh, and has its own mesh now
    (Make Single User, the owner's mesh replaced): it leaves that history and starts its own."""
    h = _REG.history_for(uid)
    if h is None or len(h.members) < 2 or h.members[0] == uid or getattr(obj, "data", None) is None:
        return
    if obj.data.users > 1 or any(e.target == uid for e in h.entries):
        return
    _REG.remove_object(uid)
    _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": h.enabled,
                      "morph_target": h.morph_target})
    ensure_state(obj, refresh=obj.mode != "EDIT")


def commit(obj, label: str | None = None, mode: str | None = None, full: bool = False, _edit: bool = False,
           _mr_step=None, _deep: bool = True, _pause_end: bool = False, _from: tuple = (),
           _undo: bool = False, _switch: dict | None = None):
    """Record what changed on obj since the last commit as ONE step. Returns the Step or None. _undo: Blender's undo
    or redo changed it, not the user: never a step. _switch: the states of datarec.stroke_through, for the step."""
    if obj is None or obj.type != "MESH":
        return None
    uid = obj_uid(obj, create=True)
    _DIRTY.pop(uid, None)
    _STROKE_SEEN.discard(uid)
    if _mr_step is None and multires.active(obj):
        return None      # a Multires object: its step is the visit's (multires.end_visit), never a stroke's
    if not _edit and obj.mode != "EDIT":
        _leave_shared(obj, uid)
        shared = _shared_owner(obj, uid)
        if shared is not None and shared[1] not in _from:      # two copies can name each other
            # D104: one mesh, one history. The step is the owner's (it writes the one mesh); obj
            # joins that history, so its slider shows it too.
            o, ou = shared
            ho = _REG.history_for(ou)
            if _REG.history_for(uid) is not ho and uid not in _REG.disabled:
                _REG.attach(uid, ho)
                _journal("META", {"hist": ho.uid, "members": list(ho.members), "enabled": ho.enabled,
                                  "morph_target": ho.morph_target})
            if ou not in _STATES or not _STATES[ou].counts:
                ensure_state(o, refresh=True)
                _take_mesh(uid, ou)
                return None
            step = commit(o, label=label, mode=mode or obj.mode, full=full, _from=(*_from, uid), _undo=_undo)
            _take_mesh(uid, ou)
            return step
        old = _STATES.get(uid)
        if obj.data.users > 1 and not _undo and _switch is None and (sw := datarec.stroke_through(obj, uid)):
            step = None
            try:
                step = commit(obj, label, mode, full, _edit, _mr_step, _deep, _pause_end, _from, _undo, sw)
            finally:
                if step is None:
                    _STATES[uid] = old      # no stroke: its state is still of the mesh it left
                else:
                    _OWN.pop(uid, None)
            return step
    if _in_edit(obj) and not _edit:
        return None  # Edit Mode changes are grouped and recorded when leaving Edit Mode
    if (mode or obj.mode) == "TEXTURE_PAINT" and not texture_on():
        return None
    if uid in _REG.disabled or is_excluded(obj):
        return None
    mode = _shared(mode or obj.mode)
    st = _STATES.get(uid)
    if st is not None and multires.MR_KEY in st.light and _mr_step is None:
        st = ensure_state(obj, refresh=True)      # the state held a Multires snapshot: read the mesh again
    if st is None or not st.counts:          # no mesh baseline yet (or data values only)
        ensure_state(obj, refresh=True)
        return None
    if _blocking(obj) and not _pause_end:
        if not _keep_paused_baseline(obj, uid, st):
            ensure_state(obj, refresh=True)
        return None
    if uid in _PAUSED:                       # D153: the paused visit ends here: everything it changed, one step
        _PAUSED.discard(uid)
        full = True
        label = DYNTOPO_VISIT_LABEL
    h = _REG.history_for(uid)
    full = full or h is not None and uid in h.loose  # what Blender's undo left is recorded too
    if h is not None and (not h.enabled or h.held()):
        return None
    if h is not None and h.waits:            # only a real change goes after them, entering a mode is none
        return h.step(len(h.entries) - 1) if _changed_while_paused(obj, uid) and after_recovered(h, label, True) else None
    if h is None and mode not in RECORD_MODES and not _edit and not extras_on(obj):
        # Only a sculpt or paint stroke starts a history. Leaving Edit Mode on an object without
        # one (for example a file saved in Edit Mode) just takes a new baseline. An object recorded
        # with Record everything records the visit (D50).
        ensure_state(obj, refresh=True)
        return None
    if label is None:
        label = {"SCULPT": "Sculpt", "VERTEX_PAINT": "Vertex Paint", "WEIGHT_PAINT": "Weight Paint", "TEXTURE_PAINT": "Texture Paint",
                 "EDIT": "Edit Mode"}.get(mode, "Change")
        with contextlib.suppress(Exception):
            ops = bpy.context.window_manager.operators
            if len(ops):
                label = ops[-1].bl_label or label
    label = _shared(label)
    dyn = dyntopo_active(obj)
    if dyn:
        if stroke_running():
            _DIRTY[uid] = time.time()        # never in the middle of a stroke: when it ends
            return None
        if not _flush_dyntopo(obj):
            return None
        full = True                          # Dyntopo changes the topology: compare all of it
    src = None
    if _edit and obj.mode == "EDIT":
        # In Edit Mode the mesh's attributes are the edit-mode layers ("position" isn't one of them):
        # read a plain copy of the mesh instead (update_from_editmode has made it current).
        with suspended():
            src = obj.data.copy()
    try:
        step = _mr_step if _mr_step is not None else _observe(obj, st, full, label, mode, me=src, deep=_deep)
        if uid not in _NATIVE_PENDING:
            step = own_step(uid, st, step, lambda: _observe(obj, st, True, label, mode, me=src))
    finally:
        if src is not None:
            with suspended():
                bpy.data.meshes.remove(src)
    native = uid in _NATIVE_PENDING
    _NATIVE_PENDING.discard(uid)
    if step is None and h is not None and full:
        h.settle(uid, st)                    # the mesh is what its state says again
    if step is None or h is not None and not native and datarec.only_left(h, uid, st, step):
        return None
    was = bool(_DYN_LAST.get(uid))
    if dyn or was:                           # D145: going back and forward puts Dyntopo on or off with it
        step.extra = dict(step.extra or {})
        step.extra["dyn"] = [int(was), int(dyn)]
    _DYN_LAST[uid] = dyn
    if h is not None and native:
        # Native undo / redo / F9 redo moved the mesh onto a recorded state
        vals = h.off.get(uid, st.values)
        p = None if _kept(uid) else datarec.position_of(h, {uid: (st, vals, step)}, UNDO_DIRECTION[0])
        if p is not None:
            if p < h.cursor:
                _LAST_UNDO_MATCH[0] = time.time()
            h.cursor = p
            UNDO_MOVES[0] += 1
            st.values = vals
            h.off.pop(uid, None)
            _apply_to_state(st, step)
            h.note(uid, st)
            _journal("CURSOR", {"hist": h.uid, "cursor": h.cursor})
            tag_redraw_all()
            return None
        if uid in _WROTE and mode in RECORD_MODES:
            # Blender's undo replayed stroke data recorded before a Hindsight jump: the result is
            # not a real state. Put the mesh back (never record it, never drop later steps).
            _put_back_after_native_undo(obj, st, step)
            return None
        if mode == "EDIT" and _edit:
            # D40: Blender's own Edit Mode undo landed somewhere that isn't next to the cursor (with
            # Global Undo off a jump isn't on Blender's undo). Blender's undo never records a step
            # or drops later ones: put the mesh back and say so.
            _put_back_after_native_undo(obj, st, step, NATIVE_UNDO_EDIT_TEXT)
            return None
        if _undo:
            if _kept(uid):
                _apply_to_state(st, step)       # #597: what is on screen; its history's own state is kept
            else:
                datarec.leave_loose(h, uid, st, step, obj)
            return None
    if h is not None and (h.away() or native and h.future_count()):
        if not keep_later(h):
            return None
        step = _observe(obj, st, True, label, mode, deep=_deep) if _mr_step is None and not _edit else step
        if native:
            step = own_step(uid, st, step, lambda: _observe(obj, st, True, label, mode))
        if step is None:
            return None
    if h is not None:
        fut = h.future_count()
        if fut > 0:
            replace = fut == 1 and time.time() - _LAST_UNDO_MATCH[0] < 3.0
            thr = SETTINGS.truncation_threshold
            if not replace and thr > 0 and fut >= thr:
                # Discard this stroke, ask first; the user repeats the stroke after confirming.
                _revert(obj, st, step)
                _PENDING_TRUNCATE[uid] = fut
                _ask_truncate(fut)
                return None
    else:
        h = _REG.create(uid)
        _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": True,
                          "morph_target": None})
    _number(step)
    at = h.cursor
    if uid not in h.sums:
        h.note(uid, st)
    made_on = _made_on(obj, uid, st)
    if _other_mesh_before(uid, h, obj.data):
        step.extra[MOVED] = True
    if _switch is not None:
        step.extra.update({"mesh": "switched", SNAPSHOTS_KEY: _switch})
    _STEPS_ON[step.seq] = obj.data.session_uid
    removed = h.push(step)
    _apply_to_state(st, step)
    h.note(uid, st)
    if obj.data.users > 1:
        # #409, #597: another user of this mesh may be the one that records it (_MESH_OWNER). It takes the mesh as
        # recorded here, or the operation's end finds the same stroke again and records it a second time there
        ou = datarec._MESH_OWNER.get(obj.data.as_pointer())
        if ou not in (None, uid) and ou in _STATES and _STATES[ou].counts:
            _take_mesh(ou, uid)
    if step.kind != DELTA and obj.mode == "TEXTURE_PAINT" and texture_on():
        refresh_images(obj, st)      # a rebuilt mesh dropped the image baselines
    if step.kind == DELTA and getattr(obj.data, "shape_keys", None) is not None:
        _SHAPES_STALE.add(uid)   # D106: a stroke can change a shape key; read again when leaving
    if removed:
        _journal("TRUNC", {"hist": h.uid, "keep": at})
    if made_on:
        _journal("META", {"hist": h.uid, "made_on": {uid: made_on}})
    entry = h.entries[-1]
    _journal("STEP", {"hist": h.uid, "at": at}, step_payload(entry))
    _enforce(h)
    with contextlib.suppress(Exception):
        datarec.drop_undone_jumps()
    tag_redraw_all()
    return step


def _plays_alone(h, lo: int, hi: int) -> bool:
    """Can entries lo to hi be crossed on the states alone, with nothing made, joined or swapped in Blender?"""
    return not any(e.meta.get("kind") == JOIN or x.get("mesh") is not None or x.get("multires") or x.get("scene")
                   for e in h.entries[lo:hi] for x in (e.meta.get("extra") or {},))


def keep_later(h) -> bool:
    """A change where no position is on screen (Blender's undo left something no step has) goes after the last step, so
    none is cut: the states go there, Blender's data stays, and every difference is recorded from there. False: a step
    in between can't be crossed that way, so the user is asked."""
    n = h.future_count()
    if n and not (_plays_alone(h, h.cursor, len(h.entries)) and h.reach()[1] == len(h.entries)):
        for u in h.members:
            _PENDING_TRUNCATE[u] = n
        _ask_truncate(n)
        return False
    loose = set(h.loose)
    if n:
        states = {m: st for m in h.members if (st := own_state(m)) is not None}
        loose |= {u for u, keys in h.goto(len(h.entries), states, final=False).items() if datarec.split_keys(keys)[0]}
        _journal("CURSOR", {"hist": h.uid, "cursor": h.cursor})
    h.loose = loose                         # compared whole when it is recorded
    h.off.clear()
    for u in h.members:
        datarec.forget_left(u)
        datarec.mark(u, u in loose)
    return True


def _put_back_after_native_undo(obj, st: MeshState, step: Step, text: str = NATIVE_UNDO_TEXT) -> None:
    keys = {d.key for d in step.deltas} | set(st.removed) if step.kind == DELTA else {"__TOPO__"}
    if obj.mode == "EDIT":
        keys = {"__TOPO__"}       # in Edit Mode the edit mesh is written by leaving and entering it
    name = obj.name

    def _later():
        ob = bpy.data.objects.get(name)
        if ob is not None:
            _write_state(ob, st, keys)
            if (h := history_of(ob)) is not None:
                h.loose.discard(obj_uid(ob))
            tag_redraw_all()
        return None
    # Never write meshes or switch modes inside Blender's undo handler: do it right after.
    if bpy.app.background:
        _later()                  # tests call the handler themselves, outside Blender's undo
    else:
        bpy.app.timers.register(_later, first_interval=0.0)
    log.warn(text)
    with contextlib.suppress(Exception):
        flash_status("Hindsight: " + text, 10.0)


def _revert(obj, st: MeshState, step: Step) -> None:
    if step.kind == DELTA:
        _write_state(obj, st, {d.key for d in step.deltas} | set(st.removed))
    else:
        _write_state(obj, st, {"__TOPO__"})


def _ask_truncate(n: int) -> None:
    if bpy.app.background:
        return
    try:
        wm = bpy.context.window_manager
        win = wm.windows[0]
        area = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None)
        region = next((r for r in area.regions if r.type == "WINDOW"), None) if area else None
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.hindsight.confirm_truncate("INVOKE_DEFAULT", count=n)
    except Exception as e:
        log.error_once(("truncate_dialog", str(e)), f"could not show the new-branch dialog: {e}", e)


def confirm_truncate(obj) -> int:
    """User confirmed: drop the future steps. They then repeat their stroke."""
    h = history_of(obj)
    uid = obj_uid(obj)
    _PENDING_TRUNCATE.pop(uid, None)
    if h is None:
        return 0
    at = h.cursor
    n = len(h.truncate_future())
    if n:
        _journal("TRUNC", {"hist": h.uid, "keep": at})
    tag_redraw_all()
    return n


_ENFORCE_COUNT = [0]
MEMORY = {"estimate": 0, "over": False, "warned": False}
MEMORY_TEXT = ("Memory limit passed: the history is using more than {limit} MB. Nothing is dropped. "
               "Raise the limit in Preferences, or save and delete earlier steps to free memory")


def _note_over_limit(over: bool) -> None:
    """The exact size was measured: remember if it is over the limit; say so once."""
    MEMORY["over"] = over
    if over and not MEMORY["warned"]:
        MEMORY["warned"] = True
        text = MEMORY_TEXT.format(limit=int(SETTINGS.memory_limit_mb))
        log.warn(text)
        with contextlib.suppress(Exception):
            flash_status("Hindsight: " + text, 15.0)


def _enforce(h=None) -> None:
    """Keep tiers (packing). Incremental per commit (O(1)); a full pass every 64 commits or when
    the memory estimate crosses the limit, so recording cost does not grow with history length.
    Nothing is ever dropped: past the memory limit only a warning shows (decision 3, #283)."""
    try:
        _ENFORCE_COUNT[0] += 1
        if h is not None and h.entries:
            MEMORY["estimate"] += h.entries[-1].nbytes()
        crossed = MEMORY["estimate"] > int(SETTINGS.memory_limit_mb) * (1 << 20) and not MEMORY["over"]
        if h is not None and _ENFORCE_COUNT[0] % 64 and not crossed:
            k = len(h.entries) - max(0, SETTINGS.raw_steps) - 1
            if k >= 0 and not h.entries[k].is_packed():
                if packer is not None:
                    packer.submit(h.entries[k], SETTINGS.compression)
                else:
                    h.entries[k].pack(SETTINGS.compression)
            return
        stats = {}
        store.enforce(_REG.all(), SETTINGS, packer, stats)
        MEMORY["estimate"] = stats["total"]
        _note_over_limit(stats["over_limit"])
    except Exception as e:
        log.error_once(("store", str(e)), f"history store error: {e}", e)


# ----------------------------------------------------------------------------- mode tracking
def _active():
    try:
        return bpy.context.view_layer.objects.active
    except Exception:
        return None


def _enter(obj) -> None:
    uid = obj_uid(obj, create=True)
    _WROTE.discard(uid)      # entering a mode starts a fresh Blender undo context for it
    if obj.mode == "SCULPT" and multires.active(obj):
        multires.begin_visit(obj)
    h = _REG.history_for(uid)
    st = _STATES.get(uid)
    if _mesh_owned_elsewhere(obj):
        # D39: a linked duplicate's mesh is recorded by its owner; this object starts from the mesh
        # as it is (nothing done through the owner becomes a step here)
        ensure_state(obj, refresh=obj.mode != "EDIT", force=True)
        return
    if obj.mode == "EDIT":
        if st is None or not st.counts:
            ensure_state(obj)
        elif h is not None and h.enabled and edit_steps_on(obj):
            # Edit Mode step by step: changes made outside the history are their own step first,
            # so the first Edit Mode step holds only that operation.
            commit(obj, label="Changes Outside History", mode="OBJECT", full=True, _edit=True)
        return
    if (obj.mode == "WEIGHT_PAINT" and st is not None and st.counts and topo_extras_on(obj)
            and not any(k.startswith(meshio.VG_PREFIX) for k in st.light)):
        # D-f: a state read without weights (a file just loaded) takes them as they are now: the
        # weights of strokes are compared with this baseline, nothing outside a stroke is a step
        refresh_extras(obj, st)
    if h is not None and st is not None and h.enabled and uid not in _REG.disabled:
        # Anything changed while the object was not being tracked becomes one step.
        commit(obj, label="Changes Outside History", mode=obj.mode, full=True)
    else:
        ensure_state(obj, refresh=True)
    if not is_paused(uid):
        refresh_extras(obj)      # D106: weights and shapes as they are now (Weight Paint isn't a step)
    if obj.mode == "TEXTURE_PAINT" and texture_on():
        refresh_images(obj)


def check_mode_transition() -> None:
    if _SUSPEND[0]:
        return
    obj = _active()
    name = obj.name if obj is not None else None
    mode = obj.mode if obj is not None else None
    if _TRACK["name"] == name and _TRACK["mode"] == mode:
        return
    prev = find_object(_TRACK["uid"]) if _TRACK["uid"] else None
    pmode = _TRACK["mode"]
    _TRACK.update(name=name, uid=obj_uid(obj) if obj is not None else None, mode=mode)
    if prev is not None and pmode == "SCULPT" and prev.mode != "SCULPT" and multires.active(prev):
        multires.leave(prev)              # a Multires visit is one step, taken (flush) once Sculpt Mode has ended
    if prev is not None and pmode == "EDIT" and prev.mode != "EDIT":
        if _mesh_owned_elsewhere(prev):
            ensure_state(prev, refresh=True, force=True)    # D39: the mesh's owner records this visit
        else:
            commit(prev, label="Edit Mode", mode="EDIT", full=True)
    elif prev is not None and pmode in RECORD_MODES and obj_uid(prev) in _DIRTY:
        commit(prev, mode=pmode)
    if prev is not None and pmode in RECORD_MODES and prev.mode != pmode and obj_uid(prev) in _SHAPES_STALE \
            and not is_paused(obj_uid(prev)):
        refresh_extras(prev, shapes_only=True)
    if obj is not None and obj.type == "MESH" and mode in TRACK_MODES and (mode != "TEXTURE_PAINT" or texture_on()) \
            and not is_excluded(obj):
        if mode == "VERTEX_PAINT" and not len(obj.data.color_attributes):
            # Blender adds a colour layer on entering Vertex Paint; 5.3 does it after the mode's first
            # update. The mesh is read once it is there, so that layer is never taken for a change.
            _TRACK["mode"] = None
            return
        _enter(obj)
        _TRACK["uid"] = obj_uid(obj)


_GEN = [0]       # counts depsgraph updates, undo and file loads (scrub_info's cache for drawing)


@persistent
def on_depsgraph(scene, depsgraph=None) -> None:
    _GEN[0] += 1           # also while suspended or switched off: what is visible may have changed
    _on_depsgraph(scene, depsgraph)


@guard.guarded("recorder", where="on_depsgraph")
def _on_depsgraph(scene, depsgraph=None) -> None:
    if _SUSPEND[0] and depsgraph is not None:
        datarec.touched(depsgraph)
    if _SUSPEND[0] or depsgraph is None:
        return
    guard.mark_ok("recorder")
    try:
        datarec.on_update(depsgraph)
    except Exception as e:
        log.error_once(("datarec_update", str(e)), f"data recorder error: {e}", e)
    obj = _active()
    if obj is None or obj.type != "MESH":
        check_mode_transition()
        return
    if _mode_recorded(obj.mode):
        data = obj.data
        paint = {i.name for i in meshio.paint_images(obj)} if obj.mode == "TEXTURE_PAINT" else ()
        for u in depsgraph.updates:
            idv = u.id
            orig = getattr(idv, "original", idv)
            if orig == obj or orig == data or (paint and isinstance(orig, bpy.types.Image) and orig.name in paint):
                uid = obj_uid(obj)
                if uid is not None:
                    _DIRTY[uid] = time.time()
                    if stroke_running():
                        _STROKE_SEEN.add(uid)
                break
    check_mode_transition()


@guard.guarded("recorder")
def _tick_once() -> bool:
    check_mode_transition()
    painting = _watch_image_paint()
    multires.flush()
    if _PAUSED:
        end_paused()                         # D153
    ob_ = _active()
    if ob_ is not None and ob_.mode == "SCULPT" and multires.active(ob_) and not stroke_running():
        multires.tick(ob_)
    if _DIRTY and stroke_running():
        return painting   # never split a stroke, even if a slow modifier stack pauses its updates
    if not (_DRAGGED and datarec._operation_running()):      # #500: no step in the middle of a drag
        _commit_dirty(DEBOUNCE)
    return painting


def _commit_dirty(wait: float) -> None:
    now = time.time()
    for uid, t in list(_DIRTY.items()):
        # A stroke that has finished is committed at once, so quick strokes stay separate steps.
        # Changes without a stroke operator (filters run from a menu, scripts) wait for the
        # updates to settle.
        if uid in _STROKE_SEEN or now - t >= wait:
            ob = find_object(uid)
            if ob is None or not _mode_recorded(ob.mode):
                _DIRTY.pop(uid, None)
                _STROKE_SEEN.discard(uid)
                continue
            commit(ob)


# R069: a baseline's topology (edge and corner indices: about 50 MB at 1M vertices) is packed on a helper
# thread while the user is idle; the main thread swaps it in only if the arrays are still the same.
TOPO_PACK_DEFAULT = 8 << 20      # bytes of topology before packing pays (a mesh of about 150k vertices)
TOPO_PACK_MIN = [TOPO_PACK_DEFAULT]
TOPO_PACK_IDLE_S = 2.0           # seconds without a stroke or jump before packing starts
_PACKING: dict = {}              # uid -> (MeshState, job, future) being packed
_PACK_EXEC = [None]


def baseline_bytes() -> int:
    """What the baselines of the recorded meshes hold (packed topology at its packed size)."""
    return sum(st.nbytes() for st in _STATES.values())


def _pack_job(st):
    job = st.pack_job()
    if job is None or sum(a.nbytes for a in job.values()) < TOPO_PACK_MIN[0]:
        return None
    return job


def pack_idle_states(wait: bool = False) -> int:
    """Swap in the packed topology of finished jobs and start the next one (one at a time). wait
    (tests): pack every baseline that can be before returning. Returns how many were swapped in."""
    done = 0
    for uid, (st, job, fut) in list(_PACKING.items()):
        if not (wait or fut.done()):
            continue
        _PACKING.pop(uid, None)
        try:
            packed = fut.result()
        except Exception as e:
            log.error_once(("topo_pack", str(e)), f"could not pack a mesh's topology: {e}", e)
            continue
        if _STATES.get(uid) is st and st.finish_pack(job, packed):
            done += 1
    if wait:
        for uid, st in list(_STATES.items()):
            job = _pack_job(st)
            if job is not None and st.finish_pack(job, topopack.pack_all(job)):
                done += 1
        return done
    if not _PACKING:
        for uid, st in _STATES.items():
            job = _pack_job(st)
            if job is not None:
                ex = _PACK_EXEC[0]
                if ex is None:
                    from concurrent.futures import ThreadPoolExecutor
                    ex = _PACK_EXEC[0] = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hindsight-topo")
                _PACKING[uid] = (st, job, ex.submit(topopack.pack_all, job))
                break
    return done


def _maybe_pack() -> None:
    p = packer
    idle = p._user_idle_for() if p is not None else TOPO_PACK_IDLE_S
    if _PACKING or (idle >= TOPO_PACK_IDLE_S and not _DIRTY and not stroke_running()):
        pack_idle_states()


def tick() -> float:
    """Commits each stroke as it ends (or once updates settle). Never raises."""
    busy = False
    try:
        if _DRAGGED is None:
            addresses.settle()           # a drag that ended without its last jump (closed window, error)
        busy = _tick_once()
        ensure_handlers()
    except Exception as e:
        log.error_once(("tick", str(e)), f"timer error: {e}", e)
    if not busy:
        try:
            _maybe_pack()
        except Exception as e:
            log.error_once(("topo_pack_tick", str(e)), f"could not pack a mesh's topology: {e}", e)
    try:
        datarec.tick()
        busy = busy or bool(datarec._DIRTY)
    except Exception as e:
        log.error_once(("datarec_tick", str(e)), f"data recorder error: {e}", e)
    try:
        from . import movie
        movie.follow_new_steps()        # #107; the camera check has its own timer now (#113, camrig.start)
    except Exception as e:
        log.error_once(("movie_follow", str(e)), f"Movie Mode error: {e}", e)
    return 0.02 if (_DIRTY or busy) else 0.1


OP_GROUP = [None]             # [first step number] while one operator's changes are recorded (D52)
UNDO_DIRECTION = ["undo"]      # which way Blender's last undo or redo went (see commit, datarec.on_undo)
UNDO_MOVES = [0]               # histories moved by Blender's undo or redo: Movie Mode's Step value follows (#107)


@persistent
@guard.guarded("undo_sync")
def on_undo(*_a) -> None:
    """After Blender's undo."""
    UNDO_DIRECTION[0] = "undo"
    _after_native_undo()


@persistent
@guard.guarded("undo_sync")
def on_redo(*_a) -> None:
    """After Blender's redo."""
    UNDO_DIRECTION[0] = "redo"
    _after_native_undo()


def _after_native_undo() -> None:
    """Compare the mesh with our state (commit() detects the match)."""
    _GEN[0] += 1
    try:
        idmap.restore_after_undo()        # D42: ids set after Blender's undo push come back first
    except Exception as e:
        log.error_once(("restore_ids", str(e)), f"could not restore ids after undo: {e}", e)
    _UID_CACHE.clear()
    _NATIVE_PENDING.update(_STATES.keys())   # objects in other modes are checked on their next commit
    # D53: Hindsight's jumps on Blender's undo are matched first; an object whose history that moved
    # is where it belongs and isn't compared again (in Edit Mode that compare would undo the undo)
    moved = set()
    try:
        moved = datarec.on_undo(UNDO_DIRECTION[0]) or set()
    except Exception as e:
        log.error_once(("datarec_undo", str(e)), f"data recorder error after undo: {e}", e)
        for h in _REG.histories.values():
            h.loose.update(m for m in h.members if m in _STATES and _STATES[m].counts)   # not looked at: written whole
    for h in _REG.histories.values():
        if h.uid in moved:                   # also when another object is active
            _NATIVE_PENDING.difference_update(h.members)
    obj = _active()
    h = history_of(obj) if obj is not None else None
    if h is not None and h.uid in moved:
        return
    if obj is not None and obj.type == "MESH" and obj.mode in RECORD_MODES:
        if obj_uid(obj) in _STATES:
            commit(obj, _undo=True)
    elif obj is not None and obj.type == "MESH" and obj.mode == "EDIT" and edit_steps_on(obj):
        if obj_uid(obj) in _STATES:
            if h is not None and obj_uid(obj) in h.loose:
                _NATIVE_PENDING.add(obj_uid(obj))      # every edit is a step here, so this one is Blender's: put back (D40)
            commit_edit(obj, "Edit")


_HANDLERS = (("depsgraph_update_post", on_depsgraph), ("undo_post", on_undo), ("redo_post", on_redo))


def ensure_handlers() -> list:
    """Re-install any recorder handler that went missing (another add-on or script removed it).
    Returns the names that had to be re-added."""
    added = []
    for name, fn in _HANDLERS:
        hl = getattr(bpy.app.handlers, name)
        if fn not in hl:
            hl.append(fn)
            added.append(name)
    return added


def handlers_installed() -> dict:
    return {name: fn in getattr(bpy.app.handlers, name) for name, fn in _HANDLERS}


@persistent
def on_load_post(*_a) -> None:
    global _DRAGGED
    _DRAGGED = None                 # a drag ends with its file
    _GEN[0] += 1
    added = ensure_handlers()
    if added:
        log.warn("recorder handlers were missing after loading a file and were re-installed: "
                 + ", ".join(added))


# ----------------------------------------------------------------------------- playback
def _join_hook(step, forward, states):
    try:
        from . import joinsep
        return joinsep.join_hook(step, forward, states)
    except ImportError:
        st = states.get(step.target)
        if st is not None:
            st.set_snapshot(step.after if forward else step.before)
        return None


def _find_any(uid):
    """An object by uid, or any other recorded datablock (a scene, ...)."""
    ob = find_object(uid)
    if ob is not None:
        return ob
    try:
        return idmap.find(uid)
    except Exception:
        return None


def _scene_history(h) -> bool:
    """#110: the history of a scene that is gone at its cursor: the step before it deleted the scene, or the
    step after it makes it (a scene can't change while it's gone, so no other step is between)."""
    return any(0 <= i < len(h.entries) and isinstance(m := h.entries[i].meta, dict)
               and isinstance(x := m.get("extra"), dict) and "scene" in x for i in (h.cursor - 1, h.cursor))


def _after_mesh_write(ob) -> None:
    try:
        adapters.after_mesh_write(ob)      # D108: UV map flags, once the UV maps exist again
    except Exception as e:
        log.error_once(("after_mesh_write", str(e)), f"could not finish restoring {ob.name}: {e}", e)


STOPPED_TEXT = "You can't go {way} past step {n}: a newer Hindsight saved a step there that this version can't read"


def _multires_stops(h, pos: int) -> list:
    """D221: where a jump to pos stops on its way: just past the last Multires step it crosses, if a delta
    step follows it (before a whole mesh). The snapshot is written and read back there, so the deltas apply to
    the mesh, not to zeros (the state held the snapshot alone); a snapshot before it is written over anyway."""
    fwd = pos > h.cursor
    stop, delta = None, False
    for i in (range(h.cursor, pos) if fwd else range(h.cursor - 1, pos - 1, -1)):
        m = h.entries[i].meta
        m = m if isinstance(m, dict) else {}
        if (m.get("extra") or {}).get("multires"):
            stop, delta = (i + 1 if fwd else i), False
        elif m.get("kind") == "TOPO":
            stop = None                      # a whole mesh again
        elif m.get("kind") == "DELTA":
            delta = True
    return [stop] if stop is not None and delta else []


DAMAGED_TEXT = "You can't go {way} past step {n}: the mesh saved in the step there is damaged"
GONE_TEXT = "You can't go {way} past step {n}: the mesh used there is no longer in the file"


NO_MEMORY_TEXT = "There wasn't enough memory to go past step {n}. Nothing is lost: close something and try again"
WAITS_TEXT = "There isn't enough memory to record your change yet. Close something: it is tried again by itself"
# D221: a Multires snapshot is a mesh datablock, not arrays
History.adds_up = staticmethod(lambda counts, arrays: arrays.keys() == {multires.MR_KEY} or meshio.adds_up(counts, arrays))


def _put_right(h, at: dict) -> None:
    """The one repair after a jump that failed: the cursor where it was before the part that failed (at, _crossings)
    and every state as Blender has it. An object that left the mesh its state is of (#156, #157) gets back the state it
    had: Blender shows another mesh for it. So does one whose mesh wasn't its state's already (loose)."""
    if h.cursor == at["cursor"]:
        h.half &= at["half"]            # Blender has what the cursor says: nothing stays half crossed
    h.cursor = at["cursor"]
    h.loose |= at["loose"]
    for m, st in at["states"].items():
        idb = _find_any(m)
        if idb is None:
            continue
        if m in at["held"]:
            st.set_snapshot(at["held"][m])
        elif isinstance(idb, bpy.types.Object) and not datarec.mesh_owned_elsewhere(idb):
            st = at["states"][m] = refresh_state_any_mode(idb)
        if st.values:
            st.values = datarec.capture(idb)


OWNER_EDITED_TEXT = ("'{obj}' crossed steps that change the topology of the mesh '{owner}' records now: they weren't "
                     "written, so '{owner}' keeps its changes of it")


def _elsewhere(owner: str, ob, h, b: int, goals: dict) -> bool:
    """#303: at the steps h just crossed (from b to its cursor) of a global jump, owner, which recorded ob's mesh
    before the jump, isn't on that mesh: it left it already, or the jump takes it (goals: history -> position) over a
    change of mesh made before those steps (after them, going back). The path is the order the steps were made in,
    not the order the histories are moved in"""
    o = find_object(owner)
    if o is None:
        return False
    if o.data is not ob.data:
        return True
    oh = _REG.history_for(owner)
    goal = goals.get(id(oh), oh.cursor) if oh is not None else None
    part = [e.seq for e in h.entries[min(b, h.cursor):max(b, h.cursor)]]
    if goal is None or goal == oh.cursor or not part:
        return False
    changes = [e.seq for e in oh.entries[min(goal, oh.cursor):max(goal, oh.cursor)]
               if (e.meta.get("extra") or {}).get("mesh")]
    return any(c < max(part) for c in changes) if goal > oh.cursor else any(c > min(part) for c in changes)


def _left_before(owner: str, target: str, h, b: int) -> bool:
    """#641: did target leave the mesh between its steps h just crossed (from b to its cursor) and every later step of
    owner on it? By the order they were made in: the change of mesh can be a step of its own, before or after this part"""
    crossed = [e.seq for e in h.entries[min(b, h.cursor):max(b, h.cursor)] if e.target == target and e.meta.get("kind") != DATA]
    oh = _own_steps(owner)
    if not crossed or oh is None:
        return False
    left = next((e.seq for e in h.entries if e.target == target and e.seq >= crossed[0]
                 and (e.meta.get("extra") or {}).get("mesh")), None)
    later = [e.seq for e in oh.entries[:oh.cursor] if e.target == owner and e.meta.get("kind") != DATA and e.seq > crossed[0]]
    return left is not None and bool(later) and left < min(later)


def _owner_merge(ob, target: str, st: MeshState, keys, was, ordered: bool = False,
                 path=None, away: bool = False, b: int | None = None) -> MeshState | None | bool:
    """D204: target's mesh steps written onto a mesh another object records now: that object's state with only what
    the steps changed (was: target's state before them), so its later edits stay and its next tick finds nothing.
    D232: steps that change more (the topology, the counts) are written whole only while that object changed nothing
    of the mesh since (its state is was, its history holds no mesh step), and its state takes them; else False:
    nothing is written. None: target's own state is written (nothing to merge). ordered (#363): a global jump, which
    crosses the steps of both in the order they were made, so only that object's steps up to its cursor count.
    away: these steps change target's mesh too, so that object's edits since were made while target used another. b: the
    cursor of target's history before these steps (_left_before)"""
    owner = datarec._MESH_OWNER.get(ob.data.as_pointer()) if was is not None and ob.type == "MESH" else None
    ost = _STATES.get(owner) if owner not in (None, target) else None
    if ost is None or path is not None and _elsewhere(owner, ob, *path):
        return None
    now, old, theirs = st.light, was.arrays, ost.light
    if not st.removed and ost.counts == st.counts == was.counts and not any(
            k in meshio.TOPO_KEYS or k not in now or k not in old or k not in theirs
            or not now[k].shape == old[k].shape == theirs[k].shape for k in keys):    # "__TOPO__", topology keys
        if not away and any(not np.array_equal(old[k], theirs[k]) for k in keys) and not (
                b is not None and _left_before(owner, target, _REG.history_for(target), b)):
            return None         # #597: the step wasn't made against that state: both in one is a shape the mesh never had
        keep_own(owner)         # #597: its own steps start from the state without this change
        for k in keys:
            i = np.flatnonzero(old[k] != now[k])
            ost._ensure(k)[i] = now[k][i]       # its own copy where a step holds the array (#497)
            ost.sums.pop(k, None)
        return ost
    h = _REG.history_for(target)
    if h is not None and h is _REG.history_for(owner) and _own_steps(owner) is None:
        return None             # #597: what that object changed are target's steps too: target's state holds them
    h = _REG.history_for(owner) if not _kept(owner) else None       # #597: its own state is kept
    mine = ost.arrays
    if (ost.counts != was.counts or set(mine) != set(old) or any(not np.array_equal(mine[k], old[k]) for k in old)
            or h is not None and h is not _REG.history_for(target)      # one history for both: its own jump
            and any(e.meta.get("kind") != DATA for e in (h.entries[:h.cursor] if ordered else h.entries))):
        return False
    keep_own(owner)
    ost.set_snapshot(st.to_snapshot())
    return ost


def _hand_over(uid: str, ob, states: dict) -> None:
    """#303: ob crossed its change of mesh forward, so a mesh it recorded and left is the next user's from here on, as
    the tick after that change made it: else the tick after the jump finds ob as owner of a mesh its state isn't of
    (when the jump brings it back there) and records a switch, which drops the undone steps. And as that tick (D44),
    the next user's state is read from the mesh, which holds every step up to here: its own is of some earlier
    position on the path (it didn't record the mesh), and its later steps would be written from it"""
    here = ob.data.as_pointer()
    tracked = datarec.tracked_uids()
    for ptr in [p for p, u in datarec._MESH_OWNER.items() if u == uid and p != here]:
        # shortcut: walks every object per change of mesh crossed, index the users by mesh if such jumps get slow
        users = sorted((o.name, u, o) for o in bpy.data.objects if o is not ob and o.type == "MESH"
                       and o.data is not None and o.data.as_pointer() == ptr and (u := idmap.uid_of(o)) in tracked)
        if users:
            _name, new, o = users[0]
            datarec._MESH_OWNER[ptr] = new
            if datarec._MESH_OF.get(new) != ptr and o.mode != "EDIT":
                st = ensure_state(o, refresh=True, force=True)
                if new in states:
                    states[new] = st
                if (nh := _REG.history_for(new)) is not None:
                    nh.note(new, st)
                datarec._MESH_OF[new] = ptr
        else:
            del datarec._MESH_OWNER[ptr]


def _crossings(h, pos: int, states: dict, movers, at: dict, final: bool = True):
    """h.goto(pos) in parts, each crossed once the one before it is written (lazily). #157: a step that switches
    which mesh an object's mesh state is of is crossed on its own and writes nothing: what is written before it is
    of the mesh it leaves, what is written after it of the mesh it starts. #375: a change of mesh of an object whose
    mesh steps are crossed too is a part of its own, so each mesh step is written to the mesh it was recorded on, never
    to a later one. D233: at has what was there before the part: the cursor, the mesh state of each of movers and of
    each object written whole (for _owner_merge and _put_right), and the marks of the history"""
    es, fwd = h.entries, pos > h.cursor

    def cross(to):
        at.update(cursor=h.cursor, states=states, loose=set(h.loose), half=set(h.half),
                  held={m: states[m].to_snapshot() for m in set(movers) | h.loose & states.keys()})
        return at["cursor"], h.goto(to, states, join_hook=_join_hook, final=final)
    span = range(min(h.cursor, pos), max(h.cursor, pos))
    edited = {es[i].target for i in span if es[i].meta.get("kind") != DATA}
    kinds = {i: (es[i].meta.get("extra") or {}).get("mesh") for i in span}
    cuts = [i for i in span if datarec.is_switch(es[i].meta) or kinds[i] == datarec.READ or kinds[i] and es[i].target in edited]
    for i in (cuts if fwd else cuts[::-1]):
        near, far = (i, i + 1) if fwd else (i + 1, i)
        yield cross(near)
        step, target = h.step(i) if h.cursor == near else None, es[i].target
        if step is None:
            return                      # a step before the change of mesh, or the change itself, can't be crossed
        stroke = kinds[i] == "switched" and step.kind != DATA       # #641: a stroke that holds the switch before it
        if stroke and fwd and target in states:
            states[target].set_snapshot(step.extra[SNAPSHOTS_KEY]["after"])
            h.note(target, states[target])
        part = cross(far)
        if h.cursor != far:
            return
        if stroke:
            yield part
        if kinds[i] != "switched":
            yield part
            ob = find_object(target)
            # D230: its state is of the mesh it uses now. #303: and going back onto a mesh no other object records: it
            # records it from here on, and its state can be of another mesh (a later change of mesh read that one), so
            # its steps before this one would be undone from the wrong shape. The mesh holds every step up to here
            if ob is not None and (kinds[i] == datarec.READ or not fwd and ob.type == "MESH" and ob.mode != "EDIT"
                                   and datarec._MESH_OWNER.get(ob.data.as_pointer()) in (None, target)):
                states[target] = ensure_state(ob, refresh=True, force=True)
                h.note(target, states[target])
                datarec._MESH_OF[target] = ob.data.as_pointer()
            continue
        if target in states and not (stroke and fwd):       # D197: a DATA step with no records, so its state is set here
            states[target].set_snapshot(step.extra[SNAPSHOTS_KEY]["after" if fwd else "before"])
            h.note(target, states[target])
        ob = find_object(target)
        if fwd and ob is not None:
            datarec._MESH_OF[target] = ob.data.as_pointer()
            _hand_over(target, ob, states)
        else:
            datarec._MESH_OF.pop(target, None)      # its state is of a mesh it doesn't use: read again (D44)
    yield cross(pos)


def _keep_open_edits(uids) -> bool:
    """#386: the open edit of each of these objects in Edit Mode, kept as a step (a jump may leave Edit Mode). Only
    before a jump is planned: that step drops the undone ones, so during it the plan would point past the end"""
    found = False
    for u in uids:
        ob = find_object(u)
        if ob is None or ob.mode != "EDIT":
            continue
        found = True
        with suspended():
            bpy.ops.object.mode_set(mode="OBJECT")
        commit(ob, label="Edit Mode", mode="EDIT", full=True)
        with suspended():
            bpy.ops.object.mode_set(mode="EDIT")
    return found


WRONG_BASE_TEXT = ("Nothing was moved: {name} was changed outside Hindsight's history, "
                   "so going to that step would have damaged it.")


def changed_since(context, everywhere: bool) -> bool:
    """Did Blender's undo leave something that no step has? The next jump writes it back."""
    h = None if everywhere else history_of(_ctx_active(context))
    return any(x.away() for x in (_REG.histories.values() if everywhere else (h,) if h is not None else ()))


def _not_known(h, pos: int) -> bool:
    """#597: would h move, while the shape its mesh steps start from isn't known? It stays, and the person is told."""
    lost = next((m for m in h.members if _kept(m) and own_state(m) is None), None) if pos != h.cursor else None
    if lost is not None:
        tell(OWN_UNKNOWN_TEXT.format(obj=getattr(find_object(lost), "name", "an object")))
    return lost is not None


def _bases_right(moves, final: bool) -> bool:
    """Does every object of a jump hold the data its steps were made from (or get it back)? Asked for all of them
    before the first is moved: a jump happens whole or not at all."""
    for h, pos in moves:
        if _not_known(h, pos):
            return False
        span = h.entries[min(h.cursor, pos):max(h.cursor, pos)]
        for u in {e.target for e in span if e.meta.get("kind", DELTA) == DELTA} | h.loose | h.half:
            ob = find_object(u)
            st = ensure_state(ob) if ob is not None and not _kept(u) else own_state(u)   # the jump can bring it back
            if st is None:
                continue
            try:
                h.check(u, st)
            except WrongBase:
                text = WRONG_BASE_TEXT.format(name=ob.name if ob is not None else "an object")
                log.warn(text)
                if final and not bpy.app.background:
                    bpy.context.window_manager.popup_menu(lambda menu, _c: menu.layout.label(text=text),
                                                          title="Hindsight", icon="ERROR")
                return False
    return True


def _goto_history(h, pos: int, final: bool, acc: dict | None = None) -> dict:
    """_jump, put right when it fails. What moved before the part that failed stays, and acc says so."""
    h.waits = False         # a script that jumps has chosen where to go on (#496)
    at: dict = {}
    try:
        return _jump(h, pos, final, acc, at)
    except Exception:
        if "cursor" in at:
            if h.cursor != at["cursor"]:    # writing failed: what is written already goes back the way it came
                with contextlib.suppress(Exception):
                    _jump(h, at["cursor"], final, _new_acc(), {})
            _put_right(h, at)
            if h.cursor != at["before"]:
                _note_moved(h, acc, at)
        raise


def _note_moved(h, acc: dict, at: dict) -> None:
    """Note in acc where a jump took one history: its cursor and the values before and after."""
    before = at["before"]
    entry = acc["hists"].setdefault(h.uid, [before, h.cursor, h._id(before), h._id(h.cursor)])
    entry[1::2] = h.cursor, h._id(h.cursor)
    for k, v in at["vb"].items():
        acc["vb"].setdefault(k, v)
    acc["va"].update({m: dict(at["states"][m].values) for m in at["tracked"] if m in at["states"]})
    acc["wrote"] = acc["wrote"] or before != h.cursor or bool(acc["meshes"])


def _jump(h, pos: int, final: bool, acc: dict | None, at: dict) -> dict:
    """Move one history to pos and write what changed to Blender. With acc (a global jump), the
    move is noted in acc instead of being pushed onto Blender's undo stack on its own; the caller
    has kept the open edits."""
    multires.flush()
    if acc is None:
        if _keep_open_edits(list(h.members)):
            pos = min(pos, len(h.entries))   # the step asked for can be one the edit dropped
        if not _bases_right([(h, pos)], final):
            return {}
        acc = _new_acc()
        try:
            changes = _goto_history(h, pos, final, acc)
            _show_newest(list(h.members), final, acc["meshes"], True)
            return changes
        finally:                            # also when it failed on the way: what moved is one undo step
            acc["wrote"] = datarec.resolve_missing_refs() or acc["wrote"]
            if final:
                datarec.refresh_mesh_users(jumped=True)    # an edit straight after it is of the mesh there now (#499)
                datarec.settle_strayed()
                _push_jump(acc, acc["vb"], acc["va"])
    pos = max(0, min(int(pos), len(h.entries)))
    lo, hi = h.reach()
    near = max(lo, min(pos, hi))
    stop = datarec.meshes_reach(h, near)
    if stop != near:
        tell(GONE_TEXT.format(way="back" if stop > pos else "forward", n=stop))
        pos = stop
        if acc.get("goals"):
            acc["goals"][id(h)] = pos
    # within reach: a stop past it would never be got to. Record Multires on or off: the restores don't ask either
    stops = _multires_stops(h, max(lo, min(pos, hi)))
    if stops:                                # one jump in parts, one entry on Blender's undo (as global_goto)
        for p in stops:
            _goto_history(h, p, final, acc)
        return _goto_history(h, pos, final, acc)
    states = {}
    for m in list(h.members):
        ob = find_object(m)
        if ob is None:
            other = _find_any(m)
            if other is not None:
                states[m] = datarec.baseline(other, m)
            elif _scene_history(h):
                states[m] = _STATES.setdefault(m, MeshState({}, {}))    # #110: a scene that isn't there
            elif _own_steps(m) is h and _shows_mesh_of(_STATES.get(m)) is not None:
                states[m] = _STATES[m]          # #641: deleted, its mesh is still on screen
            continue
        if ob is not None:
            states[m] = ensure_state(ob)
            if not states[m].values:            # never read (it was gone when the file was opened): whole, not only
                states[m] = datarec.baseline(ob, m)     # the few values of the steps crossed
    tracked = [m for m in h.members if m in datarec.tracked_uids()]
    datarec.put_back(h)
    before = h.cursor
    at.update(before=before, states=states, tracked=tracked,
              vb={m: dict(states[m].values) for m in tracked if m in states})
    changes = {}
    # A jump that may go onto Blender's undo stack: note each recorded mesh before it's written, so
    # Blender's undo of the jump can be told apart from anything else (datarec.on_undo)
    pushing = (final or _DRAGGED is not None) and not IN_HANDLER[0] and datarec.can_push()
    meshes = acc["meshes"]
    for m in states:
        if _own_here(find_object(m), m):
            _show_own(find_object(m), m, states[m], final, meshes)
    # D204: objects whose mesh steps the jump crosses, which may land on a mesh another object records (one it left,
    # #156, #164): they use one now, or (D233) change mesh in between. _owner_merge writes them
    crossed = h.entries[min(h.cursor, pos):max(h.cursor, pos)]
    swapped = {e.target for e in crossed if (e.meta.get("extra") or {}).get("mesh")}
    movers = {e.target for e in crossed if e.meta.get("kind") != DATA and e.target in states}
    movers = {m for m in movers if m in swapped or datarec.mesh_owned_elsewhere(find_object(m))}
    for b, part in _crossings(h, pos, states, movers, at, final):
        for target, keys in part.items():
            changes.setdefault(target, set()).update(keys)
            ob = _find_any(target)
            st = states.get(target) or _STATES.get(target)
            mesh_keys, data_keys = datarec.split_keys(keys)
            if st is not None and adapters.SCENE_NAME in data_keys.get("scene", ()):
                ob = datarec.scene_here(target, ob, st)       # #110: made again, removed or renamed
            gone = ob is None and st is not None and mesh_keys
            if gone:                    # #641: deleted, but its steps are of a mesh another object still shows
                ob, data_keys = _shows_mesh_of(st), {}
            if ob is None or st is None:
                continue
            if not isinstance(ob, bpy.types.Object):
                if data_keys:
                    datarec.write(ob, st, data_keys)
                continue
            # D44: steps that change which mesh the object uses: its mesh steps are of the later mesh, so that one is
            # written (going back, before it goes back to the earlier mesh; going forward, after it uses the later one),
            # unless another object records the later mesh: then they are of the earlier one (#156: Ctrl+L)
            relink_last = False
            if "data" in data_keys.get("rna", ()):
                v = st.values.get(("rna", "data"))
                if isinstance(v, str) and idmap.find(v) is None:
                    datarec.remake_mesh(h, v, h.cursor < b)     # #160: a mesh nothing used, so Blender didn't save it
                later = ob.data if h.cursor < b else idmap.find(v) if isinstance(v, str) else None
                mine = later is None or datarec._MESH_OWNER.get(later.as_pointer()) in (None, target)
                relink_last = (h.cursor < b) == (mine and datarec.next_switch(h, target, max(b, h.cursor)) is None)
                if ob.mode == "EDIT":       # Blender doesn't change the mesh of an object in Edit Mode
                    with suspended(), bpy.context.temp_override(object=ob, active_object=ob):
                        bpy.ops.object.mode_set(mode="OBJECT")
            if data_keys and not relink_last:
                datarec.write(ob, st, data_keys)
            if not mesh_keys:
                if relink_last:
                    datarec.write(ob, st, data_keys)
                _after_mesh_write(ob)
                continue
            # the mesh can be in Edit Mode through the object itself or (D51) through a linked duplicate
            editor = ob if ob.mode == "EDIT" else _mesh_editor(ob)
            if editor is not None:
                with suspended(), bpy.context.temp_override(object=editor, active_object=editor):
                    bpy.ops.object.mode_set(mode="OBJECT")
            # in every mode: without it any undo that left the values alone was taken for this jump's (#446)
            fp = pushing and ob.type == "MESH" and target in datarec.tracked_uids()
            if fp and target not in meshes:
                meshes[target] = [mesh_fingerprint(ob), None, ob.data.session_uid]     # D205: the mesh written
            if ob.type == "MESH":
                _DYN_WANT[target] = _dyn_at(h, pos)
            merged = _owner_merge(ob, target, st, mesh_keys, at["held"].get(target), bool(acc and acc.get("ordered")),
                                  (h, b, acc["goals"]) if acc and "goals" in acc else None,
                                  "data" in data_keys.get("rna", ()), b)
            if merged is not False:
                alone = multires.MR_KEY in st.light
                _write_state(ob, merged or st, mesh_keys, final)
                if gone:
                    _others_take(None, target, ob.data)
                acc["written"].add(target)
                if datarec.TOUCHED[0] is not None:
                    datarec.TOUCHED[0].add(target)
                if alone and final and multires.MR_KEY not in st.light:
                    h.note(target, st)          # the snapshot's mesh, read back
            elif final:
                log.warn(OWNER_EDITED_TEXT.format(obj=ob.name, owner=datarec.mesh_owner_name(ob)))
            _after_mesh_write(ob)
            if fp:
                meshes[target][1] = mesh_fingerprint(ob) if final else None     # a drag: read once, at its end
            if editor is not None:
                with suspended(), bpy.context.temp_override(object=editor, active_object=editor):
                    bpy.ops.object.mode_set(mode="EDIT")
            if relink_last:
                datarec.write(ob, st, data_keys)
        for m in part:                  # #597: back on the mesh its kept state is of, before that mesh's steps are crossed
            if m in states and _own_here(find_object(m), m):
                _show_own(find_object(m), m, states[m], final, meshes)
    for m in states:
        datarec._STRAYED.pop(m, None)       # in Blender again
    datarec.follow(h, before, [m for m in h.members if m not in states])
    # #500: mesh steps crossed while the object was deleted: its mesh waits in the file as it was, for global_goto
    gone = {e.target for e in crossed if e.meta.get("kind") != DATA and find_object(e.target) is None}
    h.loose |= gone
    acc["unwritten"].update(dict.fromkeys(gone, h))
    why = _refused(h, pos) or (NO_MEMORY_TEXT.format(n=h.cursor) if h.cursor != pos else "")
    if why:
        tell(why)
    _note_moved(h, acc, at)
    _journal("CURSOR", {"hist": h.uid, "cursor": h.cursor})
    return changes


# Modal operators that edit the mesh. A jump (which may switch modes for topology steps) must
# never run while one of these is active: Blender 5.1 crashes in SculptPaintStroke::done if the
# object leaves Sculpt Mode mid-stroke (reproduced without Hindsight, see DECISIONS.md).
_STROKE_OPS = frozenset({
    "SCULPT_OT_brush_stroke", "PAINT_OT_vertex_paint", "PAINT_OT_weight_paint", "SCULPT_OT_mesh_filter",
    "SCULPT_OT_cloth_filter", "SCULPT_OT_color_filter", "HINDSIGHT_OT_morph_stroke", "PAINT_OT_image_paint",
})


def stroke_running() -> bool:
    with contextlib.suppress(Exception):
        for win in bpy.context.window_manager.windows:
            for op in getattr(win, "modal_operators", ()):
                if op.bl_idname in _STROKE_OPS:
                    return True
    return False


# A drag of the slider: {"acc", "pre"} of the jump its moves have made so far, so that letting go puts the whole of it
# onto Blender's undo stack. Without that step Blender's Edit Mode undo steps name objects the drag took away: a crash
_DRAGGED: dict | None = None


def begin_drag() -> None:
    global _DRAGGED
    _DRAGGED, datarec.TOUCHED[0] = {}, None
    addresses.settle()


def _new_acc(**kw) -> dict:
    return {"hists": {}, "vb": {}, "va": {}, "meshes": {}, "written": set(), "wrote": False, "unwritten": {}, **kw}


def _push_jump(acc: dict, before: dict, after: dict) -> None:
    """The one place a jump ends, after its last write. Blender's Edit Mode, sculpt and paint undo steps keep names
    and changes only: undoing one, Blender takes the open data to be the newest full step plus the steps after it, and
    doesn't check. So a jump that moved a cursor or wrote anything ends in a full step, whatever mode it is in, or Blender crashes later."""
    addresses.settle()
    if not datarec.can_push():
        addresses.pushed()               # no undo steps
        return
    if not acc["wrote"] or IN_HANDLER[0]:
        return
    for uid, m in list(acc["meshes"].items()):
        if m[1] is None:                 # written by a move of the drag, which reads no fingerprint after it
            ob = find_object(uid)
            if ob is None or ob.type != "MESH":
                del acc["meshes"][uid]
            else:
                m[1] = mesh_fingerprint(ob)
    ob = bpy.context.view_layer.objects.active
    mode = ob.mode if ob is not None else "OBJECT"
    partial = mode.startswith("EDIT") or mode == "TEXTURE_PAINT"      # there Blender pushes a step of the edit alone
    if partial:
        with suspended():
            bpy.ops.object.mode_set(mode="OBJECT")
    if datarec.push_undo():
        addresses.pushed()
        datarec.note_jump(acc["hists"], before, after, acc["meshes"])
        if multires.PUSH_REWRITES and mode == "SCULPT" and multires.active(ob) and obj_uid(ob) in acc["written"]:
            multires.begin_visit(ob)     # only a mesh this jump wrote: strokes no step has yet stay out of the baseline
    if partial:
        with suspended():
            bpy.ops.object.mode_set(mode=mode)


def commit_waiting(hidden: bool = False) -> bool | None:
    """#107: a change the timer hasn't recorded yet becomes a step now, before a jump or a save. True when one
    still waits for memory (datarec.flush_pending). hidden: what is hidden otherwise too, before a jump, or it would
    count as what the jump left"""
    _commit_dirty(0.0)
    if hidden:
        for u in datarec.hidden_otherwise():
            datarec.mark(u, False)
    return datarec.flush_pending()


def goto(context, pos: int, final: bool = True, compared: bool = False) -> None:
    """compared: a later frame of a drag, whose first frame compared the paused objects (bridge_paused)."""
    global _DRAGGED
    last = datarec._JUMPS[-1:]
    try:
        _goto(context, pos, final, compared)
    finally:
        if final:
            _DRAGGED = None
        if datarec.TOUCHED[0] is not None and _DRAGGED is None:     # not where a jump gave up: it left nothing
            pushed = datarec._JUMPS[-1:]
            datarec.jump_ended(pushed[0]["meshes"] if pushed and not (last and pushed[0] is last[0]) else {})
        tag_redraw_all()                     # a jump that failed too: the slider shows where it stands


def _goto(context, pos: int, final: bool, compared: bool) -> None:
    if _movie_locked(context) and not getattr(goto, "_movie", False):
        return
    if stroke_running():
        log.warn("history jump skipped: a stroke is still in progress")
        return
    if _PAUSED:
        end_paused(now=True)                 # D153: a paused Dyntopo visit is a step before any jump
    if _DRAGGED is not None and datarec.TOUCHED[0] is not None:
        _goto_there(context, pos, final, compared)      # #500: nobody can act between two moves of a drag: nothing to compare
        return
    h = history_of(_ctx_active(context))
    if h is not None and not compared and not use_global(context):
        bridge_paused([h])                   # so is what was changed while paused: the jump writes over it
    if commit_waiting(hidden=not compared):  # #107: so is a change still waiting to settle (a filter)
        return
    datarec.TOUCHED[0] = set()
    datarec._RECENT.clear()                  # what comes after a jump is no running change going on (_continue)
    _goto_there(context, pos, final, compared)


def _goto_there(context, pos: int, final: bool, compared: bool) -> None:
    if use_global(context):
        global_goto(context, pos, final, compared)
    else:
        h = history_of(_ctx_active(context))
        if h is None:
            return
        acc = None if _DRAGGED is None else _DRAGGED.setdefault("acc", _new_acc())
        held = _leave_edit_for_push(context, final, keep=not (acc and acc["wrote"]))
        if acc is not None and _keep_open_edits(list(h.members)):
            pos = min(pos, len(h.entries))
        try:
            if acc is None or _bases_right([(h, pos)], final):
                _goto_history(h, pos, final, acc)
        finally:
            if acc is not None:
                acc["wrote"] = datarec.resolve_missing_refs() or acc["wrote"]
                if final:
                    datarec.refresh_mesh_users(jumped=True)    # as in _jump
                    _push_jump(acc, acc["vb"], acc["va"])
            _reenter_edit(context, held)


def _mesh_editor(ob):
    """The object through which ob's mesh is in Edit Mode right now (a linked duplicate), or None."""
    me = getattr(ob, "data", None)
    if me is None or not getattr(me, "is_editmode", False):
        return None
    for o in bpy.context.view_layer.objects:
        if o.data == me and o.mode == "EDIT":
            return o
    return None


def _leave_edit_for_push(context, final: bool, keep: bool = True):
    """A jump that goes onto Blender's undo stack is pushed in Object Mode: in Edit Mode the push
    would keep only the edit mesh, and Blender's undo would later put back stale data for every
    other object. The edit is kept as a step first (as when a jump leaves Edit Mode), unless the
    first move of a drag has done that (keep False: the mesh is the jump's own). Returns the
    object to put back into Edit Mode after the push, or None."""
    ob = _ctx_active(context)
    if not final or IN_HANDLER[0] or not datarec.can_push() or ob is None or ob.mode != "EDIT":
        return None
    obs = [o for o in context.view_layer.objects if o.mode == "EDIT"]
    if not any(datarec.is_tracked(o) for o in obs):
        return None
    with suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
    if keep:
        for o in obs:                       # #500: all left it together, and the jump writes over each of them
            commit(o, label="Edit Mode", mode="EDIT", full=True)
    return ob.name


def _reenter_edit(context, name) -> None:
    if name is None:
        return
    ob = bpy.data.objects.get(name)
    if ob is None or ob.type != "MESH" or ob.mode != "OBJECT" or context.view_layer.objects.active != ob:
        return
    with suspended():
        try:
            bpy.ops.object.mode_set(mode="EDIT")
        except Exception as e:
            log.error_once(("reenter_edit", str(e)), f"could not go back to Edit Mode after a jump: {e}", e)


def mesh_changed(ob, stored) -> bool:
    """Is the object's mesh not the one a stored fingerprint was made of? The stored value says how it was
    made (R060: blake2b without a tag before, "x3:" xxh3-128 now), and the mesh is hashed that way, so a
    value written by an older build still compares; a tag this build doesn't know is never taken as unchanged."""
    algo = meshio.print_algo(stored)
    return algo is None or mesh_fingerprint(ob, algo) != stored


def mesh_fingerprint(ob, algo: str = "x3", me=None) -> str:
    """meshio.fingerprint of an object's mesh (algo "x3" or "blake2b"), also in Edit Mode, its own or a linked
    copy's (read from a copy). me: another mesh, read with the object's extras (D205: one it doesn't use now)."""
    with_ob = ob if extras_on(ob) else None
    if me is not None and me != ob.data:
        return meshio.fingerprint(me, with_ob, algo)
    if not _in_edit(ob):
        return meshio.fingerprint(ob.data, with_ob, algo)
    with suspended():
        ob.update_from_editmode()
        tmp = ob.data.copy()
    try:
        return meshio.fingerprint(tmp, with_ob, algo)
    finally:
        with suspended():
            bpy.data.meshes.remove(tmp)


_GROUPS = {}   # the global timeline's operations and the position on it, kept until they change


def _hist_sig(h):
    return (tuple(h.members), len(h.entries), h.entries[0].seq if h.entries else 0,
            h.entries[-1].seq if h.entries else 0)


def _groups(vis) -> list:
    """globaltl.global_groups, kept between calls: the slider, the header, the sidebar and Movie
    Mode ask for it on every redraw and every frame, and building it walks and sorts every step.
    A step recorded at the end of one history (the usual case) extends the kept groups; anything else
    (a history gains, loses or replaces steps or objects, what is visible changes) builds them again."""
    vis = frozenset(vis)
    sigs = {h.uid: _hist_sig(h) for h in _REG.histories.values()}
    key = (id(_REG), _REG.next_seq, vis, tuple(sorted(sigs.items())))
    if _GROUPS.get("key") == key:
        return _GROUPS["groups"]
    groups = _extend_groups(vis, sigs)
    if groups is None:
        groups = globaltl.global_groups(_REG, vis)
    _GROUPS.clear()
    _GROUPS.update(key=key, groups=groups, vis=vis, reg=id(_REG), sigs=sigs,
                   ver=_GROUPS_VER[0] + 1)
    _GROUPS_VER[0] += 1
    return groups


_GROUPS_VER = [0]


def _extend_groups(vis, sigs):
    """The kept groups with the one step appended since they were built, or None to build again."""
    old = _GROUPS.get("sigs")
    if old is None or _GROUPS.get("vis") != vis or _GROUPS.get("reg") != id(_REG) or set(old) != set(sigs):
        return None
    grown = [u for u in sigs if sigs[u] != old[u]]
    if len(grown) != 1:
        return None
    u = grown[0]
    om, olen, ofirst, olast = old[u]
    m, n, first, last = sigs[u]
    if m != om or n != olen + 1 or (olen and first != ofirst) or last <= olast:
        return None
    h = _REG.histories[u]
    groups = list(_GROUPS["groups"])
    if vis is not None and not (set(h.members) & vis):
        return groups                                    # not on the visible timeline
    if groups and last <= groups[-1][-1][0]:
        return None                                      # not after every kept step: build again
    e = h.entries[-1]
    if h.unknown and is_wall(e._bc[0]):
        return None                                      # #309: what is before it is out of reach now
    item = (e.seq, h.uid, n - 1)
    gk = globaltl._group_key(e)
    if gk != e.seq:                                      # D52: part of an operation already on it
        for gi in range(len(groups) - 1, -1, -1):
            g = groups[gi]
            if globaltl._group_key(_entry(g[0])) == gk:
                groups[gi] = sorted(g + [item])
                return groups
    groups.append([item])
    return groups


def _entry(t):
    _seq, hid, i = t
    return _REG.histories[hid].entries[i]


def _pos_index(groups):
    """globaltl.position_index of the kept groups (R055), built once per version of them."""
    if _GROUPS.get("groups") is not groups:
        return None
    if _GROUPS.get("pidx_ver") != _GROUPS.get("ver"):
        _GROUPS.update(pidx=globaltl.position_index(groups), pidx_ver=_GROUPS.get("ver"))
    return _GROUPS["pidx"]


def _plan_index(groups):
    """globaltl.plan_index of the kept groups (R059), built once per version of them."""
    if _GROUPS.get("groups") is not groups:
        return None
    if _GROUPS.get("plan_ver") != _GROUPS.get("ver"):
        _GROUPS.update(plan=globaltl.plan_index(groups), plan_ver=_GROUPS.get("ver"))
    return _GROUPS["plan"]


def _gpos(vis, groups) -> int:
    return globaltl.global_position(_REG, vis, groups, _pos_index(groups))


def _position(vis, groups) -> int:
    """globaltl.global_position, kept until a cursor moves."""
    key = (_GROUPS.get("ver"), id(groups), tuple(h.cursor for h in _REG.histories.values()))
    if _GROUPS.get("pos_key") != key:
        _GROUPS.update(pos_key=key, pos=_gpos(vis, groups))
    return _GROUPS["pos"]


def _another_meshs_state(h, uid: str) -> bool:
    """#632: a change of mesh was crossed while uid was deleted, so its state is of a mesh it doesn't use now, and what
    it came back with is its place's (or nobody knows better): written whole, that mesh would get the other's shape"""
    ob = find_object(uid)
    ptr = ob.data.as_pointer() if ob.type == "MESH" else None
    if datarec._MESH_OF.get(uid, ptr) == ptr:
        return False
    snap = read_mesh_snapshot(ob)
    return not h.seen(uid) or h.fits(uid, h.cursor, MeshState(snap.counts, snap.arrays))


def _mesh_of_its_place(uid: str, final: bool, acc: dict) -> None:
    """An object the jump brought back has the mesh it was deleted with: it gets its position's, also when its own
    cursor didn't move (the values: datarec._at_their_steps). Before the mesh users are read again: that takes the mesh
    on screen for the state."""
    ob, st, h = find_object(uid), _STATES.get(uid), _REG.history_for(uid)
    if ob is None or st is None or h is None or not st.counts or not h.seen(uid) or not h.enabled or h.held() \
            or h.off or is_excluded(ob) or datarec.mesh_owned_elsewhere(ob):
        return                              # (never seen there: the state can be of another mesh too)
    if idmap.find(st.values.get(("rna", "data")) or "") != ob.data:
        return                              # not the mesh of its place: what is in it is that one's own
    ptr = ob.data.as_pointer()
    if datarec._MESH_OF.get(uid, ptr) != ptr:       # D230: a change of mesh that is read from the mesh was crossed while
        return              # the object was deleted: the state is still the other mesh's, and is read again at the end
    # right as it came when it was seen here, or at a place with no step of the mesh and no change of mesh between
    # (a place can have been seen with two meshes, and the state can be the other one)
    snap, lo, hi = read_mesh_snapshot(ob), h.cursor, h.cursor
    now = MeshState(snap.counts, snap.arrays)

    def same(e):
        return e.target != uid or e.meta.get("kind") == DATA and not (e.meta.get("extra") or {}).get("mesh")
    while lo and same(h.entries[lo - 1]):
        lo -= 1
    while hi < len(h.entries) and same(h.entries[hi]):
        hi += 1
    if any(h.fits(uid, p, now) for p in range(lo, hi + 1)):
        return
    try:
        h.check(uid, st)
    except WrongBase:                       # only this object stays as it came
        log.warn(WRONG_BASE_TEXT.format(name=ob.name))
        return
    h.loose.add(uid)                        # written whole
    _goto_history(h, h.cursor, final, acc)


def global_goto(context, g: int, final: bool = True, compared: bool = False) -> None:
    """Move the global timeline to position g. Steps are undone and redone across histories in
    step-number order (globaltl.transition), and the whole jump is one entry on Blender's undo."""
    if _PAUSED:
        end_paused(now=True)                 # D153
    vis = _visible_uids()
    if not compared:
        bridge_paused([h for h in list(_REG.histories.values()) if not vis.isdisjoint(h.members)])
    groups = _groups(vis)
    old = _gpos(vis, groups)
    drag = _DRAGGED if _DRAGGED is not None else {}
    acc = drag.get("acc") or _new_acc(ordered=True)
    held = _leave_edit_for_push(context, final, keep=not acc["wrote"]) if g != old or acc["wrote"] else None
    # the whole scene before the jump (objects it brings back or removes must not count on the wrong
    # side), for Blender's undo of a final jump only: R057, a drag doesn't read it at every event, only at its first
    pre = drag.get("pre")
    if pre is None and (final or _DRAGGED is not None) and not IN_HANDLER[0]:
        pre = _recorded_values()
    if _DRAGGED is not None:
        _DRAGGED.update(acc=acc, pre=pre)
    moves = globaltl.transition(_REG, g, vis, groups, _plan_index(groups))
    if _keep_open_edits({m for hid, _cur in moves for m in _REG.histories[hid].members}):
        groups = _groups(vis)
        old = _gpos(vis, groups)
        moves = globaltl.transition(_REG, g, vis, groups, _plan_index(groups))
    # an object whose mesh isn't its cursor's is written too when its own cursor doesn't move
    going = {hid for hid, _cur in moves}
    moves = [*moves, *((h.uid, h.cursor) for h in globaltl._visible_histories(_REG, vis)
                       if (h.away() or h.half) and h.uid not in going)]
    moves = [(hid, cur) for hid, cur in moves if hid not in _REG.histories or not _not_known(_REG.histories[hid], cur)]
    if not _bases_right([(_REG.histories[hid], cur) for hid, cur in moves if hid in _REG.histories], final):
        _reenter_edit(context, held)
        return
    acc["goals"] = {id(_REG.histories[hid]): cur for hid, cur in moves if hid in _REG.histories}
    datarec.CAME.clear()
    try:
        for hid, cur in moves:
            h = _REG.histories.get(hid)
            if h is not None and (h.cursor != cur or h.away()):
                _goto_history(h, cur, final, acc)
        for u, h in list(acc["unwritten"].items()):
            if find_object(u) is not None:      # a later history of this jump brought it back
                del acc["unwritten"][u]
                if _another_meshs_state(h, u):
                    h.loose.discard(u)          # it stays as it came: refresh_mesh_users reads its state from it
                else:
                    _goto_history(h, h.cursor, final, acc)
        if datarec.CAME:                        # the mesh they use first, then what is in it
            acc["wrote"] = datarec.resolve_missing_refs() or acc["wrote"]
            for m in dict.fromkeys(datarec.CAME):
                _mesh_of_its_place(m, final, acc)
                ob = find_object(m)     # #645: it was gone while this jump wrote its mesh through another user
                by = datarec._MESH_OWNER.get(ob.data.as_pointer()) if ob is not None and ob.type == "MESH" else None
                if by != m and by in acc["written"] and by in _STATES and getattr(find_object(by), "data", ob.data) == ob.data:
                    _take_mesh(m, by)
        _show_newest(list(_STATES), final, acc["meshes"], False)
    finally:                                # also when one failed: the histories before it have moved
        acc["wrote"] = datarec.resolve_missing_refs() or acc["wrote"]  # D37: their references back
        if final:
            datarec.refresh_mesh_users(jumped=True)    # an edit straight after it is of the mesh there now (#499)
            datarec.settle_strayed()
        if final and pre is not None:
            _push_jump(acc, pre, _recorded_values())
        _reenter_edit(context, held)
    p = _scene_props(context)
    preserve = bool(p.preserve_modes) if p is not None else _REG.preserve_modes
    new_g = _gpos(vis, groups) if preserve and final else old
    if preserve and final and new_g != old:
        piv = globaltl.pivot_entry(_REG, old, new_g, vis, groups)
        if piv is not None:
            h = _REG.histories.get(piv[0])
            e = h.entries[piv[1]] if h else None
            if e is not None:
                tgt = find_object(e.target) or _find_any(e.target)
                if isinstance(tgt, bpy.types.Object) and context.view_layer.objects.get(tgt.name) == tgt:
                    _switch_to(context, tgt, e.meta.get("mode", "SCULPT"))


def _recorded_values() -> dict:
    """datarec.recorded_values in one id frame (its look-ups use the frame's index: 7.2 -> 1.4 ms with
    500 recorded objects). Nothing is made or removed while it reads."""
    with idmap.frame():
        return datarec.recorded_values()


def _switch_to(context, ob, mode: str) -> None:
    if ob is None:
        return
    vl = context.view_layer
    cur = vl.objects.active
    with suspended():
        try:
            if cur is not None and cur != ob and cur.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            if cur != ob:
                for o in context.selected_objects:
                    o.select_set(False)
                vl.objects.active = ob
                ob.select_set(True)
            if mode in ("SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT", "TEXTURE_PAINT", "EDIT") and ob.mode != mode:
                bpy.ops.object.mode_set(mode=mode)
        except Exception as e:
            log.error_once(("preserve", str(e)), f"Follow object and mode could not switch objects: {e}", e)
    _TRACK.update(name=ob.name, uid=obj_uid(ob), mode=ob.mode)
    if ob.mode in TRACK_MODES:
        ensure_state(ob)


_SCRUB = {}       # scrub_info's last global answer for drawing: {"key": ..., "info": ...}


def _scrub_key(context):
    """Everything the global answer of scrub_info depends on, cheap to build: the histories (steps,
    cursors, members), the scene and its Hindsight settings (global, Movie Mode, Collection
    Filtering), the step cap, the recorded data's ids, the number of objects, and _GEN, which
    counts depsgraph updates (objects added, deleted, renamed, moved between collections, marked),
    undo and file loads."""
    sc = context.scene
    p = getattr(sc, "hindsight", None)
    filt = None
    if p is not None:
        filt = (p.filter_mode, tuple(it.collection.as_pointer() if it.collection is not None else 0
                                     for it in p.filter_collections), bool(p.movie_mode), bool(p.use_global))
    try:
        tracked = frozenset(datarec.tracked_uids())
    except Exception:
        tracked = None
    # rigmark.GEN: counts Movie Mode marks set or taken off, where rigmark has it (setting a custom
    # property sends no depsgraph update)
    return (id(_REG), _REG.next_seq, _REG.use_global, _GEN[0], len(bpy.data.objects), sc.as_pointer(),
            filt, tracked, tuple(getattr(rigmark, "GEN", ())),
            tuple((h.uid, h.cursor, len(h.entries), tuple(h.members)) for h in _REG.histories.values()))


def scrub_info(context, cached: bool = False):
    """Where the slider is: {"pos", "len", "global", "locked", "morph_target"} or None.
    cached (for drawing only, which asks several times per redraw): in global mode the answer is
    kept until _scrub_key changes. Operators that act on the answer leave it off."""
    if cached:
        try:
            if use_global(context):
                key = _scrub_key(context)
                if _SCRUB.get("key") != key:
                    _SCRUB.clear()
                    _SCRUB.update(key=key, info=scrub_info(context))
                info = _SCRUB["info"]
                return dict(info) if info is not None else None
        except Exception:
            _SCRUB.clear()
    try:
        locked = _movie_locked(context)
        if use_global(context):
            vis = _visible_uids()
            groups = _groups(vis)
            n = globaltl.global_length(_REG, vis, groups)
            if not n:
                return None
            return {"pos": _position(vis, groups), "len": n,
                    "global": True, "locked": locked, "morph_target": None}
        obj = _ctx_active(context)
        h = history_of(obj)
        if h is None:
            return None
        return {"pos": h.cursor, "len": len(h.entries), "reach": h.reach(), "global": False,
                "locked": locked, "morph_target": h.morph_target}
    except Exception:
        return None


def step_list(context, around: int = 12) -> list:
    """Steps near the cursor for the step list: [(position after the step, label, current)], newest
    first, plus the start (position 0). Uses the global timeline when global history is on."""
    out = []
    try:
        if use_global(context):
            vis = _visible_uids()
            groups = _groups(vis)
            cur = _position(vis, groups)
            n = len(groups)

            def label(k):                            # one position per operation
                _seq, hid, i = groups[k][0]
                h = _REG.histories.get(hid)
                return h.entries[i].meta.get("label", "Step") if h else "Step"
        else:
            h = history_of(_ctx_active(context))
            if h is None:
                return []
            cur = h.cursor
            entries = h.entries
            n = len(entries)

            def label(k):
                return entries[k].meta.get("label", "Step")
        lo, hi = max(0, cur - around), min(n, cur + around)
        for i in range(hi, lo, -1):                  # only the rows shown (was: every step's label)
            out.append((i, label(i - 1), i == cur))
        if lo == 0:
            out.append((0, "Start", cur == 0))
    except Exception:
        return []
    return out


def step(context, delta: int) -> bool:
    info = scrub_info(context)
    if info is None or info["locked"]:
        return False
    new = info["pos"] + delta
    if new < 0 or new > info["len"]:
        return False
    global _DRAGGED
    _DRAGGED = None             # a step is no move of a drag: one left without its end would drop an open edit
    goto(context, new, final=True)
    return True


# ----------------------------------------------------------------------------- menu actions
def set_global(context, on: bool) -> None:
    p = _scene_props(context)
    if p is not None:
        p.use_global = on
    _REG.use_global = on
    tag_redraw_all()


def set_preserve_modes(context, on: bool) -> None:
    p = _scene_props(context)
    if p is not None:
        p.preserve_modes = on
    _REG.preserve_modes = on


def set_morph_target(context) -> None:
    h = history_of(_ctx_active(context))
    if h is not None:
        h.morph_target = h.cursor
        _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": h.enabled,
                          "morph_target": h.morph_target})
    tag_redraw_all()


def delete_past(context, obj) -> int:
    h = history_of(obj)
    if h is None:
        return 0
    n = h.delete_past()
    if n:
        _journal("DROP", {"hist": h.uid, "n": n})
    tag_redraw_all()
    return n


def reset_history(context, obj) -> None:
    h = history_of(obj)
    if h is None:
        return
    at = h.cursor
    h.reset()
    _journal("RESET", {"hist": h.uid, "at": at})
    if obj.mode == "EDIT":
        return
    ensure_state(obj, refresh=True)
    tag_redraw_all()


def reset_all(context) -> None:
    for ob in bpy.data.objects:
        if _REG.history_for(obj_uid(ob) or "") is not None:
            reset_history(context, ob)


OUTSIDE_LABEL = "Changes Outside Hindsight"
OUTSIDE_BRIDGED_TEXT = ("{name} was changed while Hindsight wasn't running. Its history goes on, with the "
                        "change as one step, read from the backup copy Blender keeps of the file")
OUTSIDE_REBUILT_TEXT = ("{name} was changed while Hindsight wasn't running. Its history goes on, with the change as "
                        "one step")
OUTSIDE_WALL_LABEL = "Changed outside Hindsight"
OUTSIDE_MESH_TEXT = ("{name} was changed while Hindsight wasn't running, so you can't go back to the {n} step{s} from "
                     "before that; they stay in the file, and new steps are recorded after them")
OUTSIDE_LOST_TEXT = ("{name} was changed while Hindsight wasn't running, and that couldn't be recorded. Its steps are "
                     "kept, but moving the slider undoes the change")
OUTSIDE_RECORD_TEXT = ("What this file notes about {name} can't be read, so you can't go back to the {n} step{s} from "
                       "before; they stay in the file, and new steps are recorded after them")
OPENING_MAX = 256 << 20     # bytes of steps unpacked to compare a file with its history, all objects together, ...
OPENING_MESHES = 8          # ... and this many times the size of each mesh as it is now
OPENING_COPY = 1 << 30      # bytes the backup copy may unpack to, and at most four times what the file itself does
WALL_TEXT = ("You can't go {way} past step {n}. The mesh was changed without "
             "Hindsight\u00a0there.")       # a no-break space: "there." isn't left alone on a line in the sidebar
TOLD_SECONDS = 10.0
def tell(why: str) -> None:
    """Say it once, and again only after TOLD_SECONDS."""
    if why != _TOLD[0] or time.monotonic() >= _TOLD[1]:
        _TOLD[:] = why, time.monotonic() + TOLD_SECONDS, True
        log.warn(why)


_TOLD = ["", 0.0, False]    # the last refusal, until when the status bar shows it, and is it still to be put there?


def tell_refusal() -> None:
    """Called by a timer that runs anyway: a jump can come from a property's set function, where starting an operator
    or a timer isn't safe (an operator started there ended Blender, #309)."""
    if _TOLD[2]:
        _TOLD[2] = False
        flash_status("Hindsight: " + _TOLD[0], TOLD_SECONDS)


def _refused(h, pos: int) -> str:
    """Why no jump of h gets to pos, in one sentence; "" when one does."""
    lo, hi = h.reach()
    pos = max(0, min(pos, len(h.entries)))
    if lo <= pos <= hi:
        return ""
    back = pos < lo
    e = h.entries[lo - 1 if back else hi]
    text = DAMAGED_TEXT if e.sound is False else WALL_TEXT if is_wall(e._bc[0]) else STOPPED_TEXT
    return text.format(way="back" if back else "forward", n=lo if back else hi)


def refusal(context, pos: int) -> str:
    """_refused for the active object. The global timeline has no position out of reach."""
    h = None if use_global(context) else history_of(_ctx_active(context))
    return _refused(h, pos) if h is not None else ""


def _number(step) -> Step:
    step.seq = _REG.new_seq()
    group = OP_GROUP[0]
    if group is not None:                    # D52: one operator's steps are one global position
        if group[0] is None:
            group[0] = step.seq
        else:
            step.extra = dict(step.extra or {}, op=group[0])
    return step


def _append_outside(h, step) -> None:
    """The outside change goes after every step, those after the cursor too: nothing is cut (#309)."""
    at = h.cursor = len(h.entries)
    h.push(step)
    _journal("STEP", {"hist": h.uid, "at": at}, step_payload(h.entries[-1]))


def _outside_step(ob, uid, st, extras: bool) -> Step:
    """The step from st, the mesh as it was saved, to ob's mesh now: only the difference when the topology is the same.
    extras: weights and shape keys a stroke's step doesn't hold (D106) are in st, so the step holds both meshes whole."""
    step = None if extras else _observe(ob, st, True, OUTSIDE_LABEL, "OBJECT")
    if step is None:
        step = Step(seq=0, label=OUTSIDE_LABEL, mode="OBJECT", target=uid, time=time.time(), kind=TOPO,
                    before=st.to_snapshot(), after=meshio.read_snapshot(ob.data, ob=ob, extras=extras or extras_on(ob)))
    return _number(step)


def _mesh_steps_elsewhere(ob) -> bool:
    """ob shares its mesh and only another object's steps hold it (D104: one mesh, one history): a change made
    outside is noted there, once."""
    def holds(o):
        u = obj_uid(o)
        h = _REG.history_for(u) if u else None
        return h is not None and any(e.target == u and e.kind != DATA for e in h.entries)
    return (ob.data.users > 1 and not holds(ob)
            and any(o != ob and o.data == ob.data and holds(o) for o in bpy.data.objects))


def _plays_mesh(h, uid, lo: int, hi: int) -> bool:
    """Can uid's mesh be played over entries lo to hi with nothing but its own state?"""
    for e in h.entries[lo:hi]:
        x = e.meta.get("extra") or {}
        if (e.kind == JOIN or x.get("mesh") is not None or x.get("multires")
                or e.step is None and is_unknown(e._bc[0])):
            return False
    return True


def _play_alone(h, uid, st, a: int, b: int) -> None:
    """Take st, uid's mesh at position a of h, to position b."""
    order = range(a, b) if b > a else range(a - 1, b - 1, -1)
    if h.cross(order, {uid: st}, None, {}) < len(order) or not meshio.adds_up(st.counts, st.arrays):
        raise ValueError("a recorded mesh doesn't add up")


def _take(left: list, entries) -> bool:
    """May these steps be unpacked while the file opens? Takes their size, from their headers, off what is left."""
    sizes = [unpacked_size(e.blob) for e in entries if e.step is None]
    if None in sizes:
        return False
    total = sum(n for n, _most in sizes)
    if max((total, *(most for _n, most in sizes))) > left[0]:
        return False
    left[0] -= total
    return True


def _blend_size(path) -> int | None:
    """Bytes a .blend unpacks to. A compressed one ends in a table of its parts' sizes, which Blender holds each part
    to; None when that table isn't there or isn't one Blender takes (it would then unpack without any limit)."""
    with open(path, "rb") as f:
        if f.read(7) == b"BLENDER":
            return os.path.getsize(path)
        f.seek(-9, 2)
        n, flags, magic = struct.unpack("<IBI", f.read(9))
        at = f.seek(-17 - 8 * n, 2)
        head = struct.unpack("<II", f.read(8))
        sizes = struct.unpack(f"<{2 * n}I", f.read(8 * n))
    ok = magic == 0x8F92EAB1 and flags == 0 and head == (0x184D2A5E, 8 * n + 9) and sum(sizes[::2]) == at >= 8 * n
    return sum(sizes[1::2]) if ok else None


def _saved_mesh(h, uid, fp, n: int, left) -> MeshState | None:
    """uid's mesh at h's cursor, played from the nearest step that holds a whole one, when its fingerprint is fp. n: how far
    the caller plays on from there."""
    algo, c = meshio.print_algo(fp), h.cursor
    whole = [i for i, e in enumerate(h.entries) if e.kind == TOPO and e.target == uid]
    for i, side in ((max((i for i in whole if i < c), default=None), "after"),
                    (min((i for i in whole if i >= c), default=None), "before")):
        if i is None:
            continue
        end = max(n, i + 1)
        if not _plays_mesh(h, uid, min(i, c), end) or not _take(left, h.entries[min(i, c):end]):
            continue
        step = h.step(i)
        if step is None:
            continue
        st = MeshState({}, {})
        st.set_snapshot(getattr(step, side))
        _play_alone(h, uid, st, i + 1 if side == "after" else i, c)
        if meshio.digest(st.counts, {k: (lambda a=a: a) for k, a in st.arrays.items()}, algo) == fp:
            return st
    return None


def _rebuild_from_history(ob, uid, h, fp, vals, left) -> dict | None:
    """#309: the saved mesh again, played from the nearest step that holds a whole mesh to the saved cursor. Only when
    it has exactly the saved fingerprint does the change become one step from the end of the history to the mesh
    now. Returns the recorded values at that end (vals: those at the cursor), or None (then _wall_off)."""
    algo = meshio.print_algo(fp)
    c, n = h.cursor, len(h.entries)
    # weights and shape keys the fingerprint doesn't cover can't be checked, so they are never written back
    if ob.mode == "EDIT" or algo is None or topo_extras_on(ob, any_size=True) or (c < n and len(h.members) > 1):
        return None
    try:
        st = _saved_mesh(h, uid, fp, n, left)
        if st is None:
            return None
        st.values = dict(vals)
        _play_alone(h, uid, st, c, n)
        step = _outside_step(ob, uid, st, False)
    except Exception as e:
        log.error_once(("outside_rebuild", str(e)), f"could not rebuild the saved mesh of {ob.name}: {e}", e)
        return None
    _append_outside(h, step)
    return st.values


def _wall_off(h, uid) -> int:
    """#309: the mesh the steps lead to can't be rebuilt, so they stay behind a step no jump crosses. Returns how
    many steps that newly puts out of reach (0: h ends in such a step already, nothing was recorded since)."""
    if is_wall(h.entries[-1]._bc[0]):
        h.cursor = len(h.entries)
        return 0
    lo = h.reach()[0]
    n = len(h.entries) - lo
    step = Step(seq=_REG.new_seq(), label=OUTSIDE_WALL_LABEL, mode="OBJECT", target=uid, time=time.time(), kind=TOPO)
    _append_outside(h, Entry(blob=with_encoding(step_to_bytes(step, JOURNAL_CODEC, 0), WALL), meta=step.meta()))
    h.unknown += 1
    if h.morph_target is not None:         # it is behind the wall
        h.morph_target = None
        _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": h.enabled, "morph_target": None})
    return n


SAVE_TO_KEEP = "Save the file to keep "        # how each of these notes ends: the save takes them away
RECOVERED_START = "Blender closed unexpectedly. "
RECOVERED_TEXT = RECOVERED_START + "{} brought back. " + SAVE_TO_KEEP + "{}."
RECOVERED_STUCK_TEXT = (RECOVERED_START + "{} brought back, but can't be shown here: the scene is as you last saved it. "
                        + SAVE_TO_KEEP + "{}.")
NOWHERE_TEXT = "{} kept, but can't be shown: the object isn't in this file as it was saved. " + SAVE_TO_KEEP + "{}."
LEFT_START = "This file was closed without saving. "
LEFT_TEXT = LEFT_START + "{} brought back, ahead on the slider. " + SAVE_TO_KEEP + "{}."
FOUND_TEXT = "{} found and brought back, ahead on the slider. " + SAVE_TO_KEEP + "{}."


def _brought_back(seqs: set, of: str = "") -> tuple:
    """The words for these steps, counted as the slider counts them: one operation on several objects is one."""
    n = len({globaltl._group_key(e) for h in _REG.all() for e in h.entries if e.seq in seqs})
    return (f"1 unsaved step{of} was", "it") if n == 1 else (f"{n} unsaved steps{of} were", "them")


def say_nowhere(seqs: set, played: bool = False) -> set:
    """#607: the steps among these whose object isn't in the file (added after the save), or can't be told. They stay in the
    history, and nobody is told that they came back. A step of the scene among these can bring an
    object, or take it away: nothing is said of those. With the scene recorded an older one can too: said once they are played."""
    if not played and any(datarec._is_scene_uid(u) for u in datarec.tracked_uids()):
        return set()
    lost = [h for h in _REG.all() if not any(idmap.find(m) for m in h.members) and any(e.seq in seqs for e in h.entries)]
    if lost:
        # (its details and not its mesh: a lamp, a camera or an empty has none)
        known = {p[5:] for h in _REG.all() if datarec._is_scene_uid(h.members[0]) for i, e in enumerate(h.entries)
                 if e.kind == DATA and e.seq in seqs for r in getattr(h.step(i), "records", None) or ()
                 for p in r.changes if isinstance(p, str) and p.startswith("body:")}
        lost = [h for h in lost if not known.intersection(h.members)]
    gone = {e.seq for h in lost for e in h.entries if e.seq in seqs}
    if gone:
        _tell("WARNING", NOWHERE_TEXT.format(*_brought_back(gone)))
    return gone


def _tell(sev: str, text: str) -> None:
    load_notes.append((sev, text))
    flash_status(text, 15.0)
    tag_redraw_all()


def say_left(seqs: set, unsure: bool = False) -> None:
    """#496: not saving was the person's choice, so the file stays as it was saved; they are told that the steps are
    ahead, because the next change there replaces them. unsure: nobody can say how the session that made them ended."""
    _tell("INFO", FOUND_TEXT.format(*_brought_back(seqs, " of this file")) if unsure else LEFT_TEXT.format(*_brought_back(seqs)))


def keep_recovered(seqs: set) -> None:
    """#496: a script in the background gets the file as it was saved; what it changes goes after the steps that were
    brought back (after_recovered)."""
    log.info(f"{len(seqs)} unsaved step(s) brought back; the scene is as it was last saved")
    _wait_for(seqs)


def _wait_for(seqs: set) -> None:
    """Until these steps are shown, a change goes after them (commit) instead of cutting them."""
    for h in _REG.all():
        if any(e.seq in seqs for e in h.entries[h.cursor:]):
            h.waits = True
            for m in h.members:         # what a script changes is found by comparing with this
                if (o := find_object(m)) is not None:
                    ensure_state(o)


def _begin_in_object_mode(context, groups) -> None:
    """A jump to the newest step ends at that step's object (Follow object and mode). When that is another object, in
    Object Mode, Ctrl+Z is Blender's own there: begun in Object Mode, the jump has its entry on Blender's undo."""
    ob, p = _ctx_active(context), _scene_props(context)
    if not groups or ob is None or ob.mode in ("OBJECT", "EDIT") or not (p.preserve_modes if p is not None else _REG.preserve_modes):
        return
    _seq, hid, i = groups[-1][0]
    e = _REG.histories[hid].entries[i]
    if e.meta.get("mode", "SCULPT") == "OBJECT" and e.target != obj_uid(ob):
        with suspended():
            bpy.ops.object.mode_set(mode="OBJECT")


def show_recovered(seqs: set) -> None:
    """#496: after a crash the steps that were brought back (their numbers) are played, so the newest work is on screen
    and the next change goes after them. In a timer: Blender's undo starts again after the load handlers, so Ctrl+Z
    leads back to the last save."""
    reg = _REG
    _wait_for(seqs)             # another add-on can change the mesh, or save, before the timer runs (#572)

    def ahead():
        return [h for h in reg.all() if any(e.seq in seqs for e in h.entries[h.cursor:])]

    def play():
        context = bpy.context
        try:
            bridge_paused([h for h in reg.all() if h.waits and h.enabled])  # a change made meanwhile, before the steps are counted
            commit_waiting(hidden=True)
        finally:
            for h in reg.all():
                h.waits = False         # from here on it is Hindsight's own playback, never a change (#572)
        if use_global(context) and not any(h.held() for h in ahead()):
            groups = _groups(_visible_uids())
            _begin_in_object_mode(context, groups)
            goto(context, len(groups))
        mine = None if use_global(context) else history_of(_ctx_active(context))
        if mine in ahead() and not mine.held():
            goto(context, len(mine.entries))    # first: it records what waits, and what the others leave is no change
        datarec.TOUCHED[0] = set()
        try:
            for h in ahead():
                if not h.held():
                    _goto_history(h, len(h.entries), True)
        finally:
            datarec.jump_ended({})              # #500: or the next comparison records that and cuts the steps ahead

    def later():
        wm = bpy.context.window_manager
        win = wm.windows[0] if wm and wm.windows else None
        if reg is not _REG:
            return None
        if win is None:
            return 0.1
        with bpy.context.temp_override(window=win, screen=win.screen):
            try:
                play()
            except Exception as e:
                log.error_once(("recovered", str(e)), f"could not show the steps that were brought back: {e}", e)
            gone = set()
            try:
                gone = say_nowhere(seqs, True)
            except Exception as e:
                log.error_once(("nowhere", str(e)), f"could not tell which steps can't be shown: {e}", e)
            stuck = ahead()
            for h in stuck:
                if not h.held():            # a held history isn't recorded into, so nothing cuts it
                    _wall_off(h, h.members[0])
                    _journal("META", {"hist": h.uid, "file_at": h.cursor})
            datarec.mark_changed()
        if seqs - gone:
            _tell("WARNING" if stuck else "INFO",
                  (RECOVERED_STUCK_TEXT if stuck else RECOVERED_TEXT).format(*_brought_back(seqs - gone)))
        bpy.app.timers.register(started, first_interval=0.0)
        return None

    def started():
        # Blender started with the file (a double click) runs the first timers, then calls the file saved, then draws:
        # what later() marked is gone by the next timers, so it is marked once more there
        wins = bpy.context.window_manager.windows
        if reg is _REG and wins:
            with bpy.context.temp_override(window=wins[0]):
                datarec.mark_changed()
    bpy.app.timers.register(later, first_interval=0.0)


def _override_key(idb):
    """[library file, name of the linked datablock] of a library override, else None."""
    ol = getattr(idb, "override_library", None)
    ref = getattr(ol, "reference", None) if ol is not None else None
    lib = getattr(ref, "library", None) if ref is not None else None
    if lib is None:
        return None
    return [type(idb).__name__, idmap.lib_path(lib), ref.name]


OVERRIDES_KEY = "~overrides"   # D109: in Registry.saved, {id: [type, library file, name]} of overrides


def override_ids() -> dict:
    """Every library override (objects and collections) that has a Hindsight id, by its key."""
    out = {}
    for col in (bpy.data.objects, bpy.data.collections):
        for idb in col:
            if getattr(idb, "override_library", None) is None:
                continue
            u = idb.get(UID_PROP)
            k = _override_key(idb) if u else None
            if k is not None:
                out[u] = k
    return out


def restamp_overrides(saved) -> int:
    """D109: Blender builds library overrides again from their library when a file is opened, and the
    id Hindsight gave one is gone. Each override saved with an id gets it back, found by its type,
    library file and the name of the datablock it overrides. Returns how many."""
    m = (saved or {}).get(OVERRIDES_KEY)
    if not isinstance(m, dict) or not m:
        return 0
    want = {}
    for u, k in m.items():
        if isinstance(k, list) and len(k) == 3 and idmap.find(u) is None:
            want.setdefault(tuple(k), []).append(u)
    n = 0
    for col in (bpy.data.objects, bpy.data.collections):
        for idb in col:
            k = _override_key(idb)
            if k is None or tuple(k) not in want or idb.get(UID_PROP) is not None:
                continue
            us = want[tuple(k)]
            if len(us) != 1:
                continue                  # two overrides of one datablock: can't tell them apart
            idb[UID_PROP] = us[0]
            idmap.note(idb, us[0])
            n += 1
    return n


def saved_prints() -> dict:
    """D46: every recorded object as it is saved (a fingerprint of its mesh, its recorded values), so
    opening the file can tell whether it was changed in a session without Hindsight."""
    tracked = datarec.tracked_uids()
    uids = set(tracked)
    for h in _REG.histories.values():
        if h.entries:
            uids.update(h.members)
    out = {}
    for u in sorted(uids):
        ob = idmap.find(u) or find_object(u)
        if ob is None:
            continue
        rec = {}
        try:
            if isinstance(ob, bpy.types.Object) and ob.type == "MESH" and ob.data is not None:
                rec["mesh"] = mesh_fingerprint(ob)
            if u in tracked:
                rec["values"] = [[a, p, v] for (a, p), v in sorted(datarec.capture(ob).items())]
                # D57: references still waiting for a deleted object to come back
                miss = [[path, ref, a, ap, adapters.WANTED[(u, a, ap)], datarec.ref_label(ref)]
                        for path, (ref, a, ap) in sorted((adapters.MISSING_REFS.get(u) or {}).items())
                        if (u, a, ap) in adapters.WANTED]
                if miss:
                    rec["missing"] = miss
        except Exception as e:
            log.error_once(("saved_prints", str(e)), f"could not note {getattr(ob, 'name', u)} for saving: {e}", e)
            rec = None                         # not noted: never taken as unchanged when the file is opened
        out[u] = rec
    ov = override_ids()
    if ov:
        out[OVERRIDES_KEY] = ov               # D109: their ids, which Blender drops on load
    return out


def _copy_meshes(ids) -> dict:
    """{id: its mesh} of the objects ids in the copy Blender keeps of the file as it was before the last save (<file>.blend1,
    Save Versions). {} when there is none, or it unpacks to more than an opening may cost."""
    path = bpy.data.filepath
    if not path or not os.path.isfile(path + "1"):
        return {}
    out = {}
    try:
        size = _blend_size(path + "1")
        if size is None or size > min(OPENING_COPY, 4 * (_blend_size(path) or 0)):
            return {}
        # Not bpy.data.temp_data(): in Blender 4.2 memory of ours was overwritten after it, and it crashed. So what the
        # copy brings along is in the open file for a moment, and all of it goes again
        now = {u: idmap.find(u) or find_object(u) for u in ids}
        kinds = [k for k in dir(bpy.data) if isinstance(getattr(bpy.data, k), bpy.types.bpy_prop_collection)]
        ours = {d.as_pointer() for k in kinds for d in getattr(bpy.data, k)}
        with suspended():
            try:
                with bpy.data.libraries.load(path + "1", link=False) as (src, dst):
                    dst.objects = list(src.objects)
                for was in dst.objects:
                    u = was.get(UID_PROP) if was is not None and was.type == "MESH" else None
                    if isinstance(u, str) and now.get(u) is not None and u not in out:
                        # with the copy's own vertex groups: their numbers mean nothing in the object as it is now
                        out[u] = meshio.read_snapshot(was.data, ob=was, extras=extras_on(now[u])).copy()
            finally:
                bpy.data.batch_remove([d for k in kinds for d in getattr(bpy.data, k) if d.as_pointer() not in ours])
    except Exception as e:
        log.error_once(("blend1_bridge", type(e).__name__), f"could not read the backup copy of the file ({type(e).__name__})")
        return {}
    return out


def _bridge_from_backup(ob, uid, h, fp, vals, left, copy) -> dict | None:
    """D107: the mesh was changed in a session without Hindsight. When the mesh of this very object in Blender's copy of the
    file (_copy_meshes; copy() gives them, read once for all objects) is exactly the one Hindsight saved, the change
    becomes one step from the end of the history to the mesh now, and every step can be reached. Returns the recorded
    values at that end (vals: those at the cursor), or None when there is no such copy or it doesn't match (then
    _rebuild_from_history)."""
    algo = meshio.print_algo(fp)
    if ob.mode == "EDIT" or algo is None:
        return None
    # The cursor is at the saved position; steps after it (jumped back before saving, or recovered after a
    # crash) are played onto the copy's mesh, so they must not need more than that
    c, n = h.cursor, len(h.entries)
    extras = topo_extras_on(ob, any_size=True)
    if c < n and (extras or len(h.members) > 1 or not _plays_mesh(h, uid, c, n)):
        return None
    snap = copy().pop(uid, None)
    if snap is None:
        return None
    try:
        if (not _take(left, h.entries[c:n]) or not meshio.adds_up(snap.counts, snap.arrays)
                or meshio.digest(snap.counts, {k: (lambda a=a: a) for k, a in snap.arrays.items()}, algo) != fp):
            return None
        st = MeshState({}, {})
        st.set_snapshot(snap)
        st.values = dict(vals)
        _play_alone(h, uid, st, c, n)
        step = _outside_step(ob, uid, st, False)
        # Weights and shape keys the fingerprint doesn't cover can't be checked, so they are never written back; a step
        # that builds the mesh again would lose them
        if extras and step.kind == TOPO:
            return None
        _append_outside(h, step)
        return st.values
    except Exception as e:
        log.error_once(("blend1_bridge", type(e).__name__), f"could not use the backup copy of the file ({type(e).__name__})")
        return None


def _as_recorded(ob, uid, h, left) -> bool:
    """For an object without a note this build can read: do its own steps lead to exactly the mesh it has now?"""
    if h.cursor < len(h.entries) and len(h.members) > 1 or topo_extras_on(ob, any_size=True):
        return False
    try:
        return _saved_mesh(h, uid, mesh_fingerprint(ob), h.cursor, left) is not None
    except Exception as e:
        log.error_once(("outside_rebuild", str(e)), f"could not rebuild the saved mesh of {ob.name}: {e}", e)
        return False


def _fits_steps(ob, uid, h, left) -> bool:
    """For a file from before there were notes: do the counts and the topology of ob's mesh fit its steps on both sides of
    the cursor? Such a file says no more: only what doesn't fit speaks for a change, a moved point can't be told."""
    n = meshio.counts(ob.data)
    try:
        for way, side in ((range(h.cursor - 1, -1, -1), "after"), (range(h.cursor, len(h.entries)), "before")):
            near = True                     # of the steps that only move something the nearest is enough
            for i in way:
                e = h.entries[i]
                if not _plays_mesh(h, uid, i, i + 1):
                    break                   # what lies beyond is another mesh
                if e.target != uid or e.kind == DATA or e.kind == DELTA and not near:
                    continue
                if e.step is None and unpacked_size(e.blob) is None:
                    size = old_size(e.blob, left[0])
                    if size is None:
                        break
                    left[0] -= size
                elif not _take(left, [e]):
                    break
                step, near = h.step(i), False
                if step is None:
                    break                   # no sign of a change; a jump over it is refused
                if e.kind == TOPO:
                    snap = getattr(step, side)
                    if not meshio.topology_equal(ob.data, snap.counts, snap.arrays, deep=True):
                        return False
                    break
                if any(len(d.idx) and d.idx.max() >= n[split_key(d.key)[1]] for d in step.deltas):
                    return False
    except Exception as e:                  # a damaged step is no sign of a change; a jump over it is refused
        log.error_once(("outside_fits", str(e)), f"could not compare {ob.name} with its steps: {e}", e)
    return True


def _saved_values(rec) -> dict:
    """The recorded values in what was noted of one object at saving. ValueError when the note can't be read."""
    if not isinstance(rec, dict) or not isinstance(rec.get("mesh", ""), str):
        raise ValueError("not the note of an object")
    old = rec.get("values")
    if old is not None and not (isinstance(old, list) and all(
            isinstance(x, (list, tuple)) and len(x) == 3 and isinstance(x[0], str) and isinstance(x[1], str) for x in old)):
        raise ValueError("values that can't be read")
    return {(a, p): v for a, p, v in old or ()}


def _to_the_end(ob, u, h, st, left) -> bool:
    """#459: values were changed while the position was back. Takes the position and st.values, those that were saved, to
    the end of the history, in memory only, so the step for the change cuts none. False when that can't be done."""
    c, n = h.cursor, len(h.entries)
    if len(h.members) > 1 or h.reach()[1] < n or not _plays_mesh(h, u, c, n):
        return False
    if any(e.target == u and e.kind != DATA for e in h.entries[c:]):      # back from there to the mesh as it is now
        end = _bridge_from_backup(ob, u, h, mesh_fingerprint(ob), st.values, left,
                                  lambda: {u: meshio.read_snapshot(ob.data, ob=ob, extras=extras_on(ob))})
        if end is None:
            return False
        ensure_state(ob, refresh=True)
        datarec._state(u).values = end
        return True
    if not _take(left, h.entries[c:]):
        return False
    h.goto(n, {u: st})
    if h.cursor < n:                        # a step that can't be read (History.step)
        h.goto(c, {u: st})
        return False
    return True


def _values_changed(old, now) -> bool:
    changes = datarec._diff(old, now)
    return len(changes) > len(list(datarec._moves_only(changes)))


def _back_together(saved, changed, left, same) -> dict:
    """#459: one position for all (global history) and it is back: a change made without Hindsight takes every history to
    its end, so the position is what is on screen. {history with steps ahead: bytes of left kept for it}, empty when
    nothing changed or none is back. Each on its own: one that can't be read to its end isn't in it and stops no other.
    same: gets the objects whose values are as they were saved."""
    vis = _visible_uids() if use_global() else set()
    back = [h for h in _REG.histories.values() if h.cursor < len(h.entries) and not vis.isdisjoint(h.members)]
    if not back:
        return {}
    tracked, old, differs = datarec.tracked_uids(), set(), any(changed.values())
    for u, rec in saved.items():
        ob = idmap.find(u) or find_object(u)
        if u in tracked and ob is not None and isinstance(rec, dict) and rec.get("values") and not (
                isinstance(ob, bpy.types.Object) and is_excluded(ob)):
            old.add(u)
            if not differs:
                try:
                    was = _saved_values(rec)
                    datarec._state(u).values = dict(was)     # a kept datablock is compared with its record there (D156)
                    now = datarec.capture(ob)
                    differs = _values_changed(was, now)
                    if isinstance(ob, bpy.types.Object) and not rec.get("missing") and not datarec._diff(was, now):
                        same.add(u)
                except Exception as e:      # _check_outside says so for this one
                    differs = True
                    log.error_once(("outside_back", str(e)), f"could not compare {ob.name} with how it was saved: {e}", e)
    if not differs:
        return {}
    same.clear()        # those with steps ahead go to their end: as saved is no longer as their history has them
    out, scenes = {}, True
    for h in sorted(back, key=lambda h: not datarec._is_scene_uid(h.members[0])):
        u, had = h.members[0], left[0]
        ob = idmap.find(u) or find_object(u)
        try:
            ready = _ready(h, u, ob, saved, old, left)
        except Exception as e:
            ready = False
            log.error_once(("outside_ready", str(e)), f"could not read the steps ahead of the position: {e}", e)
        kept, left[0] = had - left[0], had
        if ready and (ob is not None or scenes):
            out[h] = kept
            left[0] -= kept
        elif ob is not None and not h.held():
            out[h] = 0                      # _after_all may still take it there
            scenes = scenes and not datarec._is_scene_uid(u)
        elif datarec._is_scene_uid(u):
            scenes = False
    return out


def _ready(h, u, ob, saved, old, left) -> bool:
    """Can h go to its end by _to_the_end (ob is None: by _take_back_missing)? Takes the size of its steps off left."""
    c, n = h.cursor, len(h.entries)
    es = h.entries[c:]
    if len(h.members) > 1 or h.held() or not _plays_mesh(h, u, c, n):
        return False
    if ob is not None and (not isinstance(saved.get(u), dict) or u not in old and any(e.kind == DATA for e in es)
                           or any(e.kind != DATA for e in es) and (ob.mode == "EDIT" or topo_extras_on(ob, any_size=True))):
        return False
    return _take(left, es) and all(_note_names(h, i) for i in range(c, n))


def _after_all(h, left) -> bool:
    """#459: steps ahead that _to_the_end can't play (joined objects, a mesh switched, weights): h goes to its end as after
    a pause (#308), and what is in the file is recorded there. False when that can't be done."""
    if h.held() or not any(find_object(m) for m in h.members) or not _take(left, h.entries[h.cursor:]):
        return False
    try:
        commit_paused(h, OUTSIDE_LABEL, True)
    except Exception as e:
        log.error_once(("outside_after", str(e)), f"could not go to the end of a history: {e}", e)
        return False
    return h.cursor == len(h.entries)


_NAMED: dict = {}       # filled by _note_names, emptied when the opening is done


def _note_names(h, i) -> bool:
    """_NAMED[h's entry i] = [(mesh, an object that uses it, did the step add that object?)]. False: it can't be read.
    _ready reads the steps ahead anyway, and _mesh_users then doesn't unpack them again."""
    step = h.step(i)
    if step is None:
        return False
    e, out = h.entries[i], []
    for r in step.records or ():
        for path, (a, b) in r.changes.items():
            if path.startswith("body:"):
                out += [(x.get("data") if isinstance(x, dict) else None, path[5:], a is datarec.MISSING) for x in (a, b)]
            elif path == "data":
                out += [(x, e.target, False) for x in (a, b) if isinstance(x, str)]
    _NAMED[e] = out
    return True


def _mesh_users(scene, added, left) -> dict | None:
    """#497: {mesh: ids of the objects that use it}: those in the file, in any scene and also hidden, and those the steps
    have since the first of added came (deleted again, or on another mesh by now). None: some of it can't be read."""
    out: dict = {}
    for ob in bpy.data.objects:
        if ob.type == "MESH":
            out.setdefault(idmap.uid_of(ob.data), set()).add(idmap.uid_of(ob))
    added, first = set(added), len(scene.entries)

    def look(h, at) -> bool:
        new = [i for i in at if h.entries[i] not in _NAMED]
        # a copy of left: only a limit, the steps ahead are paid for already
        if new and not (_take(list(left), [h.entries[i] for i in new]) and all(_note_names(h, i) for i in new)):
            return False
        for i in at:
            for mesh, u, came in _NAMED[h.entries[i]]:
                out.setdefault(mesh, set()).add(u)
                if came:
                    added.discard(u)
        return True
    while added and first:
        first -= 1
        if not look(scene, [first]):
            return None
    if added:
        return None
    since = scene.entries[first].seq
    for h in _REG.histories.values():
        # a step that changes a mesh can have the change to another mesh too: its extra says so
        if not look(h, [i for i, e in enumerate(h.entries) if e.seq > since and (
                e.kind == DATA or (e.meta.get("extra") or {}).get("mesh"))]):
            return None
    return out


def _take_back_missing(back, scene, st, left) -> None:
    """#459: objects the steps ahead added (st: their scene, at its end) aren't in the file. One step takes back their own
    steps, so that the scene's step takes them away as the step that added them has them."""
    gone = {}
    for h in list(back):
        u, es = h.members[0], h.entries[h.cursor:]
        if not es or idmap.find(u) is not None or u not in st.values.get(("scene", "objects"), ()):
            continue
        if ("scene", f"body:{u}") not in st.values:       # deleted without Hindsight: nothing has it, its steps stay
            continue
        gone[h] = u, es
    meshes = any(e.kind != DATA for _u, es in gone.values() for e in es)
    users = _mesh_users(scene, [u for u, _es in gone.values()], left) if meshes else None
    for h, (u, es) in gone.items():
        try:
            mesh = (st.values["scene", f"body:{u}"] or {}).get("data")
            _take_back(h, u, es, st, alone=users is not None and users.get(mesh, set()) <= {u})
        except Exception as e:
            del back[h]                     # it stays before its steps, which is how the scene's step has it
            log.error_once(("outside_missing", str(e)), f"could not take back the steps of an object: {e}", e)


def _take_back(h, u, es, st, alone) -> None:
    """alone: no other object has its mesh. Else (#497) the weights and shape keys that the step which added it has can be
    older than what its own steps start from, so they stay out."""
    was, now = {}, {}
    for i in range(h.cursor, len(h.entries)):
        for r in h.step(i).records or ():
            for path, (a, b) in r.changes.items():
                was.setdefault((r.adapter, path), a)
                now[r.adapter, path] = b
    by: dict = {}
    for (a, path), v in now.items():
        by.setdefault(a, {})[path] = (v, was[a, path])
    step = Step(seq=0, label=OUTSIDE_LABEL, mode="OBJECT", target=u, time=time.time(), kind=DATA,
                records=[DataChange(a, u, ch) for a, ch in sorted(by.items())])
    if any(e.kind != DATA for e in es):
        end, snap = MeshState({}, {}), st.snaps[u]
        if not alone:
            snap = Snapshot(dict(snap.counts), {k: a for k, a in snap.arrays.items()
                                                if not k.startswith((meshio.VG_PREFIX, meshio.SK_PREFIX))})
        end.set_snapshot(snap)
        _play_alone(h, u, end, h.cursor, len(h.entries))
        step.kind, step.before, step.after = TOPO, end.to_snapshot(), snap
    _append_outside(h, _number(step))


def _wall_note(ob, u, h, text) -> None:
    if n := _wall_off(h, u):
        load_notes.append(("WARNING", text.format(name=ob.name, n=n, s="" if n == 1 else "s")))


def _mesh_history(ob, u):
    """The history whose steps are played onto ob's mesh, or None."""
    h = _REG.history_for(u) if isinstance(ob, bpy.types.Object) and ob.type == "MESH" else None
    return h if h is not None and h.entries else None


def _check_outside(ob, u, rec, left, changed, copy, back, same) -> bool:
    """check_outside_changes for one object. left: [bytes of steps that may still be unpacked]; changed: is its mesh
    another one than its note says? copy: see _bridge_from_backup; back, same: _back_together. Was it changed?"""
    h = _REG.history_for(u)
    if h in back:
        left[0] += back[h]                  # what _back_together kept for it
        back[h] = 0
    h = _mesh_history(ob, u)
    fp = rec.get("mesh") if isinstance(rec, dict) else None
    if rec is None and _REG.unnoted.get(u):
        if h is None or _fits_steps(ob, u, h, left):
            return False
        _wall_note(ob, u, h, OUTSIDE_MESH_TEXT)
        ensure_state(ob, refresh=ob.mode != "EDIT")
        return True
    if h is not None and any(e.target == u and e.kind != DATA for e in h.entries) and (
            not isinstance(fp, str) or meshio.print_algo(fp) is None):
        if not _as_recorded(ob, u, h, left):
            raise ValueError("no note of its mesh that can be read")
        rec, changed = {k: v for k, v in (rec or {}).items() if k != "mesh"} if isinstance(rec, dict) else {}, False
    old, outside = _saved_values(rec), False
    if fp is not None and h is not None:
        if changed and _mesh_steps_elsewhere(ob):
            ensure_state(ob, refresh=ob.mode != "EDIT")
            outside = True
        elif changed:
            me = ob.data
            left[0] += OPENING_MESHES * (12 * len(me.vertices) + 8 * (len(me.edges) + len(me.loops)) + 4 * len(me.polygons))
            end, text = None, OUTSIDE_BRIDGED_TEXT
            if all(getattr(find_object(m), "data", None) == me for m in h.members):       # D107
                end = _bridge_from_backup(ob, u, h, fp, old, left, copy)
            if end is None:
                end, text = _rebuild_from_history(ob, u, h, fp, old, left), OUTSIDE_REBUILT_TEXT
            if end is not None:
                load_notes.append(("INFO", text.format(name=ob.name)))
                old = end if old else old
                if old:                     # first of all: should something fail below, _check_each records them
                    datarec._state(u).values = dict(old)
            else:
                _wall_note(ob, u, h, OUTSIDE_MESH_TEXT)
            ensure_state(ob, refresh=ob.mode != "EDIT")
            outside = True
    tracked = rec.get("values") is not None and u in datarec.tracked_uids()
    mine, h = h, _REG.history_for(u)
    if h in back and not tracked and h.cursor < len(h.entries) and not _to_the_end(ob, u, h, datarec._state(u), left):
        outside = _after_all(h, left) or outside
    if fp is not None and mine is not None and not changed and u not in datarec.tracked_uids() and datarec.left_at(mine) is None:
        # read while it is proven to be the cursor's shape, after the history went to its end (prime reads the tracked
        # ones next): read at the first jump, a change made in between would be taken for that shape
        mine.note(u, refresh_state_any_mode(ob))
    if tracked:
        st = datarec._state(u)
        st.values = dict(old)
        _restore_missing_refs(u, rec.get("missing"))
        if (old and h is not None and h.cursor < len(h.entries) and h.enabled and not h.held()
                and not (isinstance(ob, bpy.types.Object) and is_excluded(ob))):
            now = datarec.capture(ob)
            changes = datarec._diff(st.values, now)
            datarec._owner_moves(st, changes)
            if (changes or h in back) and not _to_the_end(ob, u, h, st, left):
                st.values = dict(old)
                if _after_all(h, left):
                    return True
                if changes:
                    _wall_note(ob, u, h, OUTSIDE_MESH_TEXT)
                    datarec._state(u).values = now
                return outside or bool(changes)     # not changed: it stays where it is, and nothing is lost
            if back and isinstance(ob, bpy.types.Scene):
                _take_back_missing(back, h, datarec._state(u), left)
        if old and h is not None and h.enabled and h.held() and _values_changed(old, datarec.capture(ob)):
            _wall_note(ob, u, h, OUTSIDE_MESH_TEXT)
            datarec._state(u).values = datarec.capture(ob)
            return True
        if (outside or u not in same) and datarec.commit(label=OUTSIDE_LABEL, uids={u}, mesh=False):
            outside = True
    return outside


def check_outside_changes(saved: dict) -> None:
    """D46: after opening a file, compare every recorded object with how Hindsight saved it. Values
    changed in a session without Hindsight become one step, and so does a changed mesh when the saved one can be
    had again; when it can't, the steps stay behind one that can't be crossed (#309), never played back onto it."""
    outside, left, changed, copies = set(), [OPENING_MAX], {}, []
    saved = {**dict.fromkeys(_REG.unnoted), **(saved or {})}       # a missing note is one that can't be read
    for u, rec in saved.items():        # R045: each mesh is hashed once, before anything is changed here
        ob = None if u == OVERRIDES_KEY else idmap.find(u) or find_object(u)
        fp = rec.get("mesh") if isinstance(rec, dict) else None
        if isinstance(fp, str) and _mesh_history(ob, u) is not None:
            try:
                changed[u] = mesh_changed(ob, fp)
            except Exception as e:
                changed[u] = True
                log.error_once(("outside", u), f"could not compare {ob.name} with how it was saved: {e}", e)

    def copy():
        if not copies:                          # once per opening, for the first object that needs it
            copies.append(_copy_meshes([u for u, c in changed.items() if c]))
        return copies[0]
    same: set = set()
    try:
        back = _back_together(saved, changed, left, same)
    except Exception as e:
        back = {}
        same.clear()
        log.error_once(("outside_back", str(e)), f"could not compare the file with how it was saved: {e}", e)
    was, OP_GROUP[0] = OP_GROUP[0], [None]      # all that was changed is one global position
    paused = [h for h in back if not h.enabled]
    for h in paused:                            # as bridge_paused: what was changed is recorded, the pause stays
        h.enabled = True
    try:
        _check_each(saved, left, changed, copy, back, same, outside)
    finally:
        _NAMED.clear()
        OP_GROUP[0] = was
        for h in paused:
            h.enabled = False
    there = all(h.cursor == len(h.entries) for h in _REG.histories.values() if datarec._is_scene_uid(h.members[0]))
    for h in back:
        if there and idmap.find(h.members[0]) is None:
            h.cursor = len(h.entries)           # added and deleted ahead: not there at the end either
        outside.update(h.members)
    if outside:
        # D83: the file already holds these changes, so for crash recovery its state is the position
        # after the step just made, and the values to compare with next time are today's
        prints = saved_prints()
        for u in sorted(outside):
            h = _REG.history_for(u)
            if h is not None:
                _journal("META", {"hist": h.uid, "file_at": h.cursor})
        _journal("META", {"saved": {u: prints[u] for u in sorted(outside) if u in prints}})


def _check_each(saved, left, changed, copy, back, same, outside) -> None:
    # the scenes first: an object they bring back exists before its own step is played
    for u, rec in sorted(saved.items(), key=lambda x: not isinstance(idmap.find(x[0]), bpy.types.Scene)):
        ob = None if u == OVERRIDES_KEY else idmap.find(u) or find_object(u)
        if ob is None:
            continue
        h = _REG.history_for(u)
        n = len(h.entries) if h is not None else 0
        try:
            if _check_outside(ob, u, rec, left, changed.get(u, False), copy, back, same):
                outside.add(u)
        except Exception as e:             # this object only: the others are still compared
            log.error_once(("outside", u), f"could not compare {ob.name} with how it was saved: {e}", e)
            h = _REG.history_for(u)
            if h is not None and h.entries:
                outside.add(u)
                try:
                    if len(h.entries) > n and h.cursor == len(h.entries):   # its step is there; so are the values with it
                        datarec.commit(label=OUTSIDE_LABEL, uids={u}, mesh=False)
                        continue
                    _wall_note(ob, u, h, OUTSIDE_RECORD_TEXT)
                except Exception as e2:
                    log.error_once(("outside_wall", u), f"could not record what was changed on {ob.name}: {e2}", e2)
                    if h.cursor < len(h.entries) or len(h.entries) > n:
                        load_notes.append(("WARNING", OUTSIDE_LOST_TEXT.format(name=ob.name)))


def _restore_missing_refs(u, miss) -> None:
    """D57: references that were waiting for a deleted object to come back when the file was saved
    wait again (the sidebar says so, the global history puts them in). One changed without Hindsight
    meanwhile stops waiting when that change is recorded, right after this."""
    for item in miss if isinstance(miss, list) else ():
        try:
            path, ref, aid, apath, value = item[:5]
        except (TypeError, ValueError):
            continue
        adapters.MISSING_REFS.setdefault(u, {})[path] = (ref, aid, apath)
        adapters.WANTED[(u, aid, apath)] = value
        if len(item) > 5 and isinstance(item[5], str):
            adapters.REF_NAMES[ref] = item[5]


def turn_off(context, obj) -> None:
    uid = obj_uid(obj, create=True)
    if uid in _STATES and obj.mode in RECORD_MODES and uid in _DIRTY:
        commit(obj)
    h = _REG.history_for(uid)
    if h is None:
        h = _REG.create(uid)
    multires.flush()
    for m in h.members:
        o = find_object(m)
        if o is not None and multires.active(o):
            multires.hold(o)
        else:
            multires._BASE.pop(m, None)
            multires._PLAIN.add(m)
    h.enabled = False
    _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": False,
                      "morph_target": h.morph_target})
    tag_redraw_all()


def after_recovered(h, label: str | None = None, force: bool = False) -> int:
    """#496: a script in the background changed h's objects while the steps that came back after a crash are ahead: the
    change goes after them. With global history all of them go to their end, like a change made without Hindsight."""
    n, hists = 0, [x for x in _REG.all() if x.waits] if use_global(bpy.context) else [h]
    if not force and not any(_changed_while_paused(o, m) for x in hists for m in x.members if (o := idmap.find(m))):
        return 0                # Blender said "changed" (a mode, the file just opened) and nothing is (#572)
    for x in hists:
        x.waits = False
        try:
            n += commit_paused(x, label or "Change", True)
        finally:
            x.waits = x.future_count() > 0
    return n


def commit_paused(h, label="Changes While Off", always=False) -> int:
    """What was changed on h's objects while its recording was paused becomes one step per object (D46: values and
    mesh together). #308: in the middle of the history nothing goes: the step leads from the last state to the
    object as it is now, so the later steps stay before it (always: also when nothing was changed). Returns the number of
    steps made."""
    found = {m: o for m in h.members if (o := find_object(m)) is not None}
    n = 0
    if h.future_count() and not h.held() and (always or any(_changed_while_paused(o, m) for m, o in found.items())):
        from . import joinsep
        states = {m: ensure_state(o) for m, o in found.items()}
        # #597: a deleted one goes along, or it comes back without these steps and they are undone from a wrong shape
        away = {m: st for m in h.members if m not in found and (st := own_state(m)) is not None and st.values}
        states.update(away)
        was, kept = h.cursor, {m: (st.to_snapshot(), dict(st.values)) for m, st in states.items()}
        try:
            h.goto(len(h.entries), states, join_hook=joinsep.join_states)
            if h.future_count():        # a step there can't be read: recording now would cut the later ones
                raise MemoryError(NO_MEMORY_TEXT.format(n=h.cursor))
        except Exception:
            h.cursor = was
            for m, (snap, values) in kept.items():
                states[m].set_snapshot(snap)
                states[m].values = values
            if h.held():
                return 0
            raise
        _journal("CURSOR", {"hist": h.uid, "cursor": h.cursor})
        h.loose |= {e.target for e in h.entries[was:] if e.meta.get("kind") != DATA and find_object(e.target) is None}
        states = {m: st for m, st in states.items() if m not in away}
        for m, st in states.items():
            if multires.MR_KEY in st.light:
                multires.rebase(m, st.light[multires.MR_KEY])
        n += joinsep.record_members(h, found, states, label)
    for m, o in found.items():
        _NATIVE_PENDING.discard(m)     # a Ctrl+Z made while paused is part of what changed, never a move in the history
        if o.type == "MESH" and (multires.active(o) or multires.changed(o)):   # changed: applied while paused
            n += multires.end_visit(o, label) is not None
        # #104: in Sculpt Mode the mesh is the sculpt history's even with Record everything
        elif m in _STATES and not (datarec.is_tracked(o) and o.mode == "OBJECT"):
            n += commit(o, label=label, full=True, _edit=o.mode == "EDIT") is not None
        if datarec.is_tracked(o):
            n += len(datarec.catch_up(o, label) or ())
    return n


def bridge_paused(hists) -> int:
    """commit_paused for the paused ones of hists, which stay paused: before a save, and before a jump writes over
    the objects."""
    n = 0
    for h in hists:
        if h.waits and h.enabled and any(_changed_while_paused(o, m) for m in h.members if (o := find_object(m))):
            n += after_recovered(h)
        if h.enabled or not h.entries:
            continue
        h.enabled = True
        try:
            n += commit_paused(h)
        finally:
            h.enabled = False
    return n


_DRAG = [None, 0.0]     # what drag_goto moved last, and when that jump ended


def drag_goto(context, pos: int, what, held: bool, **kw) -> None:
    """goto for a value Blender drags without saying when the drag began (sidebar slider, Movie Mode): the paused
    objects are compared at its first jump. held: the mouse button is down, so only the drag itself can have moved
    anything in the last 0.3 s. A longer rest compares again."""
    same = held and _DRAG[0] == what and time.monotonic() - _DRAG[1] < 0.3
    goto(context, pos, final=True, compared=same, **kw)
    _DRAG[:] = what if held else None, time.monotonic()


def from_ui() -> bool:
    """For a property's own set or update function: did Blender's interface call it? A script leaves a frame."""
    return sys._getframe(1).f_back is None


def _changed_while_paused(obj, uid) -> bool:
    st, mesh = _STATES.get(uid), isinstance(obj, bpy.types.Object) and obj.type == "MESH"
    if mesh and multires.changed(obj):
        return True
    if mesh and multires.active(obj):
        pass
    elif mesh and st is not None and st.counts:
        if dyntopo_active(obj):
            _flush_dyntopo(obj)
        me = None
        if obj.mode == "EDIT":
            with suspended():
                obj.update_from_editmode()
                me = obj.data.copy()
        try:
            if _observe(obj, st, True, "", obj.mode, me=me) is not None:
                return True
        finally:
            if me is not None:
                with suspended():
                    bpy.data.meshes.remove(me)
    return bool(st is not None and st.values and datarec.is_tracked(obj) and datarec._diff(st.values, datarec.capture(obj)))


def turn_on(context, obj) -> None:
    uid = obj_uid(obj, create=True)
    _REG.disabled.discard(uid)
    h = _REG.history_for(uid)
    if h is not None:
        h.enabled = True
        try:
            commit_paused(h)
        except Exception:
            h.enabled = False           # still paused, so the change stays one to record
            raise
        _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": True,
                          "morph_target": h.morph_target})
        multires._PLAIN.difference_update(h.members)
        ensure_state(obj)
    else:
        if obj.mode != "EDIT":
            ensure_state(obj, refresh=True)
    tag_redraw_all()


def reset_and_turn_off(context, obj) -> None:
    uid = obj_uid(obj, create=True)
    h = _REG.history_for(uid)
    if h is not None:
        at = h.cursor
        h.reset()
        _journal("RESET", {"hist": h.uid, "at": at})
        _REG.remove_object(uid)
    _REG.disabled.add(uid)
    _STATES.pop(uid, None)
    _DIRTY.pop(uid, None)
    tag_redraw_all()


_HIST_BYTES: dict = {}    # history uid -> (signature, sizes key, bytes): memory_stats per history


def _history_bytes(h, gkey) -> int:
    """sum(e.nbytes() for e in h.entries), kept while the history's steps and cursor are the same
    (store._sig) and no step changed size: gkey holds the packer's counters (it packs and
    recompresses in the background) and _ENFORCE_COUNT (packing on the main thread only happens in
    _enforce)."""
    sig = store._sig(h)
    c = _HIST_BYTES.get(h.uid)
    if c is not None and c[0] == sig and c[1] == gkey:
        return c[2]
    b = sum(e.nbytes() for e in h.entries)
    _HIST_BYTES[h.uid] = (sig, gkey, b)
    return b


def memory_stats() -> dict:
    """The Memory panel's numbers (drawn on every redraw while it is open)."""
    total = 0
    steps = 0
    active_b = 0
    active_s = 0
    ah = None
    with contextlib.suppress(Exception):
        ah = history_of(_ctx_active(bpy.context))
    gkey = (store._packer_key(packer), _ENFORCE_COUNT[0], id(_REG))   # read before any size
    hs = _REG.all()
    if len(_HIST_BYTES) > 2 * len(hs) + 16:
        _HIST_BYTES.clear()                          # histories gone: don't keep their sizes
    for h in hs:
        b = _history_bytes(h, gkey)
        total += b
        steps += len(h.entries)
        if h is ah:
            active_b, active_s = b, len(h.entries)
    base = baseline_bytes()
    return {"total_bytes": total, "ram_bytes": total + base, "steps": steps,
            "objects": len(_REG.by_object), "active_bytes": active_b, "active_steps": active_s}


def warnings_for(context, obj) -> list:
    out = []
    if missing_message[0]:
        out.append(("ERROR", missing_message[0]))
    out.extend(load_notes)
    if MEMORY["over"]:
        out.append(("WARNING", MEMORY_TEXT.format(limit=int(SETTINGS.memory_limit_mb))))
    with contextlib.suppress(Exception):
        out.extend(_warn.collect(context, obj))
    return out


# ----------------------------------------------------------------------------- register
def register() -> None:
    ensure_handlers()
    if on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(on_load_post)
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, first_interval=0.5, persistent=True)
    global packer
    try:
        packer = Packer()
    except Exception as e:
        log.warn(f"background packing unavailable, packing inline: {e}")
        packer = None


def unregister() -> None:
    for name, fn in _HANDLERS + (("load_post", on_load_post),):
        hl = getattr(bpy.app.handlers, name)
        while fn in hl:
            hl.remove(fn)
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    _PACKING.clear()
    ex, _PACK_EXEC[0] = _PACK_EXEC[0], None
    if ex is not None:
        ex.shutdown(wait=False)
    global packer
    if packer is not None:
        with contextlib.suppress(Exception):
            packer.stop()
        packer = None
