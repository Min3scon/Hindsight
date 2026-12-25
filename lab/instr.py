"""instr.py PART PARTS: the whole folder on a copy that writes down each write in which Blender refused or rounded something"""
import os, subprocess, sys
p = os.environ["HS_W"] + "/hindsight/bl/datarec.py"; s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
a = "                    failed[aid] = False if adapters.REFUSED[0] != before[0] else None\n"
b = "        for k, b in left.items():\n            st.values.pop(k, None)\n"
assert s.count(a) == s.count(b) == 1
s = s.replace(a, a + "                    _GREW[aid] = adapters.REFUSED[0] - before[0], adapters.NEAREST[0] - before[1]\n")
s = s.replace(b, """        import sys as _s, os as _o
        with open(_o.environ["HS_OUT"] + "/reflog.txt", "a") as _f:
            for _aid, _v in failed.items():
                print(_o.path.basename(_s.argv[0]), _aid, _v, "grew", _GREW.get(_aid), "left", [k[1][:40] for k in left if k[0] == _aid], "told", bool(bad), file=_f)
""" + b).replace("def write(idb, st: MeshState", "_GREW = {}\n\n\ndef write(idb, st: MeshState")
open(p, "w", encoding="utf-8", newline="").write(s)
sys.exit(subprocess.call([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "wholefolder.py"), *sys.argv[1:]]))
