# ml_t.py [swap|swapd|trace|only=NAME]... PATTERN... : runs the repo's tests whose file name holds a pattern, one short line each
import glob, os, re, subprocess, sys, tempfile
W = os.environ["HS_W"]; a = sys.argv[1:]


def edit(name, x, y):
    f = W + "/hindsight/bl/" + name; t = open(f, encoding="utf-8").read(); assert t.count(x) == 1, (x, t.count(x))
    open(f, "w", encoding="utf-8").write(t.replace(x, y))


PAT, SHOW = "BAD|ROW FAIL|BRANCH", 0
while a[0].startswith(("swap", "trace", "only=")):
    w = a.pop(0)
    if w == "swap":         # the whole-mesh branch: before and after change places
        edit("runtime.py", "for x, b in ((end, multires._BASE[m]), (snap, bases[m])))", "for x, b in ((snap, bases[m]), (end, multires._BASE[m])))")
    if w == "swapd":        # the deltas' branch, for a Multires mesh only
        edit("runtime.py", "            if end.counts != snap.counts or any(k in meshio.TOPO_KEYS", "            if (_o := find_object(m)) is not None and multires.active(_o): differ = [(k, b, a) for k, a, b in differ]; end, snap = snap, end\n            if end.counts != snap.counts or any(k in meshio.TOPO_KEYS")
    if w == "swapl": edit("../core/globaltl.py", "return lo if lo < hi else None", "return lo")     # a number though no place shows the same
    if w == "trace":
        SHOW = 1
        edit("runtime.py", "        if made.kind != DATA or SNAPSHOTS_KEY in made.extra:       # kept is of", "        if bases[m]: print('BRANCH', made.kind, 'same base' if bases[m][0] == multires._BASE[m][0] else 'bases differ', [d.key if hasattr(d, 'key') else '?' for d in made.deltas or ()], flush=True)\n        if made.kind != DATA or SNAPSHOTS_KEY in made.extra:       # kept is of")
        edit("runtime.py", "    name, number, group = _BACK[0]\n", "    name, number, group = _BACK[0]\n    if any(bases.values()) and any((bases[m] is None) != (m not in multires._BASE) for m in kept): print('BRANCH none: Multires came or went', flush=True)\n")
    if w.startswith("only="):
        for f in glob.glob(W + "/tests/test_bl_back_place.py"):
            t = open(f, encoding="utf-8").read()
            open(f, "w", encoding="utf-8").write(re.sub(r"(?m)^H\.run\((?!%s\)).*\n" % w[5:], "", t))
red = 0
for f in sorted({f for p in a for f in glob.glob(W + "/tests/test_*" + p + "*.py")}):
    e = dict(os.environ, PYTHONPATH=W + os.pathsep + os.environ["HS_ENG"], BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    try: r = subprocess.run([sys.executable, f], env=e, cwd=W, capture_output=True, text=True, errors="replace", timeout=900); rc, s = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired: rc, s = "timeout", ""
    red += rc != 0
    print("ML TEST", os.path.basename(f), rc, "" if rc == 0 else [l.strip()[:150] for l in s.splitlines() if "AssertionError" in l or l.startswith(("FAIL", "not ok"))][:3], flush=True)
    if SHOW:
        from collections import Counter
        for k, n in Counter(l for l in s.splitlines() if l.startswith("BRANCH")).items(): print("ML", n, k)
    if rc:
        L = s.splitlines()
        for i, l in enumerate(L):
            if l.startswith("BAD"): print("\n".join("ML " + x[:230] for x in L[i:i + 9]))
        if not any(l.startswith("BAD") for l in L): print("\n".join("ML . " + x[:200] for x in L[-8:]))
sys.exit(red > 0)
