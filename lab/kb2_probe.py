# kb2_probe.py visit|e ours|base : visit = the act SDOuu1O of test_bl_dyntopo click by click; e = E's history played with the product's own slider jump
import os, sys, traceback
what, kind = sys.argv[1:3]
if kind == "base":
    os.environ["PYTHONPATH"] = ""; sys.path[:] = [p for p in sys.path if p not in (os.environ["HS_W"], os.environ["HS_ENG"])]
    sys.path[:0] = [os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]]
else:
    sys.path.insert(0, os.environ["HS_W"])
tree = os.environ["HS_BASE" if kind == "base" else "HS_W"]
import bpy
import hindsight, tests.harness as H
from hindsight.bl import datarec, runtime, prefs
C = bpy.context
print("K7 product", kind, hindsight.__file__[-60:], bpy.app.version_string, "hash", os.environ.get("PYTHONHASHSEED"), flush=True)


def timer():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def visit():
    s = "\n".join(l for l in open(tree + "/tests/test_bl_dyntopo.py", encoding="utf-8").read().split("\n") if not l.startswith(("H.run(", "H.finish(")))
    g = {"__file__": tree + "/tests/test_bl_dyntopo.py", "__name__": "kb2"}
    exec(compile(s, "dyn", "exec"), g)
    for clicks in ("SDOuu1O", "SDOuuO", "SDOu1O"):
        g["one_undo_list"]()
        for c in clicks:
            now = g["click"](c); ob = C.active_object
            print("K7", kind, clicks, c, now, ob.mode, "dyntopo", runtime.dyntopo_active(ob), "points", len(ob.data.vertices), "uv", len(ob.data.uv_layers), flush=True)


def e():
    def stroke(o, k):
        C.view_layer.objects.active = o; H.enter(o, "SCULPT"); H.fake_stroke(o, k, n=20); H.commit(o); H.enter(o, "OBJECT"); timer()
    for act in ("switch and stroke", "switch alone", "no first stroke"):
        H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; datarec.set_file_tracked(True)
        a, b, x = (H.make_mesh(n, name=k, location=(i * 3, 0, 0)) for i, (k, n) in enumerate((("A", 300), ("B", 80), ("E", 30))))
        datarec.commit("Add"); timer()
        if act != "no first stroke": stroke(x, 5)
        x.data = b.data; C.view_layer.update(); datarec.commit("Link"); timer()
        bpy.data.objects.remove(b); C.view_layer.update(); datarec.commit("Delete B"); timer()
        if act != "switch alone": stroke(x, 7)
        C.view_layer.objects.active = x; timer()
        n = runtime.scrub_info(C)["len"]
        print("K7", kind, act, "steps", n, [str(z.meta.get("label")) for z in runtime.history_of(x).entries], flush=True)
        for q in [*range(n, -1, -1), *range(n + 1)]:
            try:
                runtime.goto(C, q); timer(); print("K7", kind, act, "to", q, "at", runtime.scrub_info(C)["pos"], "points", len(x.data.vertices), flush=True)
            except Exception as err:
                print("K7", kind, act, "to", q, "ERROR", repr(err)[:120], [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(err.__traceback__)][-5:], flush=True)


try: {"visit": visit, "e": e}[what]()
except BaseException: print("K7 ERR", traceback.format_exc()[-700:], flush=True)
print("K7 END", what, kind, flush=True)
sys.stdout.flush(); os._exit(0)
