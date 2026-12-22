"""a strange scene, with the traceback of a jump that raises and, per wrong jump, the objects with a wrong mesh"""
import os, sys, traceback, collections
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
from tests import brk
from hindsight.bl import runtime
_g = runtime._goto_history
def goto(h, pos, final, acc=None):
    if pos > len(h.entries) or h.cursor > len(h.entries):
        print("@@", n, "PAST THE END pos", pos, "cursor", h.cursor, "len", len(h.entries), "first steps", [(e.seq, e.meta.get("label")) for e in h.entries[-3:]], "plan", runtime._PLAN_DEBUG if hasattr(runtime, "_PLAN_DEBUG") else "", flush=True)
    return _g(h, pos, final, acc)
runtime._goto_history = goto
n = sys.argv[sys.argv.index("--") + 1]
def crash(self, phase, i): print("@@", n, "RAISED", i, traceback.format_exc()[-560:].replace("\n", " | "), flush=True)
brk.Attack.crash = crash
def fault(self, phase, i, a, b):
    if phase != "JUMP": return
    A, B = a["obs"], b["obs"]
    bad = [o for o in A if o in B and (A[o].get("mesh") if isinstance(A[o], dict) else a["mesh"].get(A[o][1])) != (B[o].get("mesh") if isinstance(B[o], dict) else b["mesh"].get(B[o][1]))]
    if bad: print("@@", n, "WRONG", i, bad[:12], flush=True)
brk.Attack.fault = fault
try: brk.main(n)
except BaseException as x: print("@@", n, "END", repr(x)[:200])
