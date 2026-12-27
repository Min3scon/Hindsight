"""rs3_diag.py TREE: a change right before a jump beside a missing group: is it recorded, is it held (S step at the jump and value held, W step but value wrong, a step only at the next operator, L lost, c an old step cut)"""
import os, sys
TREE = sys.argv[1]
sys.path[:0] = [TREE]
import hindsight
import tests.test_bl_slider_rule as S
from hindsight.bl import adapters, datarec, idmap, runtime
print("RESULT product", hindsight.__file__, flush=True)
D, C = S.D, S.C
S.ATTACKS["plain"] = [lambda: setattr(S.mat().nodes["Principled BSDF"].inputs["Roughness"], "default_value", .7), S.move, S.move]
rough = lambda: S.mat().nodes["Principled BSDF"].inputs["Roughness"]
def recs(d):
    out = []
    for k, r in d.items():
        n = ((r.get("tree") or {}).get("node") or {}).get("Principled BSDF") if isinstance(r, dict) else None
        if n and (idmap.uid_of(D.materials["Paint"]) or "?") in k[-1]:
            out.append(round(dict(n.get("in") or ()).get("Roughness", -1), 3))
    return out
def stage(tag, was):
    st = [x for u in datarec.tracked_uids() for x in recs(datarec._state(u).values or {})]
    print("RESULT   ", tag, "blender", round(rough().default_value, 3), "state", st, "wanted", recs(adapters.WANTED), "waits", sorted(p.split("|")[-1] for d in adapters.MISSING_REFS.values() for p in d), "n", S.count(), "new", sorted((s, l) for _u, s, l in S.which() - was), "cut", sorted((s, l) for _u, s, l in was - S.which()), flush=True)
def leaves(a, b, p=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in [*a, *(k for k in b if k not in a)]:
            yield from leaves(a.get(k, "-"), b.get(k, "-"), p + "/" + str(k))
    elif a != b:
        yield p[-90:], repr(a)[:130], repr(b)[:130]
def held():
    return {u: dict(datarec._state(u).values or {}) for u in datarec.tracked_uids()}
def jump(kind, k):
    if kind == "drag":
        c = []
        runtime.goto(C, k, False, c)
        runtime.goto(C, k, True, c)
    else:
        S.go(k)
def one(kind, name, k, loud=False):
    S.played(name)
    n = S.count()
    for x in (0, n):
        S.go(x); S.look()
    was = S.which()
    loud and stage("at the end", was)
    (S.silent if kind == "silent" else S.by_hand)(rough(), .875)
    loud and stage("changed", was)
    if loud:
        runtime.commit_waiting(); stage("commit_waiting", was)
    jump(kind, k)
    now = S.which() - was
    loud and stage("jumped to %d" % k, was)
    for i in range(3):
        a, w = held() if loud else {}, S.which()
        S.act(lambda: None)
        if loud and S.which() != w:
            b = held()
            [print("RESULT     the operator's step:", getattr(idmap.find(u), "name", u), *x, flush=True) for u in a for x in [*leaves(a[u], b.get(u, {}))][:4]]
        loud and stage("act %d" % i, was)
    made, cut = S.which() - was, was - S.which()
    for x in (S.count(), 0, S.count()):
        S.go(x); S.look()
        loud and stage("at %d" % x, was)
    ok = abs(rough().default_value - .875) < 1e-6
    return n, ("S" if now else "a") * bool(made) * ok + "W" * bool(made and not ok) + "L" * (not made) + "c" * bool(cut)
for kind in ("silent", "typed", "drag"):
    for name in ("plain", "copy of a copy", "original deleted"):
        n, out = one(kind, name, 0)
        out = [out] + [one(kind, name, k)[1] for k in range(1, n)]
        print("RESULT", kind, name, "n", n, " ".join(out), flush=True)
for kind, name, k in (("silent", "copy of a copy", 1), ("typed", "original deleted", 2)):
    print("RESULT TRACE", kind, name, k, flush=True)
    one(kind, name, k, True)
os._exit(0)
