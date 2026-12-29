"""Headless test helpers. Import after inserting the repo root into sys.path."""
import functools
import os
import shutil
import sys
import tempfile

# Every temporary file of this test process (the crash journals of its sessions, saved test files,
# history folders) goes into one folder that finish() removes. Headless Blender never unregisters the
# add-on on exit, so the journals stayed behind: 19 GB of them and of test folders filled the disk in
# one day of runs. Processes a test starts inherit the folder (TMPDIR) and leave it to their parent.
# HS_KEEP_TMP=1 keeps it.
_OWN_TMP = None
if not os.environ.get("HS_TEST_TMP_OWNER"):
    _OWN_TMP = tempfile.mkdtemp(prefix="hs_test_")
    os.environ["TMPDIR"] = _OWN_TMP
    os.environ["HS_TEST_TMP_OWNER"] = str(os.getpid())
    tempfile.tempdir = _OWN_TMP

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests import runner  # noqa: E402
import hindsight  # noqa: E402
from hindsight.bl import runtime, meshio  # noqa: E402
from hindsight.bl import prefs
from hindsight.core.types import SETTINGS  # noqa: E402

_registered = [False]


def grease_pencils():
    """bpy.data's Grease Pencils an object can use (4.3 to 4.5: beside grease_pencils, which holds annotations)."""
    return getattr(bpy.data, "grease_pencils_v3", bpy.data.grease_pencils)


def _previews():
    """HS_PREVIEWS=1: Blender has made a preview of every material, world, light, texture and image a test makes, as a
    window does (the background makes none), so a slider move sets them aside instead of removing them (#1035)."""
    from hindsight.bl.adapters import core, loose
    real = getattr(core, "set_aside", None)

    def set_aside(coll, idb, *state):
        if coll in core.SHOWN:
            idb.preview_ensure()
        return real(coll, idb, *state)
    if real:
        core.set_aside = loose.set_aside = set_aside


if os.environ.get("HS_PREVIEWS"):
    _previews()


def fresh(register=True):
    """Factory settings, empty scene. register=False leaves Hindsight off (the replay oracle runs
    the same operations without it)."""
    if _registered[0]:
        hindsight.unregister()
        _registered[0] = False
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if not register:
        return
    hindsight.register()
    _registered[0] = True
    runtime.set_registry(runtime.Registry())
    runtime.reg().disabled.clear()
    from hindsight.bl import datarec, guard, idmap, persistence
    datarec.forget()          # module state from an earlier test must not leak into this one
    idmap.forget()
    persistence._PROTECT.update(sidecar=False, embed=False)     # what loading a file resets (no handler ran)
    guard.reset()
    prefs.FORCE["record_scope"] = None
    prefs.FORCE["record_kinds"] = None


def make_mesh(n_verts_approx=2000, name="Obj", location=(0, 0, 0)):
    seg = max(8, int((n_verts_approx / 2) ** 0.5 * 1.41))
    rings = max(4, n_verts_approx // seg)
    if bpy.context.mode == "SCULPT":      # Blender 5.2+ adds to the sculpted mesh there, and ends itself when nothing is on its undo
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in bpy.context.selected_objects:
        o.select_set(False)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=rings, location=location)
    ob = bpy.context.active_object
    ob.name = name
    return ob


def enter(obj, mode):
    vl = bpy.context.view_layer
    if vl.objects.active is not None and vl.objects.active.mode != "OBJECT" and vl.objects.active != obj:
        bpy.ops.object.mode_set(mode="OBJECT")
    vl.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode=mode)
    runtime.check_mode_transition()


