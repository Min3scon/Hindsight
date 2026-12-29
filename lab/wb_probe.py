"""wb_probe.py PART OF [ACT ...]   (lab): one act makes a world and / or a node group; the slider back over it and forward, every way there."""
import collections, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.abspath(os.path.dirname(__file__))
# what the act makes: W world with Fake User, w world nothing uses, S world the scene uses, G group with Fake User, g group nothing uses,
# M group in a material's node, N group in a Geometry Nodes modifier, V group in the scene's world, O the operators' own, A appended
ACTS = ["S", "SI", "S+I", "ST", "S+T", "M", "Mx", "M+x", "N", "Nx", "N+x", "HAD-S+I", "SM", "SMIx", "OS", "S+W", "V" * 0 + "SV+I", "THINGS"]


def child(name, seed):
    import bpy
    import tests.harness as H
    from tests import t1_gate_lib as L
    from tests.test_bl_evening_rest import act, goto, look, move, seeded
    from hindsight.bl import datarec, log, prefs, runtime
    D, C = bpy.data, bpy.context
    lib = os.path.join(tempfile.mkdtemp(), "l.blend")
    O = lambda: D.objects["O"]

    def mat(g):
        m = D.materials.get("Ma") or D.materials.new("Ma")
        if not m.node_tree:
            m.use_nodes = True
        if g:
            n = m.node_tree.nodes.new("ShaderNodeGroup")
            n.name, n.node_tree = "G", g
        if not O().data.materials:
            O().data.materials.append(m)

    def one(s):
        def f():
            w = g = None
            if "I" in s:
                i = D.images.new("Pic", 4, 4)
                i.pack()
                i.use_fake_user = True
            if "T" in s:
                D.texts.new("Tx")
            if "x" in s:
                D.node_groups.new("Other", "ShaderNodeTree")
            if "A" in s:
                with D.libraries.load(lib) as (a, b):
                    b.worlds, b.node_groups = ["Wo"], ["GrGeo" if "N" in s else "Gr"]
                w, g = b.worlds[0], b.node_groups[0]
            elif "O" in s:
                if "S" in s:
                    bpy.ops.world.new()
                    w = D.worlds[-1]
                if "N" in s:
                    C.view_layer.objects.active = O()
                    bpy.ops.node.new_geometry_nodes_modifier()
            elif set(s) & set("WwS"):
                w = D.worlds.new("Wo")
                w.color = (0.25, 0.5, 0.75)
            if set(s) & set("GgMNV") and "O" not in s and g is None:
                g = D.node_groups.new("Gr", "GeometryNodeTree" if "N" in s else "ShaderNodeTree")
                g.nodes.new("ShaderNodeMath").inputs[0].default_value = 0.625
            if w and "W" in s:
                w.use_fake_user = True
            if w and "S" in s:
                C.scene.world = w
            if g and "G" in s:
                g.use_fake_user = True
            if "M" in s:
                mat(g)
            if "N" in s and "O" not in s:
                O().modifiers.new("N", "NODES").node_group = g
            if "V" in s:
                if not w.node_tree:
                    w.use_nodes = True
                n = w.node_tree.nodes.new("ShaderNodeGroup")
                n.name, n.node_tree = "G", g
        f.__name__ = s
        return f

    def things():
        i = D.images.new("Pic", 4, 4)
        i.pack()
        i.use_fake_user = True
        for n in ("GrA", "GrB"):
            D.node_groups.new(n, "ShaderNodeTree")
        mat(D.node_groups["GrA"])
        w = D.worlds.new("Wo")
        if not w.node_tree:
            w.use_nodes = True
        n = w.node_tree.nodes.new("ShaderNodeTexEnvironment")
        n.name, n.image = "P", i
        C.scene.world = w

    nm = lambda x: x and x.name

    def tree(t):
        return t and sorted((n.name, nm(getattr(n, "node_tree", None)), [round(s.default_value, 3) for s in n.inputs if s.type == "VALUE"][:1]) for n in t.nodes)

    def shown():
        C.view_layer.update()
        ok = lambda c: sorted((x.name, x.users, x.use_fake_user) for x in c if not x.name.startswith(".") and (x.users or x.use_fake_user))
        return dict(x=round(O().location.x, 3), worlds=ok(D.worlds), groups=ok(D.node_groups), scene_world=nm(C.scene.world),
                    color=C.scene.world and [round(v, 3) for v in C.scene.world.color], world_tree=C.scene.world and tree(C.scene.world.node_tree),
                    mats=[(nm(s.material), s.material and tree(s.material.node_tree)) for s in O().material_slots],
                    mods=[(m.name, nm(m.node_group), m.node_group and tree(m.node_group)) for m in O().modifiers], trees={g.name: tree(g) for g in D.node_groups if not g.name.startswith(".") and (g.users or g.use_fake_user)})

    H.fresh()
    seeded(seed)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M")))
    if name[0] == "A":
        x = {D.worlds.new("Wo"), D.node_groups.new("Gr", "ShaderNodeTree"), D.node_groups.new("GrGeo", "GeometryNodeTree")}
        D.libraries.write(lib, x)
        for g in list(D.node_groups):
            D.node_groups.remove(g)
        D.worlds.remove(D.worlds["Wo"])
    if name.startswith("HAD"):
        C.scene.world = D.worlds.new("Before")
        mat(None)
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    said, f = [], []
    real = log.warn
    log.warn = lambda m, *a, **k: (said.append(str(m)[:160]), real(m, *a, **k))[1]
    acts = [things] if name == "THINGS" else [one(s) for s in name.replace("HAD-", "").split("+")]
    was = {0: shown()}
    for q in (move, *acts, move):
        before = shown()
        act(q)
        n = len(runtime._groups(runtime._visible_uids()))
        if n != len(was):
            f.append(("steps", q.__name__, n, "not", len(was)))
        was[n] = shown()
    end, made = max(was), 2

    def dump():
        for h in runtime.reg().histories.values():
            for i, e in enumerate(h.entries):
                for r in (h.step(i).records if h.step(i) else ()):
                    for p, c in sorted(r.changes.items(), key=repr):
                        t = repr(c)
                        k = t.find("'world'")
                        print("STEP", name, h.uid[:4], i + 1, r.adapter, p, len(t), t[max(0, k - 60):k + 160] if k >= 0 else t[:130], flush=True)

    def check(way, p):
        got = shown()
        for k, v in was[p].items():
            if got[k] != v:
                f.append((way, "at", p, k, got[k], "not", v))
    ways = (("walk", (*range(end, -1, -1), *range(end + 1))), ("click", (0, end, made - 1, made, 0, made, made - 1, end)), ("again", (*range(end, -1, -1), *range(end + 1))))
    for way, ps in ways:
        for p in ps:
            goto("global", p)
            if way == "walk" and len(f) < 40:
                check(way, p)
            elif way != "walk":
                check(way, p)
    n = len(runtime._groups(runtime._visible_uids()))
    if n != end:
        f.append(("steps nobody made", n, "not", end))
    keys = collections.Counter((x[0], x[3]) if x[1] == "at" else x[0] for x in f)
    print("ACT", name, "LOST" if any(x[1] == "at" and x[2] >= made and x[3] in ("scene_world", "mats", "mods", "world_tree") for x in f) else "",  "seed", seed, "RED" if f else "green", dict(keys), "| first:", str(f[:2])[:420], "| said", sorted(set(said))[:3], flush=True)
    if f and seed == 1:
        dump()
        for x in f[:14]:
            print("ROW", name, str(x)[:330], flush=True)
    sys.stdout.flush()
    os._exit(1 if f else 0)


