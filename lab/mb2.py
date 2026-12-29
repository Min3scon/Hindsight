"""mb2.py files SEEDS FILE[=GREP] ...  (lab): whole test files on both trees; the lines that say something, uncut to 2500"""
import os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
P, B = (os.environ.get("HS_W"), os.environ.get("HS_ENG")), (os.environ.get("HS_BASE"), os.environ.get("HS_BASE_ENG"))
CUT = int(os.environ.get("CUT", 2500))


def run(j):
    who, tree, f, seed, extra = j
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(tree), PYTHONHASHSEED=str(seed), HINDSIGHT_VERIFY="1", BROWSER="true",
               BLENDER_USER_RESOURCES=tempfile.mkdtemp(), **extra)
    q = subprocess.run([sys.executable, "-u", "tests/" + f], cwd=tree[0], env=env, capture_output=True, text=True, errors="replace", timeout=1200)
    out = (q.stdout + q.stderr).splitlines()
    keep = [l[:CUT] for l in out if re.search(r"^(FAIL|RESULT|\w*Error\b)|adapter|Hindsight: ", l) and not re.search(r"RESULT.* 0 gaps|DeprecationWarning", l)]
    passed = sum(l.startswith("PASS") for l in out)
    return f"FILE {who} {f} seed {seed} rc {q.returncode} pass {passed}\n" + ("" if not q.returncode else "\n".join("   " + k for k in keep[:14]) + "\n")


if __name__ == "__main__":
    import bpy
    v = bpy.app.version_string.split()[0]
    seeds = sys.argv[1].split(",")
    jobs = []
    for a in sys.argv[2:]:
        f, _, kv = a.partition("=")
        extra = dict([kv.split(":", 1)]) if kv else {}
        jobs += [(who, t, f, s, extra) for who, t in (("PRODUCT", P), ("BASE", B)) for s in seeds if os.path.exists(f"{t[0]}/tests/{f}")]
    with ThreadPoolExecutor(4) as ex:
        for x in ex.map(run, jobs):
            print(v, x, flush=True, end="")
