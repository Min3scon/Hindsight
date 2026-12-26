"""gpc12_all.py tests | plant | price"""
import importlib.metadata as md, os, statistics, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); E = os.environ; W, B = E["HS_W"], E["HS_BASE"]; V = md.version("bpy")
def env(t, eng): return dict(E, GPC_T=t, PYTHONPATH=t + os.pathsep + eng)
if sys.argv[1] == "tests":
    for t in ("convert_kinds", "jump_silent_change", "object_back", "t1_added", "t1_bring_back", "t1_file_datablocks", "unused_kept"):
        p = subprocess.run([sys.executable, f"tests/test_bl_{t}.py"], cwd=W, env=env(W, E["HS_ENG"]), capture_output=True, text=True, errors="replace"); o = p.stdout + p.stderr
        print("RESULT", V, t, "GREEN" if p.returncode == 0 and "FAILED" not in o else "RED", p.returncode, *[l[:330] for l in o.splitlines() if l.startswith("FAILED") or "AssertionError" in l][:3], sep=" | ", flush=True)
elif sys.argv[1] == "plant" and V.startswith(("5.3", "4.2")):
    subprocess.run([sys.executable, os.path.join(here, "gpc12_plant.py")])
elif sys.argv[1] == "price" and V.startswith("5.3"):
    r = {"click": ([], []), "drag": ([], [])}
    for i in range(5):
        for t in ((0, 1), (1, 0))[i % 2]:
            w = (W, B)[t]
            for l in subprocess.run([sys.executable, os.path.join(here, "gpc12_price.py"), "jump"], cwd=w, env=env(w, E["HS_BASE_ENG"] if t else E["HS_ENG"]), capture_output=True, text=True).stdout.splitlines():
                if i == 0 and "product" in l: print(l, flush=True)
                if " one_moved_" in l: r[l.split()[2][10:]][t].append(float(l.split()[3]))
    for how, (a, b) in r.items():
        print("RESULT price", how, "ours", a, "main", b, "middle", f"{(statistics.median(a) / statistics.median(b) - 1) * 100:+.1f} %", "pairs", [f"{(x / y - 1) * 100:+.1f}" for x, y in zip(a, b)], flush=True)
print("RESULT ENDED")
