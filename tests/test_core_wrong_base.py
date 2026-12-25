"""A difference is applied only to the data it was made from. Here the cursor says step 1 while the data has the shape
of step 3 (seen after a quick run of Blender's undo): a jump must end in exactly the recorded shape, or refuse and
leave data and cursor as they were. Never a third shape. No bpy.

Run: python tests/test_core_wrong_base.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest import mock

import numpy as np

from hindsight.core import delta as D, native
from hindsight.core.history import TOPO_MARK, History, MeshState, WrongBase
from hindsight.core.types import Step, key_dtype, key_width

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


def no_memory(after):
    """The engine runs out of memory once it has crossed this many steps. (A damaged step doesn't raise since #344: a
    jump stops beside it, see damaged().)"""
    real = native.ENGINE.apply_steps

    def run(blobs, light, forward):
        if after:
            real(blobs[:after], light, forward)
        raise MemoryError("planted")
    return mock.patch.object(native.ENGINE, "apply_steps", run)


def raising():
    """A mesh to be written whole stays that until a jump gets through."""
    global failed
    key = KEYS[0]
    at = shapes(key)
    st = MeshState({"POINT": N}, {key: at[0].copy()})
    h, states = History("u"), {"u": st}
    for i in range(3):
        h.push(Step(seq=i + 1, label="Stroke", mode="SCULPT", target="u", deltas=[D.diff(key, at[i], at[i + 1])]))
    h.cursor = 0
    h.goto(1, states)
    for e in h.entries:
        e.pack()
    h.loose.add("u")
    try:
        with no_memory(0):
            h.goto(3, states)
        kept = False
    except MemoryError:
        kept = "u" in h.loose and h.cursor == 1
    changed = h.goto(3, states)
    ok = (kept and TOPO_MARK in changed["u"] and not h.loose
          and np.array_equal(D.view_bits(states["u"].light[key]), D.view_bits(at[3])))
    failed += not ok
    print("ok  " if ok else "FAIL", "a jump that raises leaves the mark, the next one writes the mesh whole")


def half_way():
    """A jump that raised after its first step: the next one, also to the same place, starts from the recorded shape."""
    global failed
    key = KEYS[0]
    at = shapes(key)
    for goal in (1, 0, 3):
        st = MeshState({"POINT": N}, {key: at[0].copy()})
        h, states = History("u"), {"u": st}
        for i in range(3):
            h.push(Step(seq=i + 1, label="Stroke", mode="SCULPT", target="u", deltas=[D.diff(key, at[i], at[i + 1])]))
        h.cursor = 0
        h.sums["u"] = {i: [MeshState({"POINT": N}, {key: at[i].copy()}).checksums()] for i in range(4)}     # as recorded in this session
        h.goto(1, states)
        for e in h.entries:
            e.pack()
        try:
            with no_memory(1):
                h.goto(3, states)
            raised = False
        except MemoryError:
            raised = h.cursor == 1 and np.array_equal(D.view_bits(st.light[key]), D.view_bits(at[2]))    # one step too far
        h.loose.add("u")
        changed = h.goto(goal, states)
        ok = (raised and TOPO_MARK in changed["u"]
              and np.array_equal(D.view_bits(states["u"].light[key]), D.view_bits(at[goal])))
        failed += not ok
        print("ok  " if ok else "FAIL", f"a jump to {goal} after one that raised half way gives the recorded shape")


def damaged():
    """A jump over a damaged step ends beside it, in the shape recorded there, and the way back is right too. A mesh to
    be written whole is still reported as that."""
    global failed
    key = KEYS[0]
    at = shapes(key)
    for bad, loose in ((2, False), (1, True)):
        st = MeshState({"POINT": N}, {key: at[0].copy()})
        h, states = History("u"), {"u": st}
        for i in range(3):
            h.push(Step(seq=i + 1, label="Stroke", mode="SCULPT", target="u", deltas=[D.diff(key, at[i], at[i + 1])]))
        h.cursor = 0
        h.goto(1, states)
        for e in h.entries:
            e.pack()
        h.entries[bad].blob = b"damaged"
        if loose:
            h.loose.add("u")
        changed = h.goto(3, states)
        ok = [h.cursor == bad, np.array_equal(D.view_bits(st.light[key]), D.view_bits(at[bad])),
              (TOPO_MARK in changed.get("u", ())) == loose]
        h.goto(0, states)
        ok += [h.cursor == 0, np.array_equal(D.view_bits(st.light[key]), D.view_bits(at[0]))]
        failed += not all(ok)
        print("ok  " if all(ok) else "FAIL", f"a jump to 3 over damaged step {bad + 1} ends at {bad}, and back at 0", ok)


def two_meshes():
    """An object that changed its mesh can have either mesh's data at one place: both are recorded, a third isn't."""
    global failed
    key = KEYS[0]
    at = shapes(key)
    h = History("u")
    states = [MeshState({"POINT": N}, {key: at[i].copy()}) for i in range(3)]
    h.note("u", states[0])
    h.note("u", states[1])
    for st in states:
        st.at = None
    ok = []
    for st in states:
        try:
            h.check("u", st)
            ok.append(True)
        except WrongBase:
            ok.append(False)
    failed += ok != [True, True, False]
    print("ok  " if ok == [True, True, False] else "FAIL", "either mesh is recorded data at the place of a change of mesh", ok)



def named():
    """A state kept from before (a deleted object's) says which step it is of; no checksum was noted for that step."""
    global failed
    key = KEYS[0]
    at = shapes(key)
    h = History("u")
    h.note("u", MeshState({"POINT": N}, {key: at[0].copy()}))
    for i in range(3):
        h.push(Step(seq=i + 1, label="Stroke", mode="SCULPT", target="u", deltas=[D.diff(key, at[i], at[i + 1])]))
    st = MeshState({"POINT": N}, {key: at[2].copy()})
    st.at, h.cursor = ("u", 2), 0                             # the object comes back where the cursor went without it
    try:
        h.check("u", st)
        ok = bool(np.array_equal(st.light[key], at[0]))
    except WrongBase:
        ok = False
    failed += not ok
    print("ok  " if ok else "FAIL", "a state that names its step is taken to the cursor from there")


raising()
half_way()
damaged()
two_meshes()
named()
for key in KEYS:
    for start, goal in ((1, 3), (1, 0), (3, 2)):
        for packed in (False, True):
            case(key, start, goal, packed)
print("RESULT", "FAIL" if failed else "PASS", failed, "wrong")
sys.exit(1 if failed else 0)
