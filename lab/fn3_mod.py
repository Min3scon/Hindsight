"""fn3_mod.py N: the new fluid test N times on this part's bpy module."""
import os, subprocess, sys
import bpy
W = os.environ["HS_W"]
for i in range(int(sys.argv[1])):
    p = subprocess.run([sys.executable, W + "/tests/test_bl_every_setting_fluid.py"], capture_output=True, text=True, errors="replace")
    open(f"{os.environ['HS_OUT']}/mod{i}.txt", "w").write(p.stdout + "\n--- stderr\n" + p.stderr)
    L = [x for x in p.stdout.splitlines() if x.startswith(("RESULT", "PASS", "FAIL", "ALL", "OK"))]
    print("RESULT module", bpy.app.version_string, "rc", p.returncode, L[-3:], "Manta" in p.stderr, flush=True)
