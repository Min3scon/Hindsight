"""s2_lab.py PART: play I/N | files | suite I/N | attack NAMES | fault | price. RESULT lines, the last one RESULT END."""
import os, re, shutil, statistics, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)); SEP = os.pathsep
W, B = os.environ["HS_W"], os.environ.get("HS_BASE", "")
TREES = {"base": (B, os.environ.get("HS_BASE_ENG", "")), "ours": (W, os.environ["HS_ENG"])}
VER = "%d.%d" % sys.version_info[:2]
PLANS = """Lbm30 Lbw Lbow Lbvw LbMobw LbTcobw LTcbow Lb!obw Lb!o@bow Lb!o@obw L-b+ow Lb-ow+mw L#bmow LbsRow LbosRbow LXw LbXw LEbw LbEow LZw
Lbo12040sburu0R12040 pLbo12040sSburu0R12040buru012040sR12040""".split()


def sh(tree, seed, *cmd, T_=600, **more):
    w, eng = TREES[tree] if tree in TREES else (tree, os.environ["HS_ENG"])
    env = dict(os.environ, HS_W=HERE, PYTHONPATH=w + SEP + eng, BROWSER="true", REAL="2", SEED=str(seed), PYTHONHASHSEED=str(int(seed) * 7 + 3), **more)
    try: r = subprocess.run([sys.executable, *cmd], env=env, cwd=HERE, capture_output=True, text=True, errors="replace", timeout=T_)
    except subprocess.TimeoutExpired: return "timeout", []
    return r.returncode, (r.stdout + r.stderr).splitlines()


def play(tree, plan, seed, **more):
    rc, out = sh(tree, seed, "s2_shape.py", TREES[tree][0], plan, *(["previews"] if seed % 2 else []), **more)
    L = [x[7:] for x in out if x.startswith("RESULT")]
    if len(L) < 2: return None, ["DIED rc %s %s" % (rc, out[-3:])]
    return L[0], L[1:]


def count(L):
    n = lambda k: sum(k in x for x in L)
    return dict(places=len(L), wrong=n(" WRONG"), never=n("NEVER MADE"), double=n(" DOUBLE"), lost=n(" LOST"), made=n(" MADE ["), cut=n(" CUT ["), shared=n("SHAREDACROSS"), raised=n("RAISED") + n("DIED"))


def main(part, *a):
    if part == "play":
        i, n = map(int, a[0].split("/")); jobs = [(p, s, t) for p in PLANS for s in range(1, 6) for t in TREES][:]
        jobs = [j for j in jobs if (PLANS.index(j[0])) % n == i]
        with ThreadPoolExecutor(4) as ex: res = dict(zip(jobs, ex.map(lambda j: play(j[2], j[0], j[1]), jobs)))
        print("RESULT trees", {t: next((r[0] for j, r in res.items() if j[2] == t and r[0]), None) for t in TREES})
        for p in dict.fromkeys(j[0] for j in jobs):
            for t in TREES:
                C = [count(res[p, s, t][1]) for s in range(1, 6)]
                print("RESULT PLAN", p, t, {k: [c[k] for c in C] if len({c[k] for c in C}) > 1 else C[0][k] for k in C[0] if k == "places" or any(c[k] for c in C)})
            bad = [x for s in range(1, 6) for x in ["seed %d" % s, *res[p, s, "ours"][1]] if re.search(" WRONG| DOUBLE| LOST| CUT|RAISED|DIED|SHAREDAC", x)]
            for x in bad[:5]: print("RESULT    ", re.sub(r"\(\(.*?\)\)|\(\(.*?\),\)", "", re.sub(r"\s+", " ", x))[:230])
    elif part == "files":        # files the base recorded with the doubled step, opened by both
        for plan in ("Lbms", "LbmosS"):
            for s in (1, 2, 3):
                d = tempfile.mkdtemp(); play("base", plan, s, S2_DIR=d); r = {}
                for t in TREES: r[t] = [re.sub(r"\s+", " ", x) for x in play(t, "Fwbow", s, S2_FILE=d + "/one/x.blend")[1]]
                diff = [(x[:200], y[:200]) for x, y in zip(r["base"], r["ours"]) if x != y]
                print("RESULT FILE", plan, "seed", s, "lines", len(r["base"]), len(r["ours"]), "differ", len(diff), {t: count(r[t]) for t in TREES}, *diff[:3])
    elif part == "suite":
        os.environ["HS_PREVIEWS"] = "1"
        subprocess.run([sys.executable, os.path.join(HERE, "k13_suite.py"), *a], check=False)
    elif part == "attack": subprocess.run([sys.executable, os.path.join(HERE, "ss_play.py"), *a], check=False)
    elif part == "fault":
        F = [("unplanted", "runtime.py", "", ""), ("no call", "runtime.py", "    st = datarec.takes_over(obj, uid, step) or st", "    pass"),
             ("mark not handed on", "datarec.py", "        _MESH_DIRTY.discard(was)\n        _MESH_DIRTY.add(uid)\n    _MESH_OWNER", "        _MESH_DIRTY.discard(was)\n    _MESH_OWNER"),
             ("old state not handed on", "datarec.py", "        _rt()._take_mesh(uid, was)", "        pass"),
             ("state read again", "datarec.py", "_MESH_OF[uid] = uid, [uid], ptr", "was = uid, [uid], was")]
        for name, f, x, y in F:
            t = tempfile.mkdtemp() + "/t"; shutil.copytree(W, t, ignore=shutil.ignore_patterns(".git"))
            p = os.path.join(t, "hindsight", "bl", f); o = open(p, encoding="utf8").read(); assert not x or o.count(x) == 1, name
            open(p, "w", encoding="utf8").write(o.replace(x, y) if x else o)
            rc, out = sh(t, 2, t + "/tests/test_bl_linked_dup.py")
            print("RESULT FAULT", name, "rc", rc, "PASS", sum(l.startswith("PASS") for l in out), [l[:120] for l in out if "Error:" in l and "freed" not in l][:2], flush=True)
    elif part == "price":
        what = a[0]
        print("RESULT trees", {t: subprocess.run([sys.executable, "-c", "import importlib.util as u; print(u.find_spec('hindsight').origin)"], env=dict(os.environ, PYTHONPATH=TREES[t][0] + SEP + TREES[t][1]), capture_output=True, text=True).stdout.strip() for t in TREES}, flush=True)
        r = {t: [] for t in TREES}
        for i in range(5):
            for t in TREES:
                rc, out = sh(t, i + 1, *(["a5_price.py", "200"] if what == "copies" else ["s2_price.py", what]), T_=100)
                L = [x for x in out if x.startswith(("TIME", "STEPS"))]
                T = [x for x in L if x.startswith("TIME")]
                r[t].append(list(map(float, T[0].split()[1:])) if T else None)
                print("RESULT ONE", what, i, t, rc, L or out[-4:], flush=True)
        for t in TREES:
            ok = [x for x in r[t] if x]
            print("RESULT PRICE", what, t, "runs", len(ok), "copies: quiet tick, tick after a move, jump of one, tick after it, jump over all, save | else: first stroke, later strokes, next operation ms, peak MB", [round(statistics.median(c), 3) for c in zip(*ok)], flush=True)
    print("RESULT END", flush=True)


if __name__ == "__main__": main(*sys.argv[1:])
