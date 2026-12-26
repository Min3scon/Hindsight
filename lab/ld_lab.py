"""ld_lab.py TREE N : test_bl_reopen_reads (of the newest tree) on the product TREE, N processes."""
import os, shutil, subprocess, sys
import k832o_crash as K
sha, n = K.FULL.get(sys.argv[1], sys.argv[1]), int(sys.argv[2])
d = K.tree(sha); shutil.copy("test_bl_reopen_reads.py", d + "/tests/")
seen, last = {}, ""
import bpy
for _ in range(n):
    p = subprocess.run([sys.executable, d + "/tests/test_bl_reopen_reads.py"], capture_output=True, text=True, errors="replace", env={**os.environ, "PYTHONPATH": d + ":" + d + "/eng"})
    o = p.stdout + p.stderr; ok = "RESULT read again" in o
    r = "through" if ok and p.returncode == 0 else f"rc {p.returncode}{' after the results' if ok else ''}"
    seen[r] = seen.get(r, 0) + 1
    if r != "through": last = [l[:200] for l in o.splitlines() if "Error" in l or "Fatal" in l][-3:]
print("RESULT", bpy.app.version_string, "reads", sys.argv[1][:8], seen, last, flush=True)
