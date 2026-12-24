"""#643: one of the unsaved steps that come back after a crash is damaged (bytes of it changed in the crash record). What
the person does next on that object is recorded after it, nothing is cut, and it is said once."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import struct
from zlib import crc32

import bpy
import tests.harness as H
from hindsight.bl import datarec, persistence, runtime
from hindsight.core import journal
from tests import test_bl_crash_objects as T
from tests import test_bl_crash_waits as W


def damage(path, which):
    """16 bytes of A's unsaved step number `which` changed; the record around it stays whole, so the step is brought back."""
    jp = persistence.journal_path(path)
    data = open(jp, "rb").read()
    steps = [r for r in journal.headers(jp, payloads=True) if r[0] == "STEP"]
    steps = [r for r in steps if r[1]["hist"] == steps[0][1]["hist"]]      # A is the first one the child works on
    old = bytes(steps[which][2])
    mid = len(old) // 2
    new = old[:mid] + b"\xff" * 16 + old[mid + 16:]
    i = new.find(b"HSS3")       # the step's own sum too: else the whole record is refused at opening, which is said there
    if i >= 0:
        new = new[:i + 4] + struct.pack("<I", crc32(new[i + 8:])) + new[i + 8:]
    at, end = data.index(old), data.index(old) + len(old)
    crc = struct.unpack("<I", data[end:end + 4])[0] ^ crc32(old) ^ crc32(new)
    with open(jp, "wb") as fh:
        fh.write(data[:at] + new + struct.pack("<I", crc) + data[end + 4:])
    return len(steps)


def stroke(a):
    T.strokes(a, 1)


def moved(a):
    a.location.x += 1.0
    bpy.context.view_layer.update()
    datarec.commit("Move", uids={runtime.obj_uid(a)})


def edited(a):
    bpy.context.view_layer.objects.active = a
    H.enter(a, "EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.transform.translate(value=(0, 0, 0.5))
    runtime.commit_edit(a, "Move")
    H.enter(a, "OBJECT")


def look(a):
    return H.snapshot(a), tuple(a.location)


def same(a, want, why):
    H.assert_same(H.snapshot(a), want[0], why)
    assert tuple(a.location) == want[1], why


def check(role):
    wrong = []
    for which in (0, -1):
        for act in (stroke, moved, edited):
            path, why = W.left(role), f"{role}, damaged {which}, {act.__name__}"
            assert damage(path, which) > 1
            T.opened(path)
            a = bpy.data.objects["A"]
            h = runtime.history_of(a)
            before, was, base = [e.seq for e in h.entries], h.cursor, look(a)
            assert was < len(before), (why, "the damaged step was passed")
            runtime._TOLD[:] = "", 0.0, False
            act(a)
            now, told = [e.seq for e in h.entries], runtime._TOLD[0]
            print("SAY", why, was, len(before), "->", h.cursor, len(now), "| told:", told[:170], flush=True)
            if now[:len(before)] != before or len(now) < len(before) + 2 or h.cursor != len(now) or "recorded after them" not in told:
                wrong.append(why)
                continue
            end = look(a)
            bpy.context.view_layer.objects.active = a
            wall = h.reach()[0]
            runtime._goto_history(h, wall, True)
            same(a, base, why + ": back at the wall")
            runtime._goto_history(h, len(now), True)
            same(a, end, why + ": forward again")
            runtime._TOLD[:] = "", 0.0, False
            act(a)
            assert len(h.entries) > len(now) and not runtime._TOLD[0], (why, "said again", runtime._TOLD[0])
            end, count = look(a), len(h.entries)
            bpy.ops.wm.save_mainfile()
            bpy.ops.wm.open_mainfile(filepath=path)
            a = bpy.data.objects["A"]
            h = runtime.history_of(a)
            assert (h.cursor, len(h.entries)) == (count, count), (why, "saved and opened", h.cursor, len(h.entries), count)
            same(a, end, why + ": saved and opened")
    assert not wrong, wrong


def test_what_is_done_after_a_damaged_step_is_recorded():
    check("kept")


def test_the_same_with_global_history():
    check("kept global")


def test_a_join_keeps_the_steps_ahead():
    path = W.left("kept")
    damage(path, 0)
    T.opened(path)
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    before = {e.seq for e in runtime.history_of(a).entries}
    for o in bpy.data.objects:
        o.select_set(o in (a, b))
    bpy.context.view_layer.objects.active = a
    bpy.ops.hindsight.join()
    left = {e.seq for e in runtime.history_of(a).entries}
    assert before <= left, ("the join cut", len(before - left))


if __name__ == "__main__":
    only = sys.argv[1] if sys.argv[0].endswith(".py") and len(sys.argv) > 1 else ""
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn) and only in name:
                H.run(fn)
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    H.finish()
