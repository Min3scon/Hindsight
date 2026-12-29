# ka7t_lab.py new|without|no34 SEED : the two scene tests (without = base 692a3289, no34 = ours without 34ddd916's product lines) | ours SEED FILE : a whole file
import os, re, subprocess, sys
kind, seed, *a = sys.argv[1:]
W, B, here = os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__))
f = "tests/" + (a[0] if a else "test_bl_back_place.py")
tree, eng = (B, os.environ["HS_BASE_ENG"]) if kind == "without" else (W, os.environ["HS_ENG"])
x = open(f"{W}/{f}", encoding="utf-8").read()
if kind != "ours": x = re.sub(r"(?m)^H\.run\((test_\w+)\)$", lambda m: m[0] if m[1].startswith("test_a_scene_") else "", x)
open(f"{tree}/{f}", "w", encoding="utf-8").write(x)
if kind == "no34": print("K7 patch rc", subprocess.run(["git", "apply", "-R", "--unsafe-paths", "--directory=" + W, here + "/no34.patch"], cwd="/").returncode)
e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true", HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath("r"))
os.makedirs(e["BLENDER_USER_RESOURCES"], exist_ok=True)
print("K7", kind, "seed", seed, f, tree[-40:], flush=True)
r = subprocess.run([sys.executable, "-u", f"{tree}/{f}"], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=1500)
for l in (r.stdout + r.stderr).splitlines():
    if l.startswith(("ROW", "PASS", "FAIL")) or re.match(r"\w*Error\b", l) and "Not freed" not in l: print("K7", l[:300])
print("K7 END rc", r.returncode)
