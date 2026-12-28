"""A change made after going back replaces nothing: 1 2 3, back to 1, a stroke: 1 2 3 [Back to step 1] 4. With Blender's real
undo and redo: the screen is what Blender shows, the slider stands at a place that shows the same, every place stays what it was.

Run: blender -b --factory-startup --python tests/test_bl_back_place.py (or tests/run_tests.py).
"""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, meshio, runtime
from hindsight.core import globaltl

C = bpy.context
datarec.PUSH_IN_BACKGROUND[0] = True
datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))


def tick():
    runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()


def scene():
    C.view_layer.update()
    return tuple((o.name, tuple(round(v, 3) for v in (*o.location, *o.scale)), tuple(round(c, 3) for v in o.data.vertices for c in v.co))
                 for o in sorted(bpy.data.objects, key=lambda o: o.name) if o.type == "MESH")


def steps():
    return {e.seq: (e.meta.get("label"), e.kind, repr(e.meta.get("extra"))) for h in runtime.reg().all() for e in h.entries}


def info():
    i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
    return i["pos"], i["len"]


class Play:
    def __init__(self, glob):
        L.fresh_scene(); C.scene.hindsight.use_global = glob
        self.names = ("KB", "KA")
        for n in self.names:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(3 * (n == "KA"), 0, 0)); C.object.name = n
        L.track_all(); bpy.ops.ed.undo_push(message="start"); tick()
        self.base, self.want, self.bad = info()[0], {info()[0]: scene()}, []
        self.stack, self.at = [scene()], 0          # Blender's undo stack, as it is seen

    def pushed(self):
        self.stack[self.at + 1:] = [scene()]; self.at += 1

    def act(self, kind, i, name="KA"):
        o = bpy.data.objects[name]
        if kind == "stroke":
            for v in list(o.data.vertices)[i * 3:i * 3 + 3]: v.co.y += 1 + i
            o.data.update(); o.update_tag()
        elif kind == "move": o.location.x += 1 + i
        else: o.scale.x = 2 + i
        C.view_layer.update(); bpy.ops.ed.undo_push(message=kind); L.tick_like(kind); tick()
        self.pushed()
        self.want[info()[0]] = scene()

    def undo(self, d=-1):
        (bpy.ops.ed.undo if d < 0 else bpy.ops.ed.redo)()
        C.view_layer.objects.active = bpy.data.objects["KA"]; tick()
        self.at += d
        self.look(f"{'undo' if d < 0 else 'redo'} to {self.at}", self.stack[self.at])

    def look(self, tag, screen=None):
        s, (p, n) = scene(), info()
        if screen is not None and s != screen: self.bad.append(tag + ": the screen is not Blender's")
        if self.want.get(p) != s: self.bad.append(f"{tag}: the slider is at {p} of {n}, the screen at {[k for k in self.want if self.want[k] == s]}")

    def goto(self, p):
        runtime.goto(C, p, final=True); tick()

    def walk(self):
        n, was = info()[1], steps()
        for p in [*range(self.base, n + 1), *range(n, self.base - 1, -1), n]:
            self.goto(p); self.look(f"goto {p}")
        if steps() != was: self.bad.append("the walk changed the steps")


def play(kind, how, glob):
    p = Play(glob)
    p.act(kind, 0); p.act(kind, 1, "KB" if glob else "KA"); p.act(kind, 2)
    one, was = p.base + 1, steps()
    if how == "undo":
        p.undo(); p.undo()
    else:
        p.goto(one); p.pushed()       # (the jump is on Blender's undo)
    p.look("back")
    if steps() != was: p.bad.append("a look back wrote something")
    p.act(kind, 3)
    p.want[info()[0] - 1] = p.want[one]
    if info() != (p.base + 5, p.base + 5): p.bad.append(f"slider {info()} after the change, not at {p.base + 5}")
    if [e for e in was if steps().get(e) != was[e]]: p.bad.append("an older step went or changed")
    if [x[0] for e, x in steps().items() if e not in was].count(f"Back to step {one}") != (2 if glob else 1): p.bad.append(f"new steps {[x[0] for e, x in steps().items() if e not in was]}")
    p.undo(); back = info()[0]
    if back != p.base + 4: p.bad.append(f"the first undo is at {back}")
    p.undo(); p.undo() if p.at else None
    p.undo(1); p.undo(1) if p.at < len(p.stack) - 1 else None; p.undo(1) if p.at < len(p.stack) - 1 else None
    now = steps()
    p.act(kind, 4); p.act(kind, 5)
    if [e for e in now if steps().get(e) != now[e]]: p.bad.append("going on lost or changed a step")
    if info() != (p.base + 7, p.base + 7): p.bad.append(f"slider {info()} after two more")
    p.walk()
    print("ROW", "PASS" if not p.bad else "FAIL", kind, "back by", how, "Global" if glob else "own history", "; ".join(p.bad[:4]))
    return p.bad


