import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Switching Hindsight on never changes the work. The same seeded edits run in fresh Blenders: "off" (never
registered) twice, "on", and "removed" (on, then Remove Hindsight data and the add-on disabled). Afterwards
everything in bpy.data is equal, in the session and in the saved file opened without Hindsight, except STORED.
The two "off" runs are the control: if they differ, the edits or Blender differ by themselves.

More or longer: HINDSIGHT_ONOFF_SEEDS (sessions, 1), HINDSIGHT_ONOFF_SEED (the first, 1),
HINDSIGHT_ONOFF_EDITS (100), HINDSIGHT_ONOFF_SHRINK (seconds to look for the shortest failing list, 0).
HINDSIGHT_ONOFF_REPLAY='[["stroke", 5], ...]' runs that list."""
import json
import pickle
import shutil
import subprocess
import tempfile
import time

import bpy
import tests.harness as H
import tests.onoff_edits as E
import tests.rna_walk as W
from tests import runner as R

# What Hindsight itself keeps in a .blend (METADATA.md)
STORED_IDS = {"texts/.hindsight_history"}       # the saved history
STORED = {"_hindsight_uid",                     # the id of a recorded datablock
          "hindsight"}                          # Scene.hindsight, its settings
# Only while it is switched on, never in a file: the sliders in its panel
SESSION = {"hindsight_step", "hindsight_view_step"}

JOB = os.environ.get("HINDSIGHT_ONOFF_JOB")
SEED = int(os.environ.get("HINDSIGHT_ONOFF_SEED", 1))
SEEDS = int(os.environ.get("HINDSIGHT_ONOFF_SEEDS", 1))
EDITS = int(os.environ.get("HINDSIGHT_ONOFF_EDITS", 100))
SHRINK = float(os.environ.get("HINDSIGHT_ONOFF_SHRINK", 0))
TMP = None if JOB else tempfile.mkdtemp(prefix="hindsight_onoff_")


# ---- in the Blender that does the edits
def _timer(kind):
    """What Hindsight's timer does after an edit, with the waiting taken as done (no timers without a window)."""
    from hindsight.bl import datarec, runtime
    runtime.tick()
    for dirty in (runtime._DIRTY, datarec._DIRTY):
        for uid in dirty:
            dirty[uid] -= 60
    runtime.tick()
    datarec.finish_operation(kind)


def _session(job):
    who = job["who"]
    H.fresh(register=who in ("on", "removed"))
    if who in ("on", "removed"):
        from hindsight.bl import prefs
        prefs.FORCE["record_scope"] = job["scope"]
    else:
        assert not hasattr(bpy.types.Scene, "hindsight")
    E.PATH[0] = os.path.join(job["dir"], "work.blend")
    E.build()
    did = E.play(job["edits"], _timer if who in ("on", "removed") else lambda kind: None)
    steps = 0
    if who in ("on", "removed"):
        from hindsight.bl import runtime
        steps = sum(len(h.entries) for h in runtime.reg().histories.values())
    if who == "removed":
        assert bpy.ops.hindsight.remove_data() == {"FINISHED"}
        import hindsight
        hindsight.unregister()
        H._registered[0] = False
    on = who == "on"
    live = dict(W.state(), **W.everything(STORED | SESSION if on else frozenset(), STORED_IDS if on else frozenset()))
    E.save(None)
    return {"did": did, "steps": steps, "live": live}


def _read(job):
    """The saved file in a Blender without Hindsight."""
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(job["dir"], "work.blend"))
    on = job["who"] == "on"
    kept = W.everything()
    file = W.everything(STORED if on else frozenset(), STORED_IDS if on else frozenset())
    return {"file": dict(W.state(), **file, **W.evaluated()),
            "stored": sorted(k for k in kept if k not in file and "hindsight" in k)[:20]}


# ---- in the test
def _blender(job):
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", __file__] \
        if "blender" in os.path.basename(exe).lower() else [sys.executable, __file__]
    env = dict(os.environ, HINDSIGHT_ONOFF_JOB=json.dumps(job), PYTHONHASHSEED="0")
    out = os.path.join(job["dir"], job["do"] + ".pickle")
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=1200)
    assert os.path.exists(out), f"{job['who']} {job['do']} ended with {r.returncode}:\n{(r.stdout + r.stderr)[-3000:]}"
    with open(out, "rb") as f:
        return pickle.load(f)           # written by our own process, in our own folder


def run(who, edits, tag, scope="EVERYTHING"):
    d = os.path.join(TMP, tag, who)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    job = {"who": who.rstrip("2"), "dir": d, "edits": edits, "scope": scope}
    return dict(_blender(dict(job, do="session")), **_blender(dict(job, do="read")))


def differences(a, b):
    out = [(f"edit {i} {'did'}", x, y) for i, (x, y) in enumerate(zip(a["did"], b["did"])) if x != y]
    return out + [(f"{part}: {p}", x, y) for part in ("live", "file") for p, x, y in W.diff(a[part], b[part])]


