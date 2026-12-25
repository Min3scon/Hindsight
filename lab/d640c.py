"""d640c.py new|base damage|many   our own crash records with one key changed, and very long ones"""
import json, collections, glob
import s640c as S
from s640c import *
from hindsight.core import persist as PS
def write(jp, recs):
    os.path.exists(jp) and os.remove(jp)
    for x in glob.glob(glob.escape(jp[:-4]) + '-*.hsj'): os.remove(x)      # what the variant before set aside
    j = journal.Journal(jp)
    for t, h, p in recs: j.append(t, h, p)
    j.flush(); j.close()
def variants(recs):
    n = len(recs); uids = sorted({h["hist"] for _t, h, _p in recs if h.get("hist")}); first = next(i for i, r in enumerate(recs) if r[0] == "SAVE") + 1
    seqs = sorted({h["after"] for _t, h, _p in recs if h.get("after")})
    def put(i, **k): return recs[:i] + [(recs[i][0], dict(recs[i][1], **k), recs[i][2])] + recs[i+1:]
    def ins(i, h): return recs[:i] + [("META", dict(h, s=recs[max(i - 1, first)][1].get("s", recs[-1][1].get("s"))), b"")] + recs[i:]
    for i in range(first, n):
        t, h, _p = recs[i]
        if "after" in h:
            own = max(seqs) + 1 if h["after"] == max(seqs) else next((q for q in seqs if q > h["after"]), 0)
            for what, x in [("nobody", 999), ("itself or the next", own), ("negative", -3), ("huge", 10**15), ("text", "x"), ("none", None), ("list", [1]), ("true", True), ("real", float(h["after"]))] + [(f"step {'before' if q < h['after'] else 'later'}", q) for q in seqs if q != h["after"]] + [("first", 0)]:
                yield f"{t} after {what}", i, put(i, after=x)
            g = dict(h); g.pop("after"); yield f"{t} without after", i, recs[:i] + [(t, g, _p)] + recs[i+1:]
            for at in (0, 1, 2, 7): yield f"{t} place and after differ", i, put(i, **{"at" if t == "STEP" else "keep": at})
        if "no" in h:
            for x in (0, -1, h["no"] - 1, h["no"] + 1, 10**12, "x", None, 1.5): yield f"{t} no={'less' if x == h['no'] - 1 else 'more' if x == h['no'] + 1 else repr(x)}", i, put(i, no=x)
            g = dict(h); g.pop("no"); yield f"{t} without no", i, recs[:i] + [(t, g, _p)] + recs[i+1:]
        if h.get("resync"):
            for x in (0, 50, -1, "x", None): yield f"had={x!r}", i, put(i, had=x)
        for x in (["a", "b"], "x", 5, None, [None, None]): yield f"from={x!r}", i, put(i, **{"from": x})
        for x in ({uids[0]: 10**9}, {uids[0]: -2}, {uids[0]: -1}, {uids[0]: 1}, {uids[-1]: 2}, {uids[0]: None}): yield f"lost={list(x.values())}", i, put(i, lost=x)
        if t == "TRUNC": yield "alone put in", i, put(i, alone=True)
        for u in uids + ["nobody"]:
            w = "nobody" if u == "nobody" else "own"
            yield f"older versions' mark {w}", i, ins(i, {"hist": u, "members": 2})
            yield f"branch mark {w}", i, ins(i, {"hist": u, "members": 2, "branch": True})
            yield f"branch mark without members {w}", i, ins(i, {"hist": u, "branch": True})
            yield f"file_at {w}", i, ins(i, {"hist": u, "file_at": 1, "branch": True})
        yield "older versions' mark, no history", i, ins(i, {"members": 2})
        if i + 2 < n: yield "two left out", i, recs[:i] + recs[i+2:]
        yield "all from here twice", i, recs + recs[i:]
