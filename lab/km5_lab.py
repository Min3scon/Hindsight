"""probe | kinds | file SEED... | price N | prof | fault NAME | tests FILE... | suite K/N PREVIEWS"""
import glob, os, re, subprocess, sys
E = os.environ; W, B = E["HS_W"], E["HS_BASE"]; ENG = {W: E["HS_ENG"], B: E["HS_BASE_ENG"]}; HERE = os.path.dirname(os.path.abspath(__file__))
say = lambda *x: print("RESULT", *x, flush=True)


def go(tree, path, sec=900, **more):
    env = dict(E, PYTHONPATH=tree + ":" + ENG[tree], HS_T=tree, HINDSIGHT_VERIFY="1", BROWSER="true", **more)
    try:
        r = subprocess.run([sys.executable, "-u", path], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=sec); return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        return "TIMEOUT", (e.stdout or b"").decode(errors="replace")


def test(tree, f, **more):
    rc, o = go(tree, tree + "/tests/" + f, **more); ls = o.splitlines()
    red = [x[:300] for x in ls if "FAIL " in x or x.startswith("LOST")]
    return rc == 0 and not red and "PASS " in o, rc, sum(x.startswith("PASS") for x in ls), red[:12] + [x[:420] for x in ls if re.match(r"\s*\w*(Error|Exception)\b", x)][:12] if red or rc else ""


for t in (W, B):
    say("TREE", subprocess.run([sys.executable, "-c", "import importlib.util as u; print(u.find_spec('hindsight').origin)"], env=dict(E, PYTHONPATH=t + ":" + ENG[t]), capture_output=True, text=True).stdout.strip(),
        subprocess.run(["git", "-C", t, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(), "hash", E.get("PYTHONHASHSEED"))
what, a = sys.argv[1], sys.argv[2:]
F = "test_bl_keyed_by_hand.py"
FAULTS = {"light": ("datarec.py", "            if uid in _HELD:\n                _forget_read()", "            if False:\n                _forget_read()"),
          "shown": ("datarec.py", "if orig.session_uid not in adapters.drivers.STOOD and", "if False and"),
          "played": ("adapters/drivers.py", "        STOOD.update(", "        dict().update(")}
if what in ("probe", "kinds"):
    rc, o = go(W, HERE + f"/km5_{what}.py"); print("\n".join(x for x in o.splitlines() if x.startswith("RESULT") or "Error" in x)); say("END", what, rc)
elif what == "file":
    for s in a: say("FILE seed", s, *test(W, F, PYTHONHASHSEED=s))
elif what == "price":
    for i in range(int(a[0])):
        for t in (W, B): print("\n".join(x for x in go(t, HERE + "/km5_price.py")[1].splitlines() if x.startswith("RESULT") or "Error" in x), flush=True)
elif what == "prof":
    for t in (W, B): print("\n".join(x for x in go(t, HERE + "/km5_price.py", HS_PROF="1")[1].splitlines() if x.startswith("RESULT") or "Error" in x), flush=True)
elif what == "fault":
    f, old, new = FAULTS[a[0]]; p = W + "/hindsight/bl/" + f; x = open(p, encoding="utf-8").read(); assert x.count(old) == 1, x.count(old)
    open(p, "w", encoding="utf-8").write(x.replace(old, new)); say("FAULT", a[0], *test(W, F))
elif what == "tests":
    for f in a: say("TEST", f, *test(W, f))
elif what == "suite":
    (k, n), pv, bad = map(int, a[0].split("/")), {"HS_PREVIEWS": "1"} if a[1] == "1" else {}, 0
    files = sorted(map(os.path.basename, glob.glob(W + "/tests/test_*.py")))[k::n]
    for f in files:
        r = test(W, f, **pv)
        if not r[0]:
            bad += 1; say("RED", f, *r)
            say("  on the base", *(test(B, f, **pv) if os.path.exists(B + "/tests/" + f) else ["not there"])); say("  ours again", *test(W, f, PYTHONHASHSEED="4711", **pv))
    say("END suite", a, "files", len(files), "red", bad)
