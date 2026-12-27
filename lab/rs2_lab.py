"""rs2_lab.py diag | att CASE.. | ev A B | price KIND | fault I | anything rs_lab.py knows"""
import json, os, shutil, subprocess, sys
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
T = {"cure": (E["HS_W"], E["HS_ENG"]), "base": (E["HS_BASE"], E["HS_BASE_ENG"])}
def run(w, *cmd):
    env = dict(E, PYTHONPATH=os.pathsep.join(T[w]), BROWSER="true")
    r = subprocess.run([sys.executable, *cmd], env=env, cwd=T[w][0], capture_output=True, text=True, errors="replace", timeout=1500)
    return r.returncode, r.stdout + r.stderr
def lend(name):
    if not os.path.exists(T["base"][0] + "/tests/" + name): shutil.copy(T["cure"][0] + "/tests/" + name, T["base"][0] + "/tests/")
mode, *a = sys.argv[1:]
if mode == "diag":
    print(run("cure", HERE + "/rs2_diag.py")[1][-9000:])
elif mode == "att":
    lend("test_bl_group_copied.py")
    for c in a:
        for w in T:
            o = run(w, HERE + "/rs2_att.py", T[w][0], c)[1]
            print("\n".join(w + " " + l[:300] for l in o.splitlines() if l.startswith("RESULT")) or w + " RESULT NOTHING " + c + o[-500:], flush=True)
elif mode == "ev":
    bad = {}
    for w in T:
        o = run(w, HERE + "/hk4_ev.py", T[w][0], "all", a[0] + "-" + a[1])[1]
        ev = [json.loads(l[15:]) for l in o.splitlines() if l.startswith("RESULT evening {")]
        bad[w] = {e["seed"]: e["bad"] for e in ev}
        print("RESULT ev", w, "evenings", len(ev), sorted({l[15:] for l in o.splitlines() if l.startswith("RESULT product")}), "bad", bad[w], flush=True)
    print("RESULT ev worse", {s: (b, bad["base"].get(s)) for s, b in bad["cure"].items() if any(v > (bad["base"].get(s) or {}).get(k, 0) for k, v in b.items())}, flush=True)
elif mode == "price":
    lend("test_bl_group_copied.py")
    os.execv(sys.executable, [sys.executable, HERE + "/rs2_price.py", a[0]])
elif mode == "fault":
    F = [("datarec.py", 'if not lost or not (nodes', 'if True or not (nodes'),
         ("datarec.py", "    _note_lost_groups(idb, st, data_keys)\n", ""),
         ("datarec.py", "k[1].startswith(adapters.keys.NGA_PREFIX) and v and", "False and v and"),
         ("adapters/animation.py", "if b.users > bool(b.use_fake_user) or isinstance(b, bpy.types.Material) else ()", "")]
    f, old, new = F[int(a[0])]
    p = T["cure"][0] + "/hindsight/bl/" + f
    s = open(p, encoding="utf-8").read(); assert s.count(old) == 1, (a, s.count(old))
    open(p, "w", encoding="utf-8").write(s.replace(old, new))
    for t in ("slider_rule", "group_copied"):
        rc, o = run("cure", T["cure"][0] + "/tests/test_bl_%s.py" % t)
        print("RESULT fault", a[0], t, "rc", rc, [l[8:90] for l in o.splitlines() if l.startswith("FAILED:")], flush=True)
else:
    os.execv(sys.executable, [sys.executable, HERE + "/rs_lab.py", mode, *a])
