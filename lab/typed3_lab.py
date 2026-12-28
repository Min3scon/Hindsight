"""suite k/n | prev k/n | six | faults | price ; the last line of each: END"""
import os, shutil, statistics, subprocess, sys, time
E = os.environ; N, B = E["HS_W"], E["HS_BASE"]; ENG = {N: E["HS_ENG"], B: E["HS_BASE_ENG"]}; what = sys.argv[1]
HERE = os.path.dirname(os.path.abspath(__file__)); T = "test_bl_typed_idle.py"
def run(tree, args, eng=None, **more):
    r = subprocess.run([sys.executable, *args], cwd=tree, env=dict(E, PYTHONPATH=tree + os.pathsep + (eng or ENG[tree]), **more), capture_output=True, text=True, errors="replace", timeout=1500)
    return r.returncode, r.stdout + r.stderr
if what in ("suite", "prev"):
    sys.exit(subprocess.run([sys.executable, HERE + "/typed3_suite.py", sys.argv[2]], env=dict(E, **({"HS_PREVIEWS": "1"} if what == "prev" else {}))).returncode)
if what == "six":
    for f in (T, "test_bl_group_copied.py", "test_bl_slider_rule.py"):
        rc, o = run(N, ["tests/" + f]); print("RESULT six", f, rc, [x[:300] for x in o.splitlines() if "FAIL" in x or "Assertion" in x][:3], flush=True)
if what == "faults":
    src = open(N + "/hindsight/bl/datarec.py", encoding="utf8").read(); ways = (("none", "", ""), ("no cure", "        _DIRTY.update(dict.fromkeys(_IDLE, now))", "        pass"),
        ("kept records stay", "        adapters.forget_materials()         # but", "        pass  # but"), ("no scenes", "in (*scenes, *idle)", "in idle"), ("no objects", "in (*scenes, *idle)", "in scenes"),
        ("old list kept", "if not _IDLE or not _DIRTY.keys() >= _IDLE.keys():", "if not _IDLE:"))
    for name, a, b in ways:
        t = N + "-fault"; shutil.rmtree(t, True); shutil.copytree(N, t, ignore=shutil.ignore_patterns(".git")); assert a in src
        open(t + "/hindsight/bl/datarec.py", "w", encoding="utf8").write(src.replace(a, b) if a else src)
        rc, o = run(t, ["tests/" + T], ENG[N]); print("RESULT fault", name, "GREEN" if rc == 0 and "FAIL " not in o else "RED", rc, [x[:200] for x in o.splitlines() if "AssertionError" in x][:1], flush=True)
if what == "price":
    for i in range(5):
        for name, tree in (("base", B), ("new", N)): print("RESULT", name, i, [x for x in run(tree, [HERE + "/typed2_lab.py", "one"], TYPED_TREE=tree, HERE_T=N)[1].splitlines() if x.startswith("ms") or "Error" in x], flush=True)
if what == "one":
    sys.path.insert(0, E["TYPED_TREE"]); sys.argv = ["x"]; import importlib.util as u
    s = u.spec_from_file_location("tt", E["HERE_T"] + "/tests/" + T); t = u.module_from_spec(s); s.loader.exec_module(t)
    import hindsight; D = t.D; new = D.node_groups.new
    for place in ("vis", "hide"):
        def more(name, kind):
            g = new(name, kind)
            if name == "G":
                for i in range(2000):
                    x = new("Z%04d" % i, kind); x.use_fake_user = True; n = x.nodes.new("ShaderNodeValue")
                    if i % 10 == 0: n.outputs[0].keyframe_insert("default_value", frame=1)
            return g
        class Groups:
            new = staticmethod(more)
            def __getitem__(self, k): return D.node_groups[k]
        class Data:
            node_groups = Groups()
            def __getattr__(self, k): return getattr(D, k)
        t.D = Data(); t.scene("group", place); t.D = D
        for v in (1, 2, 3): D.objects["Box"].location.x = v; t.done("Move")
        end = len(t.runtime._groups(t.runtime._visible_uids())); at = {}
        for what_, far in (("moves", 1), ("over the group", 4)):
            ms = []
            for i in range(20):
                a = time.perf_counter(); t.runtime.goto(t.C, end - far if i % 2 == 0 else end); ms.append((time.perf_counter() - a) * 1000); t.done()
            at[what_] = round(statistics.median(ms[4:]), 2)
        print("ms", hindsight.__file__[-40:], place, at, flush=True)
    os._exit(0)
print("END", flush=True)
