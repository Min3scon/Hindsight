"""scene NAME of brk: every change of a history's length inside a global jump, with its stack"""
import os, sys, traceback
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
from tests import brk
from hindsight.bl import runtime
from hindsight.core import history
n = sys.argv[sys.argv.index("--") + 1]
DEEP, SEEN, N = [0], set(), [0]
g = runtime.global_goto
def gg(*a, **k):
    DEEP[0] += 1
    try: return g(*a, **k)
    finally: DEEP[0] -= 1
runtime.global_goto = gg
H = history.History
def wrap(name):
    f = getattr(H, name)
    def w(self, *a, **k):
        if not DEEP[0] or not hasattr(self, "entries"): return f(self, *a, **k)
        b = len(self.entries), self.cursor
        try: return f(self, *a, **k)
        finally:
            if len(self.entries) != b[0]:
                s = " < ".join(f"{os.path.basename(x.filename)}:{x.lineno}:{x.name}" for x in traceback.extract_stack()[-14:-1][::-1] if x.name != "w")
                if s not in SEEN and len(SEEN) < 8:
                    SEEN.add(s); print("@@", n, "LEN", name, b, "->", (len(self.entries), self.cursor), [e.meta.get("label") for e in self.entries[-2:]], s, flush=True)
    setattr(H, name, w)
for k, v in list(vars(H).items()):
    if not k.startswith("__") and type(v).__name__ == "function": wrap(k)
def crash(self, phase, i):
    N[0] += 1
    if N[0] < 6: print("@@", n, "RAISED", i, traceback.format_exc()[-260:].replace("\n", " | "), flush=True)
brk.Attack.crash = crash
def mesh(x, o): return x["obs"][o].get("mesh") if isinstance(x["obs"][o], dict) else x["mesh"].get(x["obs"][o][1])
W = [0]
def fault(self, phase, i, a, b):
    if phase != "JUMP": return
    bad = [o for o in a["obs"] if o in b["obs"] and mesh(a, o) != mesh(b, o)]
    W[0] += bool(bad)
    if bad and W[0] < 6: print("@@", n, "WRONG", i, bad[:6], flush=True)
brk.Attack.fault = fault
try: brk.main(n)
except BaseException as x: print("@@", n, "END", repr(x)[:200], flush=True)
print("@@", n, "raised", N[0], "wrong", W[0], flush=True)
