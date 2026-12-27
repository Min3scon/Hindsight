"""sign-924b. attack: the object's own slider and Global by turns, both trees, rows compared. nodes: is NODES in WITH_PATH needed. test: the PR's test and planted faults."""
import collections, os, re, shutil, subprocess, sys
HERE, MODE, GO = os.path.abspath(__file__), sys.argv[1], os.environ.get("GO")
def sub(w, e, go, cmd):
    r = subprocess.run([sys.executable, *cmd], env=dict(os.environ, GO=go, PYTHONPATH=w + os.pathsep + e, PYTHONIOENCODING="utf-8"), cwd=w, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr
if not GO:
    W, E, B, BE = (os.environ[k] for k in ("HS_W", "HS_ENG", "HS_BASE", "HS_BASE_ENG"))
    shutil.copy(W + "/tests/test_bl_other_slashes.py", B + "/tests")
    if MODE == "attack":
        rows = {}
        for tree, w, e in (("new", W, E), ("base", B, BE)):
            code, o = sub(w, e, tree, [HERE, MODE])
            open(os.path.join(os.environ["HS_OUT"], tree + ".txt"), "w", encoding="utf-8").write(o)
            rows[tree] = dict(l[4:].split(" => ", 1) for l in o.splitlines() if l.startswith("ROW "))
            r = rows[tree]
            print("SUM", tree, "exit", code, "rows", len(r), "bad", sum(v != "ok" for v in r.values()), "LOST", sum("LOST" in v for v in r.values()), [l for l in o.splitlines() if l.startswith("RESULT")][:2], flush=True)
        n, b = rows["new"], rows["base"]
        print("SUM keys the same", n.keys() == b.keys(), "| ok only on base", sorted(k for k in n if n[k] != "ok" and b.get(k) == "ok")[:12], "| ok only on new", sum(n[k] == "ok" != b.get(k) for k in n))
        both = [k for k in n if n[k] != "ok" and b.get(k) != "ok"]
        print("SUM bad on both", len(both), "the same", sum(n[k] == b[k] for k in both))
        for k in [k for k in both if n[k] != b[k]][:10]: print("SUM DIFF", k, "| new", n[k][:200], "| base", b[k][:200])
        for k in [k for k in both if n[k] == b[k]][:4]: print("SUM SAME", k, n[k][:200])
    elif MODE == "nodes":
        for go in ("in", "out"):
            code, o = sub(W, E, go, [HERE, MODE])
            for l in o.splitlines():
                if l.startswith(("RESULT", "Traceback")): print("SUM", go, l[:330])
            print("SUM", go, "exit", code)
    else:
        T = "/tests/test_bl_other_slashes.py"
        D = "hindsight/bl/datarec.py"
        s = open(W + "/" + D, encoding="utf-8").read()
        todo = [("none", "", "")]
        if sys.argv[2:] == ["faults"]:
            g = "ob is not None and st is not None and st.values and "
            todo += [("no guard", g, ""), ("ob unasked", "ob is not None and st is not None and st.values", "st is not None and st.values"), ("st unasked", "ob is not None and st is not None and st.values", "ob is not None")]
            if '"NODES", ' in s: todo += [("NODES out", '"NODES", ', "")]
        for name, a, b in todo:
            t = W
            if a:
                t = W + "x"
                shutil.rmtree(t, ignore_errors=True); shutil.copytree(W, t, ignore=shutil.ignore_patterns(".git"))
                i = s.index("WITH_PATH = {") if name == "NODES out" else s.index("while adapters.objects.AGAIN:")
                assert a in s[i:i + 700], name
                open(t + "/" + D, "w", encoding="utf-8").write(s[:i] + s[i:].replace(a, b, 1))
            code, o = sub(t, E, "x", [t + T])
            print("SUM", name, "exit", code, "pass", len(re.findall(r"^PASS", o, re.M)), "fail", re.findall(r"^FAIL (\S+)", o, re.M), re.findall(r"^\w+Error.*", o, re.M)[-1:])
    sys.stdout.flush(); os._exit(0)
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import datarec, runtime
print("RESULT", hindsight.__file__, bpy.app.version_string, flush=True)
END, P = T.END, T.PATHS[0] + "a"
cube = lambda: bpy.data.objects.get("Cube")
def go(how, at):
    s = bpy.context.scene.hindsight
    if s.use_global != (how == "G"): s.use_global = how == "G"; T.tick()
    if how == "G": runtime.global_goto(bpy.context, at)
    else:
        if cube() is None: return
        bpy.context.view_layer.objects.active = cube()
        runtime.goto(bpy.context, at)
    if cube(): cube().update_tag()
    T.tick()
def play(seq, out):
    was = T.steps()
    for how, at in seq:
        if how == "open": T.reopen()
        else: go(how, at)
        now = T.steps()
        if now != was: out.append(f"{how}{at}: cut {[x[2] for x in was if x not in now]} made {[x[2] for x in now if x not in was]}"); was = now
if MODE == "nodes":
    if GO == "out": datarec.WITH_PATH.discard("NODES")
    real, took = runtime.turned, collections.Counter()
    def turned(was, now, name=""):
        r = real(was, now, name)
        if sys._getframe(1).f_code.co_name == "resolve_missing_refs" and r != was: took["adopted"] += 1
        return r
    runtime.turned = turned
    def group(kept):
        bpy.ops.mesh.primitive_cube_add()
        m = bpy.context.object.modifiers.new("m", "NODES")
        if kept is None: return m
        g = m.node_group = bpy.data.node_groups.new("g", "GeometryNodeTree")
        for io in ("INPUT", "OUTPUT"): g.interface.new_socket("Geometry", in_out=io, socket_type="NodeSocketGeometry")
        g.links.new(g.nodes.new("NodeGroupInput").outputs[0], g.nodes.new("NodeGroupOutput").inputs[0])
        g.nodes.new("GeometryNodeBake")
        g.use_fake_user = kept == "fake"
        if kept == "other":
            o = bpy.data.objects.new("Other", bpy.data.meshes.new("o")); bpy.context.scene.collection.objects.link(o)
            o.modifiers.new("m", "NODES").node_group = g
        bpy.context.view_layer.update()
        return m
    for kept in (None, "alone", "fake", "other"):
        for early in (False, True):         # the group is there before the cube: a slider to before the cube leaves it
            if early and kept != "fake" and kept != "other": continue
            for what in ("bake_directory", "bakes"):
                try:
                    T.fresh(); took.clear()
                    if early:
                        m = group(kept); T.tick(); g = m.node_group; bpy.data.objects.remove(bpy.data.objects["Cube"]); T.tick()
                        bpy.ops.mesh.primitive_cube_add(); m = bpy.context.object.modifiers.new("m", "NODES"); m.node_group = g; bpy.context.view_layer.update()
                    else: m = group(kept)
                    def get(m): return m if what == "bake_directory" else m.bakes[0]
                    if what == "bakes":
                        if not len(m.bakes): print("RESULT", kept, "no bakes"); continue
                        m.bakes[0].use_custom_path = True; m.bakes[0].directory = P
                    else: m.bake_directory = P
                    name = "bake_directory" if what == "bake_directory" else "directory"
                    T.tick(); bpy.context.scene.frame_end = 77; T.tick()
                    kept_in = "tmp" in repr([v for k, v in datarec._state(cube()["hindsight_uid"] if "hindsight_uid" in cube() else __import__("hindsight.bl.idmap", fromlist=["x"]).uid_of(cube())).values.items() if "modif" in k[1]])
                    T.reopen(); shown = getattr(get(cube().modifiers[0]), name)
                    cube().location = (1, 2, 3); cube().update_tag(); T.tick()
                    out, top = [], len(T.steps())
                    play([("G", a) for a in (0, *range(1, top), END, 0, END)], out)
                    print("RESULT", kept, "early" if early else "", what, "| recorded", kept_in, "| turned by Blender", shown != P, "| adopted", took["adopted"], "|", "kept" if tuple(cube().location) == (1, 2, 3) else "LOST", out[:2] or "ok", flush=True)
                except Exception as e: print("RESULT", kept, early, what, "ERROR", repr(e)[:200], flush=True)
    sys.stdout.flush(); os._exit(0)
mod = lambda n="a": cube().modifiers[n]
FIELD = {"MESH_CACHE": ("filepath", "frame_start"), "OCEAN": ("filepath", "random_seed"), "FLUID": ("cache_directory", "resolution_max")}
SEQ = {"own, Global, own": [("o", 0), ("o", END), ("G", 0), ("G", END), ("o", 0), ("o", 1), ("o", END)],
       "Global, own": [("G", 0), ("G", 1), ("G", END), ("o", 0), ("o", END), ("G", END)],
       "mixed": [("o", 0), ("G", 1), ("o", END), ("G", 0), ("G", 2), ("o", END), ("G", END), ("o", 1), ("o", END)],
       "own back, open": [("o", 0), ("open", ""), ("o", END), ("G", 0), ("G", END), ("o", END)]}
for kind, (path, near) in FIELD.items():
    held = lambda n="a", k=kind: mod(n).domain_settings if k == "FLUID" else mod(n)
    def see():
        c = cube()
        return None if c is None else (tuple(c.location), getattr(held(), path).replace("\\", "/"), getattr(held(), near), bpy.context.scene.render.resolution_x)
    ACT = {"moved": lambda: setattr(cube(), "location", (1, 2, 3)), "beside": lambda: setattr(held(), near, 9), "scene": lambda: setattr(bpy.context.scene.render, "resolution_x", 321),
           "other path": lambda: setattr(held(), path, "/other/x"), "slashes by hand": lambda: setattr(held(), path, P)}
    for act, do in ACT.items():
        for how in ("outside", "inside", "no look"):
            for sname, seq in SEQ.items():
                try:
                    T.fresh()
                    bpy.ops.mesh.primitive_cube_add()
                    bpy.context.object.modifiers.new("a", kind)
                    if kind == "FLUID": mod().fluid_type = "DOMAIN"
                    setattr(held(), path, P); bpy.context.scene.render.filepath = P
                    T.tick(); setattr(held(), near, 6); cube().update_tag(); T.tick()
                    bpy.context.scene.frame_end = 77; T.tick()
                    before = T.steps()
                    T.reopen(do if how == "outside" else None)
                    if how != "outside":
                        do(); cube().update_tag()
                        if how == "inside": T.tick()
                    out, want, exact = [], see(), getattr(held(), path)
                    if not set(before) <= set(T.steps()): out.append("the opening cut a step")
                    play(seq, out)
                    if see() != want: out.append(f"LOST {want} is {see()}")
                    print("ROW", f"{kind}, {act}, {how}, {sname}", "=>", "; ".join(out) or "ok", flush=True)
                    if act == "slashes by hand" and how == "inside": print("HAND", kind, sname, exact, getattr(held(), path), flush=True)
                except Exception as e: print("ROW", f"{kind}, {act}, {how}, {sname}", "=>", "ERROR", repr(e)[:160].replace("\n", " "), flush=True)
sys.stdout.flush(); os._exit(0)
