"""#135 (24.7): format 5's save and open run in the engine. hindsight/core/persist.py's registry_to_format5,
_history_parts, _Part, _located, hand_over, take_back, index_doc, registry_from_format5, parts_to_bytes, _encode_raw,
_json_default, _meta_for_json, _hist_doc and _registry_doc (the engine's) against tests/reference/format5.py, bit for
bit (dev/RUST_PLAN.md rule 2): random registries (raw and packed steps, metas of every JSON kind, small step parts)
saved, changed and saved again write the same index part and step parts, encode and build the same (SAVE_WORK,
ENCODED_ON_THREADS) and leave the same step parts and steps behind; a save handed over and taken back with parts
missing or damaged loses the same steps; every format 5 file of the corpus, its damaged copies and wrong types,
hypothesis-damaged saves and hostile index parts open to the same registry (every step's bytes, CRC, meta, which
metas share their strings, the step parts held, the load report) or the same exception (class and message).
The corpus's histories inside .blend files need bpy to be read out: tests/test_core_corpus_engine.py has them.
Run: <bpy python> tests/test_core_format5_engine.py"""
import ast
import json
import os
import sys
import tracemalloc
import types

import numpy as np
from hypothesis import HealthCheck, given, settings, strategies as st

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tests.runner as R  # noqa: E402
from tests import corpus as C, equiv  # noqa: E402
from tests.reference import delta as rdelta, format5 as ref, history as rhistory, registry as rregistry  # noqa: E402
from tests.reference import types as rtypes  # noqa: E402
from hindsight.core import delta, history, persist, registry  # noqa: E402
from hindsight.core import types as etypes  # noqa: E402

FAST = settings(max_examples=120, deadline=None, suppress_health_check=list(HealthCheck))
REF = types.SimpleNamespace(m=ref, Entry=rtypes.Entry, Step=rtypes.Step, Slice=rtypes.Slice, History=rhistory.History,
                            Registry=rregistry.Registry, diff=rdelta.diff, DELTA=rtypes.DELTA, POS=rtypes.POSITION_KEY)
ENG = types.SimpleNamespace(m=persist, Entry=etypes.Entry, Step=etypes.Step, Slice=etypes.Slice,
                            History=history.History, Registry=registry.Registry, diff=delta.diff, DELTA=etypes.DELTA,
                            POS=etypes.POSITION_KEY)
SIDES = (REF, ENG)
UIDS = ("0123456789abcdef", "fedcba9876543210", "00112233445566ff")
OLD = np.random.default_rng(135).random(300, dtype=np.float32)
EXTRAS = (None, {"n": np.int64(3), "f": np.float32(0.5), "b": np.bool_(True)}, {"a": np.arange(3), "s": {1},
          "t": (1, 2)}, {"_snapshots": [1], "keep": 1}, {"o": object()}, {"u": "é中", "x": [1.5, -0.0]})
SHARED = ("label", "mode", "target", "kind")


def same(a, b, what):
    where = equiv._diff(a, b)
    assert where is None, f"{what}: differs at {where}"


def run(f, *a):
    try:
        return f(*a)
    except Exception as e:  # noqa: BLE001  (compared below)
        return e


def same_outcome(r, e, what, key=lambda x: x):
    if isinstance(r, BaseException) or isinstance(e, BaseException):
        assert equiv._exc(r) == equiv._exc(e), f"{what}: reference {equiv._exc(r)!r}, engine {equiv._exc(e)!r}"
        return
    same(key(r), key(e), what)


# ------------------------------------------------------------------------------ building the same registry twice
def entry(F, seq, raw, extra):
    new = OLD.copy()
    new[seq % 300] += 1.0 + seq
    e = F.Entry(step=F.Step(seq=seq, label=f"Stroke {seq % 4}", mode="SCULPT", target="objA", time=float(seq),
                            kind=F.DELTA, deltas=[F.diff(F.POS, OLD, new, (True, True))]))
    if EXTRAS[extra] is not None:
        e.meta["extra"] = dict(EXTRAS[extra])
    if not raw:
        e.pack()
    return e


