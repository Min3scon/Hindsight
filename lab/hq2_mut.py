"""hq2_mut.py N N ...: fault N planted into a copy of the tree, the tests run over it (0 = no fault)"""
import os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
W = os.environ["HS_W"]; OUT = os.environ["HS_OUT"]
DR, RT, LO = "hindsight/bl/datarec.py", "hindsight/bl/runtime.py", "hindsight/bl/adapters/loose.py"
FILES = ["undo_quiet", "t1_real_undo", "undo_base", "crash_waits", "material_name_back"]
M = {
 0: ("none", RT, "", ""),
 1: ("take_shown never called", RT, "    if shown:\n        datarec.take_shown", "    if False:\n        datarec.take_shown"),
 2: ("take_shown for every step", RT, "    if shown:\n        datarec.take_shown", "    if True:\n        datarec.take_shown"),
 3: ("take_shown in Edit Mode only", RT, "    if shown:\n        datarec.take_shown", "    if shown and mode == 'EDIT':\n        datarec.take_shown"),
 4: ("a stroke that ends as shown stays silent", RT, "datarec.capture(obj), step) and not stroked:", "datarec.capture(obj), step):"),
 5: ("not tracked data taken too", DR, "_data_diff(st.values, new) if is_tracked(obj) else {}\n    if changes and (\"rna\"", "_data_diff(st.values, new)\n    if changes and (\"rna\""),
 6: ("taken with another mesh on the object too", DR, "    if changes and (\"rna\", \"data\") not in changes:", "    if changes:"),
 7: ("the state stays the old one", DR, "c in changes.items() if a == b}))\n        st.values = new", "c in changes.items() if a == b}))"),
 8: ("only the first adapter's values", DR, "        for a in dict.fromkeys(k[0] for k in changes):\n            step.records", "        for a in list(dict.fromkeys(k[0] for k in changes))[:1]:\n            step.records"),
 9: ("state new, no record", DR, "            step.records.append(DataChange(a, step.target, {p: c for (b, p), c in changes.items() if a == b}))\n        st.values = new", "            pass\n        st.values = new"),
 10: ("as_shown doesn't look at the mesh", DR, "(step is None or was[1] and rt._inverse_matches(step, was[1], _state(uid), False))", "True"),
 11: ("a value changed in a sculpt mode: mesh not read again", DR, "        rt._DIRTY[uid] = 0.0                # a value", "        pass                # a value"),
 12: ("the id of what was taken away is forgotten again", LO, "            _remove(_LOOSE_COLL.get(kind, kind), idb)\n        except", "            idmap.unnote(idb)\n            _remove(_LOOSE_COLL.get(kind, kind), idb)\n        except"),
}
def one(n):
    name, f, a, b = M[n]
    d = tempfile.mkdtemp(prefix="hq2_%d_" % n); T = d + "/t"
    shutil.copytree(W, T, ignore=shutil.ignore_patterns(".git"))
    s = open(T + "/" + f, encoding="utf-8").read()
    if n:
        assert s.count(a) == 1, (n, s.count(a))
        open(T + "/" + f, "w", encoding="utf-8", newline="\n").write(s.replace(a, b))
    e = dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONPATH=T + os.pathsep + os.environ["HS_ENG"], HS_TREE=T)
    out = []
    for x in FILES:
        try:
            p = subprocess.run([sys.executable, T + "/tests/test_bl_%s.py" % x], cwd=T, env=e, capture_output=True, text=True, errors="replace", timeout=700)
            o, rc = p.stdout + p.stderr, p.returncode
        except subprocess.TimeoutExpired: o, rc = "", "TIMEOUT"
        bad = [l[:130] for l in o.splitlines() if l.startswith("FAIL")]
        out.append("%s %s%s" % (x, "ok" if rc == 0 and not bad and "PASS " in o else "RED rc %s" % rc, "".join("\n      " + l for l in bad[:2])))
        open("%s/%d-%s.txt" % (OUT, n, x), "w").write(o[-8000:])
    red = [l for l in out if "RED" in l]
    return "RESULT %d %s: %s" % (n, name, "NOTICED\n    " + "\n    ".join(red) if red else "not noticed")
if __name__ == "__main__":
    if sys.argv[1] == "check":
        for n, (name, f, a, b) in M.items():
            print(n, not n or open(W + "/" + f, encoding="utf-8").read().count(a))
    else:
        with ThreadPoolExecutor(3) as ex:
            for r in ex.map(one, map(int, sys.argv[1:])): print(r, flush=True)
