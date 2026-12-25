"""#491: Join, Separate, Apply Modifier and Convert with steps ahead of the slider cut none of them: the object as the slider
showed it is one step after them, then the action. Every place shows what it showed."""
import hashlib
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import joinsep, runtime
from tests import t1_gate_lib as L

C, O = bpy.context, bpy.ops


def pick(ob, *more):
    O.object.select_all(action="DESELECT")
    for o in (ob, *more):
        o.select_set(True)
    C.view_layer.objects.active = ob


def look():
    """Every mesh object: its place and a checksum of its shape"""
    C.view_layer.update()
    return {o.name: (tuple(round(v, 4) for v in o.matrix_world.translation), hashlib.sha1(
        b"".join(a.tobytes() for k, a in sorted(runtime.read_mesh_snapshot(o).arrays.items()) if k.startswith("position"))
    ).hexdigest()) for o in C.scene.objects if o.type == "MESH"}


def seqs():
    return {e.seq for h in runtime.reg().histories.values() for e in h.entries}


def act(kind, a, b):
    pick(a, *([b] if kind.startswith("join") or kind == "own join" else []))
    if kind == "own join":
        assert joinsep.join_with_history(C)
        return
    if kind.startswith("join"):
        O.object.join()
        return L.tick_like("Join")
    if kind == "convert":
        O.object.convert(target="MESH")
        return L.tick_like("Convert To")
    if kind == "boolean":
        O.object.modifier_apply(modifier="Cut")
        return L.tick_like("Apply Modifier")
    O.object.mode_set(mode="EDIT")
    if kind == "separate":
        O.mesh.select_all(action="DESELECT")
        O.object.mode_set(mode="OBJECT")
        for v in list(a.data.vertices)[:40]:
            v.select = True
        O.object.mode_set(mode="EDIT")
    O.mesh.separate(type="LOOSE" if kind == "loose" else "SELECTED")
    O.object.mode_set(mode="OBJECT")
    L.tick_like("Separate")


def run(kind, everywhere, ahead):
    H.fresh()
    runtime.set_global(C, everywhere)
    O.mesh.primitive_cube_add(location=(3, 0, 0))
    b = C.object
    b.name = "B"
    O.mesh.primitive_uv_sphere_add()
    a = C.object
    a.name = "A"
    if kind == "loose":
        O.mesh.primitive_cube_add(location=(0, 5, 0))
        pick(a, C.object)
        O.object.join()
    if kind in ("boolean", "convert"):
        m = a.modifiers.new("Cut", "BOOLEAN")
        m.object, m.solver = b, "EXACT"
    L.track_all()
    L.tick_like("baseline")
    for k in range(6):
        for ob in [o for o in (a, b) if o.name in ahead]:
            pick(ob)
            if k % 2:
                ob.data.vertices[0].co.z += 0.5
                ob.data.update()
                L.tick_like("Smooth Vertices")
            else:
                O.transform.translate(value=(0, 0, 1))
                L.tick_like("Move")
    go = lambda p: (runtime.global_goto if everywhere else runtime.goto)(C, p)      # noqa: E731
    end = 6 * len(ahead) if everywhere else 6
    looks = {}
    for ob in ([a] if everywhere else [o for o in (a, b) if o.name in ahead]):
        pick(ob)
        for p in range(end, -1, -1):
            go(p)
            L.tick_like("Select")
            looks[ob.name, p] = look() if everywhere else look()[ob.name]
        go(2)
        L.tick_like("Select")
    was = seqs()
    act(kind, a, b)
    now = look()
    lost = was - seqs()
    assert not lost, f"{len(lost)} of {len(was)} steps gone"
    kept = seqs()
    pick(a)
    for p in range(end + 1) if "A" in ahead else ():
        go(p)
        L.tick_like("Select")
        seen = look() if everywhere else look()["A"]
        assert seen == looks["A", p], f"slider to {p}: not what it showed"
    go(10 ** 6)
    L.tick_like("Select")
    assert look()["A"] == now["A"] and (not everywhere or look() == now), "the end isn't what the action left"
    assert seqs() == kept, "the slider made or cut a step"
    path = os.path.join(tempfile.mkdtemp(), "j.blend")
    O.wm.save_as_mainfile(filepath=path)
    O.wm.open_mainfile(filepath=path)
    assert kept <= seqs(), f"{len(kept - seqs())} steps gone after opening the file"
    return len(was), len(kept)


def test_steps_ahead_of_an_action_stay():
    bad, rows = [], 0
    for g in (False, True):
        for kind, ahead in (("join", "A"), ("join", "B"), ("join", "AB"), ("own join", "A"), ("own join", "B"), ("own join", "AB"),
                            ("separate", "A"), ("loose", "A"), ("boolean", "A"), ("convert", "A")):
            rows += 1
            try:
                run(kind, g, ahead)
            except Exception as e:
                bad.append(f"{'global' if g else 'own'} {kind} {ahead}: {type(e).__name__} {e}"[:170])
    print(f"RESULT rows {rows - len(bad)} of {rows}")
    assert not bad, " | ".join(bad)


if __name__ == "__main__":
    try:
        test_steps_ahead_of_an_action_stay()
    except AssertionError as e:
        print("RESULT", str(e).replace(" | ", "\nRESULT "))
