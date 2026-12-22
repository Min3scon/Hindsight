"""THROWAWAY (never merge): writes the older file and prints it."""
import base64, os, sys, textwrap
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.argv += ["--", ROOT, os.path.join(ROOT, "old.blend")]
F = os.path.join(ROOT, "tests", "make_older_group_file.py")
exec(compile(open(F, encoding="utf-8").read(), F, "exec"))
from hindsight.bl import runtime
print("LENS", {o.name: len(runtime.history_of(o).entries) for o in bpy.data.objects if runtime.history_of(o)})
print("GROUPS", [k for u in datarec.tracked_uids() for k, v in datarec._state(u).values.items() if "ng:" in str(k) or "group" in str(k)][:12])
for ln in textwrap.wrap(base64.b64encode(open(sys.argv[-1], "rb").read()).decode(), 3000): print("B64", ln)
sys.stdout.flush()
assert False, "GEN"
