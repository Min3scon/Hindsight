"""one lab part; prints only the lines that say something"""
import os, shutil, statistics, subprocess, sys
here, out = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_OUT"]
W, B, E, F = (os.environ[k] for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG"))


def go(name, tree, eng, script, *args):
    env = dict(os.environ, HS_TREE=tree, PYTHONPATH=os.pathsep.join((tree, eng)))
    try:
        r = subprocess.run([sys.executable, script, *args], env=env, capture_output=True, text=True, errors="replace", timeout=1200, cwd=tree)
        t = r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        t = "TIMEOUT " + str(e.stdout)[-2000:]
    open(os.path.join(out, name + ".txt"), "w").write(t)
    return t


def test(name, tree, eng, f):
    t = go(name, tree, eng, os.path.join(tree, "tests", f + ".py"))
    print(name, f, *([x[:200] for x in t.splitlines() if "FAIL" in x or "Error" in x or "passed" in x or x.startswith(("OK", "INFO"))][-9:] or [t[-300:]]), sep="\n  ", flush=True)


what, args = sys.argv[1], sys.argv[2:]
if what == "price":
    rows = {}
    for i in range(5):
        for name, tree, eng in ("new", W, E), ("base", B, F):
            t = go(f"price_{name}{i}", tree, eng, os.path.join(here, "ab5_price.py"), args[0])
            x = next((x for x in t.splitlines() if x.startswith("RESULT")), None)
            if x is None or tree not in t:
                print(name, t[-500:], flush=True)
                continue
            w = x.split()[3:]
            for k, v in zip(w[::2], w[1::2]):
                rows.setdefault(k, {}).setdefault(name, []).append(float(v))
    for k, d in rows.items():
        n, b = (statistics.median(d.get(x, [0])) for x in ("new", "base"))
        print("PRICE", args[0], k, "new %.4f base %.4f diff %.4f (%.1f %%)" % (n, b, n - b, 100 * (n - b) / b if b else 0), d, flush=True)
if what == "test":
    for f in args:
        test("new", W, E, f)
if what == "both":
    for f in args:
        test("new", W, E, f)
        test("base", B, F, f)
if what == "trace":
    print("\n".join(x[:1100] for x in go("trace", W, E, os.path.join(here, "ab5_trace.py")).splitlines() if x.startswith("RESULT") or "Error" in x))
if what == "mut":       # the new tests without their cures
    for name, f, a, b in (("noclamp", "adapters/keyed.py", "min(max(x, r.hard_min), r.hard_max)", "x"), ("nofail", "runtime.py", "datarec.let_drivers_run()       # #912", "pass  # #912"),
                          ("nofailg", "runtime.py", "                        datarec.let_drivers_run()\n", "                        pass\n")):
        X = os.path.join(out, "..", "mut_" + name)
        shutil.copytree(W, X)
        p = os.path.join(X, "hindsight/bl", f)
        s = open(p, encoding="utf-8").read()
        assert s.count(a) == 1, (name, s.count(a))
        open(p, "w", encoding="utf-8").write(s.replace(a, b))
        test(name, os.path.abspath(X), E, "test_bl_keyed_number")
if what == "probe":
    print("\n".join(x for x in go("probe", W, E, os.path.join(here, "ab5_probe.py")).splitlines() if "PROBE" in x or "Error" in x))
if what == "say":
    os.environ["HS_MOVIE"] = "1" if args else ""
    rows = {}
    for name, tree, eng in ("new", W, E), ("base", B, F):
        for x in go("say_" + name, tree, eng, os.path.join(here, "ab3_say.py")).splitlines():
            if x.startswith("RESULT") and x.count("|") >= 2 and "MADE Ch" not in x:
                a, b, c = x[7:].split("|", 2)
                rows.setdefault((a.strip(), b.strip()), {})[name] = c.strip()
    for (g, r), d in rows.items():
        n, b = d.get("new"), d.get("base")
        print(g, "|", r, "|", n, "" if n == b else "  <- BASE: %s" % b)
if what == "dbg":
    print("\n".join(x[:420] for x in go("dbg", W, E, os.path.join(here, "ab5_dbg.py")).splitlines() if "DBG" in x or "Error" in x))