def shortest(edits, fails):
    """Leave out parts of the list while it still fails (delta debugging), for SHRINK seconds."""
    end, size = time.time() + SHRINK, len(edits) // 2
    while size and time.time() < end:
        i = 0
        while i < len(edits) and time.time() < end:
            less = edits[:i] + edits[i + size:]
            if fails(less):
                edits = less
            else:
                i += size
        size //= 2
    return edits


def _lists():
    if os.environ.get("HINDSIGHT_ONOFF_REPLAY"):
        return [(0, json.loads(os.environ["HINDSIGHT_ONOFF_REPLAY"]))]
    return [(s, E.make(s, EDITS)) for s in range(SEED, SEED + SEEDS)]


def test_on_or_off_gives_the_same_work():
    bad, done = [], set()
    for seed, edits in _lists():
        scope = None if seed % 2 == 0 and seed else "EVERYTHING"        # None: as installed
        off = run("off", edits, "s")
        done |= {k for (k, _), d in zip(edits, off["did"]) if d == "ok"}
        print(f"seed {seed}: {off['did'].count('ok')} of {len(edits)} edits did something, "
              f"{len(off['live'])} values, scope {scope}", flush=True)
        for (k, _), d in zip(edits, off["did"]):
            if d not in ("ok", "nothing to do"):
                print("  not possible:", k, d)
        for who in ("off2", "on", "removed"):
            other = run(who, edits, "s", scope)
            d = differences(off, other)
            print(f"  off against {who}: {len(d)} differences, {other['steps']} steps, stored {other['stored']}", flush=True)
            for line in d[:25]:
                print("   ", str(line)[:300])
            if who != "off2":
                assert other["steps"] > len(edits) // 10, "Hindsight recorded next to nothing: this proves nothing"
            if d:
                bad.append((seed, who, len(d)))
                if SHRINK and who != "off2":
                    short = shortest(edits, lambda e: differences(run("off", e, "t"), run(who, e, "t", scope)))
                    print(f"SHORT {who} HINDSIGHT_ONOFF_REPLAY='{json.dumps(short)}'", flush=True)
    assert not bad, f"different (seed, run, how many): {bad}"
    if not os.environ.get("HINDSIGHT_ONOFF_REPLAY"):
        never = {k.__name__ for k in E.KINDS} - done
        assert not never, f"edits that never did anything: {sorted(never)}"


# ---- the compare itself: break every field once
def _other_value(st, prop):
    old = getattr(st, prop.identifier)
    if prop.type == "BOOLEAN":
        return [not x for x in old] if prop.is_array else not old
    if prop.type in ("INT", "FLOAT"):
        if prop.is_array:
            if len(prop.array_dimensions) and prop.array_dimensions[1]:
                raise TypeError("a matrix is set through its own test")
            return [x + 1 if x + 1 <= prop.hard_max else x - 1 for x in old]
        return old + 1 if old + 1 <= prop.hard_max else old - 1
    if prop.type == "STRING":
        return "x" if old != "x" else "y"
    if prop.type == "ENUM":
        items = [i.identifier for i in prop.enum_items]
        return {i for i in items if i not in old} if prop.is_enum_flag else next(i for i in items if i != old)
    if old is not None:
        return None
    return next(i for _, ids in W.id_lists() for i in ids if isinstance(i, type(prop.fixed_type)))


def _open_off():
    bpy.ops.wm.open_mainfile(filepath=os.path.join(TMP, "s", "off", "work.blend"))


def test_every_field_that_changes_is_noticed():
    """Each property of each type in the file of the "off" run is set to another value once."""
    H.fresh(register=False)
    _open_off()
    spots = {}
    for kind, ids in W.id_lists():
        for i in ids:
            top = W.id_path(kind, i)
            for path, v in W.walk(i, top).items():
                spots.setdefault(v, (top, path)) if isinstance(v, str) and hasattr(bpy.types, v) else None
    noticed, missed, fixed = 0, [], []
    for typ, (top, path) in spots.items():
        _open_off()
        for ident in [p.identifier for p in eval(path).bl_rna.properties if p.identifier not in W.SKIP]:
            try:
                st, i = eval(path), eval(top)
                prop = st.bl_rna.properties[ident]
                if prop.is_readonly or prop.type == "COLLECTION":
                    continue
                before, old = W.walk(i, top), W.value(getattr(st, ident)) if prop.type != "POINTER" else None
                setattr(st, ident, _other_value(st, prop))
                name = eval(top) if ident != "name" else i          # a renamed datablock has another path
                changed = prop.type == "POINTER" or W.value(getattr(st, ident)) != old
                after = W.walk(name, top)
            except (TypeError, AttributeError, ValueError, RuntimeError, KeyError, IndexError, StopIteration,
                    ReferenceError) as e:
                fixed.append(f"{typ}.{ident} ({type(e).__name__})")
                _open_off()
                continue
            if any(p.startswith(f"{path}.{ident}") for p, _, _ in W.diff(before, after)):
                noticed += 1
            elif changed and prop.type != "POINTER":
                missed.append(f"{typ}.{ident}")
            else:
                fixed.append(f"{typ}.{ident} (stayed as it was)")
    print(f"{len(spots)} types, {noticed} fields broken and noticed, {len(fixed)} could not be changed")
    print("could not be changed:", ", ".join(fixed)[:6000])
    assert not missed, f"changed, and the compare did not see it: {missed}"
    assert noticed > 500, noticed


