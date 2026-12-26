"""which lines do the rows and the tests need? each variant takes some out; prints only what differs from the whole tree"""
import os, re, shutil, subprocess, sys
here, out = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_OUT"]
W, E = os.environ["HS_W"], os.environ["HS_ENG"]
K, R, T = "adapters/keyed.py", "datarec.py", "runtime.py"
def cut(a, b): return lambda s: s[:s.index(a)] + s[s.index(b, s.index(a)):]
def rep(a, b): return lambda s: s.replace(a, b) if a in s else 1 / 0
V = {
 "undo": [(R, rep("    keyed._NOTED.clear()        #", "    #"))],
 "first": [(R, rep("            keyed.take_curves(idb, {}, st.values)\n", ""))],
 "failown": [(T, cut("        if acc is None:\n            with contextlib.suppress(Exception):\n                datarec.let_drivers_run()", "        raise"))],
 "failglobal": [(T, cut("                    with contextlib.suppress(Exception):\n                        datarec.let_drivers_run()", "                    raise"))],
 "update": [(R, cut("        if trees:       # #912", "        for uid, (st, driver) in played:"))],
 "hidden": [(K, rep("hidden = isinstance(idb, bpy.types.Object) and not idb.visible_get()", "hidden = False"))],
 "every": [(K, rep("every = hidden or any(p.startswith(ACT_PREFIX) for ps in keys.values() for p in ps)", "every = True"))],
 "played": [(K, rep(" and ad.action_influence == 1\n                  and ad.action_blend_type == \"REPLACE\" and not ad.use_tweak_mode)", ")"))],
 "end": [(K, rep("if end and end[1] ==", "if False and end[1] =="))],
 "endframe": [(K, rep("if end and end[1] == bpy.context.scene.frame_current_final and", "if end and"))],
 "lookleft": [(K, rep("        _LEFT.clear()\n", ""))],
 "clamp": [(K, rep("min(max(x, r.hard_min), r.hard_max)", "x"))],
 "before": [(K, rep("kept = {} if wrote else _BEFORE.get(nt.session_uid, {})", "kept = {}"))],
 "matcache": [(K, rep("_MAT_CACHE.pop(_TREE_MAT.get(nt.session_uid, nt.session_uid), None)", "pass"))],
 "animated": [(K, rep("want is not None and ANIMATED not in (want if isinstance(want, list) else [want])", "want is not None"))],
}
def run(tree, name):
    r = {}
    for k, mv, f in ("off", "", here + "/ab3_say.py"), ("movie", "1", here + "/ab3_say.py"), ("test", "", tree + "/tests/test_bl_keyed_number.py"), ("slot", "", tree + "/tests/test_bl_driver_back.py"):
        p = subprocess.run([sys.executable, f], env=dict(os.environ, HS_TREE=tree, HS_MOVIE=mv, PYTHONPATH=tree + os.pathsep + E), capture_output=True, text=True, errors="replace", cwd=tree, timeout=900)
        t = p.stdout + p.stderr
        open(f"{out}/{name}_{k}.txt", "w").write(t)
        for x in t.splitlines():
            if x.startswith("RESULT") and x.count("|") >= 2 and "MADE Ch" not in x: r[(k, x.split("|")[0][7:].strip(), x.split("|")[1].strip())] = x.split("|", 2)[2].strip()[:150]
            elif k in ("test", "slot") and re.search(r"FAIL|passed", x): r[(k, x[:110])] = "yes"
    return r
whole = run(os.path.abspath(W), "whole")
print("ABL whole", len(whole), [k[1] for k in whole if k[0] in ("test", "slot")], flush=True)
for n in sys.argv[1:]:
    X = os.path.abspath(out + "/../abl_" + n); shutil.copytree(W, X, ignore=shutil.ignore_patterns(".git"))
    for f, g in V[n]:
        p = X + "/hindsight/bl/" + f; s = open(p, encoding="utf-8").read(); t = g(s); assert s != t, n
        open(p, "w", encoding="utf-8").write(t)
    r = run(X, n); d = [(k, r.get(k), whole.get(k)) for k in sorted({*r, *whole}, key=str) if r.get(k) != whole.get(k)]
    print("ABL", n, "differs in", len(d), *("\n   %s: %s   [whole: %s]" % x for x in d[:4]), flush=True)
