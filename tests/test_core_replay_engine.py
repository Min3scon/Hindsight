"""#136 (24.8): crash journal replay runs in the engine. hindsight/core/persist.py's journal_belongs, _save_point,
_journal_entry, _group and replay (the engine's) against tests/reference/replay.py, bit for bit (dev/RUST_PLAN.md
rule 2): random registries and random journals (hypothesis: every record type, sane and hostile headers, steps of
other histories and sessions, joins, resyncs) give the same result or the same exception (class and message) and
leave the same registry behind, either way (every history's members, cursor, morph target, recovered cursor, every
step's bytes, CRC, meta and which metas share their strings, the settings, the saved values, the replay report);
every journal of the corpus, cut at every record, with flipped bytes and with record headers of the wrong types,
read with the engine's Journal (24.2), replays the same onto its own registry, an empty one and a busy one.
Run: <bpy python> tests/test_core_replay_engine.py"""
import ast
import copy
import os
import shutil
import sys
import tempfile
import types

import numpy as np
from hypothesis import HealthCheck, given, settings, strategies as st

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tests.runner as R  # noqa: E402
from tests import corpus as C, equiv  # noqa: E402
from tests.reference import history as rhistory, registry as rregistry, replay as ref  # noqa: E402
from tests.reference import step as rstep, types as rtypes  # noqa: E402
from hindsight.core import history, journal, persist, registry, step  # noqa: E402
from hindsight.core import types as etypes  # noqa: E402

FAST = settings(max_examples=300, deadline=None, suppress_health_check=list(HealthCheck))
REF = types.SimpleNamespace(m=ref, Entry=rtypes.Entry, History=rhistory.History, Registry=rregistry.Registry,
                            read_header=rstep.read_header, step_from_bytes=rstep.step_from_bytes)
ENG = types.SimpleNamespace(m=persist, Entry=etypes.Entry, History=history.History, Registry=registry.Registry,
                            read_header=step.read_header, step_from_bytes=step.step_from_bytes)
UIDS = ("H1", "H2", "H3")
OBS = ("obA", "obB", "obC")
SHARED = ("label", "mode", "target", "kind")
NONE = "<not set>"


# ------------------------------------------------------------------------------ steps, registries, journals
def _step(seq, extra):
    rng = np.random.default_rng(seq)
    idx = np.unique(rng.integers(0, 200, size=12).astype(np.uint32))
    vals = rng.integers(0, 2 ** 32, size=(len(idx), 3), dtype=np.uint64).astype(np.uint32)
    s = etypes.Step(seq=seq, label=f"Stroke {seq % 3}", mode="SCULPT", target=OBS[seq % 2], time=float(seq),
                    kind=etypes.DELTA, deltas=[etypes.ChannelDelta(etypes.POSITION_KEY, idx, vals, (True, True))])
    if extra is not None:
        s.extra = extra
    return step.step_to_bytes(s)


EXTRAS = (None, {"op": 3}, {"op": "x"}, {"op": None}, {"op": 2.5}, {"brush": "Draw"}, {"op": "7"})
POOL = [_step(seq, EXTRAS[seq % len(EXTRAS)]) for seq in range(1, 11)] + [_step(5, {"op": 9}), _step(2, None)]
JUNK = (b"not a step", b"", b"\x00" * 40)


def make_entry(F, i, raw):
    b = POOL[i]
    fresh = lambda m: {k: "".join(list(v)) if type(v) is str else v for k, v in m.items()}  # noqa: E731
    if raw:       # each meta its own strings: which ones the readers share is not replay's business
        s = F.step_from_bytes(b)
        return F.Entry(step=s, meta=fresh(s.meta()))
    return F.Entry(blob=b, meta=fresh(F.read_header(b)["meta"]))


def build(F, plan):
    reg = F.Registry()
    for k, hp in enumerate(plan["hists"]):
        h = F.History(UIDS[k], list(hp["members"]))
        h.entries = [make_entry(F, i, raw) for i, raw in hp["steps"]]
        h.cursor, h.morph_target, h.enabled = min(hp["cursor"], len(h.entries)), hp["morph"], hp["enabled"]
        reg.histories[h.uid] = h
        for m in hp["members"]:
            reg.by_object[m] = h.uid
    reg.next_seq = plan["next_seq"]
    if plan["save_id"] is not NONE:
        reg.save_id = plan["save_id"]
    reg.saved = copy.deepcopy(plan["saved"])
    reg.everything, reg.named_off = set(plan["everything"]), set(plan["named_off"])
    reg.by_object.update(plan["stray"])     # objects of histories gone, or not listed as members (a join cut off)
    return reg


