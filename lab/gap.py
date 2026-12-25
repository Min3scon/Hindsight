"""gap.py MODE OUT PART/N : orders.py's sessions with a record gone from the file, before a session or after the last crash.
MODE one: any one record, one object, 1 to 3 sessions; mark: a session's opening mark and up to one more, three sessions;
two / twomark: the same for two objects. Result per case as orders.run gives it."""
import collections, itertools, json, sys
from types import SimpleNamespace
import orders as o
from hindsight.core import persist
from hindsight.core.history import History
from hindsight.core.registry import Registry
SHARED = "recs next filenext sid owner frm no reg".split()
class Sim(o.Sim):
    def __init__(s, n, c, k):
        s.c = c; super().__init__(n); s.dropped = set(); s.uid = f"H{k + 1}"; f = k * n
        s.on = {f + i: tuple(range(f + 1, f + i)) for i in range(1, n + 1)}
        s.slots, s.state = list(range(f + 1, f + n + 1)), tuple(range(f + 1, f + n + 1)); c.next = c.filenext = f + n + 1; c.sims.append(s)
    def j(s, *a): super().j(*a); s.recs[-1][1]["hist"] = s.uid
    def do(s, op):
        if op == 'd': s.dropped |= {e.seq for e in s.h.entries[:s.h.cursor]}
        for q in s.c.sims if op == "S" else [s]: o.Sim.do(q, op)
for a in SHARED: setattr(Sim, a, property(lambda s, a=a: getattr(s.c, a), lambda s, v, a=a: setattr(s.c, a, v)))
def load(c):
    reg = Registry(); reg.load_report = {"damaged": []}
    for q in c.sims:
        h = History(q.uid, ["ob" + q.uid]); reg.by_object["ob" + q.uid] = q.uid
        persist._put_history(reg, h, {"cursor": q.cur}, [None if e in q.bad else o.ent(e) for e in q.slots], {"damaged": []})
    reg.next_seq = c.filenext; persist.replay(reg, list(c.recs)); c.reg = reg
    for q in c.sims:
        h = q.h = reg.histories[q.uid]; own = [e.seq for e in h.entries]; st = q.walk(own, h.cursor, q.state, None)
        q.b = getattr(h, "branch", None); q.views = set(own)
        if q.b: bs = [e.seq for e in q.b[1]]; q.walk(bs, q.b[0], st[q.b[0]], None); q.views |= set(bs); q.start = st[q.b[0]]
        r = reg.replay_report["stopped"]; q.told = bool(r.get(q.uid) or r.get(None)); q.else_ = any(r.values()) and not q.told
def start(c, full):
    load(c); c.sid += 1; c.owner = f"s{c.sid}"; new = c.sid == 1 and len(c.recs) == 1
    c.frm = [c.reg.journal_owner, None] if o.FROM and not new else None
    if new: c.recs[0] = ("SAVE", {"s": c.owner}, b"")
    elif not full: c.recs.append(("META", {"resync": True, "s": c.owner, **({"had": getattr(c.reg, "journal_no", 0)} if o.NAMES else {})}, b""))
    c.no = 0
    for s in c.sims:
        h = s.h
        if s.b: h.cursor = s.b[0]; h.take_branch(); s.j("META", {"branch": True})
        s.now(s.views)
        if s.b and not h.entries: s.mesh = s.start
        if h.cursor != len(h.entries): h.cursor = len(h.entries); s.j("CURSOR", {"cursor": h.cursor})
