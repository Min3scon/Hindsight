"""What Hindsight adds to a file (METADATA.md), headless.

- A session that uses every feature (sculpt history, Record everything with the scene, Movie Mode
  keys, a changed scene setting, saving with the history both in the folder and embedded) writes
  nothing into the .blend or next to it that METADATA.md doesn't list, and does write each thing it
  lists that the session used (so the check can't pass by finding nothing).
- Saving a file Hindsight never recorded adds nothing (D29), also after entering Sculpt, Vertex
  Paint and Edit Mode (D30: an id given for a stroke that never came is taken off again).
- Opening a file in each of the four modes leaves it byte for byte as it was, with no folder or
  journal next to it.
- A file saved with Hindsight data opens in a Blender without Hindsight: everything loads, the
  meshes and objects are as saved.
- Remove Hindsight data from this file takes all of it out (the folder only when asked) and changes
  nothing else. It offers a history folder only when V1 left one next to the file.
- METADATA.md and the manifest's file permission say what V2 writes: no save writes a history folder
  (#48) and there is no Save mode (#51); a V1 folder is only read (#52).

Run: blender -b --factory-startup --python tests/test_bl_metadata.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hashlib
import json
import re
import subprocess
import tempfile

import bpy

import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.reference import persist as v1_persist   # V1's folder writer, for V1 files
from hindsight.bl import camrig, cleanup, datarec, persistence, prefs, rigmark, runtime
from hindsight.core import persist

C = bpy.context
ROWS = ("sculpt.positions", "obj.transforms", "obj.addremove")
TMP = tempfile.mkdtemp(prefix="hs_meta_")


def listed() -> list:
    text = open(os.path.join(H.ROOT, "METADATA.md"), encoding="utf-8").read()
    return re.findall(r"^\| `([^`]+)` \|", text, re.M)


def _ids():
    for name in dir(bpy.data):
        col = getattr(bpy.data, name, None)
        if isinstance(col, bpy.types.bpy_prop_collection) and len(col) and isinstance(col[0], bpy.types.ID):
            yield from col


def found_in_blend() -> set:
    """Everything of Hindsight's in the open file, named the way METADATA.md names it."""
    out = set()
    for idb in _ids():
        if idb.library is not None:
            continue
        get = getattr(idb, "bl_system_properties_get", None)        # registered properties (Blender 5)
        for k in idb.keys():
            if isinstance(idb, bpy.types.Scene) and k == "hindsight" and get is None:
                out.add("Scene.hindsight")      # Blender 4 keeps the registered group with the custom properties
            elif "hindsight" in k.lower() and not isinstance(idb, bpy.types.Text):
                out.add(k)
        sp = get() if get is not None else None
        for k in (sp.keys() if sp is not None else ()):
            if "hindsight" in k.lower():
                out.add(f"{type(idb).__name__ if not isinstance(idb, bpy.types.Scene) else 'Scene'}.{k}")
        if isinstance(idb, bpy.types.Object) and rigmark.is_rig(idb):
            out.add(idb.name)                                       # Movie Mode's own camera and lighting
        if isinstance(idb, bpy.types.Text) and "hindsight" in idb.name.lower():
            out.add(idb.name)
            out |= {f"{idb.name}[{k}]" for k in idb.keys()}
        ad = getattr(idb, "animation_data", None)
        if ad is not None and ad.action is not None:
            for fc in L_fcurves(ad):
                if "hindsight" in fc.data_path:
                    out.add(f"keyframes on {fc.data_path}")
    return out


def L_fcurves(ad):
    try:
        from bpy_extras import anim_utils
        cb = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
        return list(cb.fcurves) if cb is not None else []
    except Exception:
        return list(getattr(ad.action, "fcurves", ()))


def files_next_to(path) -> set:
    """Files and folders next to the .blend other than the .blend and Blender's own backups."""
    d, stem = os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]
    out = set()
    for root, dirs, files in os.walk(d):
        for n in dirs + files:
            full = os.path.join(root, n)
            rel = os.path.relpath(full, d).replace("\\", "/").replace(stem, "<file>", 1)
            if os.path.isdir(full):
                rel += "/"
            if re.fullmatch(r"<file>\.blend\d*", rel):
                continue
            out.add(rel)
    return out


