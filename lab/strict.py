"""strict.py SC[,SC]: every record damaged in its step and in its header, plus 30 random bytes; both trees. Shapes and places against the EVENING only (TL), right after the recovery and at the slider's end."""
import json, os, subprocess, sys, tempfile
ME = os.path.abspath(__file__); HERE = os.path.dirname(ME)
if sys.argv[1] != "one":
    T = {"new": (os.environ["HS_W"], os.environ["HS_ENG"]), "old": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    for sc in sys.argv[1].split(","):
        for who, (w, e) in T.items():
            r = subprocess.run([sys.executable, ME, "one", sc, who], cwd=w, env=dict(os.environ, HS_W=w, PYTHONPATH=os.pathsep.join((w, e)), TMPDIR=tempfile.mkdtemp()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
            print(*([l for l in r.stdout.splitlines() if l.startswith("RESULT")] or ["RESULT %s %s none, exit %d %s" % (sc, who, r.returncode, r.stdout[-700:])]), sep="\n", flush=True)
    sys.exit()
SC, WHO = sys.argv[2], sys.argv[3]; sys.path.insert(0, HERE)
import pre, time
o = open(os.path.join(HERE, "own.py"), encoding="utf-8").read(); exec(o[o.index("def emp("):o.index("pre.load(")], globals())
pre.load(globals(), SC, WHO, EX); T = [p for _, p in TL]
def wrong(p, f): return sorted(n for n in p if not any(n in m and f(m[n]) == f(p[n]) for m in T))
def both_(p): return ["s" + n for n in wrong(p, lambda q: q[2])] + ["p" + n for n in wrong(p, lambda q: q[:2])]
def one(b): r = opened(b); a = both_(parts()); last(); return r, a, both_(parts())
w0, wa, we = one(b0); whole_ = w0["steps"]
R_, n, lost, exc = {}, {}, {}, []; t0 = time.time(); ks = [k for k in V if k[:3] in ("pay", "hea")] + ["byte %d" % i for i in range(30)]
for k in ks:
    if time.time() - t0 > 1500: exc.append("time"); break
    kind = "byte" if k[0] == "b" else "rec"
    try: r, a, e = one(pre.bad(b0, V, k))
    except Exception as x: exc.append((k, repr(x)[:90])); continue
    less = sum(max(0, c - r["steps"].get(u, 0)) for u, c in whole_.items()); n[kind] = n.get(kind, 0) + 1; lost[kind] = lost.get(kind, 0) + less
    R_[k] = [a, e, less, 0 if r["n"] or not less else 1]
cnt = {kd: {x: sum(any(y[0] == x[0] for y in v[int(x[1])]) for k, v in R_.items() if (k[0] == "b") == (kd == "byte")) for x in ("s0", "s1", "p0", "p1")} for kd in n}
print("RESULT", SC, WHO, "%d.%d" % bpy.app.version[:2], "undamaged", wa, we, "| copies", n, "lost", lost, "wrong", cnt, "unsaid", [k for k, v in R_.items() if v[3]][:4], "exc", exc[:2], "secs", round(time.time() - t0))
print("RESULTJ", json.dumps([SC, WHO, "%d.%d" % bpy.app.version[:2], {k: v for k, v in R_.items()}], separators=(",", ":")))
sys.stdout.flush(); os._exit(0)
