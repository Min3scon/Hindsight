"""lab: files F... | play CASE... | ut | probe | price. Every line that counts begins with KB."""
import glob, os, re, shutil, subprocess, sys
HERE, W, B = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"], os.environ["HS_BASE"]
ENG = {W: os.environ["HS_ENG"], B: os.environ["HS_BASE_ENG"]}
what, *a = sys.argv[1:]


def run(tree, script, *args, sec=600):
    e = dict(os.environ, PYTHONPATH=os.pathsep.join((tree, ENG[tree])), HS_ENG=ENG[tree], HINDSIGHT_VERIFY="1")
    try:
        r = subprocess.run([sys.executable, "-u", script, *args], cwd=tree, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=sec)
        o, rc = r.stdout, r.returncode
    except subprocess.TimeoutExpired as x:
        o, rc = (x.stdout or b"").decode(errors="replace"), "TIMEOUT"
    l = o.splitlines()
    print(f"KB ## {'ours' if tree == W else 'base'} {os.path.basename(script)} {' '.join(args)[-60:]} rc {rc} PASS {sum(x.startswith('PASS') for x in l)}")
    for x in l:
        if x.startswith(("FAIL ", "RESULT")) or re.match(r"\w*Error\b", x): print("KB   ", x[:420])
    if rc not in (0, 1): print("KB    END", " / ".join(l[-4:])[-500:])
    sys.stdout.flush()


if what == "files":
    for f in a:
        for t in (W, B):
            p = f"{t}/tests/{f}.py"
            if not os.path.exists(p): print("KB ## absent", "ours" if t == W else "base", f); continue
            run(t, p)
else:
    for t in (W, B):
        for f in glob.glob(HERE + "/test_bl_*.py"): shutil.copy(f, t + "/tests")
        if what == "play": run(t, HERE + "/so4_play.py", t, "500", *a)
        if what == "ut":
            for m in ("test_bl_undone_delete", "test_bl_brought_back", "test_bl_jump_adds_nothing"): run(t, HERE + "/so4_ut.py", t, m, "250", "-")
        if what == "probe" and t == W:
            for n in ("mesh_changed_while_back", "one_paused", "the_copy_with_steps_ahead_is_deleted", "two_scenes"): run(t, HERE + "/kbs_p2.py", t, "test_global_" + n)
