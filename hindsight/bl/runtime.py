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

from ..core import delta as D, globaltl, history as _history, persist, store, topopack
from ..core.delta import view_bits
from ..core.history import BODIES, MESH, Body, History, MeshState, known
from ..core.registry import Registry, new_uid
from ..core.step import SNAPSHOTS_KEY, WALL, is_unknown, is_wall, old_size, step_to_bytes, unpacked_size, with_encoding
from ..core.store import Packer
from ..core.types import (
    DataChange, JOURNAL_CODEC, MISSING, SETTINGS, Entry, Snapshot, Step, DATA, DELTA, JOIN, TOPO, CHANNEL_TYPES, split_key, key_width,
    key_dtype, MASK_KEY,
)
from . import adapters, datarec, filtering, guard, idmap, log, meshio, multires, rigmark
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
_UNDONE: dict = {}        # uid in _PAUSED -> (mode, mesh) where Blender's undo left its visit: no step until that changes
_DYN_NATIVE: set = set()  # uids whose visit, no step yet, Blender's undo and redo go through (undo_is_blenders)
_DYN_STROKED: set = set()  # uids in _PAUSED with a stroke since Blender's last undo: changed, known without reading the mesh
DYNTOPO_VISIT_LABEL = "Dyntopo"


def _keep_paused_baseline(obj, uid, st) -> bool:
    """D153: Dyntopo pauses recording (Record Dyntopo off, or more than DYNTOPO_TRIS_MAX faces). The baseline
    from before the visit is kept, so the visit becomes one step when it ends (end_paused); reading the
    mesh again here, as before, left the history's earlier steps to be applied to another mesh. An object
    without a step too: the visit is its first one (#579)."""
    if not dyntopo_active(obj) or st is None or not st.counts:
        return False
    h = _REG.history_for(uid)
    if h is not None and not h.enabled:
        return False
    if uid not in _PAUSED:
        _DYN_STROKED.discard(uid)            # another visit's
    _PAUSED.add(uid)
    _UNDONE.pop(uid, None)
    return True


def end_paused(now: bool = False) -> None:
    """D153: a paused Dyntopo visit that has ended (Dyntopo off, Sculpt Mode left) becomes its step; with now
    (before a jump or a save), also one still going on: its mesh is written back first, and the rest of the
    visit is the next step."""
    for uid in list(_PAUSED):
        ob = find_object(uid)
        if ob is None:
            _PAUSED.discard(uid)
            _UNDONE.pop(uid, None)
            continue
        if not now and (dyntopo_active(ob) or uid in _UNDONE and _UNDONE[uid][0] == ob.mode):
            continue
        if stroke_running():
            continue
        # straight from Sculpt Mode to Edit Mode: the visit is its own step, before the edit's
        commit(ob, label=DYNTOPO_VISIT_LABEL, mode="SCULPT", full=True, _pause_end=True, _edit=ob.mode == "EDIT",
               _undo=not now)
        if uid not in _UNDONE:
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
# Objects whose next commit may be a Blender undo/redo landing on a recorded neighbour. Set by the
# undo_post/redo_post handler. Without it, a change that happens to reverse the previous step
# (fill a mask, then clear it) would be mistaken for an undo and not recorded.
_NATIVE_PENDING: set = set()
_BACK_IN: set = set()     # uids in _PAUSED whose visit Blender's undo went back into: 4.2 drops its UV maps there
# Objects whose mesh Hindsight has written since they entered their current mode. Blender's own
# sculpt undo doesn't know about those writes: undoing past one re-applies stale stroke data on
# top of the jumped-to mesh. For these objects Ctrl+Z never falls back to Blender's undo, and a
# Blender undo that lands outside the history is put back (see commit()).
_WROTE: set = set()
_PUT_BACK: dict = {}      # #619: uid -> what differs till a timer puts the mesh back after Blender's undo; None: changed since, so recorded
NATIVE_UNDO_TEXT = ("Blender's own undo can't go back past a history jump in Sculpt or Vertex Paint "
                    "Mode, so it was reversed. Use Ctrl+Z or the slider")
NATIVE_UNDO_EDIT_TEXT = ("Blender's own undo went to an Edit Mode state that isn't next to this object's "
                         "place in its history (with Global Undo off a history jump isn't on Blender's "
                         "undo), so it was reversed. Use the slider")


def mark_written(obj) -> None:
    uid = obj_uid(obj)
    if uid is not None:
        _WROTE.add(uid)
        _DYN_NATIVE.discard(uid)


def wrote(obj) -> bool:
    return obj_uid(obj) in _WROTE


def undo_is_blenders(obj, delta: int = -1) -> bool:
    """While a paused Dyntopo visit that changed something runs Ctrl+Z and redo are Blender's own, one stroke at a time:
    it becomes a step only when it is left, and from then on they are Hindsight's. Undone, it is in Blender's redo
    alone: Blender's while there is any. With Undo Steps 0 Blender can't undo it, with Global Undo off it goes back too
    far. Not once Hindsight wrote the mesh, nor over a stroke recorded with Dyntopo on: Blender's undo gives its points
    back in another order, so it isn't recognised and would become a step."""
    uid = obj_uid(obj) if obj is not None else None
    if uid is None or uid in _WROTE or not bpy.context.preferences.edit.use_global_undo:
        return False
    if bpy.ops.ed.redo.poll():
        if uid not in _DYN_NATIVE:
            return False
    elif (uid not in _PAUSED or delta < 0 and not bpy.context.preferences.edit.undo_steps
          or uid not in _DYN_STROKED | _STROKE_SEEN and commit(obj, full=True, _pause_end=True, _ask=True) is None):
        return False
    _DYN_NATIVE.add(uid)
    h = history_of(obj)
    k = -1 if h is None else h.cursor - 1 if delta < 0 else h.cursor
    m = h.entries[k].meta if 0 <= k < (len(h.entries) if h else 0) else {}
    return not (m.get("extra") or {}).get("dyn") or m.get("label") == DYNTOPO_VISIT_LABEL
_UID_CACHE: dict = {}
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
    for h in r.histories.values():              # made after Delete Earlier Steps, and the file still has those steps
        for i, e in enumerate(h.entries):
            if e.meta.get("label") == "Back to the start" and (n := globaltl.cursor_at(h, globaltl.back_number(e) or 0, i)):
                e.meta["label"] = f"Back to step {n}"
    MEMORY.update(estimate=0, over=False, warned=False)
    _GEN[0] += 1
    _STATES.clear()
    BODIES.clear()
    multires._BASE.clear()
    datarec._SHOWN.clear()
    multires._PLAIN.clear()
    from . import movie
    for kept in (movie._SHOWN, _GROUPS, _HIST_BYTES):       # they name the registry by id(): this one can stand where the last one stood
        kept.clear()
    _DIRTY.clear()
    _STROKE_SEEN.clear()
    _WROTE.clear()
    _PUT_BACK.clear()
    _UID_CACHE.clear()
    _NATIVE_PENDING.clear()
    _BACK_IN.clear()
    _DYN_NATIVE.clear()
    _DYN_STROKED.clear()
    _PAUSED.clear()                 # a visit ends with its file: the opened one's mesh is read anew (#579)
    _UNDONE.clear()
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
# #481: any Python thread of ours can crash it there (its PyC_IsInterpreterActive takes that thread's Python for its
# own), so there is none: the engine's threads, which hold no Python, make the blobs (persistence.write_ready,
# Packer.pack_ready).
NO_THREADS = bpy.app.version < (5, 1, 0)
persist.PYTHON_THREADS[0] = not NO_THREADS


def step_payload(entry):
    """The journal payload of a step: a function giving its bytes, with `.size` (the step's size as it is held)
    for the journal to decide where to encode it (R079: a big step's record is encoded and written on a helper
    thread), and `.on_main` where that thread isn't safe. The step is taken now: the packer may pack the entry meanwhile."""
    st, blob = entry.step, entry.blob

    def fn(**later):
        from ..core.step import Made, step_to_bytes  # local: tests patch core.step.step_to_bytes
        if blob is not None:
            return Made(blob) if later else blob
        return step_to_bytes(st, JOURNAL_CODEC, 0, **later)
    fn.size = entry.nbytes()
    fn.op, fn.step = persist._group(entry), st
    fn.on_main = MESH_STEPS_ON_MAIN and st is not None and bool((st.extra or {}).get("_snapshots"))
    return fn


UNWRITTEN = {"fails": False, "why": None}      # a record nobody could write: said by tick, once until one is written again
UNWRITTEN_TEXT = "Your last change could not be written to the crash record ({}). Save the file: until then a crash would lose it."


def unwritten(e) -> None:
    """From any thread: the person hears of it at the next tick."""
    if not UNWRITTEN["fails"]:
        UNWRITTEN["fails"], UNWRITTEN["why"] = True, str(e) or type(e).__name__


def _journal(rtype, header, payload_fn=None):
    if journal_hook is not None:
        try:
            journal_hook(rtype, header, payload_fn)
        except Exception as e:  # never break recording because of IO
            log.error_once(("journal", str(e)), f"crash-recovery journal error: {e}", e)
            unwritten(e)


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
    # and the mesh each of them uses: its Body is kept under that id (without it the next stroke has nothing to be compared with)
    return used | {m for u in used & _STATES.keys() for m in (_STATES[u].mesh, _STATES[u].mesh_id) if m}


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
    return h is None or h.enabled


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


def read_mesh_snapshot(obj):
    """The object's mesh as a Snapshot. In Edit Mode the mesh attributes are the edit-mode layers,
    so the edit mesh is written back first and a plain copy is read instead."""
    ext = extras_on(obj)
    if obj.mode != "EDIT":
        return meshio.read_snapshot(obj.data, ob=obj, extras=ext)
    with suspended():
        obj.update_from_editmode()
        tmp = obj.data.copy()
    try:
        return meshio.read_snapshot(tmp, ob=obj, extras=ext)
    finally:
        with suspended():
            bpy.data.meshes.remove(tmp)


def mesh_of(uid, values=None):
    """The id of the mesh the object uses now; for one that isn't there the one its values name."""
    ob = find_object(uid)
    return idmap.claim(ob.data) if ob is not None and ob.type == "MESH" else (values or {}).get(MESH)


def refresh_state_any_mode(obj) -> MeshState:
    """Read the object's mesh into its Body again (in Edit Mode from a copy)."""
    if obj.mode != "EDIT":
        return ensure_state(obj, refresh=True, force=True)
    BODIES.pop(idmap.claim(obj.data), None)
    return ensure_state(obj)


def ensure_state(obj, refresh: bool = False, force: bool = False) -> MeshState:
    """The object's state, with a Body for the mesh it uses NOW (its values can still name the one before: the change
    of mesh has no step yet); refresh reads that mesh again. Never over a change that isn't recorded: while the
    recording is paused the baseline stays, unless Hindsight itself wrote the mesh (force)."""
    uid = obj_uid(obj, create=True)
    st = _STATES.get(uid)
    if st is None:
        st = _STATES[uid] = MeshState({}, {})
    st.mesh = idmap.claim(obj.data)
    if getattr(BODIES.get(st.mesh), "counts", None) and (
            obj.mode == "EDIT" or not refresh or not force and (is_paused(uid) or _mesh_owned_elsewhere(obj))):
        return st       # (mesh arrays are not readable in Edit Mode: the pre-edit baseline stays)
    if dyntopo_active(obj) and not stroke_running():
        _flush_dyntopo(obj)          # D145: the mesh as Dyntopo has it, not as it was last written back
    snap = read_mesh_snapshot(obj)
    BODIES[st.mesh] = Body(snap.counts, snap.arrays)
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


# #918: Blender drops these after Edit Mode when they are all 0: no list and such a list are one thing
NO_LIST = ("sharp_face", "sharp_edge", "material_index", "uv_seam")


def _observe(obj, st: MeshState, full: bool, label: str, mode: str, me=None, deep=True, of=None):
    """Diff the mesh (or `me`, a copy of it) against the state. Returns an unsaved Step (seq=0) or None.
    With full, every attribute is compared, and the topology too (deep: see meshio.topology_equal)."""
    # of: the mesh this shape is read from, never the one the values name (claimed: a copy answers to the original's id until then)
    of = of or idmap.claim(obj.data)
    if not st.private:
        st = BODIES.get(of)
        if st is None or not st.counts:     # nothing is known of it: it is read, no step
            ensure_state(obj)
            return None
    if multires.MR_KEY in st.light:      # D221: a Multires snapshot is no mesh to diff against
        _read_back(obj, st)
        return None
    me = me if me is not None else obj.data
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
                    kind=TOPO, before=Snapshot(dict(st.counts), before), after=after, extra={"of": of})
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
        if new is None and old is None or key == meshio.POSITION_KEY and not st.counts["POINT"]:       # #918: no point, no array or an empty one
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
        if d is not None and (len(d.vals) or key.split("|")[0].lstrip(".") not in NO_LIST):
            deltas.append(d)
    meshio.keep_buffers(keys)
    if not deltas:
        return None
    return Step(seq=0, label=label, mode=mode, target=uid, time=time.time(), kind=DELTA, deltas=deltas, extra={"of": of})


def _apply_to_state(st: MeshState, step: Step) -> None:
    st = st if st.private else BODIES[step.extra["of"]]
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
            clamped |= meshio.clamp_weights(st._ensure(k))
    uid = obj_uid(obj)
    if clamped:
        WEIGHTS_CLAMPED.add(uid)
    else:
        WEIGHTS_CLAMPED.discard(uid)       # the note goes when a later restore needed no clamping