def state(reg):
    """Everything replay may touch, in one form for both sides."""
    hs, ids, shape = [], {}, []
    for uid, h in getattr(reg, "histories", {}).items():
        steps = []
        for e in h.entries:
            steps.append((e.step is None, equiv.plain(e.step), e._bc, e.meta))
            if type(e.meta) is dict:
                shape += [(k, ids.setdefault(id(e.meta[k]), len(ids))) for k in SHARED if k in e.meta]
        hs.append((uid, h.uid, list(h.members), h.cursor, h.enabled, h.morph_target, getattr(h, "unknown", NONE),
                   getattr(h, "recovered_cursor", None), steps))    # the engine's History holds it, None at first
    out = {"hists": hs, "shared": shape}
    out.update({n: getattr(reg, n, NONE) for n in ("by_object", "next_seq", "everything", "named_off", "unnamed_on",
                                                   "everything_chosen", "saved", "replay_report", "save_id")})
    return out


def run(f, *a):
    try:
        return f(*a)
    except Exception as e:  # noqa: BLE001  (compared below)
        return e


def same_outcome(r, e, what):
    if isinstance(r, BaseException) or isinstance(e, BaseException):
        assert equiv._exc(r) == equiv._exc(e), f"{what}: reference {equiv._exc(r)!r}, engine {equiv._exc(e)!r}"
        return
    where = equiv._diff(r, e)
    assert where is None, f"{what}: differs at {where}"


def dup(records):
    """Each side its own copy of the records; a memoryview payload (no deep copy) is shared."""
    if type(records) is not list:
        return copy.deepcopy(records)
    return [tuple(x if type(x) is memoryview else copy.deepcopy(x) for x in r) if type(r) is tuple
            else copy.deepcopy(r) for r in records]


def replayed(plan, records, what="replay"):
    """Replay `records` onto the registry of `plan` on both sides: the same journal_belongs, _save_point, result or
    exception, and the same registry afterwards. Returns the reference's result."""
    out = []
    for F in (REF, ENG):
        reg = build(F, plan) if isinstance(plan, dict) else plan(F)
        recs = dup(records)
        belongs = run(F.m.journal_belongs, reg, recs)
        point = run(F.m._save_point, recs, getattr(reg, "save_id", None))
        res = run(F.m.replay, reg, recs)
        out.append((belongs, point, res, state(reg), recs))
    (rb, rp, rr, rs, rrec), (eb, ep, er, es, erec) = out
    same_outcome(rb, eb, what + ": journal_belongs")
    same_outcome(rp, ep, what + ": _save_point")
    same_outcome(rr, er, what)
    where = equiv._diff(rs, es)
    assert where is None, f"{what}: registry differs at {where}"
    where = equiv._diff(rrec, erec)
    assert where is None, f"{what}: records differ afterwards at {where}"
    return rr


# ------------------------------------------------------------------------------ hypothesis
SMALL = st.integers(-2, 9)
HOSTILE = st.sampled_from(["1", "x", 1.5, None, True, [2], 10 ** 30, -(10 ** 30)])
NUM = st.one_of(SMALL, SMALL, SMALL, HOSTILE)
UID = st.one_of(st.sampled_from(UIDS + ("H9",)), st.sampled_from(UIDS + ("H9",)),
                st.sampled_from(["", None, 5, ("t",), ["L"]]))
MEMBERS = st.one_of(st.lists(st.sampled_from(OBS), max_size=3), st.sampled_from([None, 5, "ab", ()]))
SANE_UID = st.sampled_from(UIDS + UIDS + ("H9", "", None))
SANE_MEMBERS = st.lists(st.sampled_from(OBS), max_size=3)
SESSION = st.sampled_from(["s1", "s1", "s2", None])
SID = st.sampled_from(["sidA", "sidB", None, ""])


