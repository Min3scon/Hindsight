import json, os, subprocess, sys
v = sys.argv[1]
os.environ["MONKEY_DIAG"] = "1"
for x in json.load(open("tools/ci/diag.json"))[v]:
    print("=====", json.dumps(x), flush=True)
    subprocess.run([sys.executable, "tools/ci/monkey.py", "--blender", v, "--seeds", "1", "--replay", json.dumps(x)])
    log = open(f"ci-out/monkey/{v}-seed1/console.log", errors="replace").read().splitlines()
    keep = [l for l in log if "[driver" in l or "Undo" in l or l.strip().startswith("[") or "name=" in l]
    print("\n".join(l[:1300] for l in keep[-150:]), flush=True)
