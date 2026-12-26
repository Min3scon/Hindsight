"""ev12_lab.py eve TL S0 N | silent | test FILE... : n (HS_W) beside b (HS_BASE), in the lab. RESULT lines carry the tree's letter."""
import os, re, shutil, subprocess, sys
O = os.environ["HS_OUT"]; HERE = os.path.dirname(os.path.abspath(__file__)); mode, *a = sys.argv[1:]
T = {"n": (os.environ["HS_W"], os.environ["HS_ENG"]), "b": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
def go(w, tag, *cmd, wait=False, **more):
    env = dict(os.environ, PYTHONHASHSEED="0", PYTHONPATH=os.pathsep.join(T[w]), HSV=T[w][0], **more)
    p = subprocess.Popen([sys.executable, HERE + "/e17_who.py", *cmd], env=env, cwd=T[w][0], stdout=open(f"{O}/{tag}.txt", "w"), stderr=subprocess.STDOUT)
    return p.wait() if wait else p
def show(tag, rx, cut=600):
    for l in open(f"{O}/{tag}.txt", errors="replace").read().splitlines():
        if re.match(rx, l): print(tag, l[:cut], flush=True)
if mode == "eve":
    tl, s0, n = a[0], int(a[1]), a[2]; E = HERE + "/evening4.py"
    go("b", f"make_{tl}_{s0}", E, "make", HERE + "/m", tl, str(s0), n, wait=True); show(f"make_{tl}_{s0}", "RESULT", 160)
    for w in T: shutil.copytree(HERE + "/m", f"{HERE}/m{w}")
    ps = {w: go(w, f"{w}_{tl}_back{s0}", E, "back", f"{HERE}/m{w}", tl, str(s0), n, HS_ROWS=f"{O}/{w}_{tl}_{s0}.rows") for w in T}
    for w, p in ps.items(): print(w, "exit", p.wait()); show(f"{w}_{tl}_back{s0}", "RESULT|Traceback")
elif mode == "price":
    for r in range(2):
        for w in T:
            for n in a: go(w, f"{w}_price{n}_{r}", HERE + "/ev12_price.py", n, wait=True); show(f"{w}_price{n}_{r}", "RESULT|\\w*Error")
elif mode == "silent":
    ps = {w: go(w, f"{w}_silent", HERE + "/ev12_silent.py", *a) for w in T}
    for w, p in ps.items(): print(w, "exit", p.wait()); show(f"{w}_silent", "RESULT|Traceback|SUM")
else:
    for f in a:
        x = f"{T['b'][0]}/tests/{f}.py"; new = not os.path.exists(x)
        if new: shutil.copy(f"{T['n'][0]}/tests/{f}.py", x); shutil.copytree(f"{T['n'][0]}/tests/fixtures", f"{T['b'][0]}/tests/fixtures", dirs_exist_ok=True)
        for w in T:     # one after the other: some measure time
            print(w, f, "exit", go(w, f"{w}_{f}", f"{T[w][0]}/tests/{f}.py", wait=True), "(new)" if new else ""); show(f"{w}_{f}", r"\s*(FAIL|ERR|RED|AssertionError|cost|price)", 330)
sys.stdout.flush()
