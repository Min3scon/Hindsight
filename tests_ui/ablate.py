"""Throwaway (#578): the add-on with one part of its undo handler taken out, one zip each."""
import pathlib, subprocess, sys
R, I = pathlib.Path("hindsight/bl/runtime.py"), pathlib.Path("hindsight/bl/idmap.py")
CUT = {"noids": (I, "    if not _session:\n        return 0\n    n = 0\n", "    return 0\n    n = 0\n"),
       "nodata": (R, "        moved = datarec.on_undo(UNDO_DIRECTION[0]) or set()\n", "        moved = set()\n"),
       "nocommit": (R, "        if obj_uid(obj) in _STATES:\n            commit(obj)\n    elif", "        pass\n    elif"),
       "nohandler": (R, "    _GEN[0] += 1\n    try:\n        idmap.restore", "    _GEN[0] += 1\n    return\n    try:\n        idmap.restore")}
for name, (f, a, b) in CUT.items():
    s = f.read_text(encoding="utf-8"); assert s.count(a) == 1, (name, s.count(a))
    f.write_text(s.replace(a, b), encoding="utf-8")
    subprocess.run([sys.executable, "tests_ui/hs_ui.py", "build", "--out", name + ".zip"], check=True)
    f.write_text(s, encoding="utf-8")
