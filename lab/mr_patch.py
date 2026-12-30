"""Loaded before a test file: one RESULT line per test, and for a red one where and what."""
import os, traceback
import hindsight
import tests.harness as H
only = [x for x in os.environ.get("MR_ONLY", "").split(",") if x]
run0, fin0, count = H.run, H.finish, [0, 0]
print("RESULT product", hindsight.__file__, flush=True)


def run(f):
    if only and not any(o in f.__name__ for o in only):
        return

    def g():
        count[0] += 1
        print("LOOK == ", f.__name__, flush=True)
        try:
            f()
            print("RESULT green", f.__name__, flush=True)
            brief("END " + f.__name__)
        except BaseException as e:
            count[1] += 1
            tb = traceback.extract_tb(e.__traceback__)
            print("RESULT RED", f.__name__, type(e).__name__, str(e).replace("\n", " || ")[:2600], [(os.path.basename(x.filename), x.lineno) for x in tb[-4:]], flush=True)
            dump()
            raise
    g.__name__ = f.__name__
    return run0(g)


def finish(*a):
    print("RESULT end tests", count[0], "red", count[1], flush=True)
    return fin0(*a)


H.run, H.finish = run, finish
from hindsight.bl import runtime, idmap
from hindsight.core import globaltl


def dump():
    try:
        for h in runtime.reg().all():
            o = idmap.find(h.members[0]) if h.members else None
            print("LOOK  ", o and o.name, "at", h.cursor, "of", len(h.entries), "reach", h.reach(), "waits", h.waits_at(), " ".join(
                "%s:%s%s%s" % (e.seq, str(e.meta.get("label")).replace(" ", "_"), "" if getattr(globaltl, "back_number", lambda e: None)(e) is None else "[back %s]" % getattr(globaltl, "back_number", lambda e: None)(e),
                               "WALL" if e._bc and runtime.is_wall(e._bc[0]) else "") for e in h.entries), flush=True)
        print("LOOK   rows", [tuple(r[:2]) for r in runtime.step_list(__import__("bpy").context, 99)], flush=True)
    except BaseException as x:
        print("LOOK failed", repr(x)[:200], flush=True)
import bpy


def brief(when):
    try:
        out = []
        for h in runtime.reg().all():
            o = idmap.find(h.members[0]) if h.members else None
            out.append("%s at %s: %s" % (getattr(o, "name", None), h.cursor, " ".join(
                str(e.seq) + ("" if globaltl.back_number(e) is None else "=back to place %s" % globaltl.cursor_at(h, globaltl.back_number(e), i)) for i, e in enumerate(h.entries))))
        print("LOOK", when, "|", " | ".join(out), flush=True)
    except BaseException as x:
        print("LOOK failed", repr(x)[:200], flush=True)


MUT = os.environ.get("MR_MUT", "")


def shorten():
    for h in runtime.reg().all():
        if MUT == "opencut" and h.future_count():
            del h.entries[h.cursor:]
        if MUT == "openlose" and len(h.entries) > 3:
            del h.entries[-2]
            h.cursor = min(h.cursor, len(h.entries))


@bpy.app.handlers.persistent
def before(*_a):
    brief("before opening")


@bpy.app.handlers.persistent
def behind(*_a):
    shorten()
    brief("after opening ")


def hook(f):
    def g(*a, **k):
        r = f(*a, **k)
        for hs, fn in ((bpy.app.handlers.load_pre, before), (bpy.app.handlers.load_post, behind)):
            if fn in hs:
                hs.remove(fn)
            hs.insert(0, fn) if fn is before else hs.append(fn)
        return r
    return g


H.fresh = hook(H.fresh)
if MUT in ("cut", "lose"):
    from hindsight.bl import datarec
    dcommit0 = datarec.commit

    def dcommit(*a, **k):
        ns = {h.uid: len(h.entries) for h in runtime.reg().all()}
        if MUT == "cut":
            for h in runtime.reg().all():
                del h.entries[h.cursor:]
        r = dcommit0(*a, **k)
        for h in runtime.reg().all():
            if MUT == "lose" and len(h.entries) == ns.get(h.uid, 0) + 2:
                del h.entries[-3]
                h.cursor = min(h.cursor, len(h.entries))
        return r
    datarec.commit = dcommit
if MUT in ("cut", "lose"):         # a fault put back into the product: cut = the later steps go (before Choice 19); lose = Back is made, and one later step is lost: n + 1 steps
    commit0 = runtime.commit

    def commit(ob, *a, **k):
        try:
            h = runtime.history_of(ob)
        except Exception:
            h = None
        n = len(h.entries) if h is not None else 0
        if MUT == "cut" and h is not None and h.future_count():
            del h.entries[h.cursor:]
        r = commit0(ob, *a, **k)
        if MUT == "lose" and h is not None and len(h.entries) == n + 2:
            del h.entries[n - 1]
            h.cursor = min(h.cursor, len(h.entries))
        return r
    runtime.commit = commit
