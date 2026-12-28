# so3_lab.py suite I N | tests FILE[:TEST,TEST] ...
# suite: every test file of the product, part I of N; each red file also on the base. Every red TEST with its docstring, assert and what it got.
import ast, glob, os, re, subprocess, sys, time
W, B, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]


def run(tree, f, tag, sec):
    eng = os.environ["HS_ENG" if tree == W else "HS_BASE_ENG"]
    e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=f"{OUT}/../res/{tag}-{f}")
    os.makedirs(e["BLENDER_USER_RESOURCES"], exist_ok=True)
    log = f"{OUT}/{tag}-{f}.txt"
    t = time.time()
    with open(log, "w", encoding="utf-8") as o:
        p = subprocess.Popen([sys.executable, "-u", f"{tree}/tests/{f}"], cwd=tree, stdout=o, stderr=subprocess.STDOUT, env=e)
        try:
            rc = p.wait(sec)
        except subprocess.TimeoutExpired:
            p.kill(); rc = "TIMEOUT"
    lines = open(log, encoding="utf-8", errors="replace").read().splitlines()
    red = [l.split()[1].strip(":") for l in lines if re.match(r"FAIL\s+test_\w+", l)]
    ok = sum(l.startswith("PASS") for l in lines)
    if rc == 0 and not red:
        os.remove(log)
    return rc, ok, red, lines, round(time.time() - t)


def show(tree, f, tag, lines, red):
    docs = {n.name: ast.get_docstring(n) or "" for n in ast.walk(ast.parse(open(f"{tree}/tests/{f}", encoding="utf-8").read())) if isinstance(n, ast.FunctionDef)}
    seg, cur = {}, None
    for l in lines:
        if l.startswith("start "): cur = l.split()[1]
        seg.setdefault(cur, []).append(l)
    for t in red:
        s = seg.get(t, [])
        print("RED", tag, f, t)
        print("   doc:", " ".join(docs.get(t, "").split())[:300])
        own = [i for i, l in enumerate(s) if re.search(r'File ".*/tests/', l)]
        for i in own[-3:]:
            print("   at:", re.sub(r'.*/tests/', "", s[i])[:90], "|", (s[i + 1] if i + 1 < len(s) else "").strip()[:300])
        for l in [l for l in s if re.match(r"\s*\w*(Error|Exception|Interrupt)\b", l)][-2:]:
            print("   got:", l.strip()[:900])


def one(f, sec):
    rc, ok, red, lines, t = run(W, f, "ours", sec)
    if rc == 0 and not red:
        return
    b = run(B, f, "base", sec) if os.path.exists(f"{B}/tests/{f}") else ("NOT THERE", 0, [], [], 0)
    new = [r for r in red if r not in b[2]]
    print("FILE", f, "ours rc", rc, "pass", ok, "red", len(red), f"{t}s", "| base rc", b[0], "pass", b[1], "red", len(b[2]), f"{b[4]}s", "| new", len(new), flush=True)
    if not red:
        print("   END:", " / ".join(x[:160] for x in lines[-6:]))
    for r in [r for r in red if r in b[2]]:
        print("BOTH", f, r)
    show(W, f, "ours", lines, new)
    sys.stdout.flush()


print("PRODUCT", W, B, "seed", os.environ.get("PYTHONHASHSEED"), flush=True)
if sys.argv[1] == "previews": os.environ["HS_PREVIEWS"] = "1"
if sys.argv[1] in ("suite", "previews"):
    i, n = int(sys.argv[2]), int(sys.argv[3])
    for f in sorted(os.path.basename(x) for x in glob.glob(W + "/tests/test_*.py"))[i::n]:
        one(f, 700)
    print("END", sys.argv[1], i, n)
else:
    for f in sys.argv[2:]:
        one(f, 800)
    print("END files", *sys.argv[2:])
