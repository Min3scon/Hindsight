"""h8_set.py own|glob scene|objects FROM TO: one setting changed by hand = one step; slider back and forward = both right."""
from h8_walk import *
mode, part, lo, hi = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
rich()
for o in S().objects:
    for m in o.modifiers: m.show_viewport = False
ready()
C = bpy.context
S().hindsight.use_global = mode == "glob"
W = {k: v for k, v in owners().items() if (k == "Scene") == (part == "scene")}
todo = {k: [(e, p.identifier) for e in v for p in props(at(e)) if p.identifier not in CRASH] for k, v in W.items()}
print("RESULT owners", {k: len(v) for k, v in todo.items()}, "at start", count(), flush=True)
bad, done, nostep, refused_ = [], 0, [], 0
hist = lambda n: runtime.reg().history_for(idmap.uid_of(S() if n == "Scene" else D.objects[n]))
for r in range(lo, min(hi, max(map(len, todo.values())))):
    set_ = {}
    before = {k: snap(W[k]) for k in W if r < len(todo[k])}
    for k in before:
        e, i = todo[k][r]; st = at(e)
        if st is None: continue
        try:
            v = other(st, st.bl_rna.properties[i])
            if v is None: refused_ += 1; continue
            print("SET", e, i, v, flush=True)
            setattr(st, i, v)
        except Exception as x: refused_ += 1; continue
        set_[k] = (e, i, v)
    n0 = {k: len(hist(k).entries) if hist(k) else 0 for k in W}; tick("Change", 1); 
    after = {k: snap(W[k]) for k in before}
    t1 = lens(); tick("Later", 1); late = {u for u, n in lens().items() if n != t1.get(u, 0)}
    if late: bad.append(("LATE", r, news(t1)[:3]))
    for k in list(set_):
        if after[k] == before[k]: refused_ += 1; del set_[k]; continue
        h = hist(k); made = (len(h.entries) if h else 0) - n0[k]
        if made != 1: nostep.append((made, *set_[k])); 
        if not made: del set_[k]
    done += len(set_)
    d = lambda a, b: [(x.split(".", 1)[-1], a.get(x), b.get(x)) for x in {**a, **b} if a.get(x, 0) != b.get(x, 0)][:3]
    n1 = lens()
    if set_:
        if mode == "own":
            for k in set_:
                h = hist(k); n = len(h.entries)
                runtime._goto_history(h, n - 1, True); tick("x")
                if (g := d(before[k], snap(W[k]))): bad.append(("BACK", *set_[k], g))
                runtime._goto_history(h, n, True); tick("x")
                if (g := d(after[k], snap(W[k]))): bad.append(("FORWARD", *set_[k], g))
        else:
            g_ = len(runtime._groups(runtime._visible_uids()))
            for pos, want, what in ((g_ - 1, before, "BACK"), (g_, after, "FORWARD")):
                runtime.global_goto(C, pos, True); tick("x")
                for k in set_:
                    if (g := d(want[k], snap(W[k]))): bad.append((what, *set_[k], g))
    if lens() != n1: bad.append(("SLIDER MADE", r, list(set_.values())[:3], news(n1)[:3], sum(lens().values()) - sum(n1.values())))
    for k, (e, i, v) in set_.items():       # by hand back to what it was
        try: setattr(at(e), i, before[k][f"{e}.{i}"] if type(before[k][f"{e}.{i}"]) is not list or not isinstance(v, set) else set(before[k][f"{e}.{i}"]))
        except Exception: pass
    tick("back by hand")
print("RESULT done", done, "refused", refused_, "not one step", len(nostep), "bad", len(bad))
for x in nostep[:25]: print("RESULT NOT1", str(x)[:200])
for x in bad[:25]: print("RESULT BAD", str(x)[:420])
