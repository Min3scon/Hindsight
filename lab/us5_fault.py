"""us5_fault.py: test_bl_linked_dup on the tree, then with each planted fault (the file is put back)"""
import os, subprocess, sys
N = os.environ["HS_W"]; P = os.path.join(N, "hindsight", "bl", "runtime.py"); S = open(P, encoding="utf-8", newline="").read()
nl = "\r\n" if "\r\n" in S else "\n"
F = [("none", "", ""),
     ("1 one table after a stroke", "            _take_mesh(uid, ou)\n            return step", "            _STATES[uid] = _STATES[ou]\n            return step"),
     ("2 one table at the first look", "                _take_mesh(uid, ou)\n                if stroked", "                _STATES[uid] = _STATES[ou]\n                if stroked"),
     ("3 no packed topology", "    new._topo = st._topo\n", ""),
     ("4 another number of points", 'and len(me.vertices) != st.counts.get("POINT"):', "and False:")]
try:
    for name, a, b in F:
        a, b = a.replace("\n", nl), b.replace("\n", nl)
        assert not a or S.count(a) == 1, name
        open(P, "w", encoding="utf-8", newline="").write(S.replace(a, b) if a else S)
        env = dict(os.environ, PYTHONPATH=N + os.pathsep + os.environ["HS_ENG"], PYTHONDONTWRITEBYTECODE="1", BROWSER="true")
        r = subprocess.run([sys.executable, "tests/test_bl_linked_dup.py"], cwd=N, env=env, capture_output=True, text=True, errors="replace", timeout=300)
        o = (r.stdout + r.stderr).splitlines()
        print("RESULT FAULT", name, "exit", r.returncode, "pass", sum(x.startswith("PASS") for x in o), [x[:110] for x in o if x.startswith("FAIL ")], [x[:160] for x in o if "Error:" in x][:2], flush=True)
finally:
    open(P, "w", encoding="utf-8", newline="").write(S)
