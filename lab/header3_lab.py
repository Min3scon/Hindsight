"""prev k/n | faults | rel | many: RESULT lines, the last one END"""
import os, shutil, subprocess, sys, time
E = os.environ; N, B = E["HS_W"], E["HS_BASE"]; ENG = {N: E["HS_ENG"], B: E["HS_BASE_ENG"]}; what = sys.argv[1]
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = E["HS_OUT"]


def run(tree, args, limit=1500, **more):
    t = time.time()
    try:
        r = subprocess.run([sys.executable, *args], cwd=tree, env=dict(E, HS_W=tree, HS_ENG=ENG.get(tree, ENG[N]), BROWSER="true",
                           PYTHONPATH=tree + os.pathsep + ENG.get(tree, ENG[N]), **more), capture_output=True, text=True, errors="replace", timeout=limit)
        rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as x:
        rc, o = "TIMEOUT", (x.stdout or b"").decode(errors="replace")
    return rc, "%d s" % (time.time() - t), list(dict.fromkeys(l.strip()[:330] for l in o.splitlines() if l.startswith(("RESULT", "FAIL", "PASS", "Assertion"))))


def play(tree, *args, limit=700):
    rc, t, ls = run(tree, [HERE + "/header3_play.py", *args], limit)
    print("RESULT ==", "new" if tree == N else "rel", *args, "rc", rc, t, flush=True); print("\n".join(ls[:14]), flush=True)


if what == "prev":
    sys.exit(subprocess.run([sys.executable, HERE + "/typed3_suite.py", sys.argv[2]], env=dict(E, HS_PREVIEWS="1")).returncode)
if what == "rel":
    for act, n in (("join", "1200"), ("del", "3300")):
        p = OUT + "/%s.blend" % act
        play(N, "make", act, n, "on", "save", p); shutil.rmtree(p + ".j", True)
        play(B, "open", p); play(N, "open", p, "again"); os.remove(p)
if what == "many":
    p = OUT + "/many.blend"
    play(N, "make", "del", "20000", "on", "save", p, limit=900); shutil.rmtree(p + ".j", True); play(N, "open", p, limit=700)
    if os.path.exists(p): os.remove(p)
if what == "faults":
    S, P, R = "hindsight/core/step.py", "hindsight/core/persist.py", "hindsight/bl/runtime.py"
    for name, f, a, b in (("none", S, "", ""), ("no net in the .blend", P, "        return bare(e.step, codec)", "        raise"),
                          ("no net in the crash record", R, "            b = bare(st, JOURNAL_CODEC)", "            raise"),
                          ("33: the extra is lost", S, "_long_parts(extra_b, rec_b, snaps)", '_long_parts(b"", rec_b, snaps)'),
                          ("33: the records are lost", S, "snaps, parts[1] or None)", "snaps, None)"),
                          ("33: never used", S, "    if long:\n", "    long = False\n    if long:\n")):
        T = N + "-fault"; shutil.rmtree(T, True); shutil.copytree(N, T, ignore=shutil.ignore_patterns(".git"))
        s = open(T + "/" + f, encoding="utf8").read(); assert not a or s.count(a) == 1, (name, s.count(a))
        open(T + "/" + f, "w", encoding="utf8").write(s.replace(a, b) if a else s)
        rc, t, ls = run(T, ["tests/test_bl_big_step.py"], 400); print("RESULT fault", name, "rc", rc, t, [l for l in ls if l.startswith(("FAIL ", "Assertion"))][:4], flush=True)
print("RESULT END", flush=True)
