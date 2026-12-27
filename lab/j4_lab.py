"""j4_lab.py pairs [previews] | price | anything rs5_lab.py knows. Only RESULT lines count."""
import json, os, statistics, subprocess, sys
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
mode, *a = sys.argv[1:]
T = {"base": (E["HS_BASE"], E["HS_BASE_ENG"]), "join": (E["HS_W"], E["HS_ENG"])}
def run(w, *x):
    env = dict(E, PYTHONPATH=os.pathsep.join(T[w]), BROWSER="true", **({"HS_PREVIEWS": "1"} if "previews" in a else {}))
    r = subprocess.run([sys.executable, HERE + "/j4_play.py", T[w][0], *x], env=env, cwd=T[w][0], capture_output=True, text=True, errors="replace", timeout=900)
    o = [json.loads(l.split(" ", 1)[1]) for l in r.stdout.splitlines() if l.startswith(("PLAY ", "ONE "))]
    return o[0] if o else {"BROKEN": (r.stdout + r.stderr)[-600:], "rc": r.returncode}
if mode == "pairs":
    for n, sha in (("paths", "a3787609a5805212761bfe40f3cb63d8925a4373"), ("undo", "4762ccb45d6c5d4a733e7dcde676bfc535a07542"), ("slider", "f60af44dcaa5dfe30c848bb8f73cd24ee05d9c28")):
        d = E["HS_OUT"] + "/../tree_" + n
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run(["git", "-C", d, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", sha], check=True)
        subprocess.run(["git", "-C", d, "checkout", "-q", "FETCH_HEAD"], check=True)
        T[n] = (os.path.realpath(d), E["HS_ENG"])
    for p in ("paths+undo", "paths+slider", "undo+slider", "all"):
        for seed in "123":
            g = {w: run(w, "pair", p, seed) for w in T}
            for w in g: print("RESULT pair", p, seed, w, {k: v for k, v in g[w].items() if k != "log"}, flush=True)
            print("LOG", p, seed, json.dumps({w: x.get("log") for w, x in g.items()}), flush=True)
            bad = [(k, w) for w in g if w != "join" for k in ("made", "cut", "changed", "wrong", "nostep") if g["join"].get(k, 999) > g[w].get(k, 0)]
            print("RESULT verdict", p, seed, "WORSE than " + str(bad) if bad else "right: not worse than any", flush=True)
elif mode == "price":
    got = {"base": [], "join": []}
    for i in range(5):
        for w in got: got[w].append(run(w, "price"))
    print("RESULT price", got["base"][0], flush=True)
    for k in ("jump", "stroke", "undo"):
        b, j = (statistics.median(x.get(k, -1) for x in got[w]) for w in ("base", "join"))
        print("RESULT price 500", k, "base", b, "join", j, "%+.1f %%" % ((j / b - 1) * 100), flush=True)
else:
    os.execv(sys.executable, [sys.executable, HERE + "/rs5_lab.py", mode, *a])