def run(objs, sess, dmg, pat, when=None, gone=()):
    """dmg: per object, before each session and after the last crash; the records numbered `gone` leave the file before session `when`.
    -> result, records by `when`: [index, type]"""
    c = SimpleNamespace(sims=[]); [Sim(3, c, k) for k in range(objs)]; lists, tail = [], set()
    def damage(k):
        lists.append([(i, r[0], "resync" in r[1]) for i, r in enumerate(c.recs) if i])
        for q in c.sims: q.hurt(dmg[q.uid == "H2"][k])
        if k == when:
            for i in gone:      # a step after which its session wrote no numbered record: nobody can know of it
                t, hd, _p = c.recs[i]
                if t == "STEP" and not any(r[1].get("no", 0) > hd.get("no", 0) and r[1].get("s") == hd["s"] and j not in gone for j, r in enumerate(c.recs)): tail.add(i)
            c.recs = [r for i, r in enumerate(c.recs) if i not in gone]
    try:
        for k, (ops, full) in enumerate(sess):
            damage(k); start(c, full)
            for i, op in enumerate(ops): c.sims[int(pat[i % len(pat)]) % objs].do(op)
        have = {q.uid: [e.seq for e in q.h.entries] for q in c.sims}; damage(len(sess)); load(c)
    except o.Wrong as e: return ["WRONG " + str(e)], lists
    out, back, miss, dumb, other = [], [], [], [], []
    for s in c.sims:
        kept = [q for q in s.slots if q not in s.bad and q in have[s.uid] and q not in s.dropped]
        lo = max([i + 1 for i in range(s.cur) if s.slots[i] in s.bad], default=0); hi = min([i for i in range(s.cur, len(s.slots)) if s.slots[i] in s.bad], default=len(s.slots))
        if [q for q in kept if q in s.slots[lo:hi] and q not in s.views]: out.append("SAVED GONE")
        m = [q for q in have[s.uid] if q not in s.views and q not in s.slots]; miss += m
        back += [q for q in have[s.uid] if q in s.views and q not in s.slots]
        if m and not s.told: (other if s.else_ else dumb).extend(m)
    out.append("back " + ",".join(map(str, sorted(back))))
    if miss: out.append("refused " + ",".join(map(str, miss)) + (" SILENT" + (" tail" if tail else "") if dumb else " ELSEWHERE" + (" tail" if tail else "") if other else ""))
    return out, lists
def cases(mode):
    A = ["ss", "bs", "Bs", "bds", "sbds", "dss", "ssSs", "sbSs", "Sbs", "sbs", "sBsbs"]; N = "----"
    D = [N, "---l", "-l--", "--1-", "1---", "-m-1"]
    if mode == "one":
        for a, b in itertools.product(A, A): yield 1, ((a, False), (b, False)), ("---",), "0"
        for a in A:
            for d in ("-l", "l-", "-1", "1-", "--"): yield 1, ((a, False),), (d,), "0"
    if mode in ("one", "mark"):
        for a, b, x in itertools.product(A[1::2], A[::3], ("s", "sbs", "bbs", "dss")):
            for d in D[:1] if mode == "one" else D: yield 1, ((a, False), (b, False), (x, False)), (d,), "0"
    if mode in ("two", "twomark"):
        for a, b in itertools.product(("ssss", "ssbbss", "bbss", "sdsbsds", "BBssdd", "ssSSbs"), ("ssss", "bbss", "sbsdss")):
            for d in ((N, N), ("--l-", N), (N, "-1--")):
                for p in ("01", "001"):
                    yield 2, ((a, False), (b, False)) + ((("ssbs", False),) if mode == "twomark" else ()), d, p
if __name__ == "__main__":
    mode, out, part = sys.argv[1:4]; i, n = map(int, part.split("/")); res = {}
    for base in list(cases(mode))[i::n]:
        r, lists = run(*base); res[repr(base)] = r
        for when, l in enumerate(lists):
            for x, t, mark in l:
                if "mark" not in mode: res[repr((*base, when, (x,)))] = run(*base, when, (x,))[0]
                elif mark:
                    for y in {x, *(y for y, *_ in l)}: g = tuple(sorted({x, y})); res[repr((*base, when, g))] = run(*base, when, g)[0]
    json.dump(res, open(out, "w")); c = collections.Counter()
    for v in res.values():
        for x in v: c[x.split(" ")[0] + "".join(" " + w for w in ("SILENT", "tail", "ELSEWHERE", "GONE") if w in x)] += 1
    print("RESULT", mode, part, len(res), dict(c))
