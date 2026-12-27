"""se11_price.py child TREE N BIG | pairs [N BIG] : the price of linked_mesh; pairs: HS_BASE and HS_W in turn, five times"""
import os, statistics, subprocess, sys, time

def child(tree, n, big):
    sys.path.insert(0, tree)
    import bpy
    from tests import t1_gate_lib as L
    from tests.test_bl_evening_rest import look
    import hindsight
    from hindsight.bl import datarec, runtime
    print("loaded", os.path.dirname(hindsight.__file__), flush=True)
    spent = [0.0, 0]
    if hasattr(datarec, "linked_meshes"):
        real = datarec.linked_meshes
        def timed(*a):
            t = time.perf_counter()
            try: return real(*a)
            finally: spent[0] += time.perf_counter() - t; spent[1] += 1
        if os.environ.get("SHARE"): datarec.linked_meshes = timed
    def case(name, fn):
        spent[:] = [0.0, 0]; t = time.perf_counter(); fn(); t = time.perf_counter() - t
        print("T %s %.4f linked %.4f calls %d" % (name, t, spent[0], spent[1]), flush=True)
    def add(k, tag):
        out = []
        for i in range(k):
            me = bpy.data.meshes.new("%s%05d" % (tag, i))
            me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
            ob = bpy.data.objects.new(me.name, me); bpy.context.scene.collection.objects.link(ob); out.append(ob)
        return out
    def tick(label): L.tick_like(label); look()
    def new(k, tag):
        add(k, tag); tick("new")
    def delete(names):
        for nm in names: bpy.data.objects.remove(bpy.data.objects[nm])
        tick("delete")
    places = lambda: len(runtime._groups(frozenset(runtime._visible_uids())))
    def go(g): runtime.global_goto(bpy.context, g, True); look()
    L.fresh_scene(); bpy.context.scene.hindsight.use_global = True; L.track_all(); look()
    new(3, "S")
    if big:
        add(big, "B"); tick("new")
        case("big_add_one", lambda: new(1, "C"))
        def move():
            bpy.data.objects["B00005"].location.x += 3; tick("move")
        case("big_move", move)
        case("big_delete_one", lambda: delete(["B00007"]))
        case("big_step_back", lambda: go(places() - 1))
        case("big_step_on", lambda: go(places()))
    else:
        case("add_%d" % n, lambda: new(n, "A"))
        g = places()
        case("back_over_making", lambda: go(g - 1))
        case("on_over_making", lambda: go(g))
        case("delete_%d" % n, lambda: delete(["A%05d" % i for i in range(n)]))
        g = places()
        case("back_over_delete", lambda: go(g - 1))
        case("on_over_delete", lambda: go(g))
        def strokes():
            for i in range(n):
                me = bpy.data.objects["K%05d" % i].data
                me.vertices[0].co.z = 1; me.update(); bpy.data.objects["K%05d" % i].update_tag()
            tick("stroke")
        case("own_add", lambda: new(n, "K")); case("own_strokes", strokes)
        g = places(); go(g - 1)
        case("own_delete_back", lambda: delete(["K%05d" % i for i in range(n)]))
        g = places(); print("places", g)
        for k, to in (("own_a", g - 1), ("own_b", g - 2), ("own_c", g - 3), ("own_d", g - 2), ("own_e", g - 1), ("own_f", g)): case(k, lambda: go(to))
        def each():
            for i in range(n // 5): new(1, "O%03d" % i)
        if n <= 500: case("one_by_one_%d" % (n // 5), each)
    sys.stdout.flush(); os._exit(0)

def pairs(n, big, w, base, eng, beng):
    got = {}
    for i in range(5):
        for tag, tree, e in (("base", base, beng), ("mine", w, eng))[:: 1 if i % 2 else -1]:
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([tree, e])); env.pop("SHARE", None)
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "child", tree, str(n), str(big)], env=env, capture_output=True, text=True, errors="replace")
            if not i: print(tag, [l for l in r.stdout.splitlines() if l.startswith("loaded")], r.returncode, r.stderr[-300:] if "T " not in r.stdout else "", flush=True)
            for l in r.stdout.splitlines():
                if l.startswith("T "): got.setdefault(l.split()[1], {}).setdefault(tag, []).append(float(l.split()[2]))
    for k, v in got.items():
        b, m = (statistics.median(v.get(t) or [0]) for t in ("base", "mine"))
        print("RESULT %-20s base %.3f mine %.3f  %+.1f %%  least %.3f %.3f  runs %d %d" % (k, b, m, 100 * (m / b - 1) if b else 0, min(v["base"]), min(v["mine"]), len(v["base"]), len(v["mine"])), flush=True)

if __name__ == "__main__":
    a = sys.argv
    if a[1] == "child": child(a[2], int(a[3]), int(a[4]))
    else: pairs(int(a[2]), int(a[3]), *(os.environ[k] for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG")))
