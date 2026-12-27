"""p22_lab.py two | readonly | clock | thousand | files0 | files1: the last points of #1067, both trees in turn. RESULT lines"""
import os, subprocess, sys
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__)); W, B = E["HS_W"], E["HS_BASE"]
T = ((W, E["HS_ENG"], "ours"), (B, E["HS_BASE_ENG"], "base"))
REST = "one_door core_journal t1_scenes first_crash reopen_reads reopen_unused t1_loose_data t1_outside multires".split()


def start(tree, eng, *cmd):
    env = dict(E, PYTHONPATH=tree + os.pathsep + eng, P21_TREE=tree, USERNAME="runnerx", BROWSER="true")
    return subprocess.Popen([sys.executable, *cmd], cwd=tree if cmd[0].startswith("tests") else HERE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def end(p, what):
    L = p.communicate()[0].decode("utf-8", "replace").splitlines(); test = "test_" in what
    R = [x for x in L if "FAIL" in x or "LOST" in x or "BAD" in x or x.startswith("PASS")][-3:] if test else [x for x in L if x.startswith("RESULT")]
    print("RESULT ##", what, "exit", p.returncode, "passed", sum(x.startswith("PASS") for x in L) if test else "", flush=True)
    for x in (R if p.returncode == 0 else R + L[-8:]): print("RESULT  ", x[:420], flush=True)


def part(a):
    v = subprocess.run([sys.executable, "-c", "import importlib.metadata as m; print(m.version('bpy'))"], capture_output=True, text=True).stdout.strip()
    print("RESULT bpy", v, a, flush=True)
    if a.startswith("files"):
        for t in REST[int(a[-1])::2]:
            f = "tests/test_" + ("" if t.startswith("core") else "bl_") + t + ".py"; end(start(W, E["HS_ENG"], f), f)
        return
    if not v.startswith(("5.3", "4.2")): return
    me = HERE + "/p22_play.py"
    if a == "thousand":
        ps = [(start(t, e, me, "make", f"/tmp/k_{n}.blend"), "make " + n) for t, e, n in T]
        for p in ps: end(*p)
        for _ in range(3):
            for t, e, n, f in ((*T[0], "ours"), (*T[1], "base"), (*T[0], "base")): end(start(t, e, me, "open", f"/tmp/k_{f}.blend"), f"{n} opens {f}'s file")
    elif a == "two":
        for t, e, n in T:
            d = f"/tmp/p22secret_{n}"; os.makedirs(d)
            end(start(t, e, me, "first", d), n + " first")
            ps = [(start(t, e, me, "one", d, x), f"{n} Blender {x}") for x in "AB"]
            for p in ps: end(*p)
    else:
        for t, e, n in T: end(start(t, e, me, a), f"{n} {a}")


part(sys.argv[1]); print("RESULT LAB END", flush=True)