def fake_stroke(obj, seed, n=50, channel="position"):
    """Change some elements of one channel, as a brush/tool would."""
    rng = np.random.default_rng(seed)
    me = obj.data
    if channel == "position":
        a = me.attributes["position"]
        co = np.empty(len(a.data) * 3, np.float32)
        a.data.foreach_get("vector", co)
        idx = rng.choice(len(a.data), size=min(n, len(a.data)), replace=False)
        co.reshape(-1, 3)[idx] += rng.normal(0, 0.01, (len(idx), 3)).astype(np.float32)
        a.data.foreach_set("vector", co)
    elif channel == "mask":
        a = me.attributes.get(".sculpt_mask") or me.attributes.new(".sculpt_mask", "FLOAT", "POINT")
        v = np.empty(len(a.data), np.float32)
        a.data.foreach_get("value", v)
        idx = rng.choice(len(a.data), size=min(n, len(a.data)), replace=False)
        v[idx] = rng.random(len(idx)).astype(np.float32)
        a.data.foreach_set("value", v)
    elif channel == "fset":
        a = me.attributes.get(".sculpt_face_set") or me.attributes.new(".sculpt_face_set", "INT", "FACE")
        v = np.empty(len(a.data), np.int32)
        a.data.foreach_get("value", v)
        idx = rng.choice(len(a.data), size=min(n, len(a.data)), replace=False)
        v[idx] = rng.integers(1, 50, len(idx)).astype(np.int32)
        a.data.foreach_set("value", v)
    elif channel == "hide":
        for nm, dom in ((".hide_vert", "POINT"), (".hide_poly", "FACE")):
            a = me.attributes.get(nm) or me.attributes.new(nm, "BOOLEAN", dom)
            v = np.empty(len(a.data), bool)
            a.data.foreach_get("value", v)
            idx = rng.choice(len(a.data), size=min(n, len(a.data)), replace=False)
            v[idx] = ~v[idx]
            a.data.foreach_set("value", v)
    elif channel in ("color", "bytecolor"):
        nm = "Col" if channel == "color" else "BCol"
        typ = "FLOAT_COLOR" if channel == "color" else "BYTE_COLOR"
        a = me.color_attributes.get(nm) or me.color_attributes.new(nm, typ, "POINT")
        prop = "color" if typ == "FLOAT_COLOR" else "color_srgb"
        v = np.empty(len(a.data) * 4, np.float32)
        a.data.foreach_get(prop, v)
        idx = rng.choice(len(a.data), size=min(n, len(a.data)), replace=False)
        newc = rng.integers(0, 256, (len(idx), 4)).astype(np.float32) / 255
        v.reshape(-1, 4)[idx] = newc
        a.data.foreach_set(prop, v)
    else:
        raise ValueError(channel)
    me.update()


def beta2_limits():
    """Preferences as a beta 2 user can have stored them: 3 steps per object (a setting this build doesn't have any
    more) and its lowest memory limit. After fresh(), which resets the preferences."""
    a = bpy.context.preferences.addons.new()
    a.module = prefs._base_package
    p = a.preferences
    # Blender 5 keeps an add-on's own stored values apart from custom properties
    stored = p.bl_system_properties_get(do_create=True) if hasattr(p, "bl_system_properties_get") else p
    stored["max_steps"] = 3
    p.memory_limit_mb = 16           # its update hands the preferences to SETTINGS
    assert SETTINGS.memory_limit_mb == 16


def commit(obj, **kw):
    return runtime.commit(obj, **kw)


def old_cut(h):
    """What versions before Choice 19 did with the steps after the slider: they go, and the crash record says so."""
    at, n = h.cursor, h.future_count()
    if n:
        del h.entries[at:]
        if h.morph_target is not None and h.morph_target > at:
            h.morph_target = None
        runtime._journal("TRUNC", {"hist": h.uid, "keep": at, "alone": True})
    return n


OF_SEEN: dict = {}      # (place, test) -> how often a step's stamp and the recorder's own answer disagreed


