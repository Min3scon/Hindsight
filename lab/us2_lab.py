"""us2_lab.py even | time | pr | fault"""
import os, shutil, subprocess, sys
E, HERE, what = os.environ, os.path.dirname(os.path.abspath(__file__)), sys.argv[1]
N, B = E["HS_W"], E["HS_BASE"]
def py(tree, *a, prev="1"):
    env = dict(E, HS_T=tree, HS_PREVIEWS=prev, PYTHONPATH=tree + ":" + E["HS_ENG" if tree == N else "HS_BASE_ENG"])
    try: r = subprocess.run([sys.executable, *a], cwd=tree, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=900)
    except subprocess.TimeoutExpired: return "TIMEOUT", ["TIMEOUT"]
    return r.returncode, r.stdout.splitlines()
def lines(o): return [x[:560] for x in o if x.startswith(("RESULT", "PRODUCT"))] or o[-4:]
if what in ("even", "time"):
    for s in range(101, 113) if what == "even" else range(5):
        for t in (N, B):
            rc, o = py(t, HERE + "/us2_one.py", what, str(s))
            for l in lines(o): print("ours" if t == N else "base", l, flush=True)
if what == "pr":
    for f in ("pr413_dup", "pr413_jump", "pr529_steps", "pr600_dup"):
        for t in (N, B):
            shutil.copy(f"{HERE}/{f}.py", f"{t}/tests/test_{f}.py")
            rc, o = py(t, f"tests/test_{f}.py", prev="0")
            print("RESULT", f, "ours" if t == N else "base", "exit", rc, "passed", sum(x.startswith("PASS") for x in o), [x[:150] for x in o if "FAIL" in x][:9] or o[-1:], flush=True)
if what == "fault":
    P = N + "/hindsight/bl/runtime.py"; S = open(P, encoding="utf-8").read()
    F = [("copy after a stroke", "            _take_mesh(uid, ou)\n            return step", "            _STATES[uid] = _STATES[ou]\n            return step"),
         ("copy at the first look", "                _take_mesh(uid, ou)\n                if stroked", "                _STATES[uid] = _STATES[ou]\n                if stroked"),
         ("another number of points", 'and len(me.vertices) != st.counts.get("POINT"):', "and False:"),
         ("the owner's values", "mine.values if mine is not None else None", "st.values"),
         ("no topology", "    new._topo = st._topo\n", "")]
    for name, a, b in [("none", "", "")] + F:
        assert not a or S.count(a) == 1, name
        open(P, "w", encoding="utf-8").write(S.replace(a, b) if a else S)
        rc, o = py(N, "tests/test_bl_linked_dup.py", prev="0")
        print("RESULT FAULT", name, "exit", rc, [x[:130] for x in o if "FAIL" in x][:3], flush=True)
print("RESULT LAB END", flush=True)