BREAKS = {     # what is not one property of one struct; M is a mesh object with polygons
    "custom property": "M['z'] = 1",
    "custom property, order": "M['p'] = 1; M['q'] = 1; check(); v = M['p']; del M['p']; M['p'] = v",
    "custom property of a struct": "M.modifiers.new('a', 'BEVEL'); M.vertex_groups.new(name='n'); check(); M.pose or C.scene.render.image_settings; C.view_layer['z'] = 1",
    "one vertex": "M.data.vertices[0].co.x += 1e-6",
    "one attribute value": "M.data.attributes.new('at', 'FLOAT', 'POINT'); check(); M.data.attributes['at'].data[0].value = 1e-6",
    "a weight": "M.vertex_groups.new(name='G').add([0], .5, 'REPLACE'); check(); M.vertex_groups['G'].add([0], .6, 'REPLACE')",
    "order of modifiers": "M.modifiers.new('a', 'BEVEL'); M.modifiers.new('b', 'BEVEL'); check(); M.modifiers.move(len(M.modifiers) - 1, 0)",
    "a new datablock": "D.meshes.new('extra')",
    "a datablock gone": "D.texts.remove(D.texts['Notes'])",
    "a name": "M.name = 'other'",
    "in a collection": "c = D.collections.new('cc'); check(); c.objects.link(M)",
    "a collection in the scene": "c = D.collections.new('cc'); check(); C.scene.collection.children.link(c)",
    "excluded in the view layer": "C.scene.collection.children.link(D.collections.new('cc')); check(); C.view_layer.layer_collection.children['cc'].exclude = True",
    "a driver": "M.driver_add('location', 0).driver.expression = '1'; check(); M.animation_data.drivers[-1].driver.expression = '2'",
    "a key": "M.keyframe_insert('location', frame=3); check(); M.keyframe_insert('location', frame=4)",
    "a node link": "w = D.worlds.new('w'); w.use_nodes = True; w.node_tree.nodes.clear(); a = w.node_tree.nodes.new('ShaderNodeBackground'); b = w.node_tree.nodes.new('ShaderNodeOutputWorld'); check(); w.node_tree.links.new(a.outputs[0], b.inputs[0])",
    "a shape key point": "M.shape_key_add(name='k'); check(); M.data.shape_keys.key_blocks[-1].data[0].co.x += 1",
    "selected": "M.select_set(not M.select_get())",
    "hidden": "M.hide_set(True)",
    "the active object": "C.view_layer.objects.active = next(o for o in C.view_layer.objects if o != C.view_layer.objects.active)",
    "the mode": "C.view_layer.objects.active = M; check(); bpy.ops.object.mode_set(mode='SCULPT')",
    "Multires": "m = M.modifiers.new('mr', 'MULTIRES'); C.view_layer.objects.active = M; check(); bpy.ops.object.multires_subdivide(modifier='mr')",
}


def test_every_kind_of_change_is_noticed():
    H.fresh(register=False)
    missed = []
    for name, code in BREAKS.items():
        _open_off()
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.mesh.primitive_cube_add()
        seen = {}

        def check():
            seen.clear()
            seen.update(W.state(), **W.everything(), **W.evaluated())
        check()
        exec(code, {"bpy": bpy, "C": bpy.context, "D": bpy.data, "M": bpy.context.object, "check": check})
        if not W.diff(seen, dict(W.state(), **W.everything(), **W.evaluated())):
            missed.append(name)
    print(f"{len(BREAKS)} kinds of change, missed {missed}")
    assert not missed, missed


if __name__ == "__main__":
    if JOB:
        JOB = json.loads(JOB)
        try:
            result = {"session": _session, "read": _read}[JOB["do"]](JOB)
            with open(os.path.join(JOB["dir"], JOB["do"] + ".pickle"), "wb") as f:
                pickle.dump(result, f)
        except Exception:
            import traceback
            traceback.print_exc()
            R.finish(1)
        R.finish(0)
    R.on_finish.append(lambda: shutil.rmtree(TMP, ignore_errors=True))
    R.run(test_on_or_off_gives_the_same_work)
    R.run(test_every_field_that_changes_is_noticed)
    R.run(test_every_kind_of_change_is_noticed)
    R.finish()
