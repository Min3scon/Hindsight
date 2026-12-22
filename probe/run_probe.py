import os, sys, time, traceback, subprocess
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
C = sys.argv[sys.argv.index("--") + 1]
def say(*a): print("@@", C, *a, flush=True)
import test_bl_shared_jump as T
from hindsight.bl import log
WARN = []; _w = log.warn
def warn(t, *a, **k): WARN.append(str(t)[:70]); return _w(t, *a, **k)
log.warn = warn
N = 4
t0, bads, STEPS = time.time(), {}, {}
for s in T.scripts(N) + ["eLefBe"]:
    del WARN[:]
    try: b, st = T.wrong_jumps(s); STEPS.update({s: st} if st else {})
    except Exception as x: b = [("CRASHED", repr(x)[:120], traceback.format_exc()[-300:].replace("\n", " | "))]
    if b: bads[s] = (b, sorted(set(WARN)))
say("scripts", len(T.scripts(N)) + 1, "bad", len(bads), f"{time.time() - t0:.0f}s")
say("bad ones", " ".join(f"{s}:{len(b[0])}{'w' if b[1] else ''}" for s, b in bads.items())[:560])
for s in list(bads)[:4] + (["eLefBe"] if "eLefBe" in bads else []): say(s, bads[s][0][:4], bads[s][1][:2])
if C in ("f1bdc09", "2cef445"):
    say("jumps that record a step", len(STEPS), list(STEPS.items())[:3])
if C in ("f1bdc09", "2cef445"):
    for n in ("shapekeys", "emptynan", "shared50"):
        subprocess.run([sys.argv[0], "-b", "--factory-startup", "--python", "tests/brkt.py", "--", n], stdout=open(f"{os.environ['GITHUB_WORKSPACE']}/ci-out/{n}-{C}.log", "w"), stderr=subprocess.STDOUT, timeout=600)
        for l in open(f"{os.environ['GITHUB_WORKSPACE']}/ci-out/{n}-{C}.log", encoding="utf8", errors="replace"):
            if l.startswith("@@"): print(l.rstrip()[:680], flush=True)
