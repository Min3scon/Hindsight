# made by ms6_mk.py from ms1_twelve.py
# ms1_twelve.py PLANT FILE TEST[,TEST] SEEDS(a-b) : puts an old fault (or none) into HS_W, runs the tests through one.py, prints verdicts
import os, re, subprocess, sys
plant, f, tests, seeds = sys.argv[1:]
if plant == "time":
    import time
    for n in range(int(seeds)):
        for p in ("none", "base"):
            t = time.time()
            r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ms1_p_one.py"), p, tests, f], env=dict(os.environ, ONE_SEEDS="1"), capture_output=True, text=True, errors="replace")
            print("TIME", p, n, round(time.time() - t), [l[:120] for l in r.stdout.splitlines() if " s" in l and "steps" in l or "PASS" in l or "FAIL" in l], flush=True)
    sys.exit()
base = plant == "base"
W = os.environ["HS_W"] + "/hindsight/"
P = {
  'held_of': ("bl/runtime.py", '            [*(u for e in h.entries[was:] for u in (e.of, *((e.meta.get("extra") or {}).get("bodies") or ()))), *(st.mesh_id', '            [*(e.of for e in h.entries[was:]), *(st.mesh_id'),
  'c_end': ("../tests/test_bl_t1_outside.py", 'lambda: painted("A", .9), lambda: painted("A", .6, "h"), lambda: op(T.delete(["A"]))), keys=True)', 'lambda: painted("A", .9), lambda: painted("A", .6, "h"), lambda: op(T.delete(["A"])), lambda: painted("A.001", .4)), keys=True)'),
  'c_first': ("../tests/test_bl_t1_outside.py", 'lambda: op(T.duplicate("A", linked=True)), lambda: painted("A", .3), lambda: op(T.delete(["A"])), back,', 'lambda: op(T.duplicate("A", linked=True)), lambda: painted("A.001", .3), lambda: op(T.delete(["A"])), back,'),
  'c_gone': ("../tests/test_bl_t1_outside.py", 'lambda: op(T.duplicate("A", linked=True)), lambda: painted("A", .3), lambda: op(T.delete(["A"])), back,', 'lambda: op(T.duplicate("A", linked=True)), lambda: painted("A", .3), lambda: op(T.delete(["A"])), lambda: painted("A.001", .5), back,'),
}
if plant not in ("none", "base"):
    p, a, b = P[plant]; s = open(W + p, encoding="utf-8").read()
    assert not a or s.count(a) == 1, s.count(a)
    open(W + p, "w", encoding="utf-8", newline="\n").write(s.replace(a, b) if a else s + b)
if seeds == "file":
    r = subprocess.run([sys.executable, "-u", W + "../tests/" + f + ".py"], cwd=os.environ["HS_W"], capture_output=True, text=True, errors="replace")
    t = (r.stdout + r.stderr).splitlines()
    print("WHOLE", plant, f, "rc", r.returncode, "of", len(t), [l[:200] for l in t if tests in l or "AssertionError" in l][-4:], t[-1][:120]); sys.exit()
lo, hi = map(int, seeds.split("-"))
e = dict(os.environ, ONE_SEEDS=" ".join(map(str, range(lo, hi + 1))))
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ms1_p_one.py"), "base" if base else "none", tests, f], env=e, capture_output=True, text=True, errors="replace")
open(os.environ["HS_OUT"] + "/all.txt", "w", encoding="utf-8").write(r.stdout + r.stderr)
for l in r.stdout.splitlines():
    if m := re.search(r"seed (\d+) \| (PASS|FAIL|SKIP) +(\S+)(.*)", l): print("V", plant, m[1], m[2], m[3], m[4][:170])
    elif re.search(r"seed \d+ \| \w*Error", l): print("E", plant, l[:260])
print("END twelve", plant, f, r.returncode)
