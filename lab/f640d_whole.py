"""wholefolder.py PART PARTS: every test file of the folder, each in its own process; timing files are left out"""
import glob, os, subprocess, sys
w = os.environ["HS_W"]; part, parts = int(sys.argv[1]), int(sys.argv[2])
files = [f for f in sorted(glob.glob(w + "/tests/test_*.py")) if "t1_perf" not in f and "timing" not in f]
red = []
for f in files[part::parts]:
    n = os.path.basename(f)
    try:
        r = subprocess.run([sys.executable, f], cwd=w, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
        code, out = r.returncode, r.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        code, out = "TIMEOUT", (e.stdout or b"").decode("utf-8", "replace")
    print("FILE", n, code, flush=True)
    if code != 0:
        red.append(n); print(out[-3000:], flush=True)
print("PART", part, "files", len(files[part::parts]), "of", len(files), "RED", red, flush=True)