def check_of() -> None:
    """Every step that holds shape names its mesh (extra["of"]). For each object's last one up to the slider: do the other
    answers to "which mesh is its state of" agree? HS_OF=assert: a disagreement is an error; HS_OF=off: not looked."""
    from hindsight.bl import datarec
    if not runtime.reg():
        return
    objs = {u: o for o in bpy.data.objects if o.type == "MESH" and (u := o.get(runtime.idmap.UID_PROP))}
    for h in runtime.reg().all():
        for u in h.members:
            o = objs.get(u)
            e = next((e for e in reversed(h.entries[:h.cursor]) if e.target == u and (
                e.kind != "DATA" or datarec.is_switch(e.meta))), None)
            if o is None or e is None or runtime.is_paused(u):
                continue
            x, st, ptr = e.meta.get("extra") or {}, runtime._STATES.get(u), o.data.as_pointer()
            of, on = x.get("of"), o.data.get(runtime.idmap.UID_PROP)
            waits = u in datarec._DIRTY or u in datarec._MESH_DIRTY or u in datarec._SWITCHES
            found = [("no stamp", not of),
                     ("1 _MESH_OWNER", of != on and datarec._MESH_OWNER.get(ptr) == u and not waits),
                     ("2 _MESH_OF", of != on and datarec._MESH_OF.get(u) == ptr and not waits),
                     ("3 _SWITCHES", of == on and u in datarec._SWITCHES),
                     # shortcut: a walk over all steps, so only in short histories
                     ("5 _of_another_mesh", len(h.entries) < 200 and h.members == [u] and datarec._of_another_mesh(h) != (of != on)),
                     ("9 counts", of == on and not waits and o.mode == "OBJECT" and st is not None and bool(st.counts) and "multires" not in x
                      and st.counts.get("POINT") != len(o.data.vertices))]
            for place in (p for p, wrong in found if wrong):
                f, test = sys._getframe(), "?"
                while f is not None:
                    test, f = (f.f_code.co_name if f.f_code.co_name.startswith("test_") else test), f.f_back
                OF_SEEN[place, test] = OF_SEEN.get((place, test), 0) + 1
                if OF_SEEN[place, test] == 1:
                    line = f"OF-MESH {place} | {os.path.basename(sys.argv[0])} {test} | {h.uid} step {e.seq} of {of} on {on}"
                    print(line, flush=True)
                    if os.environ.get("HS_OF_LOG"):
                        with open(os.environ["HS_OF_LOG"], "a", encoding="utf-8") as log:
                            print(line, file=log)
                if os.environ.get("HS_OF") == "assert":
                    raise AssertionError(f"{place}: step {e.seq} is of mesh {of}, its object is on {on}")


def _then_check(mod, name) -> None:
    f = getattr(mod, name)

    @functools.wraps(f)
    def checked(*a, **k):
        depth[0] += 1
        try:
            r = f(*a, **k)
        finally:
            depth[0] -= 1
        if not depth[0]:        # a commit inside a jump is half way
            check_of()
        return r
    setattr(mod, name, checked)


depth = [0]
if os.environ.get("HS_OF") != "off":
    from hindsight.bl import datarec as _datarec  # noqa: E402
    for _m, _n in ((runtime, "commit"), (runtime, "goto"), (_datarec, "commit")):
        _then_check(_m, _n)


def went_back(n, *to, after=1, look=None):
    """The slider holds the n steps there were, then for each place N in `to` one "Back to step N" and the change made there (the last of
    them followed by after - 1 more steps). Each Back place shows what place N shows: look(), by default every object's mesh, transforms
    and modifiers. The slider makes, changes and cuts no step, and ends where it was."""
    from hindsight.bl import datarec
    from hindsight.core import globaltl

    def seen():
        return {o.name: ([tuple(r) for r in o.matrix_basis], [m.name for m in o.modifiers],
                         {k: (v.shape, v.tobytes()) for k, v in snapshot(o).items()} if o.type == "MESH" else None) for o in C.scene.objects}

    def steps():
        return [(h.uid, e.seq, e.target, globaltl.back_number(e), repr(e.meta.get("label"))) for h in runtime.reg().all() for e in h.entries]

    def show(place):
        runtime.goto(C, place)
        runtime._tick_once()
        C.view_layer.update()
        datarec.tick()
        return look()
    C, look = bpy.context, look or seen
    info, rows, now, end = runtime.scrub_info(C), steps(), look(), n + 2 * len(to) + after - 1
    assert info["pos"] == info["len"] == end, (info, "not", end, rows)
    own = runtime.reg().all() if info["global"] else [runtime.history_of(C.object)]
    backs = {globaltl._group_key(e) for h in own for e in h.entries if globaltl.back_number(e) is not None}
    assert len(backs) == len(to), (len(backs), "times Back, not", len(to), rows)
    for i, place in enumerate(to):
        want, got = show(place), show(n + 2 * i + 1)
        assert got == want, f"Back to step {place}, place {n + 2 * i + 1}, shows something else"
    assert show(end) == now, "the last place shows something else after the slider was away"
    assert steps() == rows, ("the slider changed the steps", rows, steps())


