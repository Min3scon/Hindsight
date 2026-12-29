"""cut | prof N | hide | what kb3_lab.py knows"""
import os, sys
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb3_lab.py"), encoding="utf8").read()
if sys.argv[1] not in ("cut", "prof", "hide"):
    exec(src); raise SystemExit
exec(src.split("what, *a = sys.argv[1:]")[0]); what, *a = sys.argv[1:]
if what == "cut":
    O = beta2(); d = os.path.join(here, "blends"); os.makedirs(d, exist_ok=True); S = "kb5_cut.py"
    go(W, S, "make", d, "new"); go(B, S, "make", d, "base")
    for t, n, who in ((W, "new", "new"), (B, "new", "base"), (O, "new", "beta2"), (B, "base", "base"), (W, "new-by-base", "new"), (W, "new-by-beta2", "new")): go(t, S, "open", d, n, who, "direct")
    go(W, S, "open", d, "new", "new", "slider"); go(B, S, "open", d, "new", "base", "slider")
elif what == "prof":
    for t in (B, W): go(t, "kb5_prof.py", "prof", a[0])
else: go(W, "kb5_prof.py", "hide")
