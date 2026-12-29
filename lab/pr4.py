"""pr.py swap NAME | keyed | prof N | out VARIANT|...   (lab): probes for the World and material change"""
import os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
ME = os.path.abspath(__file__)
P, B = (os.environ.get("HS_W"), os.environ.get("HS_ENG")), (os.environ.get("HS_BASE"), os.environ.get("HS_BASE_ENG"))
L_ = "hindsight/bl/adapters/loose.py"
OUT = {
    "owned_lw": [(L_, ', "lw": WORLD_PREFIX}      # the same', "}      # the same")],
    "nodes_lm": [(L_, 'if kind in ("lm", "lw") and v.get("tree")', 'if kind == "lw" and v.get("tree")')],
    "nothing": [],
    "use_nodes": [(L_, 'if kind in ("lm", "lw") and v.get("tree") is not None and idb.node_tree is None:', "if False:")],
    "queue_world": [("hindsight/bl/adapters/scene.py", "if v is MISSING and path.startswith(WORLD_PREFIX) and", "if False and")],
    "owned_rec": [(L_, '_OWNED_REC.get(kind, "") + uid} &', '"" + uid} &')],
    "not_held": [(L_, "datarec.NOT_HELD + uid in (steps := steps or datarec.group_steps(True))", '"" in (steps := steps or datarec.group_steps(True))')],
    "lw_inventory": [(L_, 'if kind in ("actions", "lm", "lw") and', 'if kind in ("actions", "lm") and')],
    "moves_world": [("hindsight/bl/datarec.py", "worlds = _worlds_changed(changes.get(_SETTINGS))", "worlds = set()")],
    "tracked": [("hindsight/bl/adapters/snapdigest.py", "idmap.uid_of(x) in tracked and m not in x.values()", "m not in x.values()")],
    "values": [("hindsight/bl/adapters/snapdigest.py", "idmap.uid_of(x) in tracked and m not in x.values()", "idmap.uid_of(x) in tracked")],
    "brush": [("hindsight/bl/adapters/snapdigest.py", " or isinstance(x, bpy.types.Brush)", "")],
    "settle": [("hindsight/bl/runtime.py", "(not d.users or i not in was and isinstance(d, bpy.types.Material) and not adapters._unused(d))", "not d.users")],
}
FILES = """test_bl_world_back test_bl_group_copied test_bl_points_saved test_bl_every_setting test_bl_material_name_back test_bl_node_group_back test_bl_t1_loose_data
test_bl_t1_materials test_bl_unused_kept test_bl_reopen_unused test_bl_group_jumps test_bl_t1_material_slots test_bl_evening_rest test_bl_adapters_package""".split()


def env(tree, seed=1, **k):
    return dict(os.environ, PYTHONPATH=os.pathsep.join(tree), PYTHONHASHSEED=str(seed), HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp(), **k)


def sub(tree, *a, seed=1):
    q = subprocess.run([sys.executable, "-u", ME, *a], cwd=tree[0], env=env(tree, seed), capture_output=True, text=True, errors="replace", timeout=900)
    ls = [l for l in q.stdout.splitlines() if l.startswith("# ")]
    return "\n".join(ls) + ("" if not q.returncode and ls else f"\nrc {q.returncode} " + repr((q.stdout + q.stderr)[-700:]))


def load():
    sys.path[:0] = [os.getcwd()]
    import importlib.util, bpy, tests.harness, tests.t1_gate_lib, tests.test_bl_evening_rest, hindsight.bl.runtime
    spec = importlib.util.spec_from_file_location("test_bl_world_back", os.environ["HS_W"] + "/tests/test_bl_world_back.py")
    T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
    return T


def swap(name):
    T = load()
    from hindsight.bl import adapters, datarec, idmap, runtime
    from hindsight.bl.adapters import loose
    names, on, prev, opened, traced = {}, [False], [None], [0], set()
    say = lambda *x: print("#", *x, flush=True)
    here = lambda: [(m.name, m.users) for m in T.D.materials]
    nm = lambda p: p.rpartition(":")[0] + ":" + names.get(p.rpartition(":")[2], p[-6:])

    def note():
        for x in (*T.D.materials, *T.D.node_groups):
            if u := idmap.uid_of(x):
                names[u] = x.name

    def dump():
        for h in runtime.reg().histories.values():
            for i, e in enumerate(h.entries):
                for r in (e.step or h.step(i)).records:
                    c = getattr(r, "changes", None) or {}
                    ps = {nm(p): "".join("-" if v is loose.MISSING else "v" for v in ch) for p, ch in c.items() if isinstance(p, str) and p.startswith((loose.LMAT_PREFIX, loose.META_PREFIX, loose.NG_PREFIX))}
                    inv = [[names.get(u, u[-6:]) for u in v] if isinstance(v, (list, tuple)) else "-" for v in c.get(loose.INV_LOOSE, ())]
                    say("STEP", e.seq, type(idmap.find(h.members[0])).__name__, ps, "INV", inv, "other", [str(p)[:28] for p in c if nm(str(p)) not in ps][:4])
    a0, g0, l0, rm, mk, wr = T.act, T.goto, T.look, loose._remove, loose._make_loose_again, loose.log.warn

    def act(f):
        a0(f); note()

    def goto(tl, k, *a):
        if None is prev[0]:
            dump()
        t = (opened[0], prev[0], k)
        on[0] = tl == "global" and (t == (0, 3, 2) or opened[0] == 2 and prev[0] in (0, 2, "o")) and t not in traced
        traced.add(t)
        if on[0]:
            say("JUMP", t, "before", here(), T.mats()[0])
        g0(tl, k, *a)
        if on[0]:
            say("     after", here(), T.mats()[0], "missing", len(adapters.MISSING_REFS))
        on[0], prev[0] = False, k

    def look():
        l0(); opened[0] += 1; prev[0] = "o"

    def remove(coll, idb, aside=False):
        if on[0]:
            say("     remove", coll, idb.name, aside)
        rm(coll, idb, aside)

    def make(values, recorded=None):
        if on[0]:
            say("     make", {nm(p): "-" if v is loose.MISSING else "v" for p, v in values.items() if p.startswith((loose.LMAT_PREFIX, loose.META_PREFIX, loose.NG_PREFIX))})
        mk(values, recorded)

    def warn(*a, **k):
        if on[0]:
            say("     warn", str(a)[:160])
        wr(*a, **k)
    T.act, T.goto, T.look, loose._remove, loose._make_loose_again, loose.log.warn = act, goto, look, remove, make, warn
    import hindsight.bl.adapters.scene as sc
    sc._make_loose_again = adapters._make_loose_again = make
    say("BAD", len(T.play(name, 1, old=True)))


