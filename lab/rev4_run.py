"""runs rev4_acts.py on the base, the product and copies with a change (ab14_cN.txt: old text, a line ====, new text)"""
import glob, os, shutil, subprocess, sys
W, B, E, F = (os.path.abspath(os.environ[k]) for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG")); here = os.path.dirname(os.path.abspath(__file__))
def py(cmd, t, e, limit=900):
    try: r = subprocess.run([sys.executable, *cmd], capture_output=True, text=True, errors="replace", timeout=limit, cwd=t, env=dict(os.environ, HS_TREE=t, HS_NEW=W, PYTHONPATH=os.pathsep.join((t, e)))); return r.returncode, r.stdout + r.stderr[-700:]
    except subprocess.TimeoutExpired as x: return 99, str(x.stdout)
trees = [("old", B, F), ("new", W, E)]
for p in sorted(glob.glob(os.path.join(here, "rev4_c*.txt"))):
    n = os.path.basename(p)[5:-4]; d = os.path.join(os.path.dirname(W), "t_" + n); shutil.copytree(W, d, ignore=shutil.ignore_patterns(".git"))
    for block in open(p, encoding="utf-8").read().split("\n####\n"):
        f, a, b = block.split("\n====\n"); q = os.path.join(d, f.strip()); s = open(q, encoding="utf-8").read(); assert s.count(a) == 1, (n, a); open(q, "w", encoding="utf-8").write(s.replace(a, b.rstrip("\n")))
    trees.append((n, d, E))
import re, statistics
def near(v, ok): return any(abs(v - x) < .002 for x in ok)
def score(n, x):
    tot = {}; bad = []; steps_ = []
    for l in x.splitlines():
        if not l.startswith("ROW"): continue
        h = l[4:].split(" @@")
        if len(h) < 2: bad.append(l[:160]); continue
        was, cs, made, views = eval(h[1]); k = ("S" if h[0].startswith("17") else "") + h[0].split()[1]; m = len(made)
        if any(x != (1, 0) for x in made): bad.append(h[0] + " made " + str(made))
        for i, (_e, end, _d, down, _u, up, st) in enumerate(views):
            if st != "kept": steps_.append(h[0] + "/" + "F1"[i] + " " + st[6:])
            for w, p, v in [("d", m, end)] + [("d", m - 1 - j, v) for j, v in enumerate(down)] + [("u", 1 + j, v) for j, v in enumerate(up)]:
                sc = ([2 * p] if p else []) + ([2 * p + 1] if p < m else [])
                ok = [was[j] for j in sc] + [cs[j][2 - i] for j in sc if cs[j][0]]
                strict = [was[2 * p] if p else was[1]]
                for name, good in (("fair", near(v, ok)), ("strict", near(v, strict))):
                    if name == "strict" and i: continue
                    c = tot.setdefault((k, "F1"[i], name), [0, 0]); c[0 if good else 1] += 1
                if not near(v, ok) and k == "glob": bad.append("%s/%s%s%d=%s(%s)" % (h[0].split()[0], "F1"[i], w, p, v, "|".join(map(str, sorted(set(ok))))))
    print("SCORE", n, " ".join("%s/%s/%s=%d:%d" % (*k, *v) for k, v in tot.items()), "| steps", len(steps_), steps_[:6])
    if n != "old": print("BAD", n, len(bad), " ".join(bad)[:1500], flush=True)
for n, t, e in trees:
    c, x = py([os.path.join(here, "rev4_acts.py")], t, e)
    print("##", n, "exit", c, "tree ok" if "LOADED " + t in x else "TREE?", "" if "END acts" in x else "NO END " + x[-600:])
    score(n, x)
    if n.startswith("c"):
        for f in ("test_bl_keyed_number.py", "test_bl_shared_slot.py", "test_bl_driver_back.py"):
            c, x = py([os.path.join(t, "tests", f)], t, e); print("SUITE", n, f, "exit", c, [l.strip()[:110] for l in x.splitlines() if l.lstrip().startswith(("FAIL", "Assertion"))][:8], flush=True)
P = {}
for i in range(5):
    for n, t, e in trees:
        c, x = py([os.path.join(here, "rev4_price.py")], t, e)
        for k, v in re.findall(r"([\w-]+)=([\d.]+)", next((l for l in x.splitlines() if l.startswith("PRICE")), "")): P.setdefault(k, {}).setdefault(n, []).append(float(v))
        if "PRICE" not in x or "LOADED " + t not in x: print("NOPRICE", n, x[-300:])
for k, d in P.items(): print("MED", k, " ".join("%s %.2f" % (n, statistics.median(v)) for n, v in d.items()), flush=True)
print("DONE")
