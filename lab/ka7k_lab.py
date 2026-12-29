# ka7g_lab.py suite I N | tests FILE[:TEST,TEST] ...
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
    for tree in (W, B):         # values of three tests, in both trees
        path = f"{tree}/tests/{f}"
        if not os.path.exists(path): continue
        x = open(path, encoding="utf-8").read()
        for a, b in (("        bad += [f\"{name}: {w}\" for w in s.wrong if w.startswith(\"opened, 3:\")]", "        print('KJ', name, s.wrong, [(e.meta.get('label'), e.kind) for e in s.history().entries])\n"),
                     ("            at = click(c)\n        if at !=", "            at = click(c); print('KJ', clicks, c, at)\n        if at !=")):
            i = x.find(a)
            if i >= 0:
                x = x[:i] + (b + x[i:] if b.endswith("\n") else b + x[i + len(a):])
        open(path, "w", encoding="utf-8").write(x)
    rc, ok, red, lines, t = run(W, f, "ours", sec)
    for l in [l for l in lines if l.startswith("KJ")][:60]: print("ours", f[8:-3], l[:420])
    print("OURS", f, "rc", rc, "PASS", ok, "red", red, f"{t}s", flush=True)
    if rc == 0 and not red:
        return
    b = run(B, f, "base", sec) if os.path.exists(f"{B}/tests/{f}") else ("NOT THERE", 0, [], [], 0)
    for l in [l for l in b[3] if l.startswith("KJ")][:60]: print("base", f[8:-3], l[:420])
    new = [r for r in red if r not in b[2]]
    print("FILE", f, "ours rc", rc, "pass", ok, "red", len(red), f"{t}s", "| base rc", b[0], "pass", b[1], "red", len(b[2]), f"{b[4]}s", "| new", len(new), flush=True)
    if not red:
        print("   END:", " / ".join(x[:160] for x in lines[-6:]))
    for r in [r for r in red if r in b[2]]:
        print("BOTH", f, r)
    show(W, f, "ours", lines, new)
    sys.stdout.flush()


if sys.argv[1] == "suite":
    i, n = int(sys.argv[2]), int(sys.argv[3])
    for f in sorted(os.path.basename(x) for x in glob.glob(W + "/tests/test_*.py"))[i::n]:
        one(f, 700)
    print("END suite", i, n)
else:
    for f in [os.path.basename(x) for a in sys.argv[2:] for x in sorted(glob.glob(W + "/tests/" + a))]:
        one(f, 800)
    print("END files", *sys.argv[2:])