def _write_body(mesh, keys, final: bool = True) -> list:
    """The ONLY writer of a recorded shape: the datablock and the arrays both come from the id. Returns the objects
    that use it; without a Body or a datablock nothing is written."""
    body, me = BODIES.get(mesh), idmap.find(mesh) if mesh else None
    if body is None or not body.counts or not isinstance(me, bpy.types.Mesh):
        return []
    if meshio.counts(me) != body.counts:
        keys = {*keys, "__TOPO__"}      # other sizes: the whole mesh, never a channel
    users = [o for o in bpy.data.user_map(subset={me}, value_types={"OBJECT"}).get(me, ()) if o.type == "MESH"]
    if not users:
        with datarec._through_object() as through:
            if "__TOPO__" in keys:
                meshio.write_snapshot(me, body.to_snapshot(), ob=through(me))
            else:       # a whole write takes the shape keys' animation away and puts old pixels in its images
                meshio.write_changes(me, body.arrays, keys, body.removed, ob=through(me))
        body.removed.clear()
        return []
    act = bpy.context.view_layer.objects.active      # who has it in a mode: Sculpt Mode, Dyntopo and Multires are the object's
    users.sort(key=lambda o: (o != act, o.mode == "OBJECT", o.name))
    _write_mesh(users[0], mesh, body, keys, final)
    return users


def _write_mesh(obj, mesh, st: Body, keys, final: bool) -> None:
    """_write_body's: st is mesh's Body, obj an object that uses it."""
    mark_written(obj)
    me = obj.data
    uid = obj_uid(obj)
    dyn_now = dyntopo_active(obj)
    want = _DYN_WANT.pop(uid, None) if uid is not None else None
    want = dyn_now if want is None else (want and obj.mode == "SCULPT")
    dyn = dyn_now or want
    mr_sculpt = obj.mode == "SCULPT" and multires.active(obj)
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
                removed = set(st.removed)

                def _later():       # as its Body is then; a whole write would take a Multires object's sculpted levels away
                    if (body := BODIES.get(mesh)) is not None:
                        body.removed.update(removed - body.arrays.keys())
                    _write_body(mesh, keys, final)
                    return None
                bpy.app.timers.register(_later, first_interval=0.0)
                st.removed.clear()
                return
            if mode != "OBJECT" and is_active:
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
        if o is not None and o.data == me:
            return o, h.members[0]
    if h is not None and any(e.target == uid for e in h.entries):
        return None                       # obj records this mesh itself
    best = None
    for o in bpy.data.objects:
        if o == obj or o.type != "MESH" or o.data != me or o.library is not None:
            continue
        ou = obj_uid(o)
        ho = _REG.history_for(ou) if ou else None
        if ho is None or not ho.entries or ou in _REG.disabled:
            continue
        key = (o.name,)
        if best is None or key < best[0]:
            best = (key, o, ou)
    if best is None:
        return None
    first = _REG.history_for(best[2]).members[0]     # best can be a linked duplicate that only joined: its state is empty
    o = find_object(first)
    return (o, first) if o is not None and o.data == me else (best[1], best[2])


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
           _mr_step=None, _deep: bool = True, _pause_end: bool = False, _undo: bool = False, _ask: bool = False):
    """Record what changed on obj since the last commit as ONE step. Returns the Step or None. _undo: the change may
    be Blender's undo stopping inside a paused visit, which is no step. _ask: only say what the running visit changed."""
    if obj is None or obj.type != "MESH":
        return None
    uid = obj_uid(obj, create=True)
    _DIRTY.pop(uid, None)
    stroked = uid in _STROKE_SEEN
    _STROKE_SEEN.discard(uid)
    if _mr_step is None and multires.active(obj):
        return None      # a Multires object: its step is the visit's (multires.end_visit), never a stroke's
    if not _edit and obj.mode != "EDIT":
        _leave_shared(obj, uid)
        shared = _shared_owner(obj, uid)
        if shared is not None:
            # D104: one mesh, one history. The step is the owner's (it writes the one mesh); obj
            # joins that history, so its slider shows it too.
            o, ou = shared
            ho = _REG.history_for(ou)
            if _REG.history_for(uid) is not ho and uid not in _REG.disabled:
                _REG.attach(uid, ho)
                _journal("META", {"hist": ho.uid, "members": list(ho.members), "enabled": ho.enabled,
                                  "morph_target": ho.morph_target})
            # the mesh is in the owner's state alone; obj's has its own values (#532: with one state for both, the slider
            # gave one object the other's name, and that became a step)
            _STATES[uid] = MeshState({}, {}, mine.values if (mine := _STATES.get(uid)) is not None else None)
            if ou not in _STATES or not _STATES[ou].counts:
                ensure_state(o, refresh=True)
                if stroked:
                    _tell_no_step(obj)
                return None
            return commit(o, label=label, mode=mode or obj.mode, full=full)
    if obj.mode == "EDIT" and not _edit:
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
        if stroked:
            _tell_no_step(obj)
        return None
    if _undo != "now" and (left := _PUT_BACK.get(uid)) is not None:
        if stroked and dyntopo_active(obj):
            _flush_dyntopo(obj)
        if (new := _observe(obj, st, True, "", mode)) is None or _inverse_matches(new, left, st, False):
            return None
        _PUT_BACK[uid], full = None, True    # the person changed it before the timer came: a step, nothing is put back
    if _blocking(obj) and not _pause_end:
        undone = uid in _NATIVE_PENDING
        if undone:                           # an undo that stays in the visit: what the user does next is no undo
            _NATIVE_PENDING.discard(uid)
            _BACK_IN.add(uid)
        if not _keep_paused_baseline(obj, uid, st):
            ensure_state(obj, refresh=True)
        elif stroked and not undone:
            _DYN_STROKED.add(uid)
        return None
    visit, back_in = uid in _PAUSED, uid in _BACK_IN
    if visit:                                # D153: the paused visit ends here: everything it changed, one step
        left = _UNDONE.pop(uid, None)
        if _undo and left and left[0] == obj.mode and _observe(obj, left[1], True, "", obj.mode) is None:
            _UNDONE[uid] = left              # only Blender's late updates after its undo
            return None
        _PAUSED.discard(uid)
        _BACK_IN.discard(uid)
        full = True
        label, mode = DYNTOPO_VISIT_LABEL, _shared("SCULPT")
    h = _REG.history_for(uid)
    if h is not None and not h.enabled:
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
    elif _DYN_LAST.get(uid):
        full = True                          # 4.2 renumbers the points when Dyntopo ends: positions alone tear the mesh
    src = None
    if _edit and obj.mode == "EDIT":
        # In Edit Mode the mesh's attributes are the edit-mode layers ("position" isn't one of them):
        # read a plain copy of the mesh instead (update_from_editmode has made it current).
        with suspended():
            src = obj.data.copy()
    try:
        step = _mr_step if _mr_step is not None else _observe(obj, st, full, label, mode, me=src, deep=_deep)
    finally:
        if src is not None:
            with suspended():
                bpy.data.meshes.remove(src)
    native = uid in _NATIVE_PENDING
    _NATIVE_PENDING.discard(uid)
    back = None
    if step is None and not native and not _undo and (datarec._SHOWN.get(uid) or (0, None))[1] is not None \
            and _observe(obj, st, True, label, mode) is None:
        back = datarec._SHOWN.pop(uid)       # an act brought back what is held: what the undo showed is a step first
        step = back[1]
        step.label = "Undo in Blender"
    if step is None:
        return None
    if visit and step.kind == DELTA and all(d.key == MASK_KEY and not d.idx.size for d in step.deltas):
        _apply_to_state(st, step)            # Dyntopo only switched on and off adds an empty mask layer: no step
        return None
    if (visit or native) and step.kind == TOPO and meshio.same_but_order(step.before, step.after, native or back_in):
        # 4.2: Blender's undo back into a finished visit has its points in another order. The history's order is kept
        _put_back_after_native_undo(obj, st, step, "") if _undo else _revert(obj, st, step)
        return None
    if _ask:
        _PAUSED.add(uid)
        if back_in:
            _BACK_IN.add(uid)
        return step
    was = bool(_DYN_LAST.get(uid))
    if dyn or was:                           # D145: going back and forward puts Dyntopo on or off with it
        step.extra = dict(step.extra or {})
        step.extra["dyn"] = [int(was), int(dyn)]
    _DYN_LAST[uid] = dyn
    if h is not None and native:
        # Native undo / redo / F9 redo moved the mesh onto a neighbouring recorded state. The
        # direction Blender went is tried first: after a step that returned to an earlier state,
        # both neighbours can match.
        for idx, inverse in globaltl.beside(h, UNDO_DIRECTION[0] == "redo"):
            near = h.step(idx)
            if near is not None and _inverse_matches(step, near, st, inverse):
                stood, h.cursor = h.cursor, idx if inverse else idx + 1
                UNDO_MOVES[0] += 1
                _apply_to_state(st, step)
                for x in (h, *globaltl.take_along(_REG, h, stood)):
                    _journal("CURSOR", {"hist": x.uid, "cursor": x.cursor})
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
        far = _undo and to_end(h)
        if far or _undo == "now" and not visit:  # #1018: an undo makes no step
            step = _observe(obj, st, full, label, mode) if far else step
            datarec._SHOWN[uid] = datarec.capture(obj), step
            return None
    if (shown := back or uid in datarec._SHOWN) and not back and datarec.as_shown(uid, datarec.capture(obj), step) and not stroked:
        return None                              # only Blender's late updates after its undo
    if visit and native and _undo:           # 5.2.6 has an undo stop with Dyntopo off and the mesh in triangles (#579)
        snap = meshio.read_snapshot(obj.data, ob=obj, extras=extras_on(obj) or topo_extras_on(obj))
        _PAUSED.add(uid)
        _UNDONE[uid] = obj.mode, MeshState(snap.counts, snap.arrays)
        return None
    if h is not None:
        keep_ahead(h)
        if h.future_count():
            _DYN_LAST[uid], n = was, len(h.entries)
            return h.step(len(h.entries) - 1) if after_later(h, obj, label, step) and len(h.entries) > n else None
    else:
        h = _REG.create(uid)
        _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": True,
                          "morph_target": None})
    if visit or step.kind == TOPO:      # #918: a mesh without a UV map gets one with the first shape added in Edit Mode
        datarec.take_uvmaps(obj, st, step)
    if shown:
        datarec.take_shown(obj, st, step)
    if visit:
        _DYN_NATIVE.discard(uid)
    group = OP_GROUP[0]
    try:
        if others_behind():         # h is at its end, others are not: they stay as they are on screen, in the same place
            OP_GROUP[0] = group or [None]
            after_later(None, obj, label)
        _number(step)
    finally:
        OP_GROUP[0] = group
    at = h.cursor
    if not h.push(step):
        return h.step(len(h.entries) - 1)
    _apply_to_state(st, step)
    if step.kind != DELTA and obj.mode == "TEXTURE_PAINT" and texture_on():
        refresh_images(obj, st)      # a rebuilt mesh dropped the image baselines
    if step.kind == DELTA and getattr(obj.data, "shape_keys", None) is not None:
        _SHAPES_STALE.add(uid)   # D106: a stroke can change a shape key; read again when leaving
    entry = h.entries[-1]
    _journal("STEP", {"hist": h.uid, "at": at}, step_payload(entry))
    _enforce(h)
    with contextlib.suppress(Exception):
        datarec.drop_undone_jumps()
    tag_redraw_all()
    return commit(obj, label, mode, True) or step if back else step


_GOING = [False]        # after_recovered is taking them along: a step it makes takes nobody along again


def _along(h) -> list:
    """The histories that a change to h goes to the end with: all with global history, else h and the scenes, which say
    which objects there are (#532: an object that Ctrl+Z brought back, then worked on, was gone at the end)."""
    kin = _kin(h, len(h.entries)) if h is not None else ()
    return [x for x in _REG.all() if x is h or x.uid in kin or x.members and (use_global(bpy.context) or datarec.is_scene_state(x.members[0]))]


def others_behind() -> bool:
    """Does any history that goes along with a change have later steps that can be played?"""
    return not _GOING[0] and any(x.cursor < len(x.entries) and x.enabled and x.members and x.stuck is None and not x.held() for x in _along(None))


def after_later(h, obj, label, step=None, keep=()):
    """No step is ever replaced: a change made after going back comes after the last step. The later steps are played in
    memory, then the step leads from the last state to what is on screen. With global history all others go to their
    end too (h None: only they). None: they can't be played now; a stroke (step) is put back,
    any other change waits for the next tick. Else what _put_back_far takes to undo it (keep: objects that may be gone then)."""
    hists, dirty = [], [(d, d.copy()) for d in (_DIRTY, datarec._DIRTY, datarec._MESH_DIRTY)]
    try:
        for x in _along(h):
            if x is h or x.enabled and x.future_count():
                hists.append((x, x.cursor, len(x.entries), x.waits, {
                    m: (s, s.to_snapshot() if (o := find_object(m)) and (o == obj or o in keep or _changed_while_paused(o, m))
                        else None, dict(s.values)) for m in x.members if (s := _STATES.get(m))}))
                if x is not h:
                    x.waits = x.waits or x.entries[x.cursor]
        after_recovered(h, label, True)
    except Exception as e:
        names = ", ".join(_name_of(x) for x, *_ in hists)
        log.error_once(("far", names, str(e)), f"could not play the later steps of {names}: {e}", e)
        _put_back_far(obj, step, hists, dirty)
        tell(PUT_BACK_TEXT if step is not None else WAITS_TEXT if h is not None else KEPT_LATER_TEXT + BEHIND_TEXT.format(names=names))
        return None
    text = KEPT_LATER_TEXT
    if behind := [_name_of(x) for x, *_ in hists if x.future_count()]:
        text += BEHIND_TEXT.format(names=", ".join(behind))
    log.info(text)
    with contextlib.suppress(Exception):
        flash_status("Hindsight: " + text, 10.0)
    return hists, dirty


