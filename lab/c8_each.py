"""c8_each.py SC MODE: the evening SC on both trees, EVERY record after the first damaged in turn (MODE all) or only copy 6's byte of eve.py (MODE six)."""
import os, subprocess, sys, tempfile
ME = os.path.abspath(__file__)
if sys.argv[1] != "one":
    T = {"new": (os.environ["HS_W"], os.environ["HS_ENG"]), "old": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    for who, (w, e) in T.items():
        r = subprocess.run([sys.executable, ME, "one", sys.argv[1], who, sys.argv[2]], cwd=w, env=dict(os.environ, HS_W=w, PYTHONPATH=os.pathsep.join((w, e)), TMPDIR=tempfile.mkdtemp()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        print(*([l for l in r.stdout.splitlines() if l.startswith("RESULT")] or ["RESULT %s none, exit %d %s" % (who, r.returncode, r.stdout[-900:])]), sep="\n", flush=True)
    sys.exit()
MODE = sys.argv[4]; sys.argv = [ME, "one", sys.argv[2], sys.argv[3], "12"]; HERE = os.path.dirname(ME); sys.path.insert(0, HERE)
s = open(os.path.join(HERE, "eve.py"), encoding="utf-8").read(); __file__ = os.path.join(HERE, "eve.py")
exec(compile(s[:s.index("rr = random.Random")], __file__, "exec"), globals())
VER = "%d.%d" % bpy.app.version[:2]; P0 = lambda *a: print("RESULT", SC, WHO, VER, *a, flush=True)
def headof(j): at, c, h, p = rs[j]; return json.loads(b0[at + 17:at + 17 + h]) if h else {}
nm = {u: n for u, n in names().items()}
def what(j): h = headof(j); return "%s op %s %s tied %s was %s" % (nm.get(h.get("hist"), h.get("k", h.get("s"))), h.get("op"), h.get("label", ""), len(h.get("tied") or ()), len(h.get("was") or ()))
P0("steps", sum(made.values()), "whole", whole["steps"] == made, [len(x) for x in base], "records", len(rs)); P0("LOG", " ; ".join(log))
rr = random.Random(SC + "damage"); L0 = len(b0); lo = rs[1][0]; f = [[rr.random() for _ in range(3)] for _ in range(7)][6]; at = lo + int(f[0] * (L0 - lo - 1)); j6 = max(j for j in range(len(rs)) if rs[j][0] <= at)
P0("copy 6 hits record", j6, "at +%d" % (at - rs[j6][0]), "head", rs[j6][2], what(j6)); tot = 0; bad = 0
T = []
for w, p1 in TL:
    v = {n: p1.get(n) for n in ("Cup", "Set")}
    if not T or T[-1][1] != v: T.append((w, v))
P0("TL", T); w0 = [n for _, n in sorted((u, str(n)) for u, n in nm.items())]; P0("UIDS", w0)
runs = [j6] if MODE == "six" else range(1, len(rs)) if MODE == "all" else [22, 27, 32, 37, 42]
for j in runs:
    b = bytearray(b0); a, c, h, p = rs[j]
    if MODE == "six": b[at] ^= 1 + int(f[2] * 254)
    else: b[a + 17 + h + p // 2 if p else a + 17 + h // 2] ^= 0x41
    r = opened(bytes(b)); s0 = r["steps"]; last(); p1 = parts(); q = [*judge2(p1)]; less = sum(n - s0.get(u, 0) for u, n in whole["steps"].items() if s0.get(u, 0) < n); tot += less
    if any(q): bad += 1; P0("WRONG", j, what(j), "| lost", less, "| place", q[0], "shape", q[1], "pair", q[2], {n: p1.get(n) for n in set(q[0]) | {x for y in q[2] for x in y}}, "END", {n: END.get(n) for n in set(q[0]) | {x for y in q[2] for x in y}}, "by obj", {str(nm.get(u)): n - s0.get(u, 0) for u, n in whole["steps"].items() if s0.get(u, 0) < n})
    if less and not r["n"]: P0("SILENT", j, what(j))
P0("END of", len(runs), "lost", tot, "wrong", bad); sys.stdout.flush(); os._exit(0)
