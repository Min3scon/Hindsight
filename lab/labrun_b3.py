"""labrun_b2.py ARM(P|B) SET PART PARTS: tests of the product tree on the product (P) or the base (B); a line for each in result.txt"""
import concurrent.futures as cf, os, re, shutil, subprocess, sys
arm, which, part, parts = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
here, P, OUT = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"], os.environ["HS_OUT"]
W, ENG = (P, os.environ["HS_ENG"]) if arm == "P" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
if arm == "B":
    shutil.copytree(P + "/tests", W + "/tests", dirs_exist_ok=True)
f = lambda n, **e: (n + "".join(e.values()), [f"{W}/tests/{n}.py"], e)
rnd = lambda s, fx="0": f("test_bl_shared_random", HS_SEEDS=s, HS_FIXED=fx)
aim = re.compile(r"^test_bl_(t1_.*|shared_mesh_jump|shared_jump|linked_.*|other_mesh|slider_change_of_mesh|position_cases|jump_adds_nothing|wrong_base|multires.*)\.py$")
S = {"seeds": [rnd(f"{s}-{s}") for s in range(40, 50)],
     "ask": [f("test_bl_t1_outside"), f("test_bl_shared_mesh_jump"), f("test_bl_t1_added"), f("test_bl_t1_migrate"), rnd("0-0", "1")],
     "hundred": [rnd(f"{a}-{a + 4}") for a in range(0, 100, 5)],
     "day": [("day", [f"{here}/day_r1.py", W], {})],
     "x641": [("641_%d" % p, [f"{here}/onefn_b1.py", W, "641:Ds+sDs+DsOs+sDsOs+sDas+sDsa+sDsOa+sDsOsDs", str(p), "3"], {}) for p in range(3)],
     "every": [("every_%d" % p, [f"{here}/onefn_b1.py", W, "test_every_jump_gives_both_objects_their_shape", str(p), "6"], {}) for p in range(6)],
     "files": [f(n[:-3]) for n in sorted(os.listdir(f"{P}/tests")) if n.startswith("test_") and n.endswith(".py")]}
J = [j for s in which.split("+") for j in (S[s] if s in S else [f(s)])]
def one(j):
    name, a, e = j; log = os.path.join(OUT, name + ".txt")
    with open(log, "w") as o:
        try: r = subprocess.run([sys.executable, "-X", "faulthandler", "-u", *a], cwd=W, stdout=o, stderr=subprocess.STDOUT, timeout=900,
                                env=dict(os.environ, PYTHONPATH=W + os.pathsep + ENG, HS_TEST_TMP_OWNER="b2" + name, **e)).returncode
        except subprocess.TimeoutExpired: r = "TIME"
    t = open(log, encoding="utf-8", errors="replace").read()
    s = f"## {name} exit {r} pass {len(re.findall('^PASS', t, re.M))} {re.findall('^FAIL test_.{0,70}', t, re.M)} " + next((l for l in t.splitlines() if l.startswith("OUTCOME")), "")[:110]
    return "\n".join([s] + ["   " + l[:200] for l in re.findall("^(?:WRONG|   WRONG|RES WRONG|  CUTS|free|Fatal|malloc|corrupt|double).*", t, re.M)][:12])
with cf.ThreadPoolExecutor(3) as x: out = "\n".join(x.map(one, J[part::parts]))
open(os.path.join(OUT, "result.txt"), "w").write(f"arm {arm} {W}\n{out}\n"); print(out)