def _late(h, step) -> None:
    log.warn(f"{step.label} on {_name_of(h)} came while the slider was back: it is recorded after the last step")
    if step.records or step.kind != DATA or (o := idmap.find(step.target)) is None or _changed_while_paused(o, step.target):
        after_later(h, idmap.find(step.target), step.label)     # else nothing changed: no Back that nobody made


_history.LATE[0] = _late


PUT_BACK_TEXT = ("The later steps can't be played right now, so your last change was put back. "
                 "Close something and make it again")


def _put_back_far(obj, step: Step, hists, dirty) -> None:
    """The steps ahead can't be played now: what was changed before them is put back, the next change is an ordinary one."""
    for x, at, n, waits, kept in hists:
        if played := x.cursor != at:         # to its end, before the error
            del x.entries[n:]
            x.cursor = at
            _journal("TRUNC", {"hist": x.uid, "keep": n, "alone": True})
            _journal("CURSOR", {"hist": x.uid, "cursor": at})
        x.waits = waits
        for m, (st, snap, values) in kept.items():
            o, st.values = find_object(m), values
            if snap is not None:
                st.set_snapshot(snap)
                if o == obj and step is not None:
                    _revert(o, st, step)     # another object's change stays: it is recorded at the next tick
            elif played and o is not None:   # nobody changed it: on screen it is as it was here
                ensure_state(o, True, True)
    for d, was in dirty:
        d.update(was)


KEPT_LATER_TEXT = "The later steps are kept. Your change comes after them, as the last step"
BEHIND_TEXT = ". The slider is not at the end: the later steps of {names} could not be played"


def put_back_now() -> None:
    """Before a save: a mesh that waits to be put back is put back now, or the file holds what Blender's undo left."""
    for uid in list(_PUT_BACK):
        _put_back(uid)


def _put_back(uid) -> None:
    """What the person changed since Blender's undo is a step, then nothing is put back. A mesh that can't be read or
    recorded is never written over: it still waits, for the next change or save."""
    ob = find_object(uid)
    if uid not in _PUT_BACK or ob is None or dyntopo_active(ob) and not _flush_dyntopo(ob):
        return
    commit(ob, full=True)
    if (left := _PUT_BACK.pop(uid)) is not None:
        st = _STATES[uid]
        _write_body(st.mesh_id, {d.key for d in left.deltas} | set(st.removed) if left.kind == DELTA else {"__TOPO__"})
        tag_redraw_all()


def _put_back_after_native_undo(obj, st: MeshState, step: Step, text: str = NATIVE_UNDO_TEXT) -> None:
    keys = {d.key for d in step.deltas} | set(st.removed) if step.kind == DELTA else {"__TOPO__"}
    if obj.mode == "EDIT":
        keys = {"__TOPO__"}       # in Edit Mode the edit mesh is written by leaving and entering it
    name, uid = obj.name, obj_uid(obj)
    waits = not bpy.app.background and obj.mode != "EDIT"

    @guard.guarded("recorder")
    def _later():
        if stroke_running():
            return 0.1            # never under a running stroke
        if waits:
            _put_back(uid)
        elif bpy.data.objects.get(name) is not None:
            _write_body(st.mesh_id, keys)
            tag_redraw_all()
        return None
    # Never write meshes or switch modes inside Blender's undo handler: do it right after.
    if bpy.app.background:
        _later()                  # tests call the handler themselves, outside Blender's undo
    else:
        if waits:
            _PUT_BACK[uid] = _observe(obj, st, True, "", obj.mode) or step
        bpy.app.timers.register(_later, first_interval=0.0)
    if not text:
        return
    log.warn(text)
    with contextlib.suppress(Exception):
        flash_status("Hindsight: " + text, 10.0)


def _revert(obj, st: MeshState, step: Step) -> None:
    if step.kind == DELTA:
        _write_body(step.extra["of"], {d.key for d in step.deltas} | set(st.removed))
    else:
        _write_body(step.extra["of"], {"__TOPO__"})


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
        # as it is recorded (one Body for all who use it: read again here, a change without a step would be lost)
        ensure_state(obj)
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
    elif uid not in _PAUSED:     # active again while its paused visit goes on: the mesh from before it is kept (#579)
        ensure_state(obj, refresh=True)
    if not is_paused(uid):
        refresh_extras(obj)      # D106: weights and shapes as they are now (Weight Paint isn't a step)
    if obj.mode == "TEXTURE_PAINT" and texture_on():
        refresh_images(obj)


def check_mode_transition() -> None:
    if _IN_UNDO[0]:
        return                 # a step made now would cut the ones after a slider that hasn't followed; the tick looks again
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
            ensure_state(prev)      # D39: the mesh's owner records this visit: beside the Body from before it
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
    _IN_UNDO[0] = False        # no timer runs inside an undo: one that never ended stops nothing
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
            commit(ob, _undo=True)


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
    if not _PACKING and not NO_THREADS:        # up to 5.0 (#481) it stays unpacked in memory: 1 to 3 %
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
    if p is not None:
        p.pack_ready()
    idle = p._user_idle_for() if p is not None else TOPO_PACK_IDLE_S
    if _PACKING or (idle >= TOPO_PACK_IDLE_S and not _DIRTY and not stroke_running()):
        pack_idle_states()


def tick() -> float:
    """Commits each stroke as it ends (or once updates settle). Never raises."""
    from . import persistence
    busy = False
    try:
        persistence.write_ready()       # #481; not in _tick_once: what waits is written with the recorder off too
    except Exception as e:
        log.error_once(("write_ready", str(e)), f"crash-recovery journal error: {e}", e)
    try:
        if UNWRITTEN["why"] is not None:
            why, UNWRITTEN["why"] = UNWRITTEN["why"], None
            _tell("WARNING", UNWRITTEN_TEXT.format(why))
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
        note_op()
    except Exception as e:
        log.error_once(("note_op", str(e)), f"could not note the last operation: {e}", e)
    try:
        from . import movie
        movie.follow_new_steps()        # #107; the camera check has its own timer now (#113, camrig.start)
    except Exception as e:
        log.error_once(("movie_follow", str(e)), f"Movie Mode error: {e}", e)
    return 0.02 if (_DIRTY or busy or persistence._JW["jobs"]) else 0.1


OP_GROUP = [None]             # [first step number] while one operator's changes are recorded (D52)
_IN_UNDO = [False]            # between undo_pre and undo_post: the scene is the new one, the slider not yet (check_mode_transition)
UNDO_DIRECTION = ["undo"]      # which way Blender's last undo or redo went (see commit, datarec.on_undo)
UNDO_MOVES = [0]               # histories moved by Blender's undo or redo: Movie Mode's Step value follows (#107)


@persistent
@guard.guarded("undo_sync")
def before_undo(*_a) -> None:
    _IN_UNDO[:] = True, {me.as_pointer(): me.session_uid for me in bpy.data.meshes}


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


def to_end(h) -> bool:
    """Blender's undo went to a place no step beside h's slider shows: the slider goes to the end and the end's state is
    held, so the next change cuts no step and holds what differs. False: nothing done, it is there or a change of mesh lies between"""
    if h.cursor >= len(h.entries) or any(datarec.is_switch(e.meta) for e in h.entries[h.cursor:]):
        return False
    h.goto(len(h.entries), {m: _STATES[m] for m in h.members if m in _STATES})
    _journal("CURSOR", {"hist": h.uid, "cursor": h.cursor})
    UNDO_MOVES[0] += 1
    tag_redraw_all()
    return True


_LAST_OP = {"seq": None, "op": None, "group": None}     # the operator that made the last steps, and their place in Global


def _last_op():
    """(address, settings) of the last operator Blender keeps, a macro's parts with it."""
    def read(op):
        rna = op.properties.bl_rna.properties
        return [repr(v[:] if getattr(p, "is_array", False) else v) for p in rna if p.type not in ("POINTER", "COLLECTION")
                for v in (getattr(op.properties, p.identifier),)]
    ops = bpy.context.window_manager.operators
    return (ops[-1].as_pointer(), [read(ops[-1]), *map(read, ops[-1].macros)]) if len(ops) else None


def note_op() -> None:
    """After every tick: which operator made the steps that are new."""
    if _LAST_OP["seq"] == _REG.next_seq:
        return
    last = max((x.entries[-1] for x in _REG.all() if x.entries), key=lambda e: e.seq, default=None)
    _LAST_OP.update(seq=_REG.next_seq, op=_last_op(), group=last and globaltl._group_key(last))


def _redone_op() -> None:
    """Adjust Last Operation (F9) undoes the last operator and runs it again with other settings: one act, one step. Its
    steps go here, as the adjusted ones come at the next tick. Nothing else ever takes a step away."""
    was, now = _LAST_OP["op"], _last_op()
    if not was or not now or now[0] != was[0] or now[1] == was[1]:
        return
    for h in _REG.all():
        k = len(h.entries)
        while k and globaltl._group_key(h.entries[k - 1]) == _LAST_OP["group"]:
            k -= 1
        if k == len(h.entries) or h.held() or any(e.meta.get("kind") == JOIN or datarec.is_switch(e.meta) for e in h.entries[k:]):
            continue
        if h.cursor > k:
            h.goto(k, {m: _STATES[m] for m in h.members if m in _STATES})
        if h.cursor == k:
            del h.entries[k:]
            _journal("TRUNC", {"hist": h.uid, "keep": k, "alone": True})
            tag_redraw_all()


def _after_native_undo() -> None:
    """Compare the mesh with our state (commit() detects the match)."""
    _IN_UNDO[0] = False
    _GEN[0] += 1
    try:
        idmap.restore_after_undo()        # D42: ids set after Blender's undo push come back first
    except Exception as e:
        log.error_once(("restore_ids", str(e)), f"could not restore ids after undo: {e}", e)
    _UID_CACHE.clear()
    _UNDONE.clear()                          # each undo is looked at anew
    _DYN_STROKED.clear()
    try:
        if UNDO_DIRECTION[0] == "undo":
            _redone_op()
    except Exception as e:
        log.error_once(("redone_op", str(e)), f"could not take the adjusted operation's step back: {e}", e)
    _NATIVE_PENDING.update(_STATES.keys())   # objects in other modes are checked on their next commit
    # D53: Hindsight's jumps on Blender's undo are matched first; an object whose history that moved
    # is where it belongs and isn't compared again (in Edit Mode that compare would undo the undo)
    moved = set()
    try:
        moved = datarec.on_undo(UNDO_DIRECTION[0]) or set()
    except Exception as e:
        log.error_once(("datarec_undo", str(e)), f"data recorder error after undo: {e}", e)
    obj = _active()
    h = history_of(obj) if obj is not None else None
    if h is not None and h.uid in moved:
        _NATIVE_PENDING.discard(obj_uid(obj))
        st = _STATES.get(obj_uid(obj))
        if obj.type == "MESH" and obj.mode in RECORD_MODES and st is not None and st.counts and not _blocking(obj) \
                and _observe(obj, st, True, "", obj.mode) is not None:
            to_end(h)      # datarec.on_undo matched the values alone: the mesh is of no step beside the slider
        return
    if obj is not None and obj.type == "MESH" and obj.mode in RECORD_MODES:
        if obj_uid(obj) in _STATES:
            commit(obj, _undo="now")
    elif obj is not None and obj.type == "MESH" and obj.mode == "EDIT" and edit_steps_on(obj):
        if obj_uid(obj) in _STATES:
            commit_edit(obj, "Edit")


_HANDLERS = (("depsgraph_update_post", on_depsgraph), ("undo_pre", before_undo), ("redo_pre", before_undo),
             ("undo_post", on_undo), ("redo_post", on_redo))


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


def _after_mesh_write(ob, uvmaps: bool) -> None:
    try:
        adapters.after_mesh_write(ob)      # D108: UV map flags, once the UV maps exist again
    except Exception as e:
        log.error_once(("after_mesh_write", str(e)), f"could not finish restoring {ob.name}: {e}", e)
    # A mesh's first UV map, made in Edit Mode, was a step of its own (files of older versions): the place between
    # the two has the mesh with the map and the list without it. There, and where the mesh was written (uvmaps),
    # the mesh says which maps there are; elsewhere the list may be another object's business (a linked duplicate).
    st = datarec._state(idmap.uid_of(ob))
    old = st.values.get(datarec.UVMAPS)
    if uvmaps and old is not None and ob.type == "MESH" and ob.data is not None and not dyntopo_active(ob):
        new = adapters.group_lists(ob)["uvmaps"]
        if [u[0] for u in new] != [u[0] for u in old]:
            st.values[datarec.UVMAPS] = new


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


def _next_multires(h, uid):
    """The first Multires step of uid from the cursor on. None: there is none."""
    return next((i for i in range(h.cursor, len(h.entries)) if (h.entries[i].meta.get("extra") or {}).get("multires") and h.entries[i].target == uid), None)


def _multires_here(h, obj, st):
    """multires._BASE for obj at h's cursor, from the record: the variable is of the last visit, and that can be at another place.
    None: no levels of it are known here."""
    uid = obj_uid(obj)
    if not any((e.meta.get("extra") or {}).get("multires") and e.target == uid for e in h.entries[:h.cursor]):
        at = _next_multires(h, uid)
        if at is None and uid not in multires._BASE:
            return None
        if at is not None and (step := h.step(at)) is not None and multires.MR_KEY not in step.before.arrays:
            return None         # Multires was added in it
    _played_multires(h, obj, st, False)
    return multires._BASE.get(uid)