def matches(name, patterns) -> bool:
    """name matches one of METADATA.md's names, where <date> and <id> stand for any text."""
    for p in patterns:
        rx = re.escape(p).replace(re.escape("<date>"), ".+").replace(re.escape("<id>"), ".+")
        if re.fullmatch(rx, name):
            return True
    return False


def full_session(path):
    H.fresh()
    T.build_scene()
    a = bpy.data.objects["A"]
    H.enter(a, "SCULPT")
    H.fake_stroke(a, 3)
    assert H.commit(a) is not None
    H.enter(a, "OBJECT")
    L.track_all()
    T.translate("B", (1, 0, 0)).run()
    L.tick_like("move")
    T.add_primitive("cube", (0, -5, 0)).run()
    L.tick_like("add")
    sc = C.scene
    sc.hindsight.use_global = True
    sc.hindsight.movie_mode = True
    sc.frame_set(1)
    assert bpy.ops.hindsight.create_time_lapse() == {"FINISHED"}
    sc.hindsight.movie_mode = False
    bpy.ops.wm.save_as_mainfile(filepath=path)


def test_session_writes_only_what_is_listed():
    want = listed()
    path = os.path.join(TMP, "session", "scene.blend")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    full_session(path)
    # #55: after the save the history is in the file only, not on the Text in memory
    blend = found_in_blend() | {f"{persistence.TEXT_NAME}[{k}]" for k in H.stored_text(path)}
    files = files_next_to(path)
    unlisted = sorted(n for n in blend | files if not matches(n, want))
    assert not unlisted, f"written but not in METADATA.md: {unlisted}"
    # #48: no save writes the history folder any more, Save history Both included
    assert not any(n.startswith("<file>_hindsight/") for n in files), files
    for must in ("_hindsight_uid", "Scene.hindsight", ".hindsight_history", ".hindsight_history[sidecar]",
                 ".hindsight_history[hindsight_data]", "keyframes on hindsight.movie_step"):
        assert matches(must, blend | files) or must in blend | files, f"the session didn't write {must}"
    j = persistence.journal_path(path)
    assert matches("journal/" + os.path.basename(j), want)


def test_saving_an_unrecorded_file_adds_nothing():
    """D29 and D30, with Record set to Sculpting only: a visit to each mode adds nothing. With the
    default (Everything) only a file saved untouched is checked below, not these mode visits."""
    for mode in ("OBJECT", "SCULPT", "VERTEX_PAINT", "EDIT"):
        H.fresh()
        prefs.FORCE["record_scope"] = "SCULPT"
        T.build_scene()
        a = bpy.data.objects["A"]
        H.enter(a, mode)
        if mode != "OBJECT":
            H.enter(a, "OBJECT")
        path = os.path.join(TMP, f"plain_{mode.lower()}", "plain.blend")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        assert not found_in_blend(), (mode, found_in_blend())
        assert not files_next_to(path), (mode, files_next_to(path))
        assert not os.path.isfile(persistence.journal_path(path)), mode
        bpy.ops.wm.open_mainfile(filepath=path)
        assert not found_in_blend(), (mode, "after reopening", found_in_blend())


def _two_strokes(ob):
    s0 = H.snapshot(ob)
    for seed in (3, 4):
        H.fake_stroke(ob, seed)
        assert H.commit(ob) is not None, f"stroke {seed - 2} was not recorded"
    h = runtime.history_of(ob)
    assert len(h.entries) == 2, len(h.entries)
    runtime._goto_history(h, 0, True)
    H.assert_same(H.snapshot(ob), s0)