def main():
    a = sys.argv[1:]
    if a[0] == "child":
        sys.path.insert(0, os.getcwd())
        return child(a[1], int(a[2]))
    import bpy
    v, acts = bpy.app.version_string.split()[0], a[2:] or ACTS[int(a[0])::int(a[1])]
    trees = [("PRODUCT", os.environ["HS_W"], os.environ["HS_ENG"]), ("BASE", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])]

    def run(job):
        (who, W, eng), n, seed = job
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((W, eng, HERE)), PYTHONHASHSEED=str(seed), HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        q = subprocess.run([sys.executable, "-u", os.path.abspath(__file__), "child", n, str(seed)], cwd=W, env=env, capture_output=True, text=True, errors="replace", timeout=300)
        ls = [l for l in q.stdout.splitlines() if l.startswith(("ACT ", "STEP ", "ROW "))]
        return "\n".join(f"{v} {who} {l}" for l in ls or [f"ACT {n} seed {seed} NO RESULT rc {q.returncode} {(q.stdout + q.stderr)[-700:]!r}"])
    with ThreadPoolExecutor(3) as ex:
        for out in ex.map(run, [(t, n, s) for t in trees for n in acts for s in (1, 8)]):
            print(out, flush=True)


if __name__ == "__main__":
    main()