def _played_multires(h, obj, st, on: bool) -> None:
    """h was played in memory: obj's last snapshot goes on a copy of it, for the deltas after it (on: the state becomes that mesh),
    or with them written on it, as what the change after them is compared with (_multires_stops does it for a jump).
    Before the first snapshot: the one it was made from has the levels there."""
    uid = obj_uid(obj)
    last = next((i for i in range(h.cursor - 1, -1, -1) if (h.entries[i].meta.get("extra") or {}).get("multires") and h.entries[i].target == uid), None)
    at = last if last is not None else _next_multires(h, uid)
    if at is not None and (step := h.step(at)) is None:
        raise MemoryError(NO_MEMORY_TEXT.format(n=at))
    levels = multires._BASE[uid][1] if at is None else (step.before if last is None else step.after).arrays[multires.MR_KEY]
    with multires.guests():
        copy = obj.copy()
        copy.data = obj.data.copy()
        multires.restore(copy, levels)
        if on:
            _read_back(copy, st)
        elif step := _observe(copy, st, True, "", "OBJECT", of=st.mesh_id):
            # the copy's mesh has an id of its own, and no Body: obj's goes on it, and never on obj's own mesh
            _write_mesh(copy, step.extra["of"], st.body, {d.key for d in step.deltas} | set(st.removed) if step.kind == DELTA else {"__TOPO__"}, True)
        raw = multires._mesh_bytes(copy)
    obj_uid(obj)        # the id is its own again, not the copy's
    multires.rebase(uid, multires.pack(raw), raw)


GUESSED_TEXT = "You can't go {way} past step {n}: this file doesn't say which mesh the step there belongs to"
DAMAGED_TEXT = "You can't go {way} past step {n}: the mesh saved in the step there is damaged"


NO_MEMORY_TEXT = "There wasn't enough memory to go past step {n}. Nothing is lost: close something and try again"
WAITS_TEXT = "There isn't enough memory to record your change yet. Close something: it is tried again by itself"
# D221: a Multires snapshot is a mesh datablock, not arrays
History.adds_up = staticmethod(lambda counts, arrays: arrays.keys() == {multires.MR_KEY} or meshio.adds_up(counts, arrays))


def _put_right(h, at: dict) -> None:
    """The one repair after a jump that failed: the cursor where it was before the part that failed (at)
    and every Body as Blender has it."""
    h.cursor = at["cursor"]
    for m, st in at["states"].items():
        idb = _find_any(m)
        if idb is None:
            continue
        if isinstance(idb, bpy.types.Object) and idb.type == "MESH":
            refresh_state_any_mode(idb)
        if st.values:
            st.values = datarec.capture(idb)


def _goto_history(h, pos: int, final: bool, acc: dict | None = None) -> dict:
    """_jump, put right when it fails. On its own (no acc) every way in takes along the histories that share a mesh (_kin)."""
    if acc is None and len(kin := _kin(h, pos)) > 1:
        return goto_exact(kin, final)
    waits, first = h.waits, h.waits_at()
    if h.branch is None and (first is None or h.stuck is None and max(pos, h.cursor) > first):
        h.waits = False     # who jumps in among the steps that wait has chosen where to go on (#496, #628), not on a branch: unseen (#637)
    at: dict = {}
    try:
        settle = datarec.left_behind([(h, pos)] if final and acc is None else ())
        changes = _jump(h, pos, final, acc, at)
        settle()
        return changes
    except Exception:
        h.waits = waits                 # it got nowhere: a change still goes after the steps ahead (#628)
        if at:
            if h.cursor != at["cursor"]:    # writing failed: what is written already goes back the way it came
                with contextlib.suppress(Exception):
                    _jump(h, at["cursor"], final, {"hists": {}, "vb": {}, "va": {}, "meshes": {}, "wrote": False,
                                                   "object_mode": True}, {})
            _put_right(h, at)
        raise


_SHAPED: dict = {}      # history uid -> [its entries read, the seq of the last one, {mesh id: its last shape step's seq}]


def _shaped(h) -> dict:
    """{mesh id: the seq of its last shape step in h}, each step read once."""
    n, es = 0, h.entries
    got = _SHAPED.get(h.uid)
    if got is not None and got[0] <= len(es) and (not got[0] or es[got[0] - 1].seq == got[1]):
        n, _seq, meshes = got
    else:
        meshes = {}
    if n < len(es):
        for e in es[n:]:
            meshes.update(dict.fromkeys(_shapes_in(e), e.seq))
        _SHAPED[h.uid] = [len(es), es[-1].seq, meshes]
    return meshes


def _shapes_in(e) -> set:
    return {u for u in (e.of if e.kind != DATA else None, *((e.meta.get("extra") or {}).get("bodies") or ())) if u}


def _kin(h, pos: int) -> dict:
    """{history uid: cursor} of a jump of h alone: h, and each history with shape steps of a mesh this crosses, at the same time,
    closed over the meshes those cross. Forward also what an earlier step of h took back with it."""
    pos = max(0, min(int(pos), len(h.entries)))
    at, forward = {h.uid: pos}, pos > h.cursor
    t = h.entries[pos].seq if pos < len(h.entries) else float("inf")
    meshes = {u for e in h.entries[0 if forward else pos:pos if forward else h.cursor] for u in _shapes_in(e)}
    grown = bool(meshes)
    while grown:
        grown = False
        for x in _REG.histories.values():
            if x.uid in at or meshes.isdisjoint(_shaped(x)):
                continue
            c = x.cursor
            while (c < len(x.entries) and x.entries[c].seq < t) if forward else (c and x.entries[c - 1].seq >= t):
                c += 1 if forward else -1
            over = {u for e in x.entries[min(c, x.cursor):max(c, x.cursor)] for u in _shapes_in(e)}
            if not meshes.isdisjoint(over):
                at[x.uid], grown = c, True
                meshes |= over
    return at


def kin_lists(h, pos: int) -> list:
    """[(History, cursor)] of the other lists that go along when h's slider goes to pos."""
    return [(_REG.histories[u], c) for u, c in _kin(h, pos).items() if u != h.uid]


def framed_lists(h, st) -> tuple:
    """(what tells that the shapes changed, the other lists with steps of the mesh `st` shows, going back and going
    forward): what the slider in use takes along from here to its first and its last place."""
    glob, others = use_global(bpy.context), [x for x in _REG.histories.values() if x is not h and st.mesh_id in _shaped(x)]
    if glob and others:
        moved = {id(x) for x in globaltl._visible_histories(_REG, _visible_uids())}
        others = [x for x in others if id(x) in moved]
    kin = ([(x, 0) for x in others], [(x, len(x.entries)) for x in others]) if glob else (kin_lists(h, 0), kin_lists(h, len(h.entries)))
    return (glob, st.mesh_id, *((x.uid, len(x.entries), x.entries[-1].seq) for x in others)), kin


def kin_names(h) -> list:
    """The other objects whose history can go along with h's slider."""
    mine = _shaped(h).keys() if h is not None else set()
    return sorted(_name_of(x) for x in _REG.histories.values() if x is not h and x.members and not mine.isdisjoint(_shaped(x))) if mine else []


def goto_exact(at: dict, final: bool, acc: dict | None = None) -> None:
    """Histories to these cursors ({uid: cursor}), step by step in the order the steps were made; one entry on Blender's undo."""
    own, was = acc is None, {u: _REG.histories[u].cursor for u in at}
    acc = {"hists": {}, "vb": {}, "va": {}, "meshes": {}, "wrote": False, "object_mode": True} if own else acc

    def moves(to):
        return [(_REG.histories[u], c) for u, c in (globaltl.moves_to(_REG, to) if len(to) > 1 else to.items())]
    settle = datarec.left_behind(moves(at) if final and own else ())
    try:
        for x, c in moves(at):
            _goto_history(x, c, final, acc)
    except Exception:
        with contextlib.suppress(Exception):    # one that failed: the others back to it, never two times on one mesh
            for x, c in moves(was):
                _goto_history(x, c, final, acc)
        raise
    if own:
        _jump_done(acc, final)
    settle()


def _jump_done(acc: dict, final: bool) -> None:
    """The end of a jump in several moves: one entry on Blender's undo."""
    datarec.jump_written()
    datarec.let_drivers_run()
    if acc["wrote"] and final and not IN_HANDLER[0] and acc["object_mode"] and datarec.push_jump():
        datarec.note_jump(acc["hists"], acc["vb"], acc["va"], acc["meshes"])
    datarec.resolve_missing_refs()


def _leave_edit(ob):
    """What has ob's mesh in Edit Mode, taken out of it: ob itself or (D51) a linked duplicate. None: nobody."""
    editor = ob if ob.mode == "EDIT" else _mesh_editor(ob)
    if editor is not None:
        with suspended(), bpy.context.temp_override(object=editor, active_object=editor):
            bpy.ops.object.mode_set(mode="OBJECT")
    return editor


def _jump(h, pos: int, final: bool, acc: dict | None, at: dict) -> dict:
    """Move one history to pos and write what changed to Blender. With acc (a global jump), the
    move is noted in acc instead of being pushed onto Blender's undo stack on its own."""
    pos = max(0, min(int(pos), len(h.entries)))
    multires.flush()
    lo, hi = h.reach()
    # within reach: a stop past it would never be got to. Record Multires on or off: the restores don't ask either
    stops = _multires_stops(h, max(lo, min(pos, hi)))
    if stops:                                # one jump in parts, one entry on Blender's undo (as global_goto)
        own = acc is None
        if own:
            acc = {"hists": {}, "vb": {}, "va": {}, "meshes": {}, "wrote": False, "object_mode": True}
        for p in stops:
            _goto_history(h, p, final, acc)
        changes = _goto_history(h, pos, final, acc)
        if own:
            _jump_done(acc, final)
        return changes
    states, away = {}, set()
    for m in list(h.members):
        ob = find_object(m)
        if ob is None:
            other = _find_any(m)
            if other is not None:
                states[m] = datarec.baseline(other, m)
            elif _scene_history(h):
                states[m] = _STATES.setdefault(m, MeshState({}, {}))    # #110: a scene that isn't there
            elif getattr(_STATES.get(m), "counts", None):
                states[m] = _STATES[m]      # #1061: away: nothing is written, but its state walks with its cursor
                away.add(m)
            continue
        if ob is not None:
            if ob.mode == "EDIT":
                with suspended():
                    bpy.ops.object.mode_set(mode="OBJECT")
                commit(ob, label="Edit Mode", mode="EDIT", full=True)
                with suspended():
                    bpy.ops.object.mode_set(mode="EDIT")
            states[m] = ensure_state(ob)
    tracked = [m for m in h.members if datarec.uid_tracked(m) and m not in away]
    vb = {m: dict(states[m].values) for m in tracked if m in states}
    before = h.cursor
    adapters.keyed.leave(h)
    changes = {}
    wrote_data = False
    # A jump that may go onto Blender's undo stack: note each recorded mesh before it's written, so
    # Blender's undo of the jump can be told apart from anything else (datarec.on_undo)
    ids = (acc or {}).get("ids")            # a drag: its first write of a mesh, not of one its own jumps made
    pushing = (final or ids) and not IN_HANDLER[0] and datarec.can_push()
    meshes = acc["meshes"] if acc is not None else {}
    shapes: dict = {}
    at.update(cursor=h.cursor, states=states)
    changes = h.goto(pos, states, join_hook=_join_hook, shapes=shapes)
    # out of Edit Mode before the lists: leaving it makes a shape key again that the list took away (#987)
    objs = {m: ob for m in states if (ob := find_object(m)) is not None}
    editors = [e for m, ob in objs.items() if ob.type == "MESH" and idmap.uid_of(ob.data) in shapes and (e := _leave_edit(ob))]
    for me in [x for u in shapes if isinstance(x := idmap.find(u), bpy.types.Mesh)] if pushing else ():
        # all its users, before the jump's first write of it: noted at each one's own move it is a shape on the way
        for ob in objs.values() if me.users == 1 else bpy.data.user_map(subset={me}, value_types={"OBJECT"}).get(me, ()):
            if ob.data == me and ob.mode == "OBJECT" and (m := obj_uid(ob)) in datarec.tracked_uids() and m not in meshes and (
                    not ids or ob.session_uid in ids):
                meshes[m] = [mesh_fingerprint(ob), None, me.name]       # D205: the mesh written
    swaps = []
    for target, keys in changes.items():
        ob = _find_any(target)
        st = states.get(target) or _STATES.get(target)
        mesh_keys, data_keys = datarec.split_keys(keys)
        if st is not None and adapters.SCENE_NAME in data_keys.get("scene", ()):
            ob = datarec.scene_here(target, ob, st)       # #110: made again, removed or renamed
        if ob is None or st is None:
            continue
        if isinstance(ob, bpy.types.Object) and ob.type == "MESH" and mesh_keys:
            _DYN_WANT[target] = _dyn_at(h, pos)
        if isinstance(ob, bpy.types.Object) and "data" in data_keys.get("rna", ()):
            v = st.values.get(MESH)
            if isinstance(v, str) and idmap.find(v) is None:    # #160: a mesh nothing used, so Blender didn't save it
                body = BODIES.get(v)
                if datarec.remake_mesh(h, v, h.cursor < before) is None and body is not None and body.counts:
                    datarec.make_mesh("Mesh", v, body.to_snapshot(), None)
            swaps.append((ob, st, data_keys))
        elif data_keys:
            datarec.write(ob, st, data_keys, bool(mesh_keys))
            wrote_data = True
            if not mesh_keys and isinstance(ob, bpy.types.Object):
                # only the list's own step went back, to right after this object's mesh step: the place between them
                _after_mesh_write(ob, "uvmaps" in data_keys.get("object", ()) and any(
                    e.target == target and e.meta.get("kind") != DATA for e in h.entries[:h.cursor][-1:]))
    for u, keys in shapes.items():
        users = _write_body(u, keys, final)
        for ob in [o for o in users if obj_uid(o) in states] or users[:1]:
            _after_mesh_write(ob, True)
    for ob, st, data_keys in swaps:         # the meshes have their shapes: now who uses which
        if ob.mode == "EDIT":               # Blender doesn't change the mesh of an object in Edit Mode
            with suspended(), bpy.context.temp_override(object=ob, active_object=ob):
                bpy.ops.object.mode_set(mode="OBJECT")
        datarec.write(ob, st, data_keys, True)
        wrote_data = True
        if ob.type == "MESH" and ob.data is not None:
            datarec._MESH_OF[obj_uid(ob)] = ob.data.as_pointer()
            _after_mesh_write(ob, True)
    for editor in editors:
        with suspended(), bpy.context.temp_override(object=editor, active_object=editor):
            bpy.ops.object.mode_set(mode="EDIT")
    if acc is None:
        datarec.jump_written()
        datarec.let_drivers_run()       # (before the jump goes onto Blender's undo stack)
    why = _refused(h, pos) or (NO_MEMORY_TEXT.format(n=h.cursor) if h.cursor != pos else "")
    if why:
        tell(why)
    ob = find_object(h.members[0]) if h.members else None
    object_mode = ob is None or ob.mode == "OBJECT"
    va = {m: dict(states[m].values) for m in tracked if m in states}
    if acc is not None:
        entry = acc["hists"].setdefault(h.uid, [before, h.cursor, len(h.entries)])
        entry[1] = h.cursor
        for k, v in vb.items():
            acc["vb"].setdefault(k, v)
        acc["va"].update(va)
        acc["wrote"] = acc["wrote"] or wrote_data or bool(meshes)
        acc["object_mode"] = acc["object_mode"] and object_mode
    elif (wrote_data or meshes) and final and not IN_HANDLER[0] and object_mode:
        if datarec.push_jump():
            datarec.note_jump({h.uid: [before, h.cursor, len(h.entries)]}, vb, va, meshes)
    if acc is None:
        datarec.resolve_missing_refs()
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


