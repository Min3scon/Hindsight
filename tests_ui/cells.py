"""Throwaway (#578): every variant in its own sessions, three at a time; one line per variant, one for all at the end."""
import os, pathlib, re, shutil, subprocess, sys, concurrent.futures as cf
V, SESSIONS, ROUNDS = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
CELLS = [c.split("=", 1) for c in sys.argv[4:]]      # name=zip,flag,flag
OUT = pathlib.Path("ci-out"); OUT.mkdir(exist_ok=True)

def one(job):
    i, name, spec, s = job
    z, *flags = spec.split(",")
    tag = f"{name}-{s}"
    env = dict(os.environ)
    if "perturb" in flags:
        env["MALLOC_PERTURB_"] = "165"
    cmd = ["xvfb-run", "-n", str(200 + i), "-s", "-screen 0 1600x900x24 +extension GLX", sys.executable, "tests_ui/hs_ui.py",
           "run", "undo_crash", "--blender", V, "--fresh", "--geometry", "0,0,1600,900", "--timeout", "400", "--profile", tag,
           "--out-tag", tag, "--arg", f"rounds={ROUNDS}"]
    cmd += ["--no-install"] if z == "none" else ["--zip", z]
    for f in flags:
        if ":" in f:
            cmd += ["--arg", f.replace(":", "=")]
        elif f != "perturb":
            cmd += ["--arg", "presses=" + f[1:] if f[1:].isdigit() else f"{f}=1"]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace")
    d = pathlib.Path(".tmp/ui/undo_crash") / tag
    rounds = (d / "rounds.txt").read_text() if (d / "rounds.txt").is_file() else ""
    code = re.search(r"exit (\S+?)\)", r.stdout)
    con = (d / "console.log").read_text(errors="replace") if (d / "console.log").is_file() else ""
    for p in re.findall(r"Writing: (\S+crash\S*)", con):
        if os.path.isfile(p):
            shutil.copy(p, d / "blender.crash.txt")
    shutil.copytree(d, OUT / tag, dirs_exist_ok=True) if d.is_dir() else None
    st = (d / "stack.txt").read_text(errors="replace") if (d / "stack.txt").is_file() else ""
    st = [x.strip() for x in st.splitlines() if "File" in x or "hread" in x]
    st = [re.sub(r'File ".*/([^/]+)", line (\d+) in (\S+)', r"\1:\2 \3", x) for x in st]
    return name, s, code.group(1) if code else "?", rounds.count("done"), (rounds.strip().splitlines() or [r.stdout[-300:] + r.stderr[-300:]])[-1], st[:16], r.stdout.count("PASS"), \
        [x for x in r.stdout.splitlines() if "FAIL" in x or "- " in x][:4]

for _n, spec in CELLS:            # a zip named r<commit> is built here; one that doesn't build is skipped
    z = spec.split(",")[0]
    if z != "none" and not os.path.isfile(z):
        r = subprocess.run([sys.executable, "tests_ui/hs_ui.py", "build-ref", z[1:].split(".")[0], os.path.abspath(z)], capture_output=True, text=True)
        if not os.path.isfile(z):
            print("SKIP", z, (r.stdout + r.stderr)[-300:], flush=True)
CELLS = [c for c in CELLS if c[1].split(",")[0] == "none" or os.path.isfile(c[1].split(",")[0])]
jobs = [(i, n, z, s) for i, (s, (n, z)) in enumerate((s, c) for s in range(SESSIONS) for c in CELLS)]
res = {}
with cf.ThreadPoolExecutor(3) as ex:
    for name, s, code, done, last, st, _, bad in ex.map(one, jobs):
        res.setdefault(name, []).append((code, done))
        print(f"{name} {s}: exit {code}, rounds {done}/{ROUNDS}, last: {last}" + (f" | {' < '.join(st)}" if code != "0" else "") + (f" | {bad}" if bad and code == "0" else ""), flush=True)
print("ALL", V, "; ".join(f"{n}: {sum(1 for c, _ in r if c != '0')} of {len(r)} sessions crashed, {sum(k for _, k in r)} rounds through" for n, r in res.items()))