def build(F, plan):
    reg = F.Registry()
    seq = 1
    for k, hp in enumerate(plan["hists"]):
        h = F.History(UIDS[k], [f"ob{k}", f"ob{k}b"][:hp["members"]])
        for raw, extra in hp["steps"]:
            h.entries.append(entry(F, seq, raw, extra))
            seq += 1
        h.cursor, h.morph_target, h.enabled = min(hp["cursor"], len(h.entries)), hp["morph"], hp["enabled"]
        reg.histories[h.uid] = h
        for m in h.members:
            reg.by_object[m] = h.uid
    reg.next_seq, reg.use_global, reg.preserve_modes = seq, plan["use_global"], plan["preserve"]
    reg.disabled, reg.everything = set(plan["disabled"]), {"matE"} if plan["use_global"] else set()
    reg.save_id, reg.everything_chosen, reg.saved = plan["sid"], plan["chosen"], {"a": 1} if plan["chosen"] else {}
    return reg


def where_in(reg, uid, b):
    for i, p in enumerate(reg.parts.get(uid, ())):
        if b.part is p:
            return i
    return None


def state(F, reg):
    """The step parts reg.parts holds and each step's form: raw, its own bytes, or read out of a step part (which one,
    where); its CRC, meta and the history's settings."""
    parts = {uid: [(p.bytes is None, p.bytes, p.first, p.listed, list(p.offs), list(p.lens), list(p.crcs), p.size,
                    len(p.keys)) for p in ps] for uid, ps in reg.parts.items()}
    hs = []
    for uid, h in reg.histories.items():
        steps = []
        for e in h.entries:
            b, c = e._bc
            form = ("slice", where_in(reg, uid, b), b.off, b.n) if type(b) is F.Slice else bytes(b) if b is not None \
                else None
            steps.append((e.step is None, form, c, e.meta))
        hs.append((uid, list(h.members), h.cursor, h.enabled, h.morph_target, getattr(h, "unknown", None), steps))
    return {"parts": parts, "hists": hs, "next_seq": reg.next_seq, "report": getattr(reg, "load_report", None)}


def full(F):
    def key(reg):
        out = state(F, reg)
        out.update({n: getattr(reg, n) for n in ("by_object", "use_global", "preserve_modes", "disabled",
                                                 "everything", "everything_chosen", "saved", "save_id")})
        ids, shape = {}, []
        for h in reg.histories.values():
            for e in h.entries:
                if type(e.meta) is dict:
                    shape += [(k, ids.setdefault(id(e.meta[k]), len(ids))) for k in SHARED + ("extra",) if k in e.meta]
        out["shared"] = shape
        return out
    return key


def save_both(regs, codec, limit):
    outs = []
    for F, reg in zip(SIDES, regs):
        F.m.PART_LIMIT = limit
        outs.append(run(F.m.registry_to_format5, reg, codec))
        outs[-1] = (outs[-1], dict(F.m.SAVE_WORK), list(F.m.ENCODED_ON_THREADS))
    (r, rw, rt), (e, ew, et) = outs
    same_outcome(r, e, "registry_to_format5", key=lambda x: (bytes(x[0]), {u: [bytes(p) for p in ps]
                                                                           for u, ps in x[1].items()}))
    assert (rw, rt) == (ew, et), f"SAVE_WORK, ENCODED_ON_THREADS: reference {rw, rt}, engine {ew, et}"
    same(state(REF, regs[0]), state(ENG, regs[1]), "after the save")
    return r, e


PLAN = st.fixed_dictionaries({
    "hists": st.lists(st.fixed_dictionaries({
        "members": st.integers(1, 2), "steps": st.lists(st.tuples(st.booleans(), st.integers(0, len(EXTRAS) - 1)),
                                                         max_size=9),
        "cursor": st.integers(0, 10), "morph": st.none() | st.integers(0, 5), "enabled": st.booleans()}), max_size=3),
    "use_global": st.booleans(), "preserve": st.booleans(), "disabled": st.lists(st.sampled_from("xyz"), max_size=2),
    "sid": st.none() | st.text("ab12", min_size=1, max_size=4), "chosen": st.booleans()})