def commit_waiting() -> bool | None:
    """#107: a change the timer hasn't recorded yet becomes a step now, before a jump or a save. True when one
    still waits for memory (datarec.flush_pending)."""
    _commit_dirty(0.0)
    return datarec.flush_pending()


_BAR_DRAG: dict = {}        # the bar's drag: what stood at its start (as a click notes it) and what its jumps did


def _all_ids() -> set:
    return {i.session_uid for p in bpy.data.bl_rna.properties if p.type == "COLLECTION" for i in getattr(bpy.data, p.identifier)}


def push_drag(context) -> None:
    """A drag's release: one entry on Blender's undo for all its jumps, there and back too when they removed a datablock and
    made it anew: Blender's next undo would work on the one that is gone, and crash."""
    d = dict(_BAR_DRAG)
    _BAR_DRAG.clear()
    if not d or not d["wrote"] or IN_HANDLER[0] or all(a == b for a, b, _n in d["hists"].values()) and _all_ids() == d["ids"]:
        return
    held = _leave_edit_for_push(context, True)
    if context.mode == "OBJECT" and datarec.push_jump():
        datarec.note_jump(d["hists"], d["pre"], _recorded_values(), d["meshes"])
    _reenter_edit(context, held)


def _left(moves, final, compared):
    """#793: datarec.left_behind for a jump. The timeline bar's drag (compared is its list) reads the
    objects once, before its first jump over more than plain numbers, and settles at the release: what it crossed, there and back too, belongs to the whole drag."""
    if isinstance(compared, list) and not any(compared[:1]) and not final:
        compared[:] = [datarec.left_behind((), (datarec.reach(moved), None)) if (moved := datarec.crossed(moves)) else None]
    return compared[0] if final and isinstance(compared, list) and any(compared[:1]) else datarec.left_behind(moves if final else ())


def _untold() -> dict:
    """The datablocks Blender tells nobody of when one is made or removed (texts, unused materials, node groups, images ...)."""
    names = {*adapters.loose._PROP_COLLS, "materials", "worlds", "node_groups"} - {*adapters.loose._DATA_COLLS}
    return {i.session_uid: idmap.uid_of(i) for n in names for i in getattr(bpy.data, n, ())}


def goto(context, pos: int, final: bool = True, compared: bool | list = False, failed: set | None = None) -> None:
    """compared: a later frame of a drag, whose first frame compared the paused objects (bridge_paused); see _left.
    failed: see global_goto."""
    if _movie_locked(context) and not getattr(goto, "_movie", False):
        return
    if stroke_running():
        log.warn("history jump skipped: a stroke is still in progress")
        return
    if _PAUSED:
        end_paused(now=True)                 # D153: a paused Dyntopo visit is a step before any jump
    h = history_of(_ctx_active(context))
    if h is not None and not compared and not use_global(context):
        bridge_paused([_REG.histories[u] for u in _kin(h, pos)])     # so is what was changed while paused: the jump writes over it
    drag = isinstance(compared, list)        # the bar's drag: what its own jumps did is told at their end, so what is told here
    if drag:                                 # is somebody else's (an add-on's timer): recorded as ever, then read anew (#793)
        context.view_layer.update()
        had, there = dict(*compared[1:]), _untold()
        if datarec._DIRTY and any(compared[:1]) or compared[1:] and had.keys() != there.keys():
            if compared[0]:
                compared[0](datarec._local_scene_ids(), {had[i] for i in had.keys() - there.keys()})
            compared[:] = [None]             # (hide_set tells of the scene alone: every object is compared)
            datarec._DIRTY.update(dict.fromkeys(datarec.tracked_uids(), datarec._now()))
    # #107: so is a change still waiting to settle (a filter); later in the bar's drag only what its own jumps left waits (#793)
    if not (drag and any(compared[:1])):
        datarec.keep_shown()
        if commit_waiting():
            return
    if drag and _BAR_DRAG.get("of") is not compared:
        _BAR_DRAG.clear()
        _BAR_DRAG.update(of=compared, ids=_all_ids(), pre=_recorded_values(), hists={}, vb={}, va={}, meshes={}, wrote=False, object_mode=True)
    acc = _BAR_DRAG if drag else None
    if use_global(context):
        global_goto(context, pos, final, compared, failed, acc)
    else:
        h = history_of(_ctx_active(context))
        if h is None:
            return
        # #838: what the last jumps left is known since their end, so what is told of it anew by now somebody changed: a step
        # before this jump takes the datablock off its list (not where it would cut steps ahead)
        if not (drag and any(compared[:1])) and (new := {u for u in datarec.left_changed() if (s := reg().history_for(u)) is None or s.cursor == len(s.entries)}):
            datarec._DIRTY.update(dict.fromkeys(new, datarec._now()))
            if commit_waiting():
                return
        held = _leave_edit_for_push(context, final)
        kin = _kin(h, pos)
        settle = _left(() if final and not drag else [(_REG.histories[u], c) for u, c in kin.items()], final, compared)      # (a jump on its own: _goto_history reads)
        goto_exact(kin, final, acc) if drag else _goto_history(h, pos, final)
        if drag:
            datarec.let_drivers_run()
            datarec.resolve_missing_refs()
        settle()
        _reenter_edit(context, held)
    if drag and not final:
        context.view_layer.update()
        datarec._DIRTY.clear()
        compared[1:] = [_untold()]
    tag_redraw_all()


def _mesh_editor(ob):
    """The object through which ob's mesh is in Edit Mode right now (a linked duplicate), or None."""
    me = getattr(ob, "data", None)
    if me is None or not getattr(me, "is_editmode", False):
        return None
    for o in bpy.context.view_layer.objects:
        if o.data == me and o.mode == "EDIT":
            return o
    return None


def _leave_edit_for_push(context, final: bool):
    """A jump that goes onto Blender's undo stack is pushed in Object Mode: in Edit Mode the push
    would keep only the edit mesh, and Blender's undo would later put back stale data for every
    other object. The edit is kept as a step first (as when a jump leaves Edit Mode). Returns the
    object to put back into Edit Mode after the push, or None."""
    ob = _ctx_active(context)
    if not final or IN_HANDLER[0] or not datarec.can_push() or ob is None or ob.mode != "EDIT":
        return None
    if not any(datarec.is_tracked(o) for o in context.view_layer.objects if o.mode == "EDIT"):
        return None
    with suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
    commit(ob, label="Edit Mode", mode="EDIT", full=True)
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
    """meshio.fingerprint of an object's mesh (algo "x3" or "blake2b"), also in Edit Mode (read from a copy). me: another
    mesh, read with the object's extras (D205: one it doesn't use now)."""
    with_ob = ob if extras_on(ob) else None
    if me is not None and me != ob.data:
        return meshio.fingerprint(me, with_ob, algo)
    if ob.mode != "EDIT":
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


def global_goto(context, g: int, final: bool = True, compared: bool = False, failed: set | None = None, drag: dict | None = None) -> None:
    """Move the global timeline to position g. Steps are undone and redone across histories in
    step-number order (globaltl.transition), and the whole jump is one entry on Blender's undo.
    failed: a history whose move fails is put in it and the others go on (#628); without it the jump ends there."""
    if _PAUSED:
        end_paused(now=True)                 # D153
    if not compared:
        datarec.keep_shown()                 # Movie Mode's frames too, as goto does
    vis = _visible_uids()
    if not compared:
        bridge_paused([h for h in list(_REG.histories.values()) if not vis.isdisjoint(h.members)])
    groups = _groups(vis)
    old = _gpos(vis, groups)
    acc = drag or {"hists": {}, "vb": {}, "va": {}, "meshes": {}, "wrote": False, "object_mode": True}
    held = _leave_edit_for_push(context, final) if g != old else None
    # the whole scene before the jump (objects it brings back or removes must not count on the wrong
    # side), for Blender's undo of a final jump only: R057, a drag doesn't read it at every event
    pre = _recorded_values() if final and not drag and not IN_HANDLER[0] else None      # (a drag: push_drag)
    moves = list(globaltl.transition(_REG, g, vis, groups, _plan_index(groups)))
    settle = _left([(_REG.histories[x], cur) for x, cur in moves if x in _REG.histories], final, compared)
    adapters.keyed.whole(groups, old, g)
    for hid, cur in moves:
        h = _REG.histories.get(hid)
        if h is not None and h.cursor != cur and h not in (failed or ()):
            try:
                _goto_history(h, cur, final, acc)
            except Exception as e:
                if failed is None:
                    raise
                failed.add(h)
                _not_shown(h, e)
    datarec.resolve_missing_refs()          # D37: objects brought back get their references back
    settle()
    p = _scene_props(context)
    preserve = bool(p.preserve_modes) if p is not None else _REG.preserve_modes
    new_g = _gpos(vis, groups) if preserve and final else old
    if acc["wrote"] and final and not IN_HANDLER[0] and acc["object_mode"] and pre is not None:
        if datarec.push_jump():
            datarec.note_jump(acc["hists"], pre, _recorded_values(), acc["meshes"])
    _reenter_edit(context, held)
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
                if ob.mode == "SCULPT" and multires.active(ob):
                    multires.begin_visit(ob)        # _enter isn't called for it: what is sculpted here is compared with this place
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

            def label(k):                            # one position per operation, named after what the person did
                es = [h.entries[i] for _seq, hid, i in groups[k] if (h := _REG.histories.get(hid))]
                if any(globaltl.back_number(e) is not None for e in es):
                    place = globaltl.back_place([_REG.histories[u] for u in {t[1] for g in groups for t in g}], globaltl._group_key(es[0]))
                    return _back_name(place and sum(globaltl._group_key(_REG.histories[g[0][1]].entries[g[0][2]]) <= place for g in groups[:k]))
                names = [e.meta.get("label", "Step") for e in es] or ["Step"]
                return next((x for x in names if x != BACK_LABEL), names[0])
        else:
            h = history_of(_ctx_active(context))
            if h is None:
                return []
            cur = h.cursor
            entries = h.entries
            n = len(entries)

            def label(k):
                if (back := globaltl.back_number(entries[k])) is not None:
                    return _back_name(globaltl.cursor_at(h, back, k))
                return entries[k].meta.get("label", "Step")
        lo, hi = max(0, cur - around), min(n, cur + around)
        for i in range(hi, lo, -1):                  # only the rows shown (was: every step's label)
            out.append((i, label(i - 1), i == cur))
        if lo == 0:
            out.append((0, "Start", cur == 0))
    except Exception:
        return []
    return out


_CAME: dict = {}        # place N -> the "Back to step N" step_back left it from: step_forward goes on after that one


def _beside_place(context, info, delta: int) -> int:
    """The place step_back and step_forward go to: as globaltl.beside has it for Blender's own undo."""
    pos, h = info["pos"], history_of(_ctx_active(context))
    if _CAME.get("seq") != _REG.next_seq:
        _CAME.clear()
        _CAME["seq"] = _REG.next_seq
    if delta > 0:
        return _CAME.get(pos, pos) + delta
    if not pos:
        return -1
    groups = _groups(_visible_uids()) if info["global"] else [[(e.seq, h.uid, i)] for i, e in enumerate(h.entries)]
    entry = lambda g: _REG.histories[g[0][1]].entries[g[0][2]]
    back = globaltl.back_number(entry(groups[pos - 1]))
    if back is None:
        return pos + delta
    n = sum(globaltl._group_key(entry(g)) <= back for g in groups[:pos - 1])
    _CAME[n] = pos
    return n + delta


def step(context, delta: int) -> bool:
    if not stroke_running() and not _movie_locked(context):    # goto makes these steps first: one back counts from them
        end_paused(now=True)
        _commit_dirty(0.0)
    info = scrub_info(context)
    if info is None or info["locked"]:
        return False
    new = _beside_place(context, info, delta)
    if new < 0 or new > info["len"]:
        return False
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
WAITING_WALL_TEXT = ("The steps of {name} that came back after the crash can't be played. They stay in the file, and "
                     "your change is recorded after them")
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


NOT_READ_YET_TEXT = "This stroke on '{name}' isn't a step: its mesh hadn't been read before it. The next stroke is recorded"
PAUSED_STROKE_TEXT = "This stroke on '{name}' isn't a step: {why}"


