"""A recorded step is never changed afterwards: what is on screen and a step share the same records (core.history.known,
runtime.turned), so nothing may write into one of them. Slider moves, undos and new steps in a random order."""
import contextlib, hashlib, os, random, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl
from hindsight.bl.adapters import keyed
from tests import test_bl_keyed_number as K

C, D = bpy.context, bpy.data


def plain(v):
    """The content of a step's part, the types too (1 is not True), a list like a tuple: packing makes one of the other."""
    if isinstance(v, dict):
        return "{%s}" % ",".join(sorted(f"{plain(k)}:{plain(x)}" for k, x in v.items()))
    if isinstance(v, (list, tuple)):
        return "[%s]" % ",".join(map(plain, v))
    if isinstance(v, np.ndarray):
        return f"{v.dtype.str}{v.shape}{hashlib.md5(np.ascontiguousarray(v).tobytes()).hexdigest()}"
    names = [n for c in type(v).__mro__ for n in getattr(c, "__slots__", ())] + list(getattr(v, "__dict__", ()))
    if names and type(v).__module__.startswith("hindsight"):
        return type(v).__name__ + plain({n: getattr(v, n, None) for n in names if n[0] != "_"})
    return repr(v)


def contents():
    return {(h.uid, e.seq): hashlib.md5(plain(h.step(i).records).encode()).hexdigest()
            for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}


def scene_of(own):
    def more():
        D.materials.new("Red").use_nodes = True
        C.object.data.materials.append(D.materials["Red"])
        C.object.modifiers.new("Bevel", "BEVEL")
        C.object["mine"] = {"a": [1, 2], "b": 0.5}
        sc = C.scene
        sc.world = D.worlds.new("Sky")
        sc.collection.objects.link(D.objects.new("Lamp", D.lights.new("Lamp", "POINT")))
        sc.collection.objects.link(D.objects.new("Cam", D.cameras.new("Cam")))
        D.objects["Cam"].driver_add("location", 0).driver.expression = "frame * 0.1"
    K.start(own, more=more)


def acts(rng):
    """(name, what a person does)"""
    n, red = round(rng.uniform(0.05, 0.95), 3), D.materials["Red"].node_tree
    shader = next(x for x in red.nodes if x.bl_idname == "ShaderNodeBsdfPrincipled")
    box, lamp, cam = (D.objects.get(x) for x in ("Box", "Lamp", "Cam"))

    def prop():
        box["mine"] = {"a": [1, rng.randrange(99)], "b": n}
        box.update_tag()        # (a property set by a script alone is only seen later: its step would come when the slider moves)

    def node():
        extra = [x for x in red.nodes if x.bl_idname == "ShaderNodeMath"]
        red.nodes.remove(extra[0]) if len(extra) > 2 else red.nodes.new("ShaderNodeMath")

    return [("Value", lambda: setattr(K.out(), "default_value", n)),
            ("Metallic", lambda: setattr(shader.inputs["Metallic"], "default_value", n)),
            ("Node", node), ("Property", prop),
            ("Move", lambda: setattr(box.location, "y", n)),
            ("Bevel", lambda: setattr(box.modifiers["Bevel"], "width", n)),
            ("Vertex", lambda: setattr(box.data.vertices[0].co, "x", n)),
            ("Light", lambda: setattr(lamp.data, "energy", n)),
            ("Lens", lambda: setattr(cam.data, "lens", 20 + n)),
            ("Sky", lambda: setattr(C.scene.world, "color", (n, 0, 0))),
            ("Frames", lambda: setattr(C.scene, "frame_end", rng.randrange(100, 300)))]