OPS = st.lists(st.tuples(st.sampled_from(("add", "drop", "pack", "cut")), st.integers(0, 2), st.integers(0, 8)),
               max_size=4)


def change(F, reg, ops):
    seq = reg.next_seq
    for op, k, j in ops:
        hs = list(reg.histories.values())
        if not hs:
            return
        h = hs[k % len(hs)]
        if op == "add":
            h.entries.append(entry(F, seq, True, j % len(EXTRAS)))
            seq += 1
        elif h.entries and op == "drop":
            del h.entries[0]
        elif h.entries and op == "pack":
            h.entries[j % len(h.entries)].pack()
        elif h.entries and op == "cut":
            del h.entries[j % len(h.entries):]
        h.cursor = min(h.cursor, len(h.entries))
    reg.next_seq = seq


# ------------------------------------------------------------------------------ the facades
def test_facades_name_the_engine():
    """persist.py's format 5 names are the engine's; it defines none of them."""
    N = persist._N
    for name in ("registry_to_format5", "registry_from_format5", "hand_over", "take_back", "index_doc",
                 "parts_to_bytes", "_Part", "_located", "_history_parts", "_encode_raw", "_json_default",
                 "_meta_for_json", "_hist_doc", "_registry_doc"):
        eng = {"_Part": "_Part", "_json_default": "meta_json_default", "parts_to_bytes": "join_parts"}.get(name, name.lstrip("_"))
        assert getattr(persist, name) is getattr(N, eng), name
    tree = ast.parse(open(persist.__file__, encoding="utf-8").read())
    defs = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    assert not defs & {"registry_to_format5", "registry_from_format5", "hand_over", "take_back", "index_doc",
                       "parts_to_bytes", "_Part", "_located", "_history_parts", "_encode_raw", "_json_default",
                       "_meta_for_json", "_hist_doc", "_registry_doc"}, defs


def test_json_helpers():
    for v in (np.int8(1), np.float64(2.5), np.bool_(False), np.zeros(2), {3}, frozenset(), (1,), object(), "s"):
        same_outcome(run(ref._json_default, v), run(persist._json_default, v), f"_json_default({v!r})")
    for m in ({}, None, {"extra": {"_snapshots": 1, "a": 2}}, {"extra": 5, "seq": 1}, {"extra": {"a": 1}}):
        same_outcome(run(ref._meta_for_json, m), run(persist._meta_for_json, m), f"_meta_for_json({m!r})")
    for v in ([1], 5, "ab"):
        same_outcome(run(ref._meta_for_json, v), run(persist._meta_for_json, v), f"_meta_for_json({v!r})")
    for parts in ([b"a", b"bc"], [], [bytearray(b"x"), memoryview(b"yz")], [b"a", "b"], 5):
        same_outcome(run(ref.parts_to_bytes, parts), run(persist.parts_to_bytes, parts), f"parts_to_bytes({parts!r})")


# ------------------------------------------------------------------------------ save, change, save, hand over
@FAST
@given(PLAN, st.sampled_from([1, 200, 1500, 6000, 4 << 20]), st.sampled_from(["auto", "zstd"]), OPS,
       st.lists(st.sampled_from(("same", "none", "flip", "short")), min_size=6, max_size=6))
