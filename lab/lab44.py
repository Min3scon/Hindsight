"""lab44.py test product|base FILE...      : whole test files, one after another
   lab44.py slow                            : the 100,000 records of test_core_journal on both trees in turn, five times, each kind in its own process
   lab44.py one KIND                        : (inner) one kind, on the tree of PYTHONPATH"""
import os, shutil, statistics, subprocess, sys, time
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
TREE = {"product": (W, os.environ["HS_ENG"]), "base": (B, os.environ["HS_BASE_ENG"])}
OUT = os.environ["HS_OUT"]


def go(tree, *a, limit=1500):
    w, eng = TREE[tree]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((w, eng)))
    t = time.time()
    try:
        r = subprocess.run([sys.executable, *a], cwd=w, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=limit)
        return r.returncode, r.stdout + r.stderr, time.time() - t
    except subprocess.TimeoutExpired as e:
        return "timeout", (e.stdout or b"").decode("utf-8", "replace"), time.time() - t


if sys.argv[1] == "test":
    tree = sys.argv[2]
    for f in sys.argv[3:]:
        code, out, t = go(tree, f"{TREE[tree][0]}/tests/{f}.py")
        open(f"{OUT}/{tree}-{f}.txt", "w").write(out)
        L = out.splitlines()
        print(f"RESULT {tree} {f} exit {code} pass {sum(l.startswith('PASS') for l in L)} {t:.0f} s", *[l[:200] for l in L if l.startswith("FAIL")], flush=True)
elif sys.argv[1] == "slow":
    shutil.copy(W + "/tests/test_core_journal.py", B + "/tests/c44_core_journal.py")
    shutil.copy(W + "/tests/test_core_journal.py", W + "/tests/c44_core_journal.py")
    rows = {}
    for i in range(5):
        for kind in ("branches", "stands on nothing", "numbers left out", "left"):
            for tree in ("product", "base"):
                code, out, t = go(tree, os.path.abspath(__file__), "one", kind, limit=170)
                got = [l for l in out.splitlines() if l.startswith("ONE ")]
                if got:
                    _o, sec, mb, before, where = got[-1].split(" ", 4)
                    rows.setdefault((kind, tree), []).append((float(sec), int(mb), int(before)))
                    if not i: print("RESULT product loaded", tree, where, flush=True)
                else:
                    print("RESULT no answer", kind, tree, code, out[-300:], flush=True)
    for (kind, tree), v in rows.items():
        s, m, b = (statistics.median(x) for x in zip(*v))
        print(f"RESULT {kind:18} {tree:8} {s:.2f} s, process {m} MB at most ({b} MB before the replay), {len(v)} runs", flush=True)
else:
    import resource
    import tests.c44_core_journal as T
    import hindsight
    from hindsight.core.persist import replay
    reg, h, recs = T.slow_records(sys.argv[2])
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    t = time.perf_counter()
    replay(reg, recs)
    t = time.perf_counter() - t
    print("ONE", round(t, 3), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, before, hindsight.__file__, flush=True)
    os._exit(0)