def test_a_save_during_a_mode_visit_misses_nothing():
    """Scope Sculpting only: a save in Sculpt Mode, or of an emptied history, takes no id from an object that
    is being recorded: its next change is a step (#321). A file without steps still gets no id."""
    bad = []
    for case in ("visit", "tick", "reset", "recorded"):
        H.fresh()
        prefs.FORCE["record_scope"] = "SCULPT"
        T.build_scene()
        a = bpy.data.objects["A"]
        if case == "recorded":             # another object has a step: the file is a recorded one
            b = bpy.data.objects.new("Other", a.data.copy())
            C.scene.collection.objects.link(b)
            H.enter(b, "SCULPT")
            H.fake_stroke(b, 2)
            assert H.commit(b) is not None
            H.enter(b, "OBJECT")
        H.enter(a, "SCULPT")
        if case == "reset":
            H.fake_stroke(a, 2)
            assert H.commit(a) is not None
            runtime.reset_history(C, a)
            assert not runtime.history_of(a).entries
        path = os.path.join(TMP, f"visit_{case}", "visit.blend")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        if case == "tick":
            runtime.tick()
        try:
            _two_strokes(a)
        except AssertionError as e:
            bad.append(f"{case}: {e}")
        if case != "recorded":
            H.fresh(register=False)
            bpy.ops.wm.open_mainfile(filepath=path)
            if found_in_blend():
                bad.append(f"{case}: in the file: {found_in_blend()}")
    assert not bad, bad