def test_saves_write_the_same(plan, limit, codec, ops, backs):
    old = persist.PART_LIMIT
    try:
        regs = [build(F, plan) for F in SIDES]
        save_both(regs, codec, limit)
        for F, reg in zip(SIDES, regs):
            change(F, reg, ops)
        r, _e = save_both(regs, codec, limit)
        if isinstance(r, BaseException):
            return
        got = []
        for F, reg in zip(SIDES, regs):         # each side's own parts: handed over, then taken back damaged
            index, parts = F.m.registry_to_format5(reg, codec)
            put = []
            F.m.hand_over(reg, parts, lambda uid, i, b, put=put: put.append((uid, i, bytes(b))))
            held = {(u, i): b for u, i, b in put}
            order = sorted(held)

            def take(uid, i, held=held, order=order):
                b = held.pop((uid, i), None)
                how = backs[order.index((uid, i)) % len(backs)] if b is not None else "none"
                return {"same": b, "none": None, "flip": b[:-1] + bytes([b[-1] ^ 1]) if b else b,
                        "short": b[:-1]}[how]
            lost = run(F.m.take_back, reg, take)
            got.append((bytes(index), put, parts, lost))
        same(got[0], got[1], "hand_over, take_back")
        same(state(REF, regs[0]), state(ENG, regs[1]), "after take_back")
        save_both(regs, codec, limit)           # the save after: the steps that came back aren't encoded again
    finally:
        persist.PART_LIMIT = ref.PART_LIMIT = old


def test_threads_encode_the_same():
    """_encode_raw on threads (ENCODED_ON_THREADS) and in place give the same bytes on both sides."""
    plan = {"hists": [{"members": 1, "steps": [(True, 1)] * 6, "cursor": 6, "morph": None, "enabled": True},
                      {"members": 2, "steps": [(True, 0), (False, 2)], "cursor": 1, "morph": 0, "enabled": False}],
            "use_global": True, "preserve": False, "disabled": ["x"], "sid": "s1", "chosen": True}
    saved = [(F.m._ENCODE_THREADS, F.m._PAR_MIN_BYTES) for F in SIDES]
    try:
        for threads, least in ((4, 0), (1, 0), (4, 1 << 40), (2, 1)):
            for F in SIDES:
                F.m._ENCODE_THREADS, F.m._PAR_MIN_BYTES = threads, least
            save_both([build(F, plan) for F in SIDES], "auto", 3000)
        assert persist.ENCODED_ON_THREADS == [7], persist.ENCODED_ON_THREADS
    finally:
        for F, (t, n) in zip(SIDES, saved):
            F.m._ENCODE_THREADS, F.m._PAR_MIN_BYTES = t, n


def test_writer_and_hist_doc():
    for F in SIDES:
        F.m.WRITER = "Hindsight 9.9.9"
    try:
        plan = {"hists": [{"members": 2, "steps": [(False, 0)], "cursor": 1, "morph": 3, "enabled": True}],
                "use_global": False, "preserve": True, "disabled": [], "sid": None, "chosen": False}
        regs = [build(F, plan) for F in SIDES]
        r, _e = save_both(regs, "auto", 4 << 20)
        assert b"Hindsight 9.9.9" in persist.index_doc(r[0], None)["writer"].encode()
        h = [next(iter(reg.histories.values())) for reg in regs]
        same(ref._hist_doc(h[0]), persist._hist_doc(h[1]), "_hist_doc")
        same(ref._registry_doc(regs[0], 5, [1]), persist._registry_doc(regs[1], 5, [1]), "_registry_doc")
    finally:
        for F in SIDES:
            F.m.WRITER = "Hindsight"


# ------------------------------------------------------------------------------ open
def opened(parts):
    def take(uid, i):
        return (parts.get(uid) or {}).get(str(i))
    r = run(ref.registry_from_format5, parts.get("index"), parts.get("index_copy"), take)
    e = run(persist.registry_from_format5, parts.get("index"), parts.get("index_copy"), take)
    if isinstance(r, BaseException) or isinstance(e, BaseException):
        same_outcome(r, e, "registry_from_format5")
    else:
        same(full(REF)(r), full(ENG)(e), "registry_from_format5")
    same_outcome(run(ref.index_doc, parts.get("index"), parts.get("index_copy")),
                 run(persist.index_doc, parts.get("index"), parts.get("index_copy")), "index_doc")
    return r


def open_corpus(parts):
    """A format 5 history of the corpus and each damaged copy: the same registry or error."""
    assert not isinstance(opened(parts), BaseException)
    for name, bad in C.damaged_parts(parts):
        opened(bad)