@st.composite
def header(draw, rtype, rough):
    """A record's header: sane values only, or (rough) now and then a value of the wrong type or size."""
    h = {}
    NUM, UID, MEMBERS = (globals()["NUM"], globals()["UID"], globals()["MEMBERS"]) if rough else         (SMALL, SANE_UID, SANE_MEMBERS)
    opt = lambda key, s, p=0.5: h.__setitem__(key, draw(s)) if draw(equiv.floats(st, 0, 1)) < p else None  # noqa: E731
    if rtype != "META_EVERYTHING" and rtype != "SAVE":
        opt("hist", UID, 0.95)
    opt("s", SESSION, 0.4)
    if rtype == "SAVE":
        opt("save_id", SID, 0.8)
    elif rtype == "STEP":
        opt("at", NUM, 0.85)
    elif rtype == "CURSOR":
        opt("cursor", NUM, 0.9)
    elif rtype == "TRUNC":
        opt("keep", NUM, 0.9)
    elif rtype == "DROP":
        opt("n", NUM, 0.9)
    elif rtype == "RESET":
        opt("at", NUM, 0.4)
        opt("mesh", st.one_of(st.dictionaries(st.sampled_from(OBS), st.sampled_from(["f1", "f2"]), max_size=2),
                              st.just("f1")), 0.3)
    elif rtype == "META":
        if draw(equiv.floats(st, 0, 1)) < 0.25:
            h.pop("hist", None)
            opt("resync", st.sampled_from([True, False, 1]), 0.6)
            opt("saved", st.one_of(st.dictionaries(st.sampled_from(OBS), st.just({"mesh": "fs"}), max_size=2),
                                   st.just(5)), 0.5)
            opt("parts", SID, 0.5)
        else:
            opt("members", MEMBERS, 0.4)
            opt("enabled", st.sampled_from([True, False, 0, ""]), 0.3)
            opt("morph_target", NUM, 0.3)
            opt("file_at", NUM, 0.2)
    elif rtype == "META_EVERYTHING":
        opt("unnamed", st.sampled_from([True, False, 0]), 0.3)
        opt("uid", st.sampled_from(["matE", "obA", None, ["L"]]), 0.8)
        opt("on", st.sampled_from([True, False, 0, "y"]), 0.8)
    if rough and draw(equiv.floats(st, 0, 1)) < 0.03:
        return draw(st.sampled_from([None, {}, [1, 2], "x", 0]))
    return h


RTYPES = ("STEP", "STEP", "STEP", "CURSOR", "TRUNC", "DROP", "RESET", "RESET", "META", "META", "SAVE",
          "META_EVERYTHING", "BOGUS")


@st.composite
def record(draw, rough):
    rtype = draw(st.sampled_from(RTYPES))
    payload = b""
    if rtype == "STEP":
        k = draw(st.integers(0, len(POOL) + (2 if rough else -1)))
        payload = POOL[k] if k < len(POOL) else JUNK[k - len(POOL)]
        wrap = draw(st.sampled_from([bytes, bytes, bytes, bytearray, memoryview]))
        payload = wrap(payload)
    return (rtype, draw(header(rtype, rough)), payload)


def journals(n):
    return st.sampled_from([False, False, True]).flatmap(lambda rough: st.lists(record(rough), max_size=n))


HIST = st.fixed_dictionaries({
    "members": st.lists(st.sampled_from(OBS), max_size=2, unique=True),
    "steps": st.lists(st.tuples(st.integers(0, len(POOL) - 1), st.booleans()), max_size=6),
    "cursor": st.integers(0, 6), "morph": st.one_of(st.none(), st.integers(-1, 6)), "enabled": st.booleans()})
PLAN = st.fixed_dictionaries({
    "hists": st.lists(HIST, max_size=3), "next_seq": st.integers(1, 12),
    "save_id": st.sampled_from(["sidA", "sidB", None, NONE]),
    "saved": st.sampled_from([{}, {"obA": {"mesh": "f0", "values": [1]}}, {"obB": 3}, None]),
    "stray": st.sampled_from([{}, {}, {"obC": "H3"}, {"obC": "H1"}, {"obD": "H2"}]),
    "everything": st.sets(st.sampled_from(["matE", "obA"])), "named_off": st.sets(st.sampled_from(["matE", "obB"]))})


@given(PLAN, journals(24))
@FAST
def test_random_journals_replay_the_same(plan, records):
    replayed(plan, records)


@given(PLAN, journals(12), journals(12), SID, SESSION)
@FAST
def test_after_a_save_or_a_parts_marker(plan, before, after, sid, s):
    """A SAVE (or a marker that the parts of this save hold every step, #124) in the middle: only what follows is
    replayed, by its owner."""
    mark = ("SAVE", {"save_id": sid, "s": s}, b"") if s != "s2" else ("META", {"parts": sid, "s": s}, b"")
    replayed(plan, before + [mark] + after)


