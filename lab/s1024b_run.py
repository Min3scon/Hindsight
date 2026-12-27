"""parts: att | mut | many | slots"""
import os, shutil, subprocess, sys
W, B, E, F = (os.path.abspath(os.environ[k]) for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG")); here = os.path.dirname(os.path.abspath(__file__)); part = sys.argv[1]
def py(cmd, t, e, limit):
    try: r = subprocess.run([sys.executable, *cmd], capture_output=True, text=True, errors="replace", timeout=limit, cwd=t, env=dict(os.environ, HS_TREE=t, HS_NEW=W, PYTHONPATH=os.pathsep.join((t, e)))); return r.returncode, r.stdout + r.stderr[-700:]
    except subprocess.TimeoutExpired as x: return 99, str(x.stdout)
if part == "att":
    for a in ("influence", "solo", "modifier", "autokey", "linked", "raise", "raise_noguard", "gone"):
        for own in "01":
            for n, t, e in (("old", B, F), ("new", W, E)):
                if n == "old" and a.startswith("raise"): continue
                c, x = py([os.path.join(here, "s1024b_att.py"), a, own], t, e, 200)
                print("##", n, a, own, "exit", c, "tree ok" if "LOADED " + t in x else "TREE?", "" if "END " + a in x else "NO END " + x[-500:])
                print(*[n + " " + l for l in x.splitlines() if l.startswith("ROW")], sep="\n", flush=True)
elif part == "mut":
    K = "hindsight/bl/adapters/keyed.py"
    for n, a, b in (("none", "", ""), ("leave_if", "    if end is not None:\n        _LEFT[uid] = end", "    if True:\n        _LEFT[uid] = end"), ("own_guard", '@guard.guarded("keyed")\ndef own_numbers', "def own_numbers")):
        d = os.path.join(os.path.dirname(W), "m_" + n); shutil.copytree(W, d, ignore=shutil.ignore_patterns(".git")); p = os.path.join(d, K); s = open(p, encoding="utf-8").read()
        if a: assert s.count(a) == 1, n; open(p, "w", encoding="utf-8").write(s.replace(a, b))
        for f in ("test_bl_keyed_number.py", "test_bl_shared_slot.py"):
            c, x = py([os.path.join(d, "tests", f)], d, E, 600); print("MUT", n, f, "exit", c, [l.strip()[:160] for l in x.splitlines() if l.lstrip().startswith("FAIL")][:5], flush=True)
else:
    if part == "many":
        s = open(os.path.join(here, "chk24_price.py"), encoding="utf-8").read(); a = "for i in range(100, 1000):"; assert s.count(a) == 1
        q = os.path.join(here, "s1024b_many.py"); open(q, "w", encoding="utf-8").write(s.replace(a, "for i in ():"))
    else:
        s = open(os.path.join(here, "ab12_price.py"), encoding="utf-8").read(); s = s[s.index("SLOTS='''") + 9:]; s = s[:s.index("'''")]; a = 'for i in range(5): t("frame"'; assert s.count(a) == 1
        q = os.path.join(here, "s1024b_slots.py"); open(q, "w", encoding="utf-8").write(s.replace(a, 'for _ in range(3): t("far",lambda:(runtime.goto(C,0),done(),runtime.goto(C,n),done()))\n' + a))
    for i in range(5):
        for n, t, e in (("old", B, F), ("new", W, E))[:: 1 if i % 2 else -1]:
            c, x = py([q, "none"], t, e, 175); print("PRICE", part, i, n, "tree ok" if "FILE " + t in x else "TREE?", " ".join(l for l in x.splitlines() if l.startswith(("MS", "RESULT"))) or "NO ROW %s %s" % (c, x[-200:]), flush=True)
print("DONE", part)
