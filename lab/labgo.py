"""labgo.py I N: the sessions I, I+N, ... of keys.json for this Blender version, both trees, h2.py"""
import json, os, subprocess, sys
import importlib.metadata as im
i, n = map(int, sys.argv[1:3]); here = os.path.dirname(os.path.abspath(__file__)); v = ".".join(im.version("bpy").split(".")[:2])
ks = [k for k in json.load(open(here + "/keys.json")) if k[0] == v][i::n]
assert ks, v
for k in ks:
    for t, w, e in (("ours", "HS_W", "HS_ENG"), ("base", "HS_BASE", "HS_BASE_ENG")):
        env = dict(os.environ, PYTHONPATH=os.environ[w] + os.pathsep + os.environ[e], TAG=t, SL="", TMO="400")
        try: r = subprocess.run([sys.executable, "-B", here + "/h2.py", os.environ[w], *k[1:], "40"], stdin=subprocess.DEVNULL, env=env, capture_output=True, text=True, timeout=420, errors="replace"); o = r.stdout + r.stderr; c = r.returncode
        except subprocess.TimeoutExpired: o, c = "", "timeout"
        l = next((x for x in o.splitlines() if x.startswith("RESULT") and " TRACE " in x), None)
        print("ROW", json.dumps(["|".join(k), t, l or f"NOLINE {c} " + o[-700:]]), flush=True)
