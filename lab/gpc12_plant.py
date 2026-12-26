"""gpc11_plant.py: the test file as it is, on the base's product, and with each planted fault"""
import os, subprocess, sys
W, B, E = (os.environ[k] for k in ("HS_W", "HS_BASE", "HS_ENG")); TF = "tests/test_bl_convert_kinds.py"
def run(name, tree):
    p = subprocess.run([sys.executable, os.path.join(tree, TF)], cwd=tree, env=dict(os.environ, PYTHONPATH=tree + os.pathsep + E), capture_output=True, text=True, errors="replace")
    ls = [l[:420] for l in (p.stdout + p.stderr).splitlines() if l.startswith("FAILED:") or name == "clean" and "AssertionError" in l]
    print("RESULT", name, "exit", p.returncode, "n", (p.stdout + p.stderr).count("ok "), "fails", len(ls), *ls[:3], sep=" | ", flush=True)
O, R = "hindsight/bl/adapters/objects.py", "hindsight/bl/runtime.py"
F = [("1 inverse", O, "        new.matrix_parent_inverse = to_rna(body[\"parent_inverse\"])\n", ""),
     ("5 unnote", O, "    del d[idmap.UID_PROP]\n    idmap.unnote(d)\n", "    del d[idmap.UID_PROP]\n"),
     ("10 edit mode", O, "    if ob.mode != \"OBJECT\":\n        with bpy.context.temp_override(object=ob, active_object=ob):\n", "    if False:\n        with bpy.context.temp_override(object=ob, active_object=ob):\n"),
     ("x2 old stays", O, "    ob.user_remap(new)\n    _remove_object(ob)\n", "    ob.user_remap(new)\n"),
     ("x3 curve stays", "hindsight/bl/datarec.py", "                    bpy.data.curves.remove(was)\n", "                    pass\n"),
     ("d1 turns", R, " or datarec.turns(h, i)]", "]"),
     ("s1 stop", R, "            pos = _own_stop(h, pos)\n", "            pass\n"),
     ("d2 read", R, " if not kv[0][1].startswith(adapters.DATA_PREFIX)] + own)", "])")]
run("clean", W)
open(os.path.join(B, TF), "w", encoding="utf8").write(open(os.path.join(W, TF), encoding="utf8").read()); run("base product", B)
for name, f, a, b in F:
    p = os.path.join(W, f); s = open(p, encoding="utf8").read()
    if s.count(a) != 1: print("RESULT", name, "NOT PLANTED", s.count(a)); continue
    open(p, "w", encoding="utf8").write(s.replace(a, b)); run(name, W); open(p, "w", encoding="utf8").write(s)
print("RESULT ENDED")
