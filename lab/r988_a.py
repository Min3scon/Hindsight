"""r988_a.py: own attacks on PR 988; one RESULT line per place, the same lines in both trees = no difference"""
import os, sys, tempfile
import bpy, hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, bar, look, seeded
from hindsight.bl import datarec, prefs, runtime
D, O, C = bpy.data, bpy.ops, bpy.context
FILE = os.path.join(tempfile.mkdtemp(prefix="hs_r988_"), "a.blend")
def say(*a): print("RESULT", *a, flush=True)
def steps(): return {(h.uid, e.seq): e.meta["label"] for h in runtime.reg().histories.values() for e in h.entries}
def total(): return len(runtime._groups(runtime._visible_uids()))
def maps(n="O"):
    m = D.objects[n].data.copy()
    try: return " ".join(u.name + "*" * u.active + "r" * u.active_render for u in m.uv_layers) + "/%d" % len(m.vertices)
    finally: D.meshes.remove(m)
def pick(n): C.view_layer.objects.active = D.objects[n]
def mode(f, n="O"):
    def g(): pick(n); O.object.mode_set(mode="EDIT"); f(); O.object.mode_set(mode="OBJECT")
    g.__name__ = getattr(f, "__name__", "f"); return g
def cube(): O.mesh.primitive_cube_add()
def add(): O.mesh.uv_texture_add()
def move(n="O"): D.objects[n].location.x += 1
def tri(name, *uvs):
    m = D.meshes.new(name); m.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    for u in uvs: m.uv_layers.new(name=u)
    return m
def start(m, p=None):
    H.fresh(); seeded(0); prefs.FORCE["record_scope"] = "EVERYTHING"
    for n, d in (("O", m), ("P", p)): C.scene.collection.objects.link(D.objects.new(n, d))
    pick("O"); L.track_all(); datarec.finish_operation("start"); C.scene.hindsight.use_global = True; look()
def old(f):
    real = datarec.take_uvmaps; datarec.take_uvmaps = lambda *a: None
    try: act(f)
    finally: datarec.take_uvmaps = real