def p_damage(only="", secs="1500"):
    t0, sums = time.time(), collections.defaultdict(collections.Counter)
    for tag, s in {"one": ["sA sA sA save 1 sA sA"], "again": ["sA sA sA save 1 sA", "win sA 1 sA"], "deep": ["sA sA sA sA save 3 sA 2 sA 1 sA", "win 1 sA", "win sA"], "two": ["global sA sB sA sB save 2 sA sB", "win sA"]}.items():
        if only not in ("", "all", tag): continue
        path = crashes("dmg_" + tag, *s); jp = P.journal_path(path, False)
        blend = open(path, "rb").read(); was, known, _s, more = pickle.load(open(path + ".state", "rb"))
        recs = [tuple(r[:3]) for r in journal.headers(jp, True)]
        print("==", tag, was, [(r[0], r[1].get("no"), r[1].get("after")) for r in recs], flush=True)
        for what, i, new in variants(recs):
            if time.time() - t0 > float(secs): print("STOPPED at", tag, what, i); break
            H.fresh(); open(path, "wb").write(blend); write(jp, new); t = time.time()
            try: opened(path); v, text = judge(path, known, was, more)
            except Exception as e: v, text = "ERROR", repr(e)[:200]
            if time.time() - t > 10: v += " SLOW"
            sums[v][what] += 1
            if v.startswith(("WRONG", "LOST, SILENT", "ERROR", "EXTRA", "ORDER")) or "SLOW" in v: print(f"[{v}] {tag} {i} {what} :: {text[:420]}", flush=True)
        H.fresh()
    for v, c in sums.items(): print("SUM", WHO, v, sum(c.values()))
def p_many(count="100000", steps="300", which=""):
    """very long records of small ones; seconds to open"""
    N = int(count); path = crashes("many", "sA " * int(steps) + "save", ); jp = P.journal_path(path, False); blend = open(path, "rb").read()
    go(path, "win 1 sA" if False else f"win {int(steps) - 1} sA"); recs = [tuple(r[:3]) for r in journal.headers(jp, True)]
    k = next(i for i, r in enumerate(recs) if r[0] == "STEP"); base, (_t, sh, sp) = recs[:k], recs[k]; sid, u = sh["s"], sh["hist"]
    if recs[k - 1][0] == "TRUNC": base = recs[:k - 1]
    n = int(steps); seq = sh.get("after") or n - 1; drop = lambda no, hist=u: ("DROP", {"hist": hist, "n": 0, "s": sid, "no": no}, b""); again = ("META", {"resync": True, "s": sid}, b"")
    step = lambda **q: ("STEP", dict(sh, **q), sp)
    print("steps", n, [(r[0], {a: b for a, b in r[1].items() if a in ("at", "after", "no", "hist", "had")}) for r in recs[-4:]], flush=True)
    M = N // 3
    cases = {
     "plain cuts": lambda: [("TRUNC", {"hist": u, "keep": n, "s": sid}, b"")] * N,
     "cuts that stand on nobody": lambda: [("TRUNC", {"hist": u, "keep": n, "after": 10**9, "s": sid}, b"")] * N,
     "branch, drop, opened again": lambda: [step(no=1), drop(2), again] * M,
     "branch, opened again": lambda: [step(no=1), again] * (N // 2),
     "steps that stand on nobody": lambda: [step(no=i + 1, after=10**9) for i in range(N // 5)],
     "steps in a circle": lambda: [step(no=i + 1, after=[seq, seq + 2][i % 2], at=[n - 1, n][i % 2]) for i in range(N // 5)],
     "many histories, numbers left out": lambda: [("TRUNC", {"hist": f"h{i}", "keep": 0, "s": sid, "alone": True}, b"") for i in range(N // 4)] + [drop(2 * i + 5) for i in range(N * 3 // 4)],
     "marks for older versions": lambda: [("META", {"hist": f"h{i % 9}", "members": 2, "s": sid}, b"") for i in range(N)],
     "lost everywhere": lambda: [("META", {"hist": u, "members": 2, "s": sid, "lost": {f"h{i}": 1 for i in range(j, j + 5)}}, b"") for j in range(N)],
     "branch taken and offered": lambda: [step(no=1), again, ("META", {"hist": u, "members": 2, "branch": True, "s": sid}, b""), again] * (N // 4),
    }
    for tag, f in cases.items():
        if which and which not in tag: continue
        H.fresh(); open(path, "wb").write(blend); write(jp, base + f()); t = time.time()
        try: opened(path); e = ""
        except Exception as x: e = repr(x)[:150]
        t = time.time() - t; notes = [m[:110] for m in R.notes()]; st = state().get("A", ([], 0))
        print(f"[{'SLOW' if t > 10 else 'quick'}] {WHO} {tag}: {t:.1f} s, {len(st[0])} steps at {st[1]}, {len(notes)} notes {notes[:2]} {TOLD and TOLD[0][0]} {e}", flush=True)
if __name__ == "__main__":
    print("Blender", bpy.app.version_string, WHO, hindsight.__file__, flush=True)
    try: globals()["p_" + sys.argv[2]](*sys.argv[3:])
    except Exception: print(sys.argv[2], "FAILED", traceback.format_exc()[-1500:])
