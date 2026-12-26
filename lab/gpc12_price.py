"""gpc9_price.py save|jump: child; prints 'ms NAME VALUE what was done' (the last part must be equal in both trees)"""
import hashlib, itertools, json, os, sys, tempfile, time
W = os.environ["GPC_T"]; sys.path.insert(0, W)
import bpy, hindsight
from tests import harness as H, t1_gate_lib as L
sys.path.insert(0, W)
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime
C, D = bpy.context, bpy.data
print("RESULT product", bpy.app.version_string, hindsight.__file__)
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def glen(): return globaltl.global_length(runtime.reg(), runtime._visible_uids())
def labels(): return hashlib.md5(json.dumps(sorted(str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries)).encode()).hexdigest()[:8]
def start(): H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
def act(l, f): f(); tick(); L.tick_like(l); tick()
def mid(ts): return round(sorted(ts)[len(ts) // 2] * 1e3, 3)
if sys.argv[1] == "save":
    for name in ("plain", "converted"):
        start(); act("Add", bpy.ops.mesh.primitive_cube_add if name == "plain" else bpy.ops.curve.primitive_bezier_circle_add); low = glen()
        if name == "converted": act("Convert", lambda: bpy.ops.object.convert(target="MESH"))
        for i in range(5000): C.object.location.x = i + 1.0; L.tick_like("Move %d" % i)
        tick(); f = tempfile.mkdtemp() + "/p.blend"; bpy.ops.wm.save_as_mainfile(filepath=f)
        def saves(what):
            ts = []
            for i in range(21): s = time.perf_counter(); bpy.ops.wm.save_mainfile(); ts.append(time.perf_counter() - s)
            print("RESULT ms", what, mid(ts), glen(), labels())
        saves(name + "_end")
        if name == "converted": runtime.global_goto(C, low); tick(); saves("held_mesh")
else:
    start()
    def many():
        for i in range(1000):
            me = D.meshes.new("M%d" % i); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)]); o = D.objects.new("O%d" % i, me); C.collection.objects.link(o)
            m = o.modifiers.new("Mirror", "MIRROR"); m.mirror_object = D.objects["O0"] if i else None
    act("Many", many); a = glen()
    act("One", lambda: setattr(D.objects["O5"].location, "x", 3.0)); b = glen()
    def every():
        for i in range(1000): D.objects["O%d" % i].location.y = 2.0
    act("All", every); c = glen()
    def aim():
        for i in range(2, 1000): D.objects["O%d" % i].modifiers[0].mirror_object = D.objects["O1"]
    act("Aim", aim); d = glen()
    for name, lo, hi in (("one_moved", a, b),):
        runtime.global_goto(C, hi); tick(); ts = {"click": [], "drag": []}
        for i in range(12):
            for how, end in (("click", True), ("drag", False)):
                for q in (lo, hi):
                    s = time.perf_counter(); runtime.global_goto(C, q, final=end); ts[how].append(time.perf_counter() - s)
            runtime.global_goto(C, hi); tick()
        for how, v in ts.items(): print("RESULT ms", name + "_" + how, mid(v), lo, hi, glen(), labels())
print("RESULT ENDED"); sys.stdout.flush(); os._exit(0)