def _edit_visit(case, path=None):
    """The steps one Edit Mode visit adds, saved to path in the middle of it if there is one."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING" if case == "everything" else "SCULPT"
    T.build_scene()
    a = bpy.data.objects["A"]
    if case == "everything":
        datarec.record_file_default()
    else:                                  # only a stroke starts a history here (DECISIONS.md, Edit Mode)
        H.enter(a, "SCULPT")
        H.fake_stroke(a, 2)
        assert H.commit(a) is not None
        if case == "emptied":
            runtime.reset_history(C, a)
    h = runtime.history_of(a)
    before = len(h.entries) if h is not None else 0
    H.enter(a, "EDIT")
    if path:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.transform.translate(value=(0, 0, 1))
    H.enter(a, "OBJECT")
    h = runtime.history_of(a)
    return [(e.meta.get("mode"), e.meta.get("label")) for e in h.entries[before:]] if h is not None else []


def test_a_save_during_an_edit_mode_visit_changes_no_step():
    """Wherever Edit Mode is recorded (Record Everything; Sculpting only on an object with a history, also an
    emptied one), a visit gives the same steps with a save in the middle as without one (#321)."""
    bad = []
    for case in ("everything", "history", "emptied"):
        want = _edit_visit(case)
        assert want, f"{case}: the visit is not recorded even without a save, so this case proves nothing"
        path = os.path.join(TMP, f"edit_{case}", "edit.blend")
        got = _edit_visit(case, path)
        if got != want:
            bad.append(f"{case}: {got} with a save, {want} without")
        if case != "history":              # nothing was recorded yet when it was saved
            H.fresh(register=False)
            bpy.ops.wm.open_mainfile(filepath=path)
            if found_in_blend():
                bad.append(f"{case}: in the file: {found_in_blend()}")
    assert not bad, bad


def test_saving_an_untouched_file_with_the_default_adds_nothing():
    """#60, D29: with the default preferences everything in a file is recorded from the moment it
    opens; saved unchanged, the file still gets nothing of Hindsight's, and recording goes on."""
    H.fresh()
    T.build_scene()
    path = os.path.join(TMP, "default_untouched", "plain.blend")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert datarec.file_tracked()
    bpy.ops.wm.save_mainfile()
    assert datarec.file_tracked(), "still recorded after the save"
    assert not files_next_to(path), files_next_to(path)
    assert not os.path.isfile(persistence.journal_path(path))
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert not found_in_blend(), found_in_blend()

def _hash(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_opening_a_file_changes_nothing():
    for mode in ("OBJECT", "SCULPT", "VERTEX_PAINT", "EDIT"):
        H.fresh(register=False)
        T.build_scene()
        T.select("A")
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)
        path = os.path.join(TMP, f"open_{mode.lower()}", "untouched.blend")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        before = _hash(path)
        H.fresh()
        bpy.ops.wm.open_mainfile(filepath=path)
        C.view_layer.update()
        runtime.check_mode_transition()
        runtime.tick()
        assert _hash(path) == before, mode
        assert not files_next_to(path), (mode, files_next_to(path))
        assert not os.path.isfile(persistence.journal_path(path)), mode
        assert not any(runtime.reg().histories), mode


def test_opens_without_hindsight():
    path = os.path.join(TMP, "nohs", "scene.blend")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    full_session(path)
    want = {o.name: O.object_state(o, derived=False) for o in C.scene.objects}
    want = {n: {k: v for k, v in s.items() if k != "custom"} for n, s in want.items()}
    script = os.path.join(TMP, "nohs", "check.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(f"""import sys, json
sys.path.insert(0, {H.ROOT!r})
import bpy
from tests import oracle as O
assert "hindsight" not in " ".join(bpy.context.preferences.addons.keys()), "the add-on is installed"
out = {{o.name: O.object_state(o, derived=False) for o in bpy.context.scene.objects}}
out = {{n: {{k: v for k, v in s.items() if k != "custom"}} for n, s in out.items()}}
json.dump(repr(sorted(out.items())), open({script + '.json'!r}, "w"))
print("LOADED", len(bpy.data.objects))
""")
    if not bpy.app.binary_path:
        raise H.runner.Skip("the bpy module has no Blender binary to open the file in")
    r = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", path, "--python-exit-code", "1",
                        "--python", script], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=300)
    assert "LOADED" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]
    assert "Traceback" not in r.stdout + r.stderr, (r.stdout + r.stderr)[-1500:]
    got = json.load(open(script + ".json"))
    assert got == repr(sorted(want.items())), "a file with Hindsight data opens differently without Hindsight"


def test_remove_hindsight_data():
    for delete_folder in (False, True):
        path = os.path.join(TMP, f"remove_{int(delete_folder)}", "scene.blend")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        full_session(path)
        assert cleanup.report()["folder"] is None, "#52: a folder is offered only when V1 left one"
        v1_persist.save_sidecar(runtime.reg(), path)    # #48: no save writes a folder; V1's Both did
        geometry = {o.name: O.object_state(o, derived=False) for o in C.scene.objects}
        r = cleanup.report()
        assert r["ids"] and r["text"] and r["keyframes"] and r["folder"], r
        own = {i.as_pointer() for i in _ids() if i.library is None and "_hindsight_uid" in i.keys()}
        assert r["ids"] == len(own), (r, len(own))       # each datablock once (bpy.data.all_ids, 5.2+)
        done = cleanup.remove(delete_folder=delete_folder)
        assert not found_in_blend(), found_in_blend()
        now = {o.name: O.object_state(o, derived=False) for o in C.scene.objects}
        strip = lambda st: {n: {k: v for k, v in s.items() if k not in ("custom",)} for n, s in st.items()}
        assert strip(now) == strip(geometry), "something other than Hindsight's data changed"
        assert os.path.isdir(os.path.dirname(path) + "/scene_hindsight") != delete_folder
        assert not any(h.entries for h in runtime.reg().histories.values())
        bpy.ops.wm.save_mainfile()
        assert not found_in_blend()
        files = files_next_to(path)
        assert files == (set() if delete_folder else {"<file>_hindsight/", "<file>_hindsight/history.hsr",
                                                       "<file>_hindsight/index.json"}), files
        assert done["ids"] == r["ids"]


def test_the_list_says_no_save_writes_a_folder():
    """#52: METADATA.md has no Save mode (gone, #51) and says this version never writes the history
    folder or its files (#48); the set-aside copy of an unreadable V1 history file is the one exception."""
    text = open(os.path.join(H.ROOT, "METADATA.md"), encoding="utf-8").read()
    assert "Save mode" not in text, "METADATA.md still names Save mode"
    rows = dict(re.findall(r"^\| `([^`]+)` \|[^|]*\|[^|]*\| ([^|]*) \|", text, re.M))
    folder = os.path.basename(persist.sidecar_dir("<file>.blend")) + "/"
    for name in (folder, folder + persist.HSR_NAME, folder + persist.INDEX_NAME):
        assert rows[name].startswith("never by this version"), (name, rows[name])


def test_the_file_permission_says_what_is_written():
    """#52: the manifest's file permission (shown when the extension is installed) no longer says the
    history is saved next to the .blend: only the crash journal is written, a V1 folder is read."""
    import tomllib
    m = tomllib.load(open(os.path.join(H.ROOT, "hindsight", "blender_manifest.toml"), "rb"))
    reason = m["permissions"]["files"]
    assert "next to" not in reason and "crash" in reason, reason
    assert len(reason) <= 64 and not reason.endswith("."), reason     # Blender's limit for a reason


def test_the_remove_dialog_is_plain_and_fits():
    """No Python class names ("1 sunlight", "1 shadernodetree"), and no line is cut off: the dialog is 420 wide,
    which holds 62 characters by ui_panel.wrap's measure, two of them the indent."""
    from hindsight.bl import cleanup, idmap
    before = len(cleanup._ids_with_uid())
    lamp, tree = bpy.data.lights.new("Sun", 'SUN'), bpy.data.node_groups.new("Nodes", 'ShaderNodeTree')
    try:
        for idb in (lamp, tree):
            idb[idmap.UID_PROP] = "u-" + idb.name
        r = cleanup.report()
        assert r["ids"] == before + 2, r
        lines = cleanup.describe(dict(r, steps=1234567, ids=1234567, settings=1, text=True, keyframes=1, movie_objects=1))
        assert "Hindsight's hidden ids on 1234567 items" in lines and len(lines) == 6, lines
        assert max(map(len, lines)) <= 60, lines
    finally:
        bpy.data.lights.remove(lamp)
        bpy.data.node_groups.remove(tree)


def test_movie_mode_objects_are_listed_and_removed():
    """The camera and lighting Movie Mode keeps in the scene: in the file only while Movie Mode is
    on, every piece listed in METADATA.md, and Remove Hindsight data takes them out again."""
    path = os.path.join(TMP, "movie_objects", "scene.blend")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    full_session(path)                                   # saved with Movie Mode off
    movie_names = {"_hindsight_rig"} | set(camrig.NAMES.values())
    assert not (found_in_blend() & movie_names), found_in_blend() & movie_names
    sc = C.scene
    own = {o.name: O.object_state(o, derived=False) for o in sc.objects}
    sc.hindsight.movie_mode = True
    bpy.ops.wm.save_mainfile()
    blend = found_in_blend()
    assert {"_hindsight_rig", "Hindsight Camera"} <= blend, blend
    lit = {"Hindsight Key", "Hindsight Fill", "Hindsight Rim"}
    assert (lit <= blend) == (not camrig.scene_has_own_light(sc)), blend
    unlisted = sorted(n for n in blend | files_next_to(path) if not matches(n, listed()))
    assert not unlisted, f"written but not in METADATA.md: {unlisted}"
    bpy.ops.wm.open_mainfile(filepath=path)
    assert "Hindsight Camera" in found_in_blend(), "saved with the file while Movie Mode is on"
    r = cleanup.report()
    assert r["movie_objects"] >= 1 and any("camera" in line for line in cleanup.describe(r)), r
    cleanup.remove()
    assert not found_in_blend(), found_in_blend()
    assert not [o.name for o in bpy.data.objects if o.name.startswith("Hindsight ")]
    now = {o.name: O.object_state(o, derived=False) for o in C.scene.objects}
    strip = lambda st: {n: {k: v for k, v in s.items() if k not in ("custom",)} for n, s in st.items()}
    assert strip(now) == strip(own), "something other than Hindsight's data changed"


for fn in (test_session_writes_only_what_is_listed, test_saving_an_unrecorded_file_adds_nothing,
           test_a_save_during_a_mode_visit_misses_nothing, test_a_save_during_an_edit_mode_visit_changes_no_step,
           test_saving_an_untouched_file_with_the_default_adds_nothing,
           test_opening_a_file_changes_nothing, test_opens_without_hindsight, test_remove_hindsight_data,
           test_the_list_says_no_save_writes_a_folder, test_the_file_permission_says_what_is_written,
           test_the_remove_dialog_is_plain_and_fits, test_movie_mode_objects_are_listed_and_removed):
    H.run(fn)
H.finish()
