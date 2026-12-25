"""faults.py NAME ...: each fault in a copy of the tree; which test file goes red, and in which test"""
import os, re, shutil, subprocess, sys
W = os.environ["HS_W"]; ENG = os.environ["HS_ENG"]; HERE = os.path.dirname(os.path.abspath(__file__))
A, DR, RT = "hindsight/bl/adapters/", "hindsight/bl/datarec.py", "hindsight/bl/runtime.py"
VALID = '_live(f) and getattr(f, "is_valid", True) and (drv is None or getattr(drv, "is_valid", True))'
UPD = """            if driver and not ran:      # (only then, and after the others: else 4.2 plays the keyframes over them)
                ran = True
                with contextlib.suppress(Exception):
                    bpy.context.view_layer.update()
"""
ID = "hindsight/bl/idmap.py"
F = {
 "control": [],
 "01-kept": [(A + "materials.py", "core.kept(_MAT_CACHE, k, m, nt)", "core.kept(_MAT_CACHE, k, nt)")],
 "02-dicts": [(A + "core.py", "    if isinstance(v, dict) and isinstance(cur, dict):\n        return {k: with", "    if False:\n        return {k: with")],
 "03-lists": [(A + "core.py", "    if isinstance(v, list) and isinstance(cur, list) and len(v) == len(cur):", "    if False:")],
 "04-noin": [(A + "core.py", 'a.keys() ^ b.keys() <= {"in"}', "a.keys() == b.keys()")],
 "05-gone": [(A + "idprops.py", "owner.get(k, [0.0] * len(v) if isinstance(v, list) else 0.0)", "owner.get(k)")],
 "06-broke": [(DR, "            _driver_broke(uid, st, changes, hidden)\n", "")],
 "07-again": [(DR, "            if now > was:\n", "            if False:\n")],
 "08-hidden": [(DR, "        hidden.clear()\n", "")],
 "09-world": [(DR, "(adapters.ACT_PREFIX, adapters.WORLDP_PREFIX)", "adapters.ACT_PREFIX")],
 "10-opened": [(DR, "if label == rt.OUTSIDE_LABEL and not any(", "if False and not any(")],
 "11-retry": [(DR, "                    f.driver.expression = f.driver.expression\n", "                    pass\n")],
 "12-notvalid": [(DR, "_LEFT.setdefault(idmap.uid_of(idb), {}).setdefault(k, adapters.ANIMATED)", "pass")],
 "13-find": [(ID, "    return next((t for t in _own_trees() if t.library is None and t.get(UID_PROP) == uid), None)", "    return None")],
 "14-claim": [(ID, "(*_all_with(u), *_own_trees())", "_all_with(u)")],
 "15-setting": [(DR, " or old == adapters.ANIMATED or new == adapters.ANIMATED:", ":")],
 "16-sorted": [(DR, "key=lambda kv: kv[1][1])", "key=lambda kv: not kv[1][1])")],
 "x1-forget": [(DR, "    _LEFT.clear()\n", "")],
 "x2-left": [(DR, "            left.update((k, new.get(k) if", "            0 and left.update((k, new.get(k) if")],
 "x3-fewer": [(DR, "if k in left and now <= was and", "if k in left and")],
 "x4-plays": [(DR, "if label == rt.OUTSIDE_LABEL and not any(_plays(k[1]) for k in changes):", "if label == rt.OUTSIDE_LABEL:")],
}
T = ["test_bl_driver_walk.py", "test_bl_driver_back.py", "test_bl_quick_two.py"]
for name in sys.argv[1:]:
    t = os.path.join(os.environ.get("HS_OUT", HERE), "..", "tree-" + name)
    shutil.rmtree(t, ignore_errors=True)
    shutil.copytree(W, t, ignore=shutil.ignore_patterns(".git", "*.whl", "__pycache__"))
    for f in T:
        if os.path.exists(os.path.join(HERE, f)): shutil.copy(os.path.join(HERE, f), os.path.join(t, "tests", f))
    for f, old, new in F[name]:
        p = os.path.join(t, f); s = open(p, encoding="utf-8").read()
        assert s.count(old) == 1, (name, f, s.count(old))
        open(p, "w", encoding="utf-8").write(s.replace(old, new))
    for f in T:
        env = dict(os.environ, PYTHONPATH=t + os.pathsep + ENG)
        try:
            r = subprocess.run([sys.executable, os.path.join(t, "tests", f)], env=env, capture_output=True, text=True, errors="replace", timeout=600)
            code, out = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired: code, out = "timeout", ""
        red = sorted(set(re.findall(r"FAIL\w*:?\s+(test_\w+)", out)) | set(re.findall(r"in (test_\w+)", out)))
        why = [l for l in out.splitlines() if "AssertionError" in l][:1]
        print("RESULT", name, f[8:-3], "green" if code == 0 else f"RED {code}", " ".join(x[5:60] for x in red), (why[0][:150] if why else "" if code == 0 else out[-150:].replace("\n", " / ")), flush=True)
    shutil.rmtree(t, ignore_errors=True)
