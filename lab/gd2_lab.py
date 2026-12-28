"""gd2_lab.py suite I N [previews] | evp A B | price | silent : only RESULT lines count."""
import collections, glob, json, os, statistics, subprocess, sys, time
E, HERE, T0 = os.environ, os.path.dirname(os.path.abspath(__file__)), time.time()
T = {"cure": (E["HS_W"], E["HS_ENG"]), "base": (E["HS_BASE"], E["HS_BASE_ENG"])}
LOG = os.path.abspath(os.path.join(E["HS_OUT"], "words.jsonl"))
mode, *a = sys.argv[1:]


def patch():
    p = T["cure"][0] + "/hindsight/core/history.py"; s = open(p, encoding="utf-8").read(); k = "                self.wrong = e.seq, new is not None\n"
    if "hs_guard_log" in s: return
    assert s.count(k) == 1
    open(p, "w", encoding="utf-8").write(s.replace(k, k + "                import hs_guard_log; hs_guard_log.word(self, e, new, t)\n"))
    p = T["cure"][0] + "/hindsight/bl/runtime.py"
    open(p, "a", encoding="utf-8").write("\nimport hs_guard_log\nhs_guard_log.install(globals())\n")


def run(w, *cmd, prev=False, t=900, **more):
    env = dict(E, PYTHONPATH=os.pathsep.join((*T[w], HERE)), BROWSER="true", HS_GUARD_LOG=LOG, **({"HS_PREVIEWS": "1"} if prev else {}), **more)
    try:
        r = subprocess.run([sys.executable, *cmd], env=env, cwd=T[w][0], capture_output=True, text=True, errors="replace", timeout=t)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return "TIMEOUT", ""


def failed(o):
    return sorted({n for l in o.splitlines() if l.startswith("FAILED:") for n in l[8:].replace(",", " ").split()})


def words(since=0):
    rows = [json.loads(l) for l in open(LOG)][since:] if os.path.exists(LOG) else []
    return len(rows), dict(collections.Counter((r["file"] + " " + r["test"] + (" sums" if r["sums"] else " file") + (" anew" if r["anew"] else " stays")) for r in rows))


if mode == "suite":
    patch(); prev = "previews" in a; green, seen = 0, 0
    for f in sorted(glob.glob(T["cure"][0] + "/tests/test_bl_*.py") + glob.glob(T["cure"][0] + "/tests/test_core_*.py") + glob.glob(T["cure"][0] + "/tests/t1_*.py"))[int(a[0])::int(a[1])]:
        n = os.path.basename(f)
        if n == "t1_gate_lib.py": continue
        if time.time() - T0 > 1560: print("RESULT NOT RUN", n, flush=True); continue
        rc, o = run("cure", f, prev=prev); k, w = words(seen); seen += k
        if w: print("RESULT WORD", n, json.dumps(w), flush=True)
        if not rc: green += 1; continue
        rb, ob = run("base", f.replace(T["cure"][0], T["base"][0]), prev=prev) if os.path.exists(f.replace(T["cure"][0], T["base"][0])) else ("none", "")
        print("RESULT red", n, "rc", rc, failed(o), "| base rc", rb, failed(ob), "" if failed(o) == failed(ob) and failed(o) else o[-300:].replace("\n", " / "), flush=True)
    print("RESULT suite", *a, "green", green, "words", seen, flush=True)
elif mode == "evp":
    patch(); want = int(a[1]) - int(a[0]) + 1
    for w in T:
        o = run(w, HERE + "/gd2_ev.py", T[w][0], "all", a[0] + "-" + a[1], prev=True, t=1600, HS_GUARD_WHO="1")[1]
        ev = [json.loads(l[15:]) for l in o.splitlines() if l.startswith("RESULT evening {")]
        print("RESULT ev", w, "played", len(ev), "of", want, sorted({l[15:] for l in o.splitlines() if l.startswith("RESULT product")}), "links", sum(e["links"] for e in ev), "steps", sum(e["steps"] for e in ev), "garbage", {e["seed"]: e["first"]["garbage"] for e in ev if "garbage" in e["bad"]},
              "bad", {e["seed"]: e["bad"] for e in ev if e["bad"]}, "" if ev else o[-900:], flush=True)
    n, c = words(); print("RESULT words", n, json.dumps(c), flush=True)
    who = collections.Counter(json.dumps([json.loads(l)["who"], json.loads(l)["sums"]]) for l in open(LOG)) if n else {}
    for k, v in collections.Counter(who).most_common(12): print("RESULT who", v, k, flush=True)
elif mode in ("price", "silent"):
    if mode == "silent":
        patch(); rc, o = run("cure", HERE + "/gd2_silent.py", T["cure"][0]); print("\n".join(l for l in o.splitlines() if l.startswith(("RESULT", "GUARDWORD"))) or o[-900:], "RESULT rc", rc, flush=True); sys.exit()
    got = {}
    for i in range(5):
        for w in ("base", "cure"):
            o = run(w, HERE + "/gd2_price.py", T[w][0])[1]; l = [l for l in o.splitlines() if l.startswith("ONE ")]
            if not l: print("RESULT price BROKEN", w, o[-900:], flush=True); sys.exit(1)
            for k, v in json.loads(l[0][4:]).items(): got.setdefault(k, {"base": [], "cure": []})[w].append(v)
    for k, v in got.items():
        b, c = statistics.median(v["base"]), statistics.median(v["cure"]); print("RESULT price", k, v, f"middle {b:.2f} -> {c:.2f} ms, {100 * (c - b) / b:+.1f} %", flush=True)