def _tell_no_step(obj) -> None:
    """A stroke on a mesh that wasn't read before it. The next one is only promised where it is recorded."""
    h, why = _REG.history_for(obj_uid(obj)), blocking_reason(obj)
    if h is None or h.enabled:               # switched off by the user: nothing to say
        tell(PAUSED_STROKE_TEXT.format(name=obj.name, why=why) if why else NOT_READ_YET_TEXT.format(name=obj.name))


HELD_TEXT = "{why}. The steps from there on stay in the file, and your change is recorded after them"


def keep_ahead(h) -> None:
    """#643: called before a change is recorded into h. A step ahead that can't be read is never cut: all of them stay,
    the change goes after them behind a wall, and that is said."""
    if h.held() or h.stuck is not None and h.future_count():       # stuck: a join, where nothing was changed
        tell(HELD_TEXT.format(why=_refused(h, len(h.entries)).rstrip(".")) if h.held()
             else WAITING_WALL_TEXT.format(name=_name_of(h)))
        _wall_off(h, h.members[0])
        h.waits, h.stuck = False, None


def _refused(h, pos: int) -> str:
    """Why no jump of h gets to pos, in one sentence; "" when one does."""
    lo, hi = h.reach()
    pos = max(0, min(pos, len(h.entries)))
    if lo <= pos <= hi:
        return ""
    back = pos < lo
    e = h.entries[lo - 1 if back else hi]
    text = DAMAGED_TEXT if e.sound is False else WALL_TEXT if is_wall(e._bc[0]) else GUESSED_TEXT if e is h.stuck and e.stamp else STOPPED_TEXT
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


def _back_from_end(h, uid, st, c: int, snap, values) -> bool:
    """While a changed file opens: st was played from c to h's end; a Back leads from there to c again (snap, values)."""
    if _BACK[0] is None or c == len(h.entries) or st.private and st.values.get(MESH) != values.get(MESH):
        return False        # (st has the shape of one mesh only, so no Back over a change of mesh)
    h.cursor = len(h.entries)
    # held is empty: no step from c on changed a Body of BODIES, and st's own way back is from snap
    return bool(_back_steps(h, c, {uid: st}, {uid: (st, snap, values)}, {uid: multires._BASE.get(uid)}, {}))


def _added_mesh(h, uid, fp, left) -> MeshState | None:
    """As _saved_mesh, played from a scene's step that added or deleted the object: that one holds its whole mesh."""
    for s in _REG.histories.values():
        for i, e in enumerate(s.entries if s.members and datarec._is_scene_uid(s.members[0]) else ()):
            snap = ((getattr(s.step(i), "extra", None) or {}).get("_snapshots") or {}).get(uid) if _take(left, [e]) else None
            if snap is not None:
                st = MeshState({}, {})
                st.set_snapshot(snap)
                _play_alone(h, uid, st, sum(x.seq < e.seq for x in h.entries), h.cursor)
                if meshio.digest(st.counts, {k: (lambda a=a: a) for k, a in st.arrays.items()}, meshio.print_algo(fp)) == fp:
                    return st
    return None


def _back_missing(h, uid, rec, left) -> None:
    """An object that was deleted without Hindsight while the position was back: its Back too, from what was saved of it."""
    c, n = h.cursor, len(h.entries)
    if c == n or not isinstance(rec, dict) or not rec.get("values"):
        return
    try:
        fp, st = rec.get("mesh"), MeshState({}, {})
        if any(e.kind != DATA for e in h.entries[c:]):
            st = (_saved_mesh(h, uid, fp, n, left) or _added_mesh(h, uid, fp, left)) if fp else None
        if st is not None:
            vals = _saved_or_dropped(rec, uid, left)
            st.values, snap = dict(vals), st.to_snapshot()
            _play_alone(h, uid, st, c, n)
            _back_from_end(h, uid, st, c, snap, vals)
    except Exception as e:
        log.error_once(("outside_missing", str(e)), f"could not record where a deleted object was: {e}", e)


def _outside_step(ob, uid, st, extras: bool) -> Step:
    """The step from st, the mesh as it was saved, to ob's mesh now: only the difference when the topology is the same.
    extras: weights and shape keys a stroke's step doesn't hold (D106) are in st, so the step holds both meshes whole."""
    step = None if extras else _observe(ob, st, True, OUTSIDE_LABEL, "OBJECT")
    if step is None:
        step = Step(seq=0, label=OUTSIDE_LABEL, mode="OBJECT", target=uid, time=time.time(), kind=TOPO,
                    before=st.to_snapshot(), after=meshio.read_snapshot(ob.data, ob=ob, extras=extras or extras_on(ob)),
                    extra={"of": idmap.claim(ob.data)})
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


def _plays_alone(h, uid, lo: int, hi: int) -> bool:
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
    es = [e for i in order if (e := h.entries[i]).target == uid]
    meshes = {u for e in es for u in (e.of, *((e.meta.get("extra") or {}).get("bodies") or ())) if u}
    if len(meshes) > 1:
        raise ValueError("steps of more than one mesh")
    if h.cross(order, {uid: st}, None, {}, {}, dict.fromkeys({*meshes, None}, st.body)) < len(order) or st.private and not meshio.adds_up(st.counts, st.arrays):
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
        if not _plays_alone(h, uid, min(i, c), end) or not _take(left, h.entries[min(i, c):end]):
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
        st.values, snap = dict(vals), st.to_snapshot()
        _play_alone(h, uid, st, c, n)
        _back_from_end(h, uid, st, c, snap, vals)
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
    step = Step(seq=_REG.new_seq(), label=OUTSIDE_WALL_LABEL, mode="OBJECT", target=uid, time=time.time(), kind=TOPO, extra={"of": mesh_of(uid)})
    _append_outside(h, Entry(blob=with_encoding(step_to_bytes(step, JOURNAL_CODEC, 0), WALL), meta=step.meta()))
    h.unknown += 1
    if h.morph_target is not None:         # it is behind the wall
        h.morph_target = None
        _journal("META", {"hist": h.uid, "members": list(h.members), "enabled": h.enabled, "morph_target": None})
    return n


