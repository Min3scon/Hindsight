"""lb6_diag.py TEST: that test of test_bl_comeback_groups, with a digest of every step after each jump, reopening and tick"""
import hashlib, os, sys
sys.path.insert(0, os.environ["HS_W"])
sys.path.insert(0, os.environ["HS_W"] + "/tests")
import traceback
import hindsight
from hindsight.bl import runtime, log, idmap, adapters
from hindsight.core import history
from tests import t1_gate_lib as L, test_bl_comeback_groups as T, test_bl_steps_stay as S
import tests.harness as H

LAST, N, SHORT = {}, [0], {}


def say(*a):
    N[0] += 1
    if N[0] < 90:
        print("RESULT", *a, flush=True)


def diff(a, b):
    a, b = S.plain(a), S.plain(b)
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return f"@{i}/{len(a)},{len(b)} {a[max(0, i - 50):i + 60]!r} => {b[max(0, i - 50):i + 60]!r}"


def now():
    out = {}
    for h in runtime.reg().histories.values():
        for i, e in enumerate(h.entries):
            st = h.step(i)
            d = {}
            for r in getattr(st, "records", None) or ():
                for p, (o, n) in r.changes.items():
                    d[r.adapter, p, "old"], d[r.adapter, p, "new"] = S.plain(o), S.plain(n)
            out[h.uid[:4], e.seq, st.label] = d
    return out


def check(at):
    new = now()
    for k in {**LAST, **new}:
        a, b = LAST.get(k), new.get(k)
        if a is None or b is None:
            say(at, k, "GONE" if b is None else "MADE", [(p[0], p[1][:34]) for p in (b or a) if p[2] == "new"][:9])
        elif a != b:
            for p in [p for p in {**a, **b} if a.get(p) != b.get(p)][:3]:
                x, y = a.get(p, "-"), b.get(p, "-")
                i = next((i for i, (u, v) in enumerate(zip(x, y)) if u != v), 0)
                say(at, k, "CHANGED", p[1][:34], p[2], x[max(0, i - 40):i + 50], "=>", y[max(0, i - 40):i + 50])
    LAST.clear()
    LAST.update(new)


def around(mod, name, tag):
    real = getattr(mod, name)
    def f(*a, **k):
        r = real(*a, **k)
        check(f"{tag}{str(a[0])[:16] if a else ''}")
        return r
    setattr(mod, name, f)


push = history.History.push
def pushed(self, step):
    if len(self.entries) > self.cursor or step.label in ("Change", "after the jumps", "Nothing"):
        who = [f.name for f in traceback.extract_stack()[-9:-1]]
        for r in step.records or ():
            for p, (o, n) in list(r.changes.items())[:4]:
                say("  PUSH", step.label, step.seq, "cuts", len(self.entries) - self.cursor, r.adapter, p[:40], diff(o, n))
        say("  by", who)
    return push(self, step)


history.History.push = pushed
first = adapters.groups_first
def firsted(moves):
    first(moves)
    g = [p[4:12] + "/" + str(idmap.find(p[4:]) is not None) for h, cur in moves for i in range(min(h.cursor, cur), max(h.cursor, cur))
         for r in h.step(i).records for p in r.changes if p.startswith("@ls:") and "node_groups" in str(r.changes[p])[:300]]
    say("  first", [(h.cursor, cur) for h, cur in moves], g)


adapters.groups_first = firsted
for n in ("warn", "error"):
    def logged(text, real=getattr(log, n)):
        say("  LOG", str(text)[:200])
        real(text)
    setattr(log, n, logged)
around(L, "goto_after", "goto ")
around(T, "reopen", "reopen")
around(L, "tick_like", "tick ")
print("RESULT file", hindsight.__file__, flush=True)
H.run(getattr(T, sys.argv[1]))
H.finish()
