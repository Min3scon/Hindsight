# mv_v.py VARIANT SCRIPT ARGS... : turns the product's tree into a variant, then runs the script. new = as it is; old = the slider half as in the base; rec = only inside records
import os, subprocess, sys
W = os.environ["HS_W"]; v = sys.argv[1]; f = W + "/hindsight/bl/datarec.py"
t = open(f, encoding="utf-8").read()
def put(t, a, b): assert t.count(a) == 1, (t.count(a), a); return t.replace(a, b)
if v == "old":
    t = put(open(os.environ["HS_BASE"] + "/hindsight/bl/datarec.py", encoding="utf-8").read(), "now, wrote=True)", "now, other=True)")
if v == "nowait":
    t = put(t, "    was = repr(a)\n    return path", "    return False\n    return path")
if v == "noflush":
    r = W + "/hindsight/bl/runtime.py"; x = open(r, encoding="utf-8").read()
    open(r, "w", encoding="utf-8").write(put(x, "        datarec.keep_shown()\n        if commit_waiting():", "        datarec.keep_shown()\n        if False:"))
if v == "ref":
    t = put(t, """repr(b).count("'ref': None") > was.count("'ref': None")""", """_there(was) > _there(repr(b))""")
    t = put(t, "def _waits(", "def _there(s) -> int:\n    return s.count(\"'ref': \") - s.count(\"'ref': None\")\n\n\ndef _waits(")
if v == "rec":
    t = put(t, "if k in wrote and (k[0] in failed or k[1]", "if k in wrote and (k[0] in failed or type(a) is dict and k[1]")
if os.environ.get("TRACE"):
    i = t.index("        differs = _diff(st.values, now)     # (it also"); j = t.index("\n", i) + 1
    t = t[:j] + "        __import__('builtins').TR('wrote', idb.name, {k: v for k, v in differs.items() if k[0] in data_keys and k[1] in data_keys[k[0]]}, 'beside', [k for k in differs if not (k[0] in data_keys and k[1] in data_keys[k[0]])])\n" + t[j:]
    i = t.index("        bad = [k for k in left if"); t = t[:i] + "        for k in differs:\n            if k not in left: print('ML NOTTAKEN', idb.name, str(k)[:60], 'wrote', k in wrote, 'other', k in other, 'waits', _waits(k[1], *differs[k]), 'new', sorted(differs[k][1].keys() - differs[k][0].keys())[:4] if type(differs[k][0]) is dict and type(differs[k][1]) is dict else '')\n        __import__('builtins').TR('swallowed', idb.name, {k: differs[k] for k in left}, sorted(failed))\n" + t[i:]
    i = t.index("            for aid, vals in back.items():\n"); t = t[:i] + "            __import__('builtins').TR('let_drivers_run puts back', idb.name, {(a, p): (st.values.get((a, p)), new.get((a, p))) for a, d in back.items() for p in d}, 'left', list(left))\n" + t[i:]
open(f, "w", encoding="utf-8").write(t)
sys.exit(subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), sys.argv[2] + ".py"), *sys.argv[3:]]).returncode)
