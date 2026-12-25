"""f2.py N..: plants fault N in HS_W, runs test_bl_damaged_record, one RESULT line each. 0 = control."""
import os, subprocess, sys
W = os.environ["HS_W"]; B = os.path.join(W, "hindsight", "bl", "persistence.py")
F = [("control", "", ""),
     ("no tie by a collection's objects (old fault 4)", '{*getattr(o, "all_objects", ()), getattr(o, "parent", None)}', '{getattr(o, "parent", None)}'),
     ("no tie by nested collections", "out.update(o.children_recursive if isinstance(o, bpy.types.Collection) else ())", "pass"),
     ("a step doesn't name its collections", 'out.update(f"collection {n}" for n in at)', "pass"),
     ("only the collections it left", "for r in a ^ b for u in r[::2]", "for r in a - b for u in r[::2]"),
     ("only the collections it came into", "for r in a ^ b for u in r[::2]", "for r in b - a for u in r[::2]")]
was = open(B, encoding="utf-8", newline="").read(); text = was.replace("\r\n", "\n")
for n in map(int, sys.argv[1:]):
    name, old, new = F[n]
    assert not old or text.count(old) == 1, (n, text.count(old))
    if os.environ.get("CHECK"): continue
    open(B, "w", encoding="utf-8", newline="").write(text.replace(old, new) if old else was)
    r = subprocess.run([sys.executable, "tests/test_bl_damaged_record.py"], cwd=W, capture_output=True, text=True, errors="replace")
    bad = [x.strip()[:110] for x in (r.stdout + r.stderr).splitlines() if x.strip().startswith("FAIL ")]
    print("RESULT", n, name, "| exit", r.returncode, "| failed", len(bad), bad[:3], flush=True)
    open(B, "w", encoding="utf-8", newline="").write(was)
