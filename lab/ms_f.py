# ms_f.py ours|main CASE... : a keyed number (or a broken driver) of each kind, a change made while the slider is back, other frames, the slider
import os, subprocess, sys, tempfile
if sys.argv[1] != "in":
    t, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if sys.argv[1] == "ours" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
    e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    for case in sys.argv[2:]:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", case], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=600)
        L = [l for l in r.stdout.splitlines() if l.startswith("ML")]
        print("ML ==", sys.argv[1], case, "|", "\n".join(x[:200] for x in L[:4]) or "NOTHING " + (r.stdout + r.stderr)[-300:].replace("\n", " / "), flush=True)
    sys.exit(0)
sys.path.insert(0, os.getcwd())
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
from hindsight.bl.adapters.drivers import _fcurves
C, D, case = bpy.context, bpy.data, sys.argv[2]


def done(label=None):
    C.view_layer.update(); runtime._tick_once(); datarec.tick()
    if label: datarec.finish_operation(label)
    C.view_layer.update()


H.fresh(); bpy.ops.mesh.primitive_cube_add(); box = C.object; box.name = "Box"
m = D.materials.new("Paint"); m.use_nodes = True; box.data.materials.append(m); nt = m.node_tree
VAL, KEEP = 'nodes["%s"].outputs[0].default_value', None
if case == "rgb": n = nt.nodes.new("ShaderNodeRGB"); own, path = nt, VAL % n.name
if case == "value": n = nt.nodes.new("ShaderNodeValue"); own, path = nt, VAL % n.name
if case == "world":
    w = C.scene.world or D.worlds.new("W"); C.scene.world = w; w.use_nodes = True; nt = w.node_tree
    n = nt.nodes.new("ShaderNodeValue"); own, path = nt, VAL % n.name
if case == "group":
    g = D.node_groups.new("G", "ShaderNodeTree"); n = g.nodes.new("ShaderNodeValue"); own, path = g, VAL % n.name
    nt.nodes.new("ShaderNodeGroup").node_tree = g; nt = g
if case in ("light", "lightnode"):
    la = D.lights.new("Lamp", "POINT"); C.collection.objects.link(D.objects.new("Lamp", la)); own, path = la, "energy"
    if case == "lightnode": la.use_nodes = True; nt = la.node_tree; n = nt.nodes.new("ShaderNodeValue"); own, path = nt, VAL % n.name
if case in ("place", "driver", "driverkeyed"): own, path = box, "location"
holder = own.path_resolve(path.rsplit(".", 1)[0]) if path.startswith("nodes") else own
prop = path.rsplit(".", 1)[-1]
many = hasattr(getattr(holder, prop), "__len__")
if case != "driver":
    for f, v in ((1, 0.0), (20, 1.0)):
        setattr(holder, prop, (v,) * len(getattr(holder, prop)) if many else v); own.keyframe_insert(path, frame=f)
if case.startswith("driver"):
    c = box.driver_add("scale", 2); c.driver.expression = "0.5 + frame / 100"
prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True
datarec.set_file_tracked(True); C.scene.frame_set(1); done("Start"); done("Start")


def steps(): return {(h.uid, h.step(i).seq) for h in runtime.reg().histories.values() for i in range(len(h.entries))}


bad, was = [], None


def look(tag, broken=[False]):
    global was
    now = steps()
    if was is not None and now != was: bad.append((tag, "steps made", len(now - was), "cut", len(was - now)))
    was = now
    if case != "driver":
        a = own.animation_data
        for c in _fcurves(a.action, getattr(a, "action_slot", None)):
            h = own.path_resolve(path.rsplit(".", 1)[0]) if path.startswith("nodes") else own
            v = getattr(h, prop); v = v[c.array_index] if many else v
            if c.data_path == path and abs(v - c.evaluate(C.scene.frame_current)) > 1e-4: bad.append((tag, "shows %.3f, curve %.3f" % (v, c.evaluate(C.scene.frame_current))))
    if case.startswith("driver"):
        d, z = box.animation_data.drivers[0], box.scale[2]
        want = 0.5 + C.scene.frame_current / 100
        if not d.driver.is_valid or BROKEN[0]: i = runtime.scrub_info(C); note.append((tag, i["pos"], i["len"], d.driver.expression[:7], round(z, 3)))
        elif abs(z - want) > 1e-4: bad.append((tag, "driven %.3f, wants %.3f" % (z, want)))


BROKEN, note = [False], []


def move(axis=0):
    global was
    other.location[axis] += 0.3; done("Move"); was = None if was is None else steps()


bpy.ops.mesh.primitive_uv_sphere_add(segments=6, ring_count=4); other = C.object; other.name = "Other"; done("Add"); C.view_layer.objects.active = box
C.scene.frame_set(2); done(); nt.nodes.new("ShaderNodeMath"); done("Node"); move(1); move(1)
if case.startswith("driver"): box.animation_data.drivers[0].driver.expression = "nothing_of_this_name + 1"; done("Expression"); BROKEN[0] = True; move(1)
look("made")


def go(at):
    n = runtime.scrub_info(C)["len"]; runtime.goto(C, n if at is None else max(0, n + at) if at < 0 else at, final=True)


go(-1); done(); look("back one"); move(0); look("changed there")
for f, at in ((16, None), (8, None), (8, -1), (12, 1), (12, None), (5, -3), (18, None)):
    C.scene.frame_set(f); done(); go(at); look((f, at, "at once")); done(); look((f, at, "later"))
print("ML", "RIGHT" if not bad else "WRONG %d" % len(bad), bad[:4], "NOTE" if note else "", note[:1], [x for x in note if x[0][0] == 5])
sys.stdout.flush(); os._exit(0)