@given(PLAN, st.data())
@FAST
def test_joins_and_resets_write_steps_again(plan, data):
    """Resets and joins that write steps known from before again (by their number), some cut short, some with new
    steps after them, the join's target sometimes a history that had no RESET; random records before and after."""
    recs = data.draw(st.sampled_from([[], [("SAVE", {"save_id": plan["save_id"], "s": "s1"}, b"")]]))
    recs += data.draw(journals(6))
    if plan["hists"]:
        order = data.draw(st.permutations(range(len(plan["hists"]))))
        steps = []
        for k in order:
            hp = plan["hists"][k]
            hdr = data.draw(st.sampled_from([{}, {}, {"at": hp["cursor"]}, {"mesh": {"obA": "f9"}}]))
            recs.append(("RESET", dict(hdr, hist=UIDS[k]), b""))
            steps += [i for i, _raw in hp["steps"]]
        last = data.draw(st.sampled_from([UIDS[order[-1]], UIDS[order[-1]], "H9"]))
        again = steps[:data.draw(st.integers(0, len(steps)))] + data.draw(st.lists(st.integers(0, len(POOL) - 1),
                                                                                    max_size=3))
        recs += [("STEP", {"hist": last, "at": at}, POOL[i]) for at, i in enumerate(again)]
    replayed(plan, recs + data.draw(journals(8)))


def test_a_join_after_dropped_steps():
    """A join takes in a history the session had dropped steps of: the merged history (no RESET of its own) starts
    from objects that aren't the file's, so it is left out."""
    plan = {"hists": [{"members": ["obA"], "steps": [(0, False), (1, False)], "cursor": 0, "morph": None,
                       "enabled": True}], "next_seq": 3, "save_id": None, "saved": {}, "everything": set(),
            "named_off": set(), "stray": {}}
    recs = [("DROP", {"hist": "H1", "n": 1}, b""), ("RESET", {"hist": "H1"}, b""), ("STEP", {"hist": "H9", "at": 0},
                                                                                  POOL[2]),
            ("STEP", {"hist": "H9", "at": 1}, POOL[1])]
    assert replayed(plan, recs) == 2          # the steps left out are not counted
    for F in (REF, ENG):
        reg = build(F, plan)
        F.m.replay(reg, copy.deepcopy(recs))
        assert reg.replay_report == {"stopped": {"H9": 2}}, reg.replay_report


# ------------------------------------------------------------------------------ the helpers on their own
def test_facades_name_the_engine():
    """persist.py's replay names are the engine's; it defines none of them, and has no Python left."""
    N = persist._N
    names = {"journal_belongs": "journal_belongs", "_save_point": "save_point", "_journal_entry": "journal_entry",
             "_group": "replay_group", "replay": "replay"}
    for name, eng in names.items():
        assert getattr(persist, name) is getattr(N, eng), name
    tree = ast.parse(open(persist.__file__, encoding="utf-8").read())
    defs = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    assert not defs - {"NewerFormatError"}, defs


def test_journal_entry():
    """Each payload as an entry with its meta read from the header, the shared strings set; junk fails alike."""
    for F in (REF, ENG):
        F.strings = {"Stroke 1": "Stroke 1", "obA": "obA"}
    for i, b in enumerate(POOL + list(JUNK)):
        for wrap in (bytes, bytearray, memoryview):
            got = [run(F.m._journal_entry, wrap(b), F.strings, F.step_from_bytes) for F in (REF, ENG)]
            key = [g if isinstance(g, BaseException) else (g.step is None, equiv.plain(g.step), g._bc, g.meta)
                   for g in got]
            same_outcome(*key, f"payload {i} as {wrap.__name__}")
    same_outcome(REF.strings, ENG.strings, "strings")
    for F in (REF, ENG):    # the decode passed is the one used, and its exception is not caught
        F.got = run(F.m._journal_entry, b"junk", {}, lambda b: (_ for _ in ()).throw(KeyError("decoded")))
    same_outcome(REF.got, ENG.got, "decode")


