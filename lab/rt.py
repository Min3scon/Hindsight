"""rt.py new|base FILE... or rt.py new|base I/N: test files of the repository (all test_*.py, every Nth from I), one process each.
Two at once. A RESULT line a file: exit code, seconds, failed cases and their last error lines."""
import concurrent.futures as cf, glob, os, re, subprocess, sys, time
tree, args = sys.argv[1], sys.argv[2:]
T, E = (os.environ["HS_W"], os.environ["HS_ENG"]) if tree == "new" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
if "/" in args[0]:
    i, n = map(int, args[0].split("/"))
    fs = sorted(os.path.basename(f)[:-3] for f in glob.glob(T + "/tests/test_*.py"))[i::n]
else:
    fs = args
    for f in fs:                                # a test that is only in the new tree
        if not os.path.exists(f"{T}/tests/{f}.py"):
            open(f"{T}/tests/{f}.py", "w").write(open(f"{os.environ['HS_W']}/tests/{f}.py").read())


def one(f):
    t = time.time()
    try:
        r = subprocess.run([sys.executable, "-B", f"{T}/tests/{f}.py"], cwd=T, capture_output=True, text=True, errors="replace", timeout=900,
                           env=dict(os.environ, PYTHONPATH=T + ":" + E, PYTHONUTF8="1", PYTHONHASHSEED="0"))
        o, code = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired as x:
        o, code = (x.stdout or b"").decode(errors="replace"), "timeout"
    open(f"{os.environ['HS_OUT']}/{tree}-{f}.txt", "w").write(o)
    failed = [l[:300] for l in o.splitlines() if l.startswith("FAILED")]
    err = [l[:300] for l in o.splitlines() if re.match(r"\w*(Error|Exception)\b", l) and "Not freed" not in l]
    print(f"RESULT {tree} {f} exit {code} {time.time() - t:.0f} s" + "".join("\n    " + l for l in failed + err[-6:] if code), flush=True)


with cf.ThreadPoolExecutor(2) as ex:
    list(ex.map(one, fs))
