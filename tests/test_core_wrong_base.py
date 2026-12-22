"""A difference is applied only to the data it was made from. Here the cursor says step 1 while the data has the shape
of step 3 (seen after a quick run of Blender's undo): a jump must end in exactly the recorded shape, or refuse and
leave data and cursor as they were. Never a third shape. No bpy.

Run: python tests/test_core_wrong_base.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np

from hindsight.core import delta as D
from hindsight.core.history import History, MeshState, WrongBase
from hindsight.core.native import ENGINE
from hindsight.core.topopack import hash_of
from hindsight.core.types import Snapshot, Step, key_dtype, key_width

N = 500
KEYS = ("position|POINT|FLOAT_VECTOR", ".sculpt_mask|POINT|FLOAT", ".sculpt_face_set|POINT|INT",
        "attr|POINT|FLOAT_COLOR", "sk:Key 1|POINT|FLOAT_VECTOR", "vg:Group|POINT|FLOAT")
failed = 0


def shapes(key):
    """What the channel holds at steps 0 to 3; each step changes some elements of the one before."""
    rng = np.random.default_rng(7)
    a = (rng.random(N * key_width(key)) * 9).astype(key_dtype(key))
    out = [a]
    for _ in range(3):
        b = out[-1].copy()
        i = rng.choice(b.size, b.size // 3, replace=False)
        b[i] = (rng.random(i.size) * 9 - 4).astype(b.dtype)
        out.append(b)
    return out


def case(key, start, goal, packed):
    global failed
    at = shapes(key)
    st = MeshState({"POINT": N}, {key: at[0].copy()})
    h, states = History("u"), {"u": st}
    for i in range(3):
        h.push(Step(seq=i + 1, label="Stroke", mode="SCULPT", target="u", deltas=[D.diff(key, at[i], at[i + 1])]))
    h.cursor = 0
    for p in (1, 2, 3, 2, 1, 0, start):                       # every position seen once, all right
        h.goto(p, states)
        assert np.array_equal(D.view_bits(st.light[key]), D.view_bits(at[p])), "the recording itself is wrong"
    if packed:
        for e in h.entries:
            e.pack()
            assert e.step is None              # else the packed way isn't the one tested
    wrong = 3 if start != 3 else 1
    st = states["u"] = MeshState({"POINT": N}, {key: at[wrong].copy()})      # read again: another step's shape
    try:
        h.goto(goal, states)
        want, cursor = at[goal], goal
    except ValueError:
        want, cursor = at[wrong], start
    got = states["u"].light[key]
    bad = int((D.view_bits(got) != D.view_bits(want)).sum())
    ok = bad == 0 and h.cursor == cursor
    failed += not ok
    with np.errstate(all="ignore"):
        big = np.abs(got.astype(np.float64))
    print(f"{'ok  ' if ok else 'FAIL'} {key.split('|')[0]:16} cursor {start}, shape of {wrong}, jump to {goal}, "
          f"{'packed' if packed else 'raw'}: {bad} of {got.size} values wrong, largest {np.nanmax(big):.3g}, "
          f"not finite {int((~np.isfinite(big)).sum())}")


for key in KEYS:
    for start, goal in ((1, 3), (1, 0), (3, 2)):
        for packed in (False, True):
            case(key, start, goal, packed)


def say(ok, what):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what)


def recorded(key, packed=True):
    at = shapes(key)
    h, st = History("u"), MeshState({"POINT": N}, {key: at[0].copy()})
    for i in range(3):
        h.push(Step(seq=i + 1, label="Stroke", mode="SCULPT", target="u", deltas=[D.diff(key, at[i], at[i + 1])]))
        if packed:
            h.entries[-1].pack()
    h.cursor = 0
    for p in (1, 2, 3, 2, 1, 0):
        h.goto(p, {"u": st})
    return h, st, at


def true_sums(st):
    """Every checksum kept is the one of the array as it is now."""
    return all(s == hash_of(a) for k, (a, s) in st.sums.items() if st.light.get(k) is a)


def every_call():
    """A checksum left behind by a call that writes would hide a wrong base, or refuse a right one."""
    pos, mask = KEYS[:2]
    h, st, at = recorded(pos)
    states, rng, d = {"u": st}, np.random.default_rng(3), D.diff(pos, at[0], at[2])
    snap = Snapshot({"POINT": N}, {pos: at[1].copy()})
    rec = Step(seq=9, label="Stroke", mode="SCULPT", target="u", deltas=[d])

    def pack():
        job = st.pack_job()
        if job:
            st.finish_pack(job, {k: v for k, v in job.items()})

    state = {
        "all_keys": st.all_keys, "topo_hashes": st.topo_hashes, "pack_job": st.pack_job, "finish_pack": pack,
        "checksums": st.checksums, "copy": st.copy, "nbytes": st.nbytes, "to_snapshot": st.to_snapshot,
        "is_packed": st.is_packed, "apply_record": None,        # values only: no array
        "apply_delta": lambda: (st.apply_delta(d, True), true_sums(st) or say(False, "half way"), st.apply_delta(d, False)),
        "set_snapshot": lambda: st.set_snapshot(snap)}
    history = {
        "future_count": h.future_count, "reach": h.reach, "held": h.held, "positions_of": lambda: h.positions_of("u"),
        "note": lambda: h.note("u", st), "find": lambda: h.find("u", st), "check": lambda: h.check("u", st),
        "goto": lambda: h.goto(int(rng.integers(0, len(h.entries) + 1)), states, final=bool(rng.integers(0, 2))),
        # these change the list of steps, never an array
        "push": None, "truncate_future": None, "drop_oldest": None, "delete_past": None, "reset": None}
    for cls, known in ((MeshState, state), (History, history)):
        new = {n for n in dir(cls) if n[0] != "_" and callable(getattr(cls, n))} - set(known)
        say(not new, f"{cls.__name__}: every public call is in this test {sorted(new)}")
    calls = [(n, f) for t in (state, history) for n, f in t.items() if f]
    calls += [("undo_apply_to_state", lambda: ENGINE.undo_apply_to_state(st, rec)),
              ("morph_target_positions", lambda: ENGINE.morph_target_positions(h, st, "u"))]
    h.morph_target, bad = 2, set()
    for i in rng.integers(0, len(calls), 600):
        name, f = calls[i]
        try:
            if name in ("apply_delta", "undo_apply_to_state"):
                h.check("u", st)                 # these trust their caller: put it right first
            f()
        except WrongBase:                        # the state holds no step's shape by now: allowed
            st.set_snapshot(snap)
        if not true_sums(st):
            bad.add(name)
    say(not bad, f"600 calls: no checksum of an array that has changed since {sorted(bad)}")


def raising():
    """A mesh to be written whole stays that until a jump gets through."""
    pos = KEYS[0]
    h, st, at = recorded(pos)
    h.goto(1, {"u": st})
    h.loose.add("u")
    good, h.entries[1].blob = h.entries[1].blob, b"damaged"
    try:
        h.goto(3, {"u": st})
        say(False, "a damaged step is refused")
    except Exception:
        say("u" in h.loose and h.cursor == 1, "a jump that raises leaves the mark")
    h.entries[1].blob = good
    changed = h.goto(3, {"u": st})
    say("__TOPO__" in changed["u"] and not h.loose and np.array_equal(D.view_bits(st.light[pos]), D.view_bits(at[3])),
        "the next one writes the mesh whole, in the recorded shape")


def half_way():
    """A jump that raises leaves the state part of the way and the mesh as it was: nothing half done is written later."""
    pos = KEYS[0]

    def same(st, want):
        return np.array_equal(D.view_bits(st.light[pos]), D.view_bits(want))

    def broken(h, st):
        good, h.entries[0].blob = h.entries[0].blob, b"damaged"
        try:
            h.goto(0, {"u": st})
        except ValueError:
            h.entries[0].blob = good
            return
        raise AssertionError("a damaged step was crossed")

    for loose in (False, True):
        h, st, at = recorded(pos)
        h.goto(3, {"u": st})
        if loose:
            h.loose.add("u")
        broken(h, st)
        changed = h.goto(3, {"u": st})
        if loose:
            say("__TOPO__" in changed["u"] and same(st, at[3]), "written whole after a raise: the recorded shape")
        else:
            say(not changed, "the mesh wasn't touched, so nothing is written")
        broken(h, st)
        changed = h.goto(2, {"u": st})
        say(same(st, at[2]) and changed == {"u": {pos}}, "the jump after a raise starts from the recorded shape")

    h, st, at = recorded(pos)
    h.goto(3, {"u": st})
    h.sums["u"].pop(2)                       # position 2 only passed in a drag
    h.goto(2, {"u": st}, final=False)
    broken(h, st)
    left = st.light[pos].copy()
    try:
        h.goto(3, {"u": st})
        say(False, "a half crossed state at a position not remembered is refused")
    except WrongBase:
        say(same(st, left) and h.cursor == 2, "refused, and nothing changed")


def walks():
    """The time lapse's walks and the Morph target start from the state too."""
    pos = KEYS[0]
    h, st, at = recorded(pos)
    h.goto(1, {"u": st})
    h.morph_target = 3
    wrong = MeshState({"POINT": N}, {pos: at[2].copy()})
    got = ENGINE.morph_target_positions(h, wrong, "u")
    say(got is None or np.array_equal(D.view_bits(got), D.view_bits(at[3])), "Morph target from another step's shape")
    none = MeshState({"POINT": N}, {pos: at[2] + 1})
    say(ENGINE.morph_target_positions(h, none, "u") is None, "Morph target from no step's shape: none")


for part in (every_call, raising, half_way, walks):
    part()
print("RESULT", "FAIL" if failed else "PASS", failed, "wrong")
sys.exit(1 if failed else 0)