def snapshot(obj):
    snap = meshio.read_snapshot(obj.data, sculpt_only=False)
    return {k: v.copy() for k, v in snap.arrays.items()}


def assert_same(a, b, msg=""):
    ka = set(a)
    kb = set(b)
    assert ka == kb, f"{msg} channel sets differ: {sorted(ka ^ kb)}"
    for k in ka:
        x, y = a[k], b[k]
        assert x.dtype == y.dtype and x.shape == y.shape, f"{msg} {k} shape/dtype"
        assert x.view(np.uint8).tobytes() == y.view(np.uint8).tobytes(), f"{msg} {k} differs"


def stored_text(path):
    """{key: value} of the history Text in the .blend at `path`, as it is on disk (groups as dicts): since format 5,
    Blender lets go of the parts once the file is written. A copy is read: Blender won't load the open file."""
    from hindsight.bl import persistence
    tmp = os.path.join(tempfile.mkdtemp(), "stored.blend")
    shutil.copyfile(path, tmp)
    known = set(bpy.data.libraries)
    out = {}
    try:
        with bpy.data.libraries.load(tmp) as (src, dst):
            dst.texts = [persistence.TEXT_NAME] if persistence.TEXT_NAME in src.texts else []
        for t in dst.texts:
            out = {k: (t[k].to_dict() if hasattr(t[k], "to_dict") else t[k]) for k in t.keys()}
            bpy.data.texts.remove(t)
    finally:
        for lib in [lib for lib in bpy.data.libraries if lib not in known]:
            bpy.data.libraries.remove(lib)
        shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
    return out


def stored_registry(path):
    """The registry the .blend at `path` holds on disk, read from its format 5 parts."""
    from hindsight.bl import persistence
    from hindsight.core import persist
    g = stored_text(path)[persistence.PARTS_PROP]
    return persist.registry_from_format5(g["index"], g.get("index_copy"), lambda uid, i: g.get(uid, {}).get(str(i)))


def saved_steps(reg):
    """A registry as a save keeps it: its settings, and each history's members, cursor, morph target and steps,
    each step as (bytes, CRC-32, meta). A step recorded since the last save has no bytes yet: (None, None, meta)."""
    from hindsight.core import persist
    out = {"settings": (reg.next_seq, reg.use_global, reg.preserve_modes, dict(reg.by_object), set(reg.disabled),
                        set(reg.everything))}
    for uid, h in reg.histories.items():
        out[uid] = (list(h.members), h.cursor, h.morph_target,
                    [(*e.blob_crc(), persist._meta_for_json(e.meta)) for e in h.entries])
    return out


def save_format4(path, **kw):
    """Saves `path` with its history in format 4, as builds before format 5 wrote it (the bytes and the save id on
    the Text, Blender keeping its copy): for the tests of reading formats 1 to 4, which is unchanged."""
    from hindsight.bl import persistence
    from hindsight.core import persist

    @bpy.app.handlers.persistent
    def as_format4(*_a):
        text = bpy.data.texts.get(persistence.TEXT_NAME)
        if text is None or persistence.PARTS_PROP not in text:
            return
        reg = runtime.reg()
        persistence._take_parts_back()      # #125: format 5's save handed the step parts over; an older build kept its copy
        del text[persistence.DATA_PROP]
        text[persistence.DATA_BIN_PROP] = persist.parts_to_bytes(persist.registry_parts(reg))
        text[persistence.SAVE_ID_PROP] = reg.save_id
    bpy.app.handlers.save_pre.append(as_format4)
    try:
        return bpy.ops.wm.save_as_mainfile(filepath=path, **kw)
    finally:
        bpy.app.handlers.save_pre.remove(as_format4)


def _cleanup():
    if _OWN_TMP and not os.environ.get("HS_KEEP_TMP"):
        shutil.rmtree(_OWN_TMP, ignore_errors=True)
        # Blender's own temporary folder (made at start-up, before this module): exiting with os._exit
        # skips Blender's clean-up of it
        bt = getattr(bpy.app, "tempdir", "") or ""
        if os.path.basename(os.path.normpath(bt)).startswith("blender_"):
            shutil.rmtree(bt, ignore_errors=True)


runner.on_finish.append(_cleanup)
run, finish = runner.run, runner.finish
