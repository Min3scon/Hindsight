"""mv5_lab.py diag product|base N | files I OF NAMES... | walks base|product"""
import os, re, subprocess, sys
P, B, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
HERE = os.path.dirname(os.path.abspath(__file__))


def go(tree, eng, script, tag, **more):
    env = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, HS_W=tree, PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1", **more)
    try:
        p = subprocess.run([sys.executable, script], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=1500)
        o, rc = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        o, rc = (e.stdout or b"").decode(errors="replace"), "TIMEOUT"
    open(os.path.join(OUT, tag + ".txt"), "w", encoding="utf-8").write(o)
    return o, rc


a = sys.argv[1:]
trees = {"product": (P, os.environ["HS_ENG"]), "base": (B, os.environ["HS_BASE_ENG"])}
if a[0] == "diag":
    o, rc = go(*trees[a[1]], os.path.join(HERE, "mv5_t1.py"), "diag-" + a[1], HS_N=a[2])
    print("\n".join(l for l in o.splitlines() if l.startswith("RESULT")) or o[-1500:], "exit", rc)
elif a[0] == "files":
    names = sorted({f[:-3] for f in os.listdir(P + "/tests") if f.startswith("test_bl_") and f.endswith(".py") and
                    (f[:-3] in a[3:] or re.search(r"collection|scene", f) or re.search(r"^def test_\w*(collection|scene)", open(f"{P}/tests/{f}", encoding="utf-8").read(), re.M))})
    print("RESULT files", len(names))
    for n in names[int(a[1])::int(a[2])]:
        o, rc = go(*trees["product"], f"{P}/tests/{n}.py", n)
        print("RESULT", "GREEN" if rc == 0 else "RED", n, "exit", rc, "passed", len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), flush=True)
        if rc: print("\n".join([l[:400] for l in o.splitlines() if re.search(r"FAIL|Error", l)][:10]), flush=True)