def test_group():
    """The global position of a step: extra "op" as an int, or its own number; odd entries fail alike."""
    for i in range(len(POOL)):
        for raw in (False, True):
            same_outcome(run(ref._group, make_entry(REF, i, raw)), run(persist._group, make_entry(ENG, i, raw)),
                         f"step {i}")

    class Odd:
        def __init__(self, meta=NONE, extra=NONE, seq=NONE):
            for k, v in (("meta", meta), ("extra", extra), ("seq", seq)):
                if v is not NONE:
                    setattr(self, k, v)
    odd = [Odd(meta={"extra": {"op": "4"}}, seq=1), Odd(meta={"extra": None}, seq=2), Odd(meta=None, seq=3),
           Odd(meta=None, extra={"op": 5}, seq=1), Odd(meta={"extra": [1]}, seq=1), Odd(meta={}, seq="s"),
           Odd(meta={"extra": {"op": [1]}}, seq=7), Odd(meta={"extra": {}}), Odd(meta=5, extra=0, seq=1),
           Odd(meta={"extra": {"op": 10 ** 40}}, seq=1), Odd(meta={"extra": {"op": "nan"}}, seq=8),
           Odd(meta={"extra": {"op": float("inf")}}, seq=9), Odd(meta={"extra": {"op": 3}})]
    for i, o in enumerate(odd):
        same_outcome(run(ref._group, o), run(persist._group, o), f"odd entry {i}")


def test_save_point_and_belongs():
    """Where the journal starts again and whether it belongs to this save, hostile records included."""
    recs = [("SAVE", {"save_id": "a"}, b""), ("META", {"parts": "a"}, b""), ("META", {"hist": "H", "parts": "a"}, b""),
            ("SAVE", {"save_id": "b"}, b""), ("META", {"parts": "b"}, b""), ("SAVE", None, b""), ("META", None, b""),
            ("META", [1], b""), ("BOGUS", {}, b"")]
    cases = [[], recs[:1], recs[:2], recs[:3], recs[:5], recs[1:2], recs[4:6], recs[5:7], recs[7:9], recs[6:7],
             [("META", {"parts": None}, b"")], [["SAVE", {"save_id": "a"}, b""]], [("SAVE", {}, b"", 4)],
             [("SAVE", {})], 5, [5], None, [("SAVE", {"save_id": ["x"]}, b"")]]
    for rid in ("a", "b", None, "", ["x"], 0):
        for i, c in enumerate(cases):
            same_outcome(run(ref._save_point, copy.deepcopy(c), rid), run(persist._save_point, copy.deepcopy(c), rid),
                         f"_save_point {rid!r} case {i}")
            for F in (REF, ENG):
                F.reg = F.Registry()
                if rid is not None:
                    F.reg.save_id = rid
                F.got = run(F.m.journal_belongs, F.reg, copy.deepcopy(c))
            same_outcome(REF.got, ENG.got, f"journal_belongs {rid!r} case {i}")
    replayed(lambda F: types.SimpleNamespace(), [("STEP", {"hist": "H"}, POOL[0])], "a registry with nothing")
    replayed(lambda F: F.Registry(), 7, "records not a list")
    replayed(lambda F: F.Registry(), [("STEP", {"hist": "H"})], "a record of two")