def reopen(): O.wm.save_as_mainfile(filepath=FILE); O.wm.open_mainfile(filepath=FILE); look()
def diff(a): b = steps(); return "lost", sorted(v for k, v in a.items() if k not in b), "made", sorted(v for k, v in b.items() if k not in a)
def walk(tag, order=None):
    a, n = steps(), total()
    for k in order or (*range(n, -1, -1), n, 0, n // 2, n, *range(n + 1)):
        runtime.goto(C, k); look(); say(tag, k, maps(), D.objects["O"].data.name, *diff(a))
# 1 the object changes mesh, the meshes have other UV maps; jumps over the change and mesh steps in one go
def relink():
    for o in (False, True):
        for back in (False, True):
            start(tri("A", "a"), tri("B", "b", "c"))
            do = old if o else act
            do(mode(cube)); act(lambda: setattr(D.objects["O"], "data", D.meshes["B"])); do(mode(cube)); do(mode(add))
            if back: act(lambda: setattr(D.objects["O"], "data", D.meshes["A"])); do(mode(cube))
            act(move); reopen(); walk(("relink", o, back))
# 2 a change of the UV maps nobody recorded yet when the slider moves: by hand, and by an add-on during the bar's drag
def swallowed():
    def new(): D.objects["O"].data.uv_layers.new(name="N")
    def ren(): D.objects["O"].data.uv_layers[0].name = "R"
    def rem(): u = D.objects["O"].data.uv_layers; u.remove(u[0])
    for shared in (False, True):
        for f in (new, ren, rem):
            for drag in (False, True):
                m = tri("A", "a", "b"); start(m, m if shared else None)
                for i in range(3): act(move)
                act(mode(cube)); act(move); act(move)
                a, n = steps(), total()
                def hit(): f(); D.objects["O"].data.update_tag(); C.view_layer.update()
                if drag: bar([n, n - 1, n - 2, n - 1, n - 2], between=hit)
                else: hit(); runtime.goto(C, n - 2); look()
                tag = ("swallowed", f.__name__, "shared" if shared else "alone", "drag" if drag else "goto")
                say(tag, "now", maps(), *diff(a)); walk(tag)
# 3 eight maps beside attributes that aren't UV maps, old and new files
def many():
    for o in (False, True):
        m = tri("A"); start(m); do = old if o else act; do(mode(cube))
        for i in range(7): do(mode(add) if i % 2 else add)
        def others():
            me = D.objects["O"].data
            me.attributes.new("i", "INT", "POINT"); me.attributes.new("v", "FLOAT_VECTOR", "CORNER"); me.color_attributes.new("c", "BYTE_COLOR", "CORNER"); me.attributes.new("f2", "FLOAT2", "POINT")
        act(others); act(lambda: D.objects["O"].vertex_groups.new(name="g")); act(move); reopen(); walk(("many", o))
# 4 Dyntopo and Multires, the slider moves in Sculpt Mode and out of it
def sculpt():
    for rec in (False, True):
        for o in (False, True):
            prefs.FORCE["record_dyntopo"] = rec; start(tri("A")); prefs.FORCE["record_dyntopo"] = rec
            do = old if o else act; do(mode(cube)); act(move); act(move)
            def on(): pick("O"); O.object.mode_set(mode="SCULPT"); O.sculpt.dynamic_topology_toggle()
            act(on); say("sculpt", rec, o, "dyntopo", runtime.dyntopo_active(D.objects["O"])); n = total()
            walk(("dyntopo", rec, o), [n - 1, n - 2, n - 3, n - 4, 0, n]); act(lambda: O.object.mode_set(mode="OBJECT")); walk(("dyntopo out", rec, o))
    prefs.FORCE.pop("record_dyntopo", None)
    start(tri("A")); old(mode(cube))
    def mr(): pick("O"); D.objects["O"].modifiers.new("M", "MULTIRES"); O.object.multires_subdivide(modifier="M")
    act(mr); act(move); reopen(); walk("multires")
# 5 a jump that fails half way, at each write in turn; then the walk
def fails():
    for o in (False, True):
        for at in range(4):
            start(tri("A")); do = old if o else act; do(mode(cube)); do(mode(add)); act(move); do(mode(cube)); reopen()
            real, left, a, n = runtime._write_state, [at], steps(), total()
            def bad(*x, **y):
                left[0] -= 1
                if left[0] == -1: raise RuntimeError("r988")
                return real(*x, **y)
            runtime._write_state = bad
            try: runtime.goto(C, 0)
            except Exception as e: say("fails", o, at, "raised", type(e).__name__)
            finally: runtime._write_state = real
            look(); say("fails", o, at, "after", maps(), *diff(a)); walk(("fails", o, at))
# open point b: which map is active on the way back after an add at the place between the old steps, or after a new file's
def flags():
    for o in (False, True):
        for stand in (1, 2, 3):
            start(tri("A")); do = old if o else act; do(mode(cube)); do(mode(add)); act(move); reopen(); runtime.goto(C, stand); look()
            a = steps(); act(mode(add)); say("flags", o, stand, "now", maps(), *diff(a)); n = total(); walk(("flags", o, stand), [n - 1, n, n - 1, n])
if __name__ == "__main__":
    say("product", os.path.dirname(hindsight.__file__), bpy.app.version_string)
    for f in (relink, swallowed, many, sculpt, fails, flags):
        if sys.argv[1:] and f.__name__ not in sys.argv[1:]: continue
        try: f()
        except Exception:
            import traceback; say(f.__name__, "ERROR", traceback.format_exc()[-500:].replace("\n", " | "))
    say("END"); sys.stdout.flush(); os._exit(0)
