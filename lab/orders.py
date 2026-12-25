"""orders.py OUT.json : what replay makes of a damaged file, damage before, between and after the sessions; each tree writes its own records"""
import sys, json, collections, itertools
from tests import test_core_journal as t
from hindsight.core import persist
from hindsight.core.history import Entry, History
from hindsight.core.registry import Registry
RULE, NAMES = hasattr(History("x", ["x"]), "below"), hasattr(History("x", ["x"]), "gone")
CACHE = {}
def rec(seq):
    if seq not in CACHE: CACHE[seq] = t._step_rec(seq, 0)[2]
    return CACHE[seq]
def ent(seq): return persist._journal_entry(rec(seq), {}, None)
import os; FROM = '_J["from"]' in open(os.path.join(os.path.dirname(persist.__file__), '../bl/persistence.py'), encoding='utf-8').read()
class Wrong(Exception): pass
class Sim:
    def __init__(s, n):
        s.on = {i: tuple(range(1, i)) for i in range(1, n + 1)}         # step -> the steps that lead to the state it was made on
        s.slots, s.cur, s.state, s.next, s.bad, s.recs = list(range(1, n + 1)), n, tuple(range(1, n + 1)), n + 1, set(), [("SAVE", {"s": "s0"}, b"")]
        s.sid, s.owner = 0, "s0"
    def walk(s, seqs, cur, state, seen):
        """state at every place of seqs, from `state` at cur; Wrong when a step isn't on the state it was made on"""
        st = {cur: state}
        for i in range(cur, len(seqs)):
            if s.on[seqs[i]] != st[i]: raise Wrong(f"{seqs[i]} on {st[i]}")
            st[i + 1] = st[i] + (seqs[i],)
        for i in range(cur, 0, -1):
            if s.on[seqs[i - 1]] + (seqs[i - 1],) != st[i]: raise Wrong(f"back over {seqs[i - 1]} from {st[i]}")
            st[i - 1] = s.on[seqs[i - 1]]
        return st
    def open(s):
        reg = Registry(); reg.load_report = {"damaged": []}; h = History("H1", ["objA"]); reg.by_object["objA"] = "H1"
        persist._put_history(reg, h, {"cursor": s.cur}, [None if q in s.bad else ent(q) for q in s.slots], {"damaged": []})
        reg.next_seq = s.filenext
        persist.replay(reg, list(s.recs)); s.h = h = reg.histories["H1"]; s.reg = reg
        own = [e.seq for e in h.entries]; st = s.walk(own, h.cursor, s.state, None); b = getattr(h, "branch", None)
        views = set(own)
        if b:
            bs = [e.seq for e in b[1]]; s.walk(bs, b[0], st[b[0]], None); views |= set(bs)
        s.told = bool(any(reg.replay_report["stopped"].values()))
        return views, b
    def j(s, rtype, header, payload=b""):
        h = s.h; header = dict(header, hist="H1", s=s.owner, **({"from": s.frm} if s.frm else {}))
        if RULE: header["under"] = h.gone
        if NAMES:
            if rtype in ("STEP", "DROP", "RESET"): s.no += 1; header["no"] = s.no
            if rtype in ("STEP", "TRUNC"):
                at = header["at" if rtype == "STEP" else "keep"]; header["after"] = h.entries[at - 1].seq if at else getattr(h, "below", 0)
        s.recs.append((rtype, header, payload))
    def start(s, full):
        """the next session: views it was given, mesh played to the end as the add-on does"""
        views, b = s.open(); s.sid += 1; old, s.owner = s.owner, f"s{s.sid}"; s.frm = [s.reg.journal_owner, None] if FROM and not (s.sid == 1 and len(s.recs) == 1) else None
        if s.sid == 1 and len(s.recs) == 1: s.recs[0] = ("SAVE", {"s": s.owner}, b"")
        elif not full: s.recs.append(("META", {"resync": True, "s": s.owner, **({"had": getattr(s.reg, "journal_no", 0)} if NAMES else {})}, b""))
        s.no = 0; h = s.h
        if b: h.cursor = b[0]; h.take_branch(); s.j("META", {"branch": True})
        s.st = s.now(views)
        if h.cursor != len(h.entries): h.cursor = len(h.entries); s.j("CURSOR", {"cursor": h.cursor})
        return views
    def now(s, _v):
        h = s.h; seqs = [e.seq for e in h.entries]
        s.mesh = s.on[seqs[0]] if seqs else s.state
        return None
    def at(s):
        h = s.h; return s.on[h.entries[h.cursor - 1].seq] + (h.entries[h.cursor - 1].seq,) if h.cursor else s.on[h.entries[0].seq] if h.entries else s.mesh
    def do(s, op):
        h = s.h
        if op == "s":
            m = s.at(); q = s.next; s.next += 1
            if h.cursor < len(h.entries): del h.entries[h.cursor:]; s.j("TRUNC", {"keep": h.cursor})
            s.on[q] = m; h.entries.append(ent(q)); h.cursor += 1; s.j("STEP", {"at": h.cursor - 1}, rec(q))
        elif op in "bB":
            s.mesh = s.at(); h.cursor = max(0, h.cursor - (1 if op == "b" else 3)); s.mesh = s.at(); s.j("CURSOR", {"cursor": h.cursor})
        elif op == "d":
            m = s.at(); n = h.delete_past(); s.mesh = m
            if n: s.j("DROP", {"n": n})
        elif op == "S":
            s.state = s.at(); s.slots, s.cur, s.bad = [e.seq for e in h.entries], h.cursor, set(); s.filenext = s.next
            s.recs = [("SAVE", {"s": s.owner}, b"")]; s.no = 0; s.frm = None
            if RULE: h.gone = h.below = 0
    def hurt(s, how):
        n = len(s.slots); pick = {"-": [], "1": [0], "m": [n // 2], "l": [s.cur - 1], "2": [0, s.cur - 1]}[how]
        s.bad |= {s.slots[i] for i in pick if 0 <= i < n}
def run(n, sess, dmg):
    """sess: per session (ops, disk full at its mark); dmg: damage before each session and after the last crash"""
    s = Sim(n); s.filenext = n + 1; out = []; views = None
    try:
        for k, (ops, full) in enumerate(sess):
            s.hurt(dmg[k]); s.start(full)
            for op in ops: s.do(op)
        have = [e.seq for e in s.h.entries]; s.hurt(dmg[-1]); s.last = have; views, _ = s.open()
    except Wrong as e: return ["WRONG " + str(e)]
    kept = [q for q in s.slots if q not in s.bad and q in have]
    # a saved step above or below the damaged one that the file itself can't reach isn't replay's doing
    lo = max([i + 1 for i in range(s.cur) if s.slots[i] in s.bad], default=0); hi = min([i for i in range(s.cur, len(s.slots)) if s.slots[i] in s.bad], default=len(s.slots))
    if [q for q in kept if q in s.slots[lo:hi] and q not in views]: out.append("SAVED GONE")
    miss = [q for q in have if q not in views and q not in s.slots]
    out.append("back " + ",".join(map(str, sorted(q for q in have if q in views and q not in s.slots))))
    if miss: out.append("refused " + ",".join(map(str, miss)) + ("" if s.told else " SILENT"))
    return out
def orders(small=False):
    A = ["ss", "bs", "Bs", "bds", "sbds", "dss", "sssS", "ssSs", "sbSs", "ssbS", "sdSs", "Sbs"]; D = "-1ml2"
    for a in A:
        for d in itertools.product(D, D): yield 3, ((a, False),), d
    for a, b in itertools.product(A[::3] if small else A, A):
        for d in (("-", x, y) for x in D for y in D) if not small else (("-", "-", "l"), ("-", "l", "-"), ("-", "1", "-"), ("-", "-", "1")):
            for full in ((False,) if small else (False, True)): yield 3, ((a, False), (b, full)), d
        if not small:
            for d in (("1", "-", "l"), ("l", "l", "-"), ("l", "-", "2")): yield 3, ((a, False), (b, False)), d
            for d in (("-", "-", "-", "l"), ("-", "l", "-", "1"), ("-", "-", "l", "-"), ("-", "1", "-", "l")): yield 3, ((a, False), (b, False), ("sbs", False)), d
if __name__ == "__main__":
    r = {repr(o): run(*o) for o in orders()}
    json.dump(r, open(sys.argv[1], "w")); c = collections.Counter(x.split(" ")[0] + (" silent" if "SILENT" in x else "") for v in r.values() for x in v)
    print("RESULT", len(r), dict(c))