def test_corpus_format5():
    """The big format 5 history corpus.py makes, its damaged copies and wrong types. The corpus's format 5 files are
    .blend files, which need bpy to be read: test_core_corpus_engine opens those."""
    open_corpus(C.make("big_format5"))
    for name, bad in C.wrong_types("parts"):
        opened(bad)


def payload_of(index, parts):
    return {"index": index, "index_copy": index, **{u: {str(i): bytes(p) for i, p in enumerate(ps)}
                                                    for u, ps in parts.items()}}


@FAST
@given(PLAN, st.sampled_from([1, 1500, 4 << 20]), st.lists(st.tuples(st.integers(0, 3), st.integers(0, 10 ** 6),
       st.sampled_from(("flip", "cut", "drop", "grow"))), max_size=3))
def test_damaged_saves_open_the_same(plan, limit, damage):
    old = persist.PART_LIMIT
    try:
        persist.PART_LIMIT = limit
        index, parts = persist.registry_to_format5(build(ENG, plan), "auto")
    finally:
        persist.PART_LIMIT = old
    p = payload_of(index, parts)
    names = [(u, k) for u in p if u not in ("index", "index_copy") for k in p[u]] + [("index", None)]
    for which, at, how in damage:
        u, k = names[which % len(names)]
        b = p[u] if k is None else p[u][k]
        if b is None:
            continue
        b = {"flip": lambda b: b[:at % len(b)] + bytes([b[at % len(b)] ^ 0x5A]) + b[at % len(b) + 1:] if b else b,
             "cut": lambda b: b[:at % (len(b) + 1)], "drop": lambda b: None, "grow": lambda b: b + b"\0" * (at % 9)}[how](b)
        if k is None:
            p["index"] = b
        else:
            p[u][k] = b
    opened(p)


def test_hostile_index_parts():
    """Index parts the engine builds from hostile JSON: huge and wrong step counts, lengths of the wrong type, keys
    missing, a newer format, histories of the wrong shape. Each raises what the reference raises; none aborts."""
    plan = {"hists": [{"members": 1, "steps": [(False, 1), (True, 2), (False, 3)], "cursor": 2, "morph": None,
                       "enabled": True}], "use_global": False, "preserve": True, "disabled": [], "sid": "z",
            "chosen": False}
    index, parts = persist.registry_to_format5(build(ENG, plan), "auto")
    good = payload_of(index, parts)
    doc = persist.index_doc(index, None)
    uid = doc["histories"][0]["uid"]
    edits = [("n_huge", lambda d: d["histories"][0]["parts"][0].update(n=10 ** 12)),
             # #135 review 2: a count its own "len" allows, next to a short step part, sized part_salvage's slots
             ("n_and_len_huge", lambda d: d["histories"][0]["parts"][0].update(n=2 ** 40, len=2 ** 43)),
             ("n_negative", lambda d: d["histories"][0]["parts"][0].update(n=-1)),
             ("n_str", lambda d: d["histories"][0]["parts"][0].update(n="3")),
             ("len_str", lambda d: d["histories"][0]["parts"][0].update(len="x")),
             ("crc_none", lambda d: d["histories"][0]["parts"][0].update(crc=None)),
             ("begin_big", lambda d: d["histories"][0]["parts"][0].update(begin=10 ** 9)),
             ("no_n", lambda d: d["histories"][0]["parts"][0].pop("n")),
             ("parts_none", lambda d: d["histories"][0].update(parts=None)),
             ("two_parts_listed", lambda d: d["histories"][0]["parts"].append(dict(d["histories"][0]["parts"][0]))),
             ("members_empty", lambda d: d["histories"][0].update(members=[])),
             ("no_uid", lambda d: d["histories"][0].pop("uid")),
             ("cursor_str", lambda d: d["histories"][0].update(cursor="1")),
             ("format_6", lambda d: d.update(format=6)), ("format_7", lambda d: d.update(format=7)),
             ("format_str", lambda d: d.update(format="5")),
             ("histories_dict", lambda d: d.update(histories={})), ("doc_list", None)]
    for name, edit in edits:
        d = json.loads(json.dumps(doc))
        if edit is None:
            d = [d]
        else:
            edit(d)
        p = dict(good, index=persist._N.index_build(json.dumps(d).encode()), index_copy=None)
        p[uid] = dict(good[uid])
        opened(p)