SAVE_TO_KEEP = "Save the file to keep "        # how each of these notes ends: the save takes them away
RECOVERED_START = "Blender closed unexpectedly. "
RECOVERED_TEXT = RECOVERED_START + "{} brought back. " + SAVE_TO_KEEP + "{}."
RECOVERED_STUCK_TEXT = "{} kept on the disk, but can't be shown here. " + SAVE_TO_KEEP + "{}."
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
        known = {p[5:] for h in _REG.all() if h.members and datarec._is_scene_uid(h.members[0]) for i, e in enumerate(h.entries)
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
        first = next((e for e in h.entries[h.cursor:] if e.seq in seqs), None)
        if first is not None:
            if h.waits_at() is None:        # else some wait since the crash before this one (#628)
                h.waits = first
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


def _not_shown(h, e) -> None:
    log.error_once(("recovered", h.uid, str(e)), f"could not show the steps of {_name_of(h)} that were brought back: {e}", e)


def _name_of(h) -> str:
    idb = _find_any(h.members[0]) if h.members else None
    return f"'{idb.name}'" if idb is not None else "an object"


def _leave_as_saved(h, at: int) -> None:
    """#628: h's steps after position at (where the file has it) can't be shown. Its object goes back there, the steps up
    to it stay in reach, and the next change goes after all of them."""
    short = False
    if h.cursor != at:
        try:
            _goto_history(h, at, True)
            short = h.cursor > max(at, h.reach()[0])    # it stopped at a step with nothing wrong: there was no memory for it
        except Exception as e:
            short = isinstance(e, MemoryError)
    if h.cursor == at or short:
        h.stuck = h.waits = h.entries[h.cursor]
        h._span = None
        _GROUPS.clear()
        _journal("META", {"hist": h.uid, "stuck": True})     # after another crash it is tried again
    else:                               # it can't go back either
        _wall_off(h, h.members[0])
        _journal("META", {"hist": h.uid, "file_at": h.cursor})


def show_recovered(seqs: set) -> None:
    """#496: after a crash the steps that were brought back (their numbers) are played, each history up to
    where it stood (#671), and the next change goes after them. In a timer: Blender's undo starts again after the load handlers, so Ctrl+Z
    leads back to the last save."""
    reg, first, to = _REG, _REG.next_seq, {}
    _wait_for(seqs)             # another add-on can change the mesh, or save, before the timer runs (#572)

    def ahead():
        return [h for h in reg.all() if any(e.seq in seqs for e in h.entries[h.cursor:to.get(h, len(h.entries))])]

    def place(h):
        if h.stood is None or any(e.seq >= first for e in h.entries):       # not touched, or changed since the file was opened
            return h.cursor
        if not h.stood:
            return 0
        end = len(h.entries) if any(e.seq in seqs for e in h.entries[h.cursor:]) else h.cursor
        return next((i for i, e in enumerate(h.entries, 1) if e.seq == h.stood), end)

    def play():
        context = bpy.context
        try:
            bridge_paused([h for h in reg.all() if h.waits and h.enabled])  # a change made meanwhile, before the steps are counted
            commit_waiting()
        finally:
            for h in ahead():           # only these: another one can wait since the file was saved (#628)
                h.waits = False         # from here on it is Hindsight's own playback, never a change (#572)
        to.update((h, place(h)) for h in reg.all())
        saved = {h: h.cursor for h in to if h.cursor != to[h]}      # each history on its own: one that fails costs no other (#628)
        # Global history plays those that stood at their last step together (one can bring another's object back)
        apart = {h for h in to if to[h] != len(h.entries)}
        failed = set(apart)
        if use_global(context) and not any(h.held() for h in saved):
            groups = _groups(_visible_uids())
            try:
                _begin_in_object_mode(context, groups)
                goto(context, len(groups), failed=failed)
            except Exception as e:
                log.error_once(("recovered", str(e)), f"could not show the steps that were brought back together: {e}", e)
        failed -= apart
        for h in saved:
            if h.cursor == to[h]:
                continue
            end = min(to[h], h.reach()[1]) if h.held() else to[h]       # up to one that can't be read
            if h not in failed and end != h.cursor:
                try:
                    if h is history_of(_ctx_active(context)) and not use_global(context):
                        goto(context, end)
                    else:
                        _goto_history(h, end, True)
                except Exception as e:
                    _not_shown(h, e)
            if h.cursor != to[h] and h.future_count() and (not h.held() or h.cursor == saved[h]):    # else shown up to there (#643)
                _leave_as_saved(h, saved[h])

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
            left = ahead()
            stuck = [h for h in reg.all() if h.stuck is not None or h in left]
            for h in stuck:
                if h.stuck is None and not h.held():        # play() ended before it: nothing may cut its steps
                    _leave_as_saved(h, h.cursor)
            ends = {h: h.cursor for h in stuck}         # where what can be shown ends
            for h in reg.all():
                if h not in ends and any(e.seq in seqs for e in h.entries[h.cursor:]):      # ahead of where it stood: read, not played
                    at = h.cursor
                    while at < len(h.entries) and h.step(at) is not None:
                        at += 1
                    ends[h] = h.reach()[1]
            datarec.mark_changed()
        gone |= {e.seq for h in reg.all() for e in h.entries if is_wall(e._bc[0])}      # our own mark, no step of the person's
        kept = {e.seq for h, end in ends.items() for e in h.entries[end:] if e.seq in seqs} - gone
        if seqs - gone - kept:
            _tell("INFO", RECOVERED_TEXT.format(*_brought_back(seqs - gone - kept)))
        if kept:
            names = [_name_of(h) for h, end in ends.items() if any(e.seq in kept for e in h.entries[end:])]
            of = names[0] if len(names) == 1 else f"{names[0]} and {len(names) - 1} more"
            _tell("WARNING", RECOVERED_STUCK_TEXT.format(*_brought_back(kept, f" of {of}")))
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


UNUSED_KEY = "~unused"   # #868: in Registry.saved, the ids of the data without a user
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
                rec["values"] = [[a, p, v] for (a, p), v in sorted({**datarec.capture(ob), **datarec.kept(u)}.items())]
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


def _settle_unused(saved) -> None:
    """#868: which data without a user is in a file is Blender's doing (it drops it, and writes what only that used), nobody's
    change: the note takes it as the file has it, its values too. What has a user, if only its fake one, is compared."""
    K, free = adapters.keys, set(saved.get(UNUSED_KEY) or ())
    for u in filter(datarec._is_scene_uid, datarec.tracked_uids().intersection(k for k, r in saved.items() if r)):
        old = datarec._state(u).values = _saved_values(saved[u])
        now, invs = datarec.capture(idmap.find(u)), [("scene", K.INV_LOOSE), ("scene", K.INV_GROUPS)]
        was, there = ({i for k in invs for i in v.get(k) or ()} for v in (old, now))
        moved = (was - there) & free | {i for i in there if (d := idmap.find(i)) and not d.users}
        new = {k: v for vals, own in ((old, False), (now, True)) for k, v in vals.items()
               if (k[1].partition(":")[2] in moved) == own or own and k[1].startswith(K.DNA_PREFIX) and k not in old}
        new.update({k: sorted(set(old[k]) - moved | moved.intersection(now.get(k) or ())) for k in invs if k in old})
        dna = {K.DNA_PREFIX + v[1] for (_a, p), v in new.items() if p.startswith(K.SNAP_PREFIX)}
        saved[u]["values"] = [[a, p, v] for (a, p), v in new.items() if p in dna or not p.startswith(K.DNA_PREFIX)]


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
        now = {u: idmap.find(u) or find_object(u) for u in ids}
        with multires.guests():
            with bpy.data.libraries.load(path + "1", link=False) as (src, dst):
                dst.objects = list(src.objects)
            for was in dst.objects:
                u = was.get(UID_PROP) if was is not None and was.type == "MESH" else None
                if isinstance(u, str) and now.get(u) is not None and u not in out:
                    # with the copy's own vertex groups: their numbers mean nothing in the object as it is now
                    out[u] = meshio.read_snapshot(was.data, ob=was, extras=extras_on(now[u])).copy()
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
    if c < n and (extras or len(h.members) > 1 or not _plays_alone(h, uid, c, n)):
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
        if _back_from_end(h, uid, st, c, snap, vals) and mesh_fingerprint(ob) == fp:
            return st.values        # the mesh is as it was saved (_to_the_end)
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
                if not _plays_alone(h, uid, i, i + 1):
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


def _saved_or_dropped(rec, u, left) -> dict:
    """_saved_values, with what an older version took out of them on opening because it didn't know it (#727): its step for
    that still holds it, so another value now is a change. The last such step counts, wherever the position is: an older
    version's slider doesn't move what it doesn't know."""
    old, h = _saved_values(rec), _REG.history_for(u)
    for i in reversed(range(len(h.entries) if h is not None and old else 0)):
        e = h.entries[i]
        if e.target == u and e.meta.get("label") == OUTSIDE_LABEL and _take(left, [e]):
            for r in getattr(h.step(i), "records", ()):
                old.update({k: known(old[k], a, p) for p, (a, _b) in r.changes.items() if (k := (r.adapter, p)) in old})
    if not any(isinstance(v, dict) and v.get("custom") for v in old.values()):     # (looking the object up takes time)
        return old
    ob = idmap.find(u) or find_object(u)
    return {k: adapters.as_in_file(ob, k[1], v) for k, v in old.items()}


def _to_the_end(ob, u, h, st, left, back=()) -> bool:
    """#459: values were changed while the position was back. Takes the position and st.values, those that were saved, to
    the end of the history, in memory only, so the step for the change cuts none. False when that can't be done."""
    c, n = h.cursor, len(h.entries)
    if len(h.members) > 1 or h.reach()[1] < n or not _plays_alone(h, u, c, n):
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
    snap, values = st.to_snapshot(), dict(st.values)
    h.goto(n, {u: st})
    if h.cursor < n:                        # a step that can't be read (History.step)
        h.goto(c, {u: st})
        return False
    if back and isinstance(ob, bpy.types.Scene):
        _take_back_missing(back, h, st, left)
    _back_from_end(h, u, st, c, snap, values)
    return True


_SYSPROPS = {"sysprops", "data.sysprops"}
_TEXT = {"idprops", "sysprops", "data.idprops", "data.sysprops", "custom", "pose"}      # where custom properties are kept: text, whatever their name


_RECORDS = {"settings", "data.values"}      # records of Blender's own settings, by Blender's names for them
_FIELDS = {"values", "props", "iface"}      # struct_values: every setting of a modifier, material, node, socket: only a version adds or takes one
_EEVEE = {"BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"}      # one engine: 4.2 to 4.5 call it by the first name, 5.0 by the second
_NAMED_BY = {"view_layers", "anim", "node_tree"}       # in those: named by the person, or there only when they made one


def _fields(was, now) -> dict:
    """was with the settings now has and no other: one that only the other Blender version knows is nobody's change (4.2's file in 5.3)."""
    return {k: was[k] if k in was else v for k, v in now.items()}


def _inputs(was, now) -> dict:
    """was, a node, with the inputs that only this version's node has. Not one whose inputs the person makes (a group, a zone)."""
    had = {r[0]: r for r in was.get("in", ())}
    if "items" in was or "node_tree" in was.get("props", ()) or not had.keys() < {r[0] for r in now.get("in", ())}:
        return was
    return {**was, "in": [had.get(r[0], r) for r in now["in"]]}


_OURS = [False]     # the file being opened is as Hindsight saved it, byte for byte, and another Blender version saved it


def turned(was, now, name="", other=None, record=False):
    """#901: was, with the paths as Blender writes them when it opens a file from another system: /tmp\\ is /tmp/ on Linux
    and macOS, //a/b is //a\\b on Windows. Only the slashes of a path differ: nobody changed that. Other text did change.
    Only for a look at an opening: at any other time the person changed the slashes.
    The same for a setting that Blender got or lost between two versions, when another version saved the file. When nobody
    can have changed that file since (_OURS), every difference is Blender's own."""
    if _OURS[0]:
        return now
    if other is None:
        other = tuple(bpy.data.version[:2]) != bpy.app.version[:2]
    if isinstance(was, dict) and isinstance(now, dict):
        record = (record or name in _RECORDS) and name not in _NAMED_BY - {"view_layers"}
        if other and (record and name != "view_layers" or name in _FIELDS) and was.keys() != now.keys():
            was = _fields(was, now)
        if other and was.keys() ^ now.keys() == {"sysprops"} and not was.get("sysprops", now.get("sysprops")):
            was = _fields(was, now)         # (a material or world of Blender 5 has them, empty)
        if other and name == "*":
            was = _inputs(was, now)
        # another modifier or other nodes under the same name: what differs inside is no version's
        inside = other and all(was.get(k) == now.get(k) for k in ("type", "nodes"))
        if other and record and {was.get("engine"), now.get("engine")} == _EEVEE:
            was = {**was, "engine": now["engine"]}
        elif other and name == "" and (empty := {k: {} for k in was.keys() ^ now.keys() if k[-1] in _SYSPROPS and not was.get(k, now.get(k))
                                               and (k[0], k[-1].replace("sys", "id")) in now}):
            was = {**{k: v for k, v in was.items() if k not in empty}, **{k: now[k] for k in empty if k in now}}   # (Blender 5 has them)
        if name == "render" and was.get("threads_mode") == now.get("threads_mode") == "AUTO":
            was = {**was, "threads": now["threads"]}      # #971: this computer's cores, counted by Blender: nobody's change
        new = {k: turned(v, now[k], n, inside, record) if (n := "*" if name in ("node", "view_layers") else k[-1] if isinstance(k, tuple) else k) not in _TEXT and k in now else v for k, v in was.items()}
        return was if new == was else new       # (the same record, not a copy: keyed._OWN knows it by that)
    if type(was) is type(now) and isinstance(was, (list, tuple)) and len(was) == len(now):
        other = other and all(a == b for a, b in zip(was, now) if isinstance(a, str))       # (a socket of another name or kind)
        return type(was)(turned(a, b, name, other) for a, b in zip(was, now))
    if (name in adapters.core.PATHS and isinstance(was, str) and isinstance(now, str) and was.replace("\\", "/") == now.replace("\\", "/")
            and was.startswith("\\\\") == now.startswith("\\\\")):       # (\\ is the network, // the file's own folder)
        return now
    return was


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
                    was = _saved_or_dropped(rec, u, left)
                    datarec._state(u).values = dict(was)     # a kept datablock is compared with its record there (D156)
                    now = datarec.capture(ob)
                    was = turned(was, now)      # (never the state's own dict: what _diff adds to was must show below)
                    differs = _values_changed(was, now)
                    if isinstance(ob, bpy.types.Object) and not rec.get("missing") and not datarec._diff(was, now) \
                            and was == datarec._state(u).values:      # (else its commit takes in what the record didn't know)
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
    if len(h.members) > 1 or h.held() or not _plays_alone(h, u, c, n):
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
    c, end, snap = h.cursor, MeshState({}, {}, now), Snapshot({}, {})
    if any(e.kind != DATA for e in es):
        snap = st.snaps[u]
        if not alone:
            snap = Snapshot(dict(snap.counts), {k: a for k, a in snap.arrays.items()
                                                if not k.startswith((meshio.VG_PREFIX, meshio.SK_PREFIX))})
        end.set_snapshot(snap)
        _play_alone(h, u, end, c, len(h.entries))
    if not _back_from_end(h, u, end, c, snap, was):
        h.cursor = c
        raise ValueError("no way back from its steps")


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
    old, outside = _saved_or_dropped(rec, u, left), False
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
    h = _REG.history_for(u)
    if h in back and not tracked and h.cursor < len(h.entries) and not _to_the_end(ob, u, h, datarec._state(u), left):
        outside = _after_all(h, left) or outside
    if tracked:
        st = datarec._state(u)
        st.values = dict(old)
        _restore_missing_refs(u, rec.get("missing"))
        if (old and h is not None and h.cursor < len(h.entries) and h.enabled and not h.held()
                and not (isinstance(ob, bpy.types.Object) and is_excluded(ob))):
            now = datarec.capture(ob)
            st.values = turned(st.values, now)
            changes = datarec._diff(st.values, now)
            datarec._owner_moves(st, changes, u)
            if (changes or h in back) and not _to_the_end(ob, u, h, st, left, back):
                st.values = dict(old)
                if _after_all(h, left):
                    return True
                if changes:
                    _wall_note(ob, u, h, OUTSIDE_MESH_TEXT)
                    datarec._state(u).values = now
                return outside or bool(changes)     # not changed: it stays where it is, and nothing is lost
        if old and h is not None and h.enabled and h.held() and _values_changed(turned(old, now := datarec.capture(ob)), now):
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
        if isinstance(fp, str) and not _OURS[0] and _mesh_history(ob, u) is not None:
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
    with contextlib.suppress(Exception):        # (then all of it is compared)
        _settle_unused(saved)
    try:
        back = _back_together(saved, changed, left, same)
        # as after_recovered: all of them get a Back to what is on screen, at one place before every outside step
        to = (*_back_to(next(iter(back))), [_REG.new_seq()]) if back else None
    except Exception as e:
        back, to = {}, None
        same.clear()
        log.error_once(("outside_back", str(e)), f"could not compare the file with how it was saved: {e}", e)
    was, OP_GROUP[0] = OP_GROUP[0], [None]      # all that was changed is one global position
    going, was_back = _GOING[0], _BACK[0]
    _GOING[0], _BACK[0] = going or bool(back), to
    paused = [h for h in back if not h.enabled]
    for h in paused:                            # as bridge_paused: what was changed is recorded, the pause stays
        h.enabled = True
    try:
        _check_each(saved, left, changed, copy, back, same, outside)
        there = all(h.cursor == len(h.entries) for h in _REG.histories.values() if h.members and datarec._is_scene_uid(h.members[0]))
        for h in back:
            if there and idmap.find(h.members[0]) is None:      # not there at the end either
                _back_missing(h, h.members[0], saved.get(h.members[0]), left)
                h.cursor = len(h.entries)
    finally:
        _NAMED.clear()
        OP_GROUP[0], _GOING[0], _BACK[0] = was, going, was_back
        for h in paused:
            h.enabled = False
    for h in back:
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


BACK_LABEL = globaltl.BACK_LABEL


_BACK = [None]          # while after_recovered runs: (the name of the Back steps, place N's number, their OP_GROUP)


def _back_name(place) -> str:
    """A Back is named by its place in the list that is shown: a step keeps the number of the list it was made in. None: no place
    of that list shows the same."""
    if place is None:
        return "Back to an earlier step"
    return f"Back to step {place}" if place else "Back to the start"


def _back_to(h) -> tuple:
    """The name and the number of the place on screen. A Back is the place it went back to."""
    if use_global(bpy.context):
        groups = _groups(vis := _visible_uids())
        pos = _position(vis, groups)
        e = _REG.histories[groups[pos - 1][0][1]].entries[groups[pos - 1][0][2]] if pos else None
    else:
        pos = h.cursor
        e = h.entries[pos - 1] if pos else None
    if e is not None and (back := globaltl.back_number(e)) is not None:
        return e.meta.get("label"), back
    return _back_name(pos), globaltl._group_key(e) if e is not None else globaltl.start_number(h)


def _back_steps(h, stood: int, states: dict, kept: dict, bases: dict, held: dict) -> int:
    """h was played to its end in memory (states): a step of its own leads from there back to where it stood (kept), whole and
    from the states alone, so that the change after it is an ordinary step. held: the Bodies there, by mesh. bases: the Multires
    meshes there. 0: it can't be told apart (Multires added or applied on the way, or a change of mesh with it)."""
    name, number, group = _BACK[0]
    if states.keys() != kept.keys() or any((bases[m] is None) != (m not in multires._BASE) for m in kept):
        return 0
    steps, seen, swapped, shaped = [], set(), set(), set()
    whole = any(st.values.get(MESH) != values.get(MESH) for st, _snap, values in kept.values())     # then one step holds every mesh of held
    for m, (st, snap, values) in kept.items():
        if id(st) in seen:          # linked objects have one state for their one mesh: one Back
            continue
        seen.add(id(st))
        changes = datarec._diff(st.values, values, hidden := {})
        changes.update((k, ch) for k, ch in hidden.items() if not datarec.adapters.same(*ch, k[1]))     # #715: whose a value is, too
        there = changes.get(("scene", datarec.adapters.SCENE_NAME), ())
        if there and there[1] is MISSING:       # not there on screen
            return 0
        was, now = ((x if isinstance(x, (list, tuple)) else ()) for x in changes.get(("scene", "objects"), ((), ())))
        for o in set(was) ^ set(now):       # #532: with its body, as the last step that added or deleted it has it, or it can't come back
            k = f"body:{o}"
            body = next((v for i in range(len(h.entries) - 1, stood - 1, -1) for r in getattr(h.step(i), "records", None) or ()
                         for v in r.changes.get(k, ()) if v is not MISSING), None)
            if body is not None:
                changes["scene", k] = (body, MISSING) if o in was else (MISSING, body)
        made = Step(seq=0, label=name, mode="OBJECT", target=m, time=time.time(), kind=DATA, records=[],
                    extra={"scene": "made"} if MISSING in there else {})
        end = st.to_snapshot()
        if ("rna", "data") in changes and (end.counts or snap.counts):      # another mesh: as datarec records going back to the one it left
            if bases[m]:        # shortcut: no Back with Multires, until its base is kept for each mesh
                return 0
            swapped.add(m)
            was_on = st.values.get(MESH)        # each mesh a step ahead touches, whole: end -> there
            ends = {u: (BODIES[u].to_snapshot(), there_) for u, there_ in held.items() if u in BODIES}
            made.extra.update(mesh="changed", bodies=list(ends),
                              **{SNAPSHOTS_KEY: {f"{u}:{i}": x for u, pair in ends.items() for i, x in enumerate(pair)}})
            if isinstance(me := idmap.find(was_on), bpy.types.Mesh) and not me.users:     # #160: Blender won't save it: for remake_mesh
                made.extra[SNAPSHOTS_KEY][was_on] = end
                with datarec._through_object() as through:
                    made.extra["mesh_left"] = [was_on, me.name, *datarec._mesh_rest(me, end, through)]
            end = snap
        if id(st.body) in shaped or whole and st.mesh_id in held:       # linked objects have one Body: its way back is in one step, never in two
            end = snap
        shaped.add(id(st.body))
        if bases[m] and bases[m][0] != multires._BASE[m][0]:        # the whole mesh, as a visit's step has it
            made.kind, made.extra["multires"] = TOPO, 1
            made.before, made.after = (Snapshot(dict(x.counts), {multires.MR_KEY: b[1]})
                                       for x, b in ((end, multires._BASE[m]), (snap, bases[m])))
        elif end.counts or snap.counts:
            keys = [k for k in {**snap.arrays, **end.arrays} if k != multires.MR_KEY]
            pairs = [(k, end.arrays.get(k), snap.arrays.get(k)) for k in keys]
            differ = [(k, a, b) for k, a, b in pairs if a is not b and (a is None or b is None or a.size != b.size or a.dtype != b.dtype
                      or not np.array_equal(view_bits(a), view_bits(b)))]
            if end.counts != snap.counts or any(k in meshio.TOPO_KEYS or a is not None and b is not None and a.size != b.size for k, a, b in differ):
                made.kind, made.before, made.after = TOPO, end, snap
            elif differ:
                made.kind = DELTA
                made.deltas = [d for k, a, b in differ if (d := D.diff(k, np.zeros_like(b) if a is None else a, np.zeros_like(a) if b is None else b,
                                                                      (a is not None, b is not None))) is not None]
        if made.kind != DATA or SNAPSHOTS_KEY in made.extra:       # kept is of the mesh used at place stood
            made.extra["of"] = values.get(("rna", "data")) or ((o := find_object(m)) and idmap.claim(o.data)) or next(
                (e.of for e in h.entries[stood:] if e.target == m and e.of), None)      # not in the file: the mesh its own steps are of
        by: dict = {}
        for (a, path), ch in changes.items():
            by.setdefault(a, {})[path] = ch
        made.records = [datarec.DataChange(a, m, ch) for a, ch in sorted(by.items())]
        if snaps := {o: st.snaps[o] for o in sorted(set(was) ^ set(now)) if o in st.snaps}:
            made.extra["_snapshots"] = snaps
        if made.kind != DATA or made.records:
            steps.append(made)
    # nothing differs (the later steps undid each other): the place is there all the same, with its number
    for made in steps or [Step(seq=0, label=name, mode="OBJECT", target=h.members[0], time=time.time(), kind=DATA, records=[], extra={})]:
        own = h.entries[stood - 1] if stood else None
        here = globaltl.back_number(own) if own is not None else globaltl.start_number(h)
        if here != number and (globaltl.cursor_at(h, number) != stood or h.gone and not stood):      # moved on its own: its own place
            made.extra["back"] = globaltl._group_key(own) if here is None else here
        else:
            made.extra["back"] = number
        if any(dyn := [int(_dyn_at(h, h.cursor)), int(_dyn_at(h, stood))]):      # Dyntopo as at that place, too: 4.2 doesn't put it on by itself
            made.extra["dyn"] = dyn
        was_group, OP_GROUP[0] = OP_GROUP[0], group
        try:
            _number(made)
        finally:
            OP_GROUP[0] = was_group
        at = h.cursor
        h.push(made)
        _journal("STEP", {"hist": h.uid, "at": at}, step_payload(h.entries[-1]))
    for m, (st, snap, values) in kept.items():
        st.values = dict(values)        # first: they name the mesh
        st.set_snapshot(snap)
        if bases[m]:
            multires._BASE[m] = bases[m]
        if m in swapped and (o := find_object(m)) is not None:      # its state is of this mesh now: read again, the change would be in no step
            datarec._MESH_OF[m] = o.data.as_pointer()
            datarec._SWITCHES.pop(m, None)
    return max(1, len(steps))


_ENDS: dict = {}        # while histories go to their ends together: mesh id -> (its shape there, the history with its last step, the one worked on)


def _shared_ends(hists, h) -> dict:
    """_ENDS for the meshes that two of these have steps of ahead: their steps played together in the order they were made."""
    ahead: dict = {}
    for x in hists:
        for e in x.entries[x.cursor:]:
            for u in _shapes_in(e):
                ahead.setdefault(u, {})[x.uid] = e.seq
    shared = {u: max(by, key=by.get) for u, by in ahead.items() if len(by) > 1}
    if not shared:
        return {}
    kin = {x.uid: x.reach()[1] for x in hists if any(x.uid in ahead[u] for u in shared)}
    was, bodies = {u: _REG.histories[u].cursor for u in kin}, {}
    for u in ahead:
        if u in BODIES:
            bodies[u] = Body({}, {})
            bodies[u].set_snapshot(BODIES[u].to_snapshot())
    try:
        for uid, c in globaltl.moves_to(_REG, kin):
            x = _REG.histories[uid]
            x.goto(c, {m: MeshState({}, {}) for m in x.members}, bodies=bodies)
            if x.cursor != c:
                raise MemoryError(NO_MEMORY_TEXT.format(n=x.cursor))
    finally:
        for uid, c in was.items():
            _REG.histories[uid].cursor = c
    return {u: (bodies[u].to_snapshot(), _REG.histories[last], h) for u, last in shared.items()}


def after_recovered(h, label: str | None = None, force: bool = False) -> int:
    """#496: a script in the background changed h's objects while the steps that came back after a crash are ahead: the
    change goes after them. With global history all of them go to their end, like a change made without Hindsight."""
    def changed(x):
        return any(_changed_while_paused(o, m) for m in x.members if (o := idmap.find(m)))
    n, hists = 0, [x for x in _along(h) if x is h or x.waits and x.stuck is None]
    if not hists or not force and not any(changed(x) for x in hists):
        return 0                # Blender said "changed" (a mode, the file just opened) and nothing is (#572)
    # scenes first, as datarec._commit has them; h last: while another one can't be played yet, h goes on waiting too
    hists.sort(key=lambda x: (x is h, not datarec.is_scene_state(x.members[0])))
    was, going, was_back = OP_GROUP[0], _GOING[0], _BACK[0]
    _BACK[0] = (*_back_to(h or hists[0]), [None])       # before _GOING: failing here must not leave it on, nothing would go along any more
    _GOING[0] = True
    OP_GROUP[0] = was or [None]     # one global position: the change, and the others as they were on screen with it
    try:
        _ENDS.update(_shared_ends(hists, h))
        for x in hists:
            name = (label or "Change") if x is h or changed(x) else BACK_LABEL      # before the branch: it moves what changed() compares with
            if x.branch is not None:
                branch_in_memory(x)
            n += commit_paused(x, name, True)
    finally:
        OP_GROUP[0], _GOING[0], _BACK[0] = was, going, was_back
        _ENDS.clear()
    return n


def branch_in_memory(h) -> None:
    """#637: what the interrupted session went on with replaces the file's steps, and the scene stays as it was saved: a
    change, or a save by a script, goes after them (commit_paused). Fails with everything as it was."""
    from . import joinsep
    states = {m: ensure_state(o) for m in h.members if (o := find_object(m)) is not None}
    was, kept = h.cursor, {m: (st.to_snapshot(), dict(st.values)) for m, st in states.items()}
    try:
        h.goto(h.branch[0], states, join_hook=joinsep.join_states)
        if h.cursor != h.branch[0]:
            raise MemoryError(NO_MEMORY_TEXT.format(n=h.cursor))
    except Exception:
        h.cursor = was
        for m, (snap, values) in kept.items():
            states[m].values = values       # first: they name the mesh
            states[m].set_snapshot(snap)
        raise
    h.take_branch()
    _journal("META", {"hist": h.uid, "branch": True})


def commit_paused(h, label="Changes While Off", always=False) -> int:
    """What was changed on h's objects while its recording was paused becomes one step per object (D46: values and
    mesh together). #308: in the middle of the history nothing goes: the step leads from the last state to the
    object as it is now, so the later steps stay before it (always: also when nothing was changed). Returns the number of
    steps made."""
    waits, h.waits = h.waits, False     # while the change goes after them it is no change that waits itself
    try:
        return _commit_paused(h, label, always, waits)
    finally:
        if h.future_count():
            h.waits = waits


def _commit_paused(h, label, always, waits) -> int:
    found = {m: o for m in h.members if (o := find_object(m)) is not None}
    # what has no mesh (a scene, a light, an empty ...). None: not in the file now, its state is played all the same
    others = {m: idmap.find(m) for m in h.members if m not in found and m in _STATES}

    def touched():
        return any(datarec.is_scene_state(m) if o is None else _changed_while_paused(o, m)
                   for m, o in {**found, **others}.items())
    n = 0
    if h.future_count() and not h.held() and (always or touched()):
        from . import joinsep
        states = {**{m: ensure_state(o) for m, o in found.items()}, **{m: _STATES[m] for m in others}}
        was, kept = h.cursor, {m: (st, st.to_snapshot(), dict(st.values)) for m, st in states.items()}
        bases = {m: _multires_here(h, found[m], st) if m in found and _BACK[0] is not None else multires._BASE.get(m) for m, st in states.items()}
        # every Body the steps ahead touch, as it is here
        held = {u: BODIES[u].to_snapshot() for u in dict.fromkeys(
            [*(e.of for e in h.entries[was:]), *(st.mesh_id for st in states.values() if not st.private)]) if u and u in BODIES}

        def back():
            h.cursor = was
            states.clear()              # a join or separate on the way changed which objects there are
            for m, (st, snap, values) in kept.items():
                st.values = dict(values)        # first: they name the mesh
                st.set_snapshot(snap)
                states[m] = st
            for u, x in held.items():
                BODIES.setdefault(u, Body({}, {})).set_snapshot(x)
        stuck, h.stuck, h._span = h.stuck, None, None       # #628: what can't be shown can mostly still be played in memory
        try:
            try:
                end = h.reach()[1]
                for at in (*_multires_stops(h, end), end):
                    h.goto(at, states, join_hook=joinsep.join_states)
                    for m, st in states.items():
                        if m in found and (multires.MR_KEY in st.light if at < end else m in multires._BASE and multires.MR_KEY not in st.light):
                            _played_multires(h, found[m], st, at < end)
                short = h.cursor < h.reach()[1]     # it stopped at a step with nothing wrong: there was no memory for it
            except Exception as e:
                if not waits:
                    raise
                short = isinstance(e, MemoryError)
                log.error_once(("waits", h.uid, str(e)), f"could not play the steps of {_name_of(h)} that wait: {e}", e)
            if h.future_count() and waits:      # not in memory either: a wall keeps them, unless memory was short for a moment
                no_memory = NO_MEMORY_TEXT.format(n=h.cursor)
                back()
                if not touched():
                    h.stuck, h._span = stuck, None
                    return 0                    # another object was changed (global history): these go on waiting
                if short:
                    raise MemoryError(no_memory)
                tell(WAITING_WALL_TEXT.format(name=_name_of(h)))
                _wall_off(h, h.members[0])
                _journal("META", {"hist": h.uid, "file_at": h.cursor})
            if h.future_count():        # a step there can't be read: recording now would cut the later ones
                raise MemoryError(NO_MEMORY_TEXT.format(n=h.cursor))
        except Exception:
            back()
            h.stuck, h._span = stuck, None
            if not h.held():
                raise
            if not touched():
                return 0
            keep_ahead(h)               # one on the way there turned out to be damaged (#643)
        _journal("CURSOR", {"hist": h.uid, "cursor": h.cursor})
        for u, (snap, last, _work) in _ENDS.items():        # played alone it is wrong: whole in the Back of its last step's history, in no other
            if u in held:
                BODIES[u].set_snapshot(snap if last is h else held[u])
        for m, st in states.items():
            if multires.MR_KEY in st.light:
                multires.rebase(m, st.light[multires.MR_KEY])
        if _BACK[0] is not None:
            if made := _back_steps(h, was, states, kept, bases, held):
                n += made
                for u, x in held.items():       # the Back leads there: every mesh, also those nobody uses there
                    BODIES[u].set_snapshot(x)
        n += joinsep.record_members(h, found, states, label)
    for m, o in found.items():
        s = None
        if o.type == "MESH" and (end := _ENDS.get(idmap.uid_of(o.data))) and end[2] not in (None, h):
            continue                   # the change to the mesh is a step of the object worked on, whose history comes last
        _NATIVE_PENDING.discard(m)     # a Ctrl+Z made while paused is part of what changed, never a move in the history
        if o.type == "MESH" and (multires.active(o) or multires.changed(o)):   # changed: applied while paused
            n += multires.end_visit(o, label) is not None
        # #104: in Sculpt Mode the mesh is the sculpt history's even with Record everything
        elif m in _STATES and not (datarec.is_tracked(o) and o.mode == "OBJECT"):
            # _pause_end: with Dyntopo still on too, or the jump writes over what was changed (#514)
            s = commit(o, label=label, full=True, _edit=o.mode == "EDIT", _pause_end=True)
            n += s is not None
        if datarec.is_tracked(o):
            d = datarec.catch_up(o, label) or ()
            n += len(d) - (s is not None and len(d) == 1 and datarec.one_step(h, s, d[0]))
    for o in others.values():
        if o is not None and always:
            n += len(datarec.catch_up(o, label))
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
        packer = Packer(threaded=not NO_THREADS)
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