def keyed(seed):
    load()
    import tests.test_bl_group_copied as G

    def fake():
        c = G.copy_of(G.D.worlds, "Sky")
        c.use_fake_user = True
        G.C.scene.world = c
    try:
        G.copied(fake, int(seed), before=G.keyed_in("worlds", "Sky"))
        print("# KEYED fake", seed, "green")
    except AssertionError as e:
        print("# KEYED fake", seed, "RED", str(e).replace("\n", " ")[:60])
        from hindsight.bl import runtime
        from hindsight.bl.adapters import loose
        for h in runtime.reg().histories.values():
            for i, x in enumerate(h.entries):
                for r in (x.step or h.step(i)).records if i == len(h.entries) - 1 else ():
                    print("#   last step", x.seq, {str(p)[:16]: "".join("-" if v is loose.MISSING else "v" for v in ch) + (str(ch)[:70] if "action" in str(p) or "inv" in str(p) else "") for p, ch in r.changes.items()})


def prof(n):
    sys.path[:0] = [os.getcwd(), os.path.dirname(ME)]
    import cProfile, pstats, io
    import hindsight.bl.datarec as datarec
    f0, pr, n0 = datarec.finish_operation, cProfile.Profile(), [0]

    def f(*a, **k):
        n0[0] += 1
        return pr.runcall(f0, *a, **k) if n0[0] > 3 else f0(*a, **k)
    datarec.finish_operation = f
    import price
    price.child(int(n))
    s = io.StringIO()
    pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats("hindsight", 46)
    for l in s.getvalue().splitlines():
        if re.match(r"\s+[\d/]+\s", l):
            c = l.split()
            print("#", c[0], c[1], c[3], " ".join(c[5:]).rpartition("/")[2])


def variant(name):
    d = tempfile.mkdtemp()
    t = d + "/w"
    shutil.copytree(P[0], t, ignore=shutil.ignore_patterns(".git"))
    for f, a, b in OUT[name]:
        s = open(f"{t}/{f}", encoding="utf-8").read()
        assert s.count(a) == 1, (name, f, s.count(a))
        open(f"{t}/{f}", "w", encoding="utf-8").write(s.replace(a, b))

    def one(j):
        f, seed = j
        q = subprocess.run([sys.executable, "-u", f"tests/{f}.py"], cwd=t, env=env((t, P[1]), seed), capture_output=True, text=True, errors="replace", timeout=1500)
        ls = (q.stdout + q.stderr).splitlines()
        return f, seed, q.returncode, [l[:150] for l in ls if l.startswith("FAIL") or re.match(r"(AssertionError: )?(material by|[a-z, A-Z]{3,40}): \[", l)][:14]
    with ThreadPoolExecutor(4) as ex:
        bad = [x for x in ex.map(one, [(f, s) for f in FILES for s in (1, 8)]) if x[2] or x[3]]
    print("OUT", name, "red:", len(bad))
    for x in bad:
        print("   ", x[0], x[1], "rc", x[2], *x[3], sep="\n        " if x[0] != "test_bl_world_back" else " ")
    for w in ("node", "input"):         # a file made by the version before, opened by this one
        for n in ("later", "in a slot too", "with Fake User", "kept, then used"):
            f = d + "/o.blend"
            e = dict(env(B), SHOW="1")
            subprocess.run([sys.executable, "-u", os.path.dirname(ME) + "/mp.py", "child", "make", f"material by {w}, {n}", "1", f], cwd=B[0], env=e, capture_output=True)
            q = subprocess.run([sys.executable, "-u", os.path.dirname(ME) + "/mp.py", "child", "old", f"material by {w}, {n}", "1", f], cwd=t, env=dict(env((t, P[1])), SHOW="1"), capture_output=True, text=True, errors="replace")
            print("OLDFILE", name, w, n, *[l[:230] for l in q.stdout.splitlines() if l.startswith(("ACT", "    ("))][:2], flush=True)


if __name__ == "__main__":
    how, a = sys.argv[1], " ".join(sys.argv[2:])
    if how == "child":
        globals()[sys.argv[2]](*sys.argv[3:])
        sys.stdout.flush(); os._exit(0)
    import bpy
    print(bpy.app.version_string)
    if how == "swap":
        print("PRODUCT", sub(P, "child", "swap", a.replace("_", " ")), sep="\n")
    elif how == "keyed":
        for s in (1, 2, 8, 13):
            for who, t in (("PRODUCT", P), ("BASE", B)):
                print(who, sub(t, "child", "keyed", str(s), seed=s), flush=True)
    elif how == "prof":
        for who, t in (("PRODUCT", P), ("BASE", B)):
            print(who, sub(t, "child", "prof", a), sep="\n", flush=True)
    else:
        for v in a.split():
            variant(v)
