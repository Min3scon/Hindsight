# ms1_twelve.py PLANT FILE TEST[,TEST] SEEDS(a-b) : puts an old fault (or none) into HS_W, runs the tests through one.py, prints verdicts
import os, re, subprocess, sys
plant, f, tests, seeds = sys.argv[1:]
base = plant == "base"
W = os.environ["HS_W"] + "/hindsight/"
P = {   # file, old text, new text ("" = put at the end)
 "read_again": ("bl/runtime.py", "", '''
_ms1 = _goto_history
def _goto_history(h, *a, **k):      # #1124: after a jump the mesh is read again as its starting state
    r = _ms1(h, *a, **k)
    if any((e.meta.get("extra") or {}).get("mesh") for e in h.entries): [BODIES.pop(e.of, None) for e in h.entries]
    return r
'''),
 "one_state": ("core/types.py", '        return (self.meta.get("extra") or {}).get("of") or self.stamp\n',      # #157: one mesh state for each object
               '        o = (self.meta.get("extra") or {}).get("of") or self.stamp\n        return _MS1.setdefault(self.target, o) if o else o\n\n    globals()["_MS1"] = {}\n'),
 "no_wait": ("bl/datarec.py", "            if not played:\n", "            if False:\n"),        # #309: the change doesn't wait for memory
 "not_damaged": ("core/history.py", 'e.sound = (not switch or all(isinstance(snaps.get(k), Snapshot) for k in ("before", "after"))) and all(', "e.sound = True and all("),
}
if plant not in ("none", "base"):
    p, a, b = P[plant]; s = open(W + p, encoding="utf-8").read()
    assert not a or s.count(a) == 1, s.count(a)
    open(W + p, "w", encoding="utf-8", newline="\n").write(s.replace(a, b) if a else s + b)
lo, hi = map(int, seeds.split("-"))
e = dict(os.environ, ONE_SEEDS=" ".join(map(str, range(lo, hi + 1))))
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ms1_p_one.py"), "base" if base else "none", tests, f], env=e, capture_output=True, text=True, errors="replace")
open(os.environ["HS_OUT"] + "/all.txt", "w", encoding="utf-8").write(r.stdout + r.stderr)
for l in r.stdout.splitlines():
    if m := re.search(r"seed (\d+) \| (PASS|FAIL|SKIP) +(\S+)(.*)", l): print("V", plant, m[1], m[2], m[3], m[4][:170])
    elif re.search(r"seed \d+ \| \w*Error", l): print("E", plant, l[:260])
print("END twelve", plant, f, r.returncode)