def test_a_change_while_back_gets_a_back_place_before_it():
    bad = [(kind, how, glob) for kind in ("stroke", "move", "value") for how in ("undo", "slider") for glob in (False, True) if play(kind, how, glob)]
    assert not bad, bad


def sculpted(glob, cancel=False):
    """1 2 3, back to 1, 4; at the Back once more, 5. cancel: 3 takes 2 away again. What each place shows."""
    H.fresh(); C.scene.hindsight.use_global = glob
    ob = H.make_mesh(400, name="A"); H.enter(ob, "SCULPT")
    shown = [H.snapshot(ob)]

    def stroke(seed):
        if cancel and seed == 3: meshio.write_changes(ob.data, shown[1], ["position|POINT|FLOAT_VECTOR"])
        else: H.fake_stroke(ob, seed, n=60)
        assert runtime.commit(ob) is not None
        shown.append(H.snapshot(ob))
    for s in (1, 2, 3): stroke(s)
    runtime.goto(C, 1, final=True); tick()
    shown.append(shown[1]); stroke(4)
    return ob, shown, stroke


def places(shown, tag):
    was, h = steps(), runtime.history_of(C.object)
    for p in [*range(len(shown)), *range(len(shown) - 1, -1, -1), len(shown) - 1]:
        runtime.goto(C, p, final=True); tick()
        H.assert_same(H.snapshot(C.object), shown[p], f"{tag}: place {p}")
    assert steps() == was and len(h.entries) == len(shown) - 1, (tag, "the slider made or changed a step")


def test_step_back_a_change_at_a_back_and_an_empty_back():
    for glob in (False, True):
        for cancel in (False, True):
            ob, shown, stroke = sculpted(glob, cancel)
            tag, came = (glob, cancel), [info()[0]]
            for op in ("back", "back", "forward", "forward", "back"):
                assert getattr(bpy.ops.hindsight, "step_" + op)() == {"FINISHED"}, (tag, op, came)
                tick(); came.append(info()[0])
                H.assert_same(H.snapshot(ob), shown[came[-1]], f"{tag} step_{op} {came}")
            assert came == [5, 4, 0, 1, 5, 4], (tag, came)
            shown.append(shown[1]); stroke(5)          # at the Back: the next one is a Back to the same step
            h = runtime.history_of(ob)
            assert [e.meta["label"] for e in h.entries if globaltl.back_number(e) is not None] == ["Back to step 1"] * 2, (tag, h.entries)
            assert globaltl.back_number(h.entries[3]) == globaltl.back_number(h.entries[5]) == h.entries[0].seq, tag
            places(shown, tag)


def test_a_back_is_the_same_after_a_reopen():
    for glob in (False, True):
        ob, shown, _ = sculpted(glob)
        was, f = steps(), os.path.join(tempfile.mkdtemp(), "back.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); tick()
        assert steps() == was, (glob, was, steps())
        places(shown, f"reopened, global {glob}")
        ob = C.object
        for op, at in (("back", 4), ("back", 0), ("forward", 1), ("forward", 5), ("back", 4)):
            getattr(bpy.ops.hindsight, "step_" + op)(); tick()
            assert info()[0] == at, (glob, op, at, info())
        if ob.mode != "SCULPT": H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 6, n=60); assert runtime.commit(ob) is not None
        shown += [shown[1], H.snapshot(ob)]
        places(shown, f"reopened and gone on, global {glob}")


H.run(test_a_change_while_back_gets_a_back_place_before_it)
H.run(test_step_back_a_change_at_a_back_and_an_empty_back)
H.run(test_a_back_is_the_same_after_a_reopen)
H.finish()