def test_hostile_records():
    """Records whose values don't fit: the same exception and the same registry as far as it got."""
    plan = {"hists": [{"members": ["obA"], "steps": [(0, False), (1, True), (2, False)], "cursor": 2, "morph": 1,
                       "enabled": True}], "next_seq": 3, "save_id": "sidA", "saved": {}, "everything": set(),
            "named_off": set(), "stray": {}}
    good = [("SAVE", {"save_id": "sidA", "s": "s1"}, b""), ("STEP", {"hist": "H1", "at": 2}, POOL[3])]
    for bad in ([("STEP", {"hist": ["L"]}, POOL[0])], [("CURSOR", {"hist": "H1", "cursor": "x"}, b"")],
                [("TRUNC", {"hist": "H1", "keep": None}, b"")], [("DROP", {"hist": "H1", "n": [1]}, b"")],
                [("RESET", {"hist": "H1", "at": "y"}, b"")], [("META", {"hist": "H1", "members": 5}, b"")],
                [("META", {"hist": "H1", "file_at": "z"}, b"")], [("META", {"hist": "H1", "morph_target": {}}, b"")],
                [("META_EVERYTHING", {"uid": ["L"], "on": 1}, b"")], [("STEP", {"hist": "H1"}, b"junk")],
                [("STEP", {"hist": "H1"}, 5)], [("STEP", {"hist": "H1"}, None)], [("STEP", [1], b"")],
                [("STEP", "hist", b"")], [("RESET", {"hist": "H1", "mesh": {"obA": "f"}}, b"")],
                [("META", {"saved": {"obA": {"mesh": "s"}}}, b""), ("RESET", {"hist": "H1", "mesh": {"obA": "f"}}, b"")],
                [("STEP", {"hist": "H1", "at": 10 ** 30}, POOL[4])], [("TRUNC", {"hist": "H1", "keep": 10 ** 30}, b"")],
                [("DROP", {"hist": "H1", "n": 10 ** 30}, b"")], [("STEP", {"hist": "H1", "at": -(10 ** 30)}, POOL[4])],
                [(5, {"hist": "H1"}, b"")], [(None, None, None)], [("META", {"resync": 1, "s": "s2"}, b""),
                                                                   ("STEP", {"hist": "H1", "s": "s2"}, POOL[5])]):
        replayed(plan, good + bad, f"bad {bad!r}"[:120])
        replayed(plan, good + bad + good[1:], f"bad then good {bad!r}"[:120])
    odd = dict(plan, saved=None)
    replayed(odd, good + [("RESET", {"hist": "H1", "mesh": {"obA": "f"}}, b""), ("META", {"saved": {"x": 1}}, b"")])

    def bare(F):        # no saved, everything nor named_off (an older registry)
        reg = build(F, plan)
        return types.SimpleNamespace(histories=reg.histories, by_object=reg.by_object, next_seq=reg.next_seq)
    replayed(bare, good + [("RESET", {"hist": "H1", "mesh": {"obA": "f"}}, b""), ("META", {"saved": {}}, b""),
                           ("META_EVERYTHING", {"uid": "matE", "on": False}, b""),
                           ("META_EVERYTHING", {"unnamed": 1}, b"")])

    def bad_cursor(F):
        reg = build(F, plan)
        reg.histories["H1"].cursor = 1.5
        reg.histories["H1"].entries.append(make_entry(F, 6, False))
        return reg
    replayed(bad_cursor, good + [("STEP", {"hist": "H2"}, POOL[2]), ("STEP", {"hist": "H2", "at": -1}, POOL[2])])


# ------------------------------------------------------------------------------ the corpus
def read(data):
    d = tempfile.mkdtemp(prefix="hs_replay_")
    try:
        with open(os.path.join(d, "j.hsj"), "wb") as fh:
            fh.write(data)
        j = journal.Journal(os.path.join(d, "j.hsj"), keep=True)
        try:
            return j.read()
        finally:
            j.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def busy(F):
    """A registry with steps in both of every_record.hsj's histories, saved as its SAVE says."""
    plan = {"hists": [{"members": ["objA"], "steps": [(0, False), (1, True), (2, False), (3, False)], "cursor": 3,
                       "morph": 1, "enabled": True},
                      {"members": ["objB"], "steps": [(4, False), (5, False)], "cursor": 1, "morph": None,
                       "enabled": False}],
            "next_seq": 7, "save_id": "a1b2c3d4e5f6", "saved": {"objA": {"mesh": "f0"}}, "everything": {"matE"},
            "named_off": set(), "stray": {}}
    reg = build(F, plan)
    for old, new in zip(UIDS, ("0123456789abcdef", "fedcba9876543210")):
        h = reg.histories.pop(old)
        h.uid = new
        reg.histories[new] = h
        for m in h.members:
            reg.by_object[m] = new
    return reg


def own(path):
    """The registry saved next to a corpus journal, read by each side's own reader."""
    from tests.reference import format4_reader
    data = C.payload(path, "registry")
    return lambda F: (format4_reader if F is REF else persist).registry_from_bytes(data)


def test_corpus_journals():
    journals = [(C.payload(p, k), [own(p.replace("scene.hsj", "scene_hindsight/history.hsr"))])
                for p, k, _f in C.FILES if k == "journal"]
    journals.append((C.make("every_record.hsj"), [busy]))
    count = 0
    for data, regs in journals:
        regs = regs + [lambda F: F.Registry(), busy]
        records = read(data)
        assert records, "a corpus journal reads"
        for cut in range(len(records) + 1):
            for mk in regs:
                replayed(mk, records[:cut], f"cut at {cut}")
                count += 1
        for name, bad in C.damaged(data, "journal") + C.wrong_types("journal"):
            for mk in regs:
                replayed(mk, read(bad), name)
                count += 1
    assert count > 60, count


def main():
    for t in (test_facades_name_the_engine, test_a_join_after_dropped_steps, test_journal_entry, test_group, test_save_point_and_belongs,
              test_hostile_records, test_corpus_journals, test_random_journals_replay_the_same,
              test_after_a_save_or_a_parts_marker, test_joins_and_resets_write_steps_again):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
