"""One planted fault a part (HS_W is the lab's own checkout): the three crash files must go red. Part 0: no fault."""
import os, pathlib, subprocess, sys
W = pathlib.Path(os.environ["HS_W"]); n = int(sys.argv[1])
P, B = "hindsight/core/persist.py", "hindsight/bl/persistence.py"
F = [None,
     (P, "len(entries) > at else deleted.get(u)", "True else deleted.get(u)"),
     (P, "len(entries) > at else deleted.get(u)", "len(entries) > at else None"),
     (P, "if keep == h.cursor:\n", "if True:\n"),
     (P, "deleted[uid] = keep, h.entries[:],", "deleted[uid] = keep, view(h)[0][:0],"),
     (P, "deleted[uid] = keep, h.entries[:],", "deleted.setdefault(uid, (keep, h.entries[:], h.morph_target, h.unknown)); 0,"),
     (B, "elif new := {e.seq for e in entries} - {e.seq for e in h.entries}:", "elif (new := {e.seq for e in entries} - {e.seq for e in h.entries}) or True:"),
     (P, "view(reg.histories[u]), deleted.get(u))", "view(reg.histories[u]), None)"),
     (P, "filed.clear(); deleted.clear()", "filed.clear()"),
     (P, " and not deleted.get(u):", ":")][n]
if F:
    p = W / F[0]; s = p.read_text(encoding="utf-8")
    assert s.count(F[1]) == 1, F
    p.write_text(s.replace(F[1], F[2]), encoding="utf-8", newline="\n")
red = []
for t in ("test_core_journal", "test_bl_crash_branch", "test_bl_crash_waits"):
    r = subprocess.run([sys.executable, str(W / "tests" / (t + ".py"))], capture_output=True, text=True, errors="replace")
    out = r.stdout + r.stderr
    fails = [x[:110] for x in out.splitlines() if x.startswith("FAIL")]
    if r.returncode or fails:
        red.append((t, r.returncode, fails[:3], [x[:110] for x in out.splitlines() if "Error" in x][-1:]))
print("RESULT fault", n, "RED" if red else "GREEN", red)
