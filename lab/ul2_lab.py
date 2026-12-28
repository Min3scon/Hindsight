# ul2_lab.py suite prev|norm I N | acts | price | fault 1..4      (HS_W = v2/undo-lookup, HS_BASE = v2/keep-all)
import glob, os, shutil, subprocess, sys
W, B = os.environ["HS_W"], os.environ.get("HS_BASE")
HERE = os.path.dirname(os.path.abspath(__file__))
def run(f, env=None, tree=W, sec=1500, args=()):
    e = dict(os.environ, PYTHONPATH=tree + os.pathsep + os.environ.get("HS_ENG" if tree != B else "HS_BASE_ENG", ""), **(env or {}))
    try:
        r = subprocess.run([sys.executable, f, *args], cwd=tree, capture_output=True, text=True, errors="replace", timeout=sec, env=e)
        o, rc = (r.stdout + r.stderr).splitlines(), r.returncode
    except subprocess.TimeoutExpired:
        o, rc = [], "TIMEOUT"
    return rc, sum(l.lstrip().startswith("PASS") for l in o), [l.strip()[:200] for l in o if l.lstrip().startswith("FAIL")], o
what = sys.argv[1]
if what == "suite":
    i, n = int(sys.argv[3]), int(sys.argv[4])
    for f in sorted(glob.glob(W + "/tests/test_*.py"))[i::n]:
        rc, ok, bad, _ = run(f, {"HS_PREVIEWS": "1"} if sys.argv[2] == "prev" else None)
        if rc or bad:
            print("RESULT RED", sys.argv[2], os.path.basename(f), "rc", rc, "pass", ok, "|", " || ".join(bad)[:900], flush=True)
elif what == "acts":
    # the acts file runs from a folder of its own: the tree comes first in PYTHONPATH, and it prints the product it loaded
    for name in "380 535 615 630 632 667 774 972 991 1040 1086 twice".split():
        for tag, tree in (("BASE", B), ("MINE", W)):
            for after in "01":
                os.makedirs("acts/x", exist_ok=True)
                shutil.copy(os.path.join(HERE, "ul2_acts.py"), "acts/x/ul2_acts.py")
                rc, ok, bad, o = run(os.path.abspath("acts/x/ul2_acts.py"), {"AFTER": after}, tree, 240, (name,))
                print("RESULT act", name, tag, "after" if after == "1" else "plain", "GREEN" if ok and not bad else "RED", "rc", rc,
                      [l for l in o if l.startswith("PRODUCT")][:1], next((l.strip()[:230] for l in o if "Error:" in l and "Not freed" not in l), ""), flush=True)
elif what == "price":
    # both trees in turn in the same part, five times: 500 histories, one Ctrl+Z, only what runs in undo_post
    for k in range(5):
        for tag, tree in (("BASE", B), ("MINE", W)):
            rc, ok, bad, o = run(os.path.join(HERE, "ul2_price500.py"), None, tree, 300)
            print("RESULT price", tag, k, "rc", rc, *[l for l in o if l.startswith(("RESULT", "PRODUCT"))], flush=True)
elif what == "fault":
    F = [("runtime.py", "        if _LOOK_AGAIN[0] < 4:\n            return ", "        if False:\n            return "),      # no second look
         ("datarec.py", "for places in (back, ahead) if way < 0 else (ahead, back):", "for places in (ahead, back):"),      # the wrong way first
         ("datarec.py", "    h.cursor = found[0]\n", ""),                                                                  # the slider stays
         ("datarec.py", "    rt._STATES.update(found[1])\n", "")][int(sys.argv[2]) - 1]                                 # the states stay
    shutil.copytree(W, "planted", dirs_exist_ok=True)
    p = "planted/hindsight/bl/" + F[0]
    s = open(p, encoding="utf-8").read()
    assert s.count(F[1]) == 1, F
    open(p, "w", encoding="utf-8").write(s.replace(F[1], F[2]))
    seen = []
    for t in ("undo_place", "bar_drag_undo", "undo_quiet", "undo_base", "far_undo"):
        a = run(os.path.abspath(f"planted/tests/test_bl_{t}.py"), tree=os.path.abspath("planted"))
        b = run(f"{W}/tests/test_bl_{t}.py")
        seen += [x for x in a[2] if x not in b[2]]
    print("RESULT fault", sys.argv[2], "NOTICED" if seen else "NOT NOTICED", seen[:4])
print("RESULT END", *sys.argv[1:])
