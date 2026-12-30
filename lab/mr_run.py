"""mr_run.py MODE NAME[,NAME] [ONLY [MUT]]: own = each tree's test NAME with mr_patch (mr_core for test_core_*) loaded; script = the sent NAME.py. On ours, then the base."""
import os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
a, bad = sys.argv[1:], 0
for test in a[1].split(","):
    for name, tree, eng in (("ours", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
        f = (here if a[0] == "script" else tree + "/tests") + "/" + test + ".py"
        print(name, "RESULT file", test, flush=True)
        if not os.path.exists(f):
            print(name, "RESULT missing", test, flush=True)
            continue
        g = here + "/mr_boot_" + name + ".py"
        with open(g, "w") as fh:
            fh.write("import runpy,sys\nsys.path[:0]=[%r,%r]\nimport %s\nsys.argv=[%r]\nrunpy.run_path(%r,run_name='__main__')\n" % (
                tree, here, "mr_core" if test.startswith("test_core") else "mr_patch", f, f))
        env = {**os.environ, "HS_W": tree, "PYTHONPATH": os.pathsep.join((tree, eng)), "HINDSIGHT_VERIFY": "1", "BROWSER": "true",
               "MR_ONLY": a[2] if len(a) > 2 and a[2] != "-" else "", "MR_MUT": a[3] if len(a) > 3 else ""}
        t = time.time()
        try:
            p = subprocess.run([sys.executable, g], env=env, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=700)
            out, rc = p.stdout.decode("utf-8", "replace").splitlines(), p.returncode
        except subprocess.TimeoutExpired as e:
            out, rc = (e.stdout or b"").decode("utf-8", "replace").splitlines(), "TIMEOUT"
        lines = [x for x in out if x.startswith(("RESULT", "SAY", "LOOK"))]
        for x in lines[:1500]:
            print(name, x[:3000], flush=True)
        print(name, "RESULT exit", rc, "%.0fs" % (time.time() - t), "" if any("RESULT end" in x for x in lines) else "NO END " + " / ".join(out[-8:])[-700:], flush=True)
        bad += name != "base" and rc != 0
sys.exit(bad != 0)