def test_lying_step_count_builds_no_slots():
    """CI on macOS (#144): an index part listing more steps than a history may hold raises MemoryError on both sides
    and builds none of the slots: the ceiling of steps for one history (MOST_STEPS, 2**22, which its own "len" allows)
    for a step part whose bytes and step table before "begin" can't hold them, short or missing; and, "begin" lying
    too, more than the ceiling, in one step part short or missing, or across two. macOS hands out the memory for 2**40
    slots and kills the process filling it."""
    plan = {"hists": [{"members": 1, "steps": [(False, 1), (True, 2), (False, 3)], "cursor": 2, "morph": None,
                       "enabled": True}], "use_global": False, "preserve": True, "disabled": [], "sid": "z",
            "chosen": False}
    index, parts = persist.registry_to_format5(build(ENG, plan), "auto")
    good = payload_of(index, parts)
    doc = persist.index_doc(index, None)
    uid = doc["histories"][0]["uid"]
    c = 1 << 22         # the reference's and the engine's MOST_STEPS
    short = {"n": c, "len": 8 * c}
    over = {"n": c + 1, "len": 8 * c + 8, "begin": 8 * c + 8}
    cases = [(lambda ps: ps[0].update(short), True), (lambda ps: ps[0].update(short), False),
             (lambda ps: ps[0].update(over), True), (lambda ps: ps[0].update(over), False),
             (lambda ps: ps.append(dict(ps[0], n=c, len=8 * c, begin=8 * c)), True)]     # part 1 missing
    for k, (edit, kept) in enumerate(cases):
        d = json.loads(json.dumps(doc))
        edit(d["histories"][0]["parts"])
        p = dict(good, index=persist._N.index_build(json.dumps(d).encode()), index_copy=None)
        p[uid] = dict(good[uid]) if kept else {}
        tracemalloc.start()
        try:
            r = opened(p)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert isinstance(r, MemoryError) and ("more than" in str(r)) == (k >= 2) and peak < 50 << 20, (
            k, r, peak >> 20)


def test_step_counts_of_all_histories_have_one_limit():
    """The steps an index part lists are limited over all its histories together, by the step parts really there and
    MOST_STEPS more for lost ones: a file past that raises MemoryError on both sides; one whose step parts are lost
    still opens and reports every lost step."""
    plan = {"hists": [{"members": 1, "steps": [(False, 1), (True, 2), (False, 3)], "cursor": 2, "morph": None,
                       "enabled": True}], "use_global": False, "preserve": True, "disabled": [], "sid": "z",
            "chosen": False}
    index, _parts = persist.registry_to_format5(build(ENG, plan), "auto")
    doc = persist.index_doc(index, None)
    c = (1 << 22) // 4
    for k, ok in ((4, True), (5, False)):
        lost = {"n": c, "len": 8 * c, "begin": 8 * c, "crc": 0}
        d = dict(doc, histories=[dict(doc["histories"][0], uid=f"u{i}", cursor=0, parts=[lost]) for i in range(k)])
        r = opened({"index": persist._N.index_build(json.dumps(d).encode()), "index_copy": None})
        if ok:
            assert not isinstance(r, Exception), r
            reg = persist.registry_from_format5(persist._N.index_build(json.dumps(d).encode()), None, lambda u, i: None)
            assert [x["lost"] for x in reg.load_report["damaged"]] == [c] * k
        else:
            assert isinstance(r, MemoryError) and "in all" in str(r), r


def main():
    for t in (test_facades_name_the_engine, test_json_helpers, test_saves_write_the_same, test_threads_encode_the_same,
              test_writer_and_hist_doc, test_corpus_format5, test_damaged_saves_open_the_same, test_hostile_index_parts,
              test_lying_step_count_builds_no_slots, test_step_counts_of_all_histories_have_one_limit):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
