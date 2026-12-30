"""Test files of the product beside the base. args: words; a file whose name holds one of them runs, both trees."""
import glob, os, re, subprocess, sys
red = {}
for who in ("HS_W", "HS_BASE"):
    w = os.environ[who]
    env = dict(os.environ, PYTHONPATH=w + os.pathsep + os.environ["HS_ENG" if who == "HS_W" else "HS_BASE_ENG"])
    red[who] = set()
    for f in sorted(glob.glob(w + "/tests/test_*.py")):
        if not any(x in os.path.basename(f) for x in sys.argv[1:]):
            continue
        try:
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x" if 0 else "-rfE", "--tb=line", f], cwd=w, env=env, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            red[who].add(os.path.basename(f) + " TIMEOUT")
            continue
        red[who] |= set(re.findall(r"^(?:FAILED|ERROR) \S*?(test_\w+\.py\S*)", r.stdout, re.M))
        if r.returncode not in (0, 1):
            red[who].add(os.path.basename(f) + " exit %d" % r.returncode)
        print("T", who, os.path.basename(f), (r.stdout.strip().splitlines() or ["nothing"])[-1][:90], flush=True)
print("NEW RED", sorted(red["HS_W"] - red["HS_BASE"]))
print("RED ON BOTH", sorted(red["HS_W"] & red["HS_BASE"]))
