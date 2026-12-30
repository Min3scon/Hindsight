"""mr_run.py MODE NAME [ONLY [MUT]]: own = each tree's test NAME with mr_patch loaded; script = the sent NAME.py. On ours, then the base."""
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
a, bad = sys.argv[1:], 0
for name, tree, eng in (("ours", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
    f = (here if a[0] == "script" else tree + "/tests") + "/" + a[1] + ".py"
    g = here + "/mr_boot_" + name + ".py"
    with open(g, "w") as fh:
        fh.write("import runpy,sys\nsys.path[:0]=[%r,%r]\nimport mr_patch\nsys.argv=[%r]\nrunpy.run_path(%r,run_name='__main__')\n" % (tree, here, f, f))
    env = {**os.environ, "HS_W": tree, "PYTHONPATH": os.pathsep.join((tree, eng)),
           "MR_ONLY": a[2] if len(a) > 2 and a[2] != "-" else "", "MR_MUT": a[3] if len(a) > 3 else ""}
    p = subprocess.run([sys.executable, g], env=env, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=800)
    out = p.stdout.decode("utf-8", "replace").splitlines()
    lines = [x for x in out if x.startswith(("RESULT", "SAY", "LOOK"))]
    for x in lines[:1500]:
        print(name, x[:3000], flush=True)
    print(name, "RESULT exit", p.returncode, "" if any("RESULT end" in x for x in lines) else "NO END " + " / ".join(out[-8:])[-700:], flush=True)
    bad += name != "base" and p.returncode != 0
sys.exit(bad != 0)
