"""The guard's words (History.goto) with the test they came in and who last set each state. Put into the product by gd2_lab.patch()."""
import json, os, sys, traceback
LAST = {}


def _stack(skip=2, n=6):
    return [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in reversed(traceback.extract_stack()[:-skip]) if "hs_guard_log" not in f.filename][:n]


class Rec(dict):
    def __setitem__(self, k, v):
        LAST[k] = _stack(); dict.__setitem__(self, k, v)


def install(g):
    if os.environ.get("HS_GUARD_WHO"):
        g["_STATES"] = Rec(g["_STATES"])
        M = g["MeshState"]; real = M.set_snapshot
        def set_snapshot(self, s):
            for u, x in list(g["_STATES"].items()):
                if x is self: LAST[u] = ["set_snapshot"] + _stack()
            return real(self, s)
        M.set_snapshot = set_snapshot


def word(h, e, new, target):
    fr = traceback.extract_stack()
    test = next((f"{os.path.basename(f.filename)}:{f.name}" for f in fr if f.name.startswith("test_") or f.name in ("do", "walk", "jump")), "?")
    row = dict(file=os.path.basename(sys.argv[0]), test=test, args=sys.argv[1:4], step=e.seq, label=str(e.meta.get("label")), sums=bool(e.sums), anew=new is not None, who=LAST.get(target), at=_stack())
    print("GUARDWORD", json.dumps(row), file=sys.stderr, flush=True)
    p = os.environ.get("HS_GUARD_LOG")
    if p: open(p, "a").write(json.dumps(row) + "\n")
