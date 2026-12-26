"""fn3_outer.py KIND N ...: N runs in the Linux program; plain|hs = the new test, oldplain1t = the old one with -t 1, mini-*."""
import collections, os, re, subprocess, sys, time
import bpy
HERE, W, OUT = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"], os.environ["HS_OUT"]
kind, n = sys.argv[1], int(sys.argv[2])
v = bpy.app.version
spec = "%d.%d.%d" % v if v[0] == 5 and v[1] < 2 else "%d.%d" % v[:2]
home = os.path.expanduser("~")
r = subprocess.run([sys.executable, W + "/tools/ci/install_blender.py", spec, "--dest", home + "/blender", "--cache", home + "/dl"], capture_output=True, text=True)
exe = re.search(r"^exe=(.*)", r.stdout, re.M).group(1)
clean = {k: x for k, x in os.environ.items() if k != "PYTHONPATH"}
print(subprocess.run([sys.executable, W + "/tools/ci/install_deps.py", "--blender-exe", exe], capture_output=True, text=True, env=clean).returncode, exe, flush=True)
print("RESULT cores", os.cpu_count(), flush=True)
for kind, n in zip(sys.argv[1::2], map(int, sys.argv[2::2])):
    old, mini = kind.startswith("old"), kind.startswith("mini")
    env = dict(clean, HINDSIGHT_VERIFY="1", FN3_TREE=os.environ["HS_BASE" if old else "HS_W"])
    if "plain" in kind:
        env["FN2_PLAIN"] = "1"
    rcs, where = collections.Counter(), collections.Counter()
    for i in range(n):
        t = time.time()
        cmd = [exe, "-b", "--factory-startup", *(["-t", "1"] if kind.endswith("1t") else []), "--python-exit-code", "1", "--python", HERE + ("/fn3_mini.py" if mini else "/fn3_inner.py")]
        p = subprocess.run(cmd + (["--", kind] if mini else []), capture_output=True, text=True, errors="replace", env=env, cwd=OUT)
        open(f"{OUT}/{kind}{i}.txt", "w").write(p.stdout + "\n--- stderr\n" + p.stderr)
        L = [x for x in p.stdout.splitlines() if x.startswith(("try ", "turn ", "phase ", "RESULT", "PASS", "FAIL", "FINISHED", "round"))]
        err = [x for x in p.stderr.splitlines() if "matches no enum" not in x and x.strip()]
        rcs[p.returncode] += 1
        if p.returncode:
            where[L[-1][:60] if L else "nothing"] += 1
        print("RUN", kind, i, "rc", p.returncode, round(time.time() - t, 1), L[-1][:150] if L else "", "|", " / ".join(err[-3:])[:260] if p.returncode else "", flush=True)
    print("RESULT", kind, "%d.%d.%d" % v, dict(rcs), dict(where), flush=True)