def test_no_act_changes_a_recorded_step(count=150):
    push = datarec.push_undo
    for own in (False, True):
        rng, did = random.Random(7 + own), {}
        scene_of(own)
        datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))
        try:
            bpy.ops.ed.undo_push(message="start")
            before = contents()
            for i in range(count):
                what = rng.choice(("slider", "slider", "slider", "new", "new", "new", "frame", "undo"))
                if what == "slider":
                    K.go(rng.choice((None, None, 0, -1, -2, rng.randrange(1, 40))))
                    K.done()
                elif what == "frame":
                    C.scene.frame_set(rng.randrange(1, 21))
                    K.done()
                elif what == "undo":
                    with contextlib.suppress(RuntimeError):     # (nothing left to undo)
                        bpy.ops.ed.undo()
                    K.done()
                else:
                    what, act = rng.choice(acts(rng))
                    act()
                    K.done(what)
                    bpy.ops.ed.undo_push(message=what)
                now = contents()
                bad = [k for k in before.keys() & now.keys() if before[k] != now[k]]
                assert not bad, (own, i, what, bad)
                if what == "slider":
                    # (Blender's undo is an act of the person: what it showed becomes its step when the slider moves next)
                    # (and with global history the others stay as they are on screen in the same place: a Back entry of ITS place)
                    entries = [(h.uid, e) for h in runtime.reg().histories.values() for e in h.entries]
                    first = {e.seq for _, e in entries if e.meta.get("label") == "Undo in Blender"}
                    undone = {(u, e.seq) for u, e in entries if e.seq in first
                              or e.meta.get("label") == runtime.BACK_LABEL and (e.meta.get("extra") or {}).get("op") in first}
                    # (undone with later steps ahead: they stay, and one place "Back to step N" stands right before the undo's own step)
                    backs = [(u, e) for u, e in entries if (u, e.seq) not in before and globaltl.back_number(e) is not None]
                    made = [s for s in first if s not in {k[1] for k in before}]
                    if made and backs:
                        assert len({globaltl._group_key(e) for _, e in backs}) == 1 and max(e.seq for _, e in backs) + 1 == min(made), (own, i, made, [e.seq for _, e in backs])
                        undone |= {(u, e.seq) for u, e in backs}
                    assert before.keys() <= now.keys() and now.keys() - before.keys() <= undone, (
                        own, i, "lost", before.keys() - now.keys(), "made", [(h.uid[:4], h.cursor, len(h.entries), e.seq, e.meta.get("label"), (e.meta.get("extra") or {}).get("op"))
                        for h in runtime.reg().histories.values() for e in h.entries if (h.uid, e.seq) not in before])
                did[what] = did.get(what, 0) + 1
                did["steps"] = did.get("steps", 0) + len(now.keys() - before.keys())
                before = now
        finally:
            datarec.push_undo = push
        print("RESULT", os.path.dirname(runtime.__file__), "own" if own else "global", "steps at the end", len(before), did)
        assert did["steps"] > count / 6 and did["slider"] > count / 6 and did.get("undo"), did


def test_a_new_file_starts_without_what_was_kept_of_the_last_one():
    """Kept by the registry's address: the next one can stand where the last one stood."""
    K.start(False)
    K.typed(0.7)
    runtime.scrub_info(C)
    runtime.memory_stats()
    assert runtime._GROUPS and runtime._HIST_BYTES
    runtime.set_registry(runtime.Registry())
    assert not runtime._GROUPS and not runtime._HIST_BYTES


def test_a_deleted_owner_leaves_nothing_wrong_behind():
    """What the steps hold of its number stays for its return by the slider: one record for each tree, not one for each act."""
    for own in (False, True):
        K.start(own)
        K.typed(0.7)
        C.scene.frame_set(10)
        K.done()
        sizes = []
        for _ in range(4):
            box = D.objects["Box"]
            bpy.ops.object.select_all(action="DESELECT")
            box.select_set(True)
            C.view_layer.objects.active = box
            bpy.ops.object.delete()
            K.done("Delete")
            K.go(-1)
            K.done()
            before = contents()
            assert "Box" in D.objects
            K.go(None)
            K.done()
            assert before == contents()
            K.go(-1)
            K.done()
            sizes.append((len(keyed._OWN), len(keyed._SEEN)))
        print("RESULT owner back", "own" if own else "global", sizes)
        assert len(set(sizes[1:])) == 1, sizes


if __name__ == "__main__":
    for test in (test_no_act_changes_a_recorded_step,
                 test_a_new_file_starts_without_what_was_kept_of_the_last_one,
                 test_a_deleted_owner_leaves_nothing_wrong_behind):
        H.run(test)
    H.finish()
