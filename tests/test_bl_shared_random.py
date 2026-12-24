"""#597: random sessions on one mesh with two or three users. Hindsight never writes a shape the mesh never had: after
every action the mesh is, vertex for vertex, a shape it really had, and with every slider at its end it is the last
one the person made. HS_SEEDS=0-99 runs those seeds (8 without it); HS_PLANT=1 must be found."""
import os, random, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime as rt

C = bpy.context
ACTIONS = ["stroke"] * 4 + ["edit"] * 2 + ["slider"] * 4 + ["ends", "global", "undo", "undo", "redo", "select", "move", "reopen"]


def shape():
    me = bpy.data.objects["A"].data
    a = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", a)
    return a


def hists():
    return [h for h in rt.reg().histories.values() if any(rt.find_object(m) is not None for m in h.members)]


def settle(label):
    rt.check_mode_transition()
    datarec.finish_operation(label)
    bpy.ops.ed.undo_push(message=label)


def pick(name):
    ob = bpy.data.objects[name]
    H.enter(ob, "OBJECT")
    for o in C.view_layer.objects:
        o.select_set(o == ob)
    settle("Select")
    return ob


def session(seed, actions=14):
    r = random.Random(seed)
    H.fresh()
    by_hand = seed % 2 == 0          # #597 by hand: own histories, the copy's Move is a step before its first stroke
    prefs.FORCE["record_scope"] = "EVERYTHING"
    a = H.make_mesh(200, name="A")
    rt.set_global(C, not by_hand and r.random() < 0.5)
    H.enter(a, "SCULPT")
    H.enter(a, "OBJECT")
    datarec.set_file_tracked(not by_hand)
    settle("Start")
    names = ["A", "B", "C"][:r.choice((2, 2, 3))]
    for name in names[1:]:
        pick("A")
        bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={"value": (3, 0, 0)})
        C.active_object.name = name
        settle("Duplicate Linked")
    if by_hand:
        datarec.set_tracked(pick("B"), True)
        bpy.ops.transform.translate(value=(0, 0, 1))
        settle("Move")
    last = shape()
    real, done = {last.tobytes()}, []
    clicks = [("stroke", "B"), ("stroke", "B"), ("start", "B"), ("ends", "B"), ("select", "A"), ("stroke", "A"),
              ("global", "A"), ("start", "A"), ("ends", "A")] if seed % 4 == 0 else []      # the clicks of #597
    for k in range(len(clicks) + actions):
        act = r.choice(ACTIONS)
        who = r.choice([n for n in names if n in bpy.data.objects])     # at 0 with Global history on a copy isn't there
        if k < len(clicks):
            act, who = clicks[k]
        done.append(f"{act} {who}")
        ob = C.active_object
        if act in ("stroke", "edit", "select", "move"):
            ob = pick(who)
        if act == "stroke":
            H.enter(ob, "SCULPT")
            settle("Mode")
            H.fake_stroke(ob, r.randrange(10 ** 6), n=40)
            rt.commit(ob)
            settle("Stroke")
            last = shape()
            H.enter(ob, "OBJECT")
            settle("Mode")
        elif act == "edit":
            H.enter(ob, "EDIT")
            settle("Mode")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.transform.vertex_random(offset=0.1, seed=r.randrange(1000))
            settle("Randomize")
            H.enter(ob, "OBJECT")
            last = shape()
            settle("Mode")
        elif act == "move":
            bpy.ops.transform.translate(value=(0, 0, 1))
            settle("Move")
            last = shape()               # after going back, a new step drops the later ones: this is the end now
        elif act in ("slider", "ends", "start"):
            n = (rt.scrub_info(C) or {"len": 0})["len"]
            pos = {"ends": n, "start": 0}.get(act, r.randint(0, n))
            done[-1] = f"slider {ob.name} to {pos} of {n}"
            (rt.global_goto if rt.use_global(C) else rt.goto)(C, pos)
            settle_quiet()               # by hand the timer runs while the slider stands there
        elif act == "global":
            rt.set_global(C, not rt.use_global(C))
            settle("Global")
        elif act in ("undo", "redo"):
            op = getattr(bpy.ops.ed, act)
            if op.poll():
                op()
                if C.active_object is not None and C.active_object.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                settle_quiet()
                if all(h.cursor == len(h.entries) for h in hists()):
                    last = shape()
        elif act == "reopen":
            path = os.path.join(tempfile.mkdtemp(), "shared.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            C.view_layer.objects.active = bpy.data.objects[who]
        if act in ("stroke", "edit"):
            real.add(last.tobytes())
        if os.environ.get("HS_PLANT") and act == "slider":
            bpy.data.objects["A"].data.attributes["position"].data[3].vector.x += 0.001
        if bpy.data.objects["A"].data.is_editmode:
            continue                     # the mesh is written when Edit Mode ends
        now = shape()
        if now.tobytes() not in real:
            far = float(np.nanmax(np.abs(now)))
            return f"seed {seed}: a shape that never was, farthest coordinate {far:g}, after {done}"
        if act != "undo" and all(h.cursor == len(h.entries) for h in hists()) and now.tobytes() != last.tobytes():
            return f"seed {seed}: not the last shape at the end, after {done}"
    return None


def settle_quiet():
    rt.check_mode_transition()
    datarec.finish_operation("Undo")


def test_random_sessions_on_a_shared_mesh():
    lo, _, hi = os.environ.get("HS_SEEDS", "0-7").partition("-")
    wrong, never, end, broke = [], 0, 0, 0
    seeds = range(int(lo), int(hi or lo) + 1)
    for seed in seeds:
        try:
            w = session(seed)
        except Exception as e:
            broke += 1
            w = f"seed {seed}: {type(e).__name__}: {str(e)[:160]}"
        if w:
            wrong.append(w)
            never += "never was" in w
            end += "not the last" in w
    print(f"SEEDS {len(wrong)} of {len(seeds)} wrong: never was {never}, not the last {end}, stopped {broke}, "
          f"plant {os.environ.get('HS_PLANT', 0)}, blender {bpy.app.version_string}")
    assert not wrong, "\n".join(x[:700] for x in wrong[:3])


if __name__ == "__main__":
    H.run(test_random_sessions_on_a_shared_mesh)
    H.finish()
