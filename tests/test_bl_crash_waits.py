"""#628: an object whose steps can't be shown after a crash, and what a person does next: work on others, save, open again,
a second crash. None of its steps goes, and nobody else gets a step. Each case: s save, o open again, x a second crash,
a a stroke on that object, b a stroke on another one, z the slider to 0, f to 1 (before the steps that wait), e to its end, d dragged fast, q saved as another file,
r deleted, u Blender's own Ctrl+Z, y its Ctrl+Shift+Z."""
import glob
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import datarec, persistence, prefs, runtime
from tests import test_bl_crash_objects as T

CASES = ("a ax axa bxa zax zeax dax bax soa sosoa sobsoa sobxa soxa qoa qobsoa sozea rx sorx ssa soboa"
         " soza sozfa sozfsoa sozfxa sozsoa sozbxa bua buya buyxa busoa soauy").split()
SEEN = {}        # role: the files a killed Blender left


def left(role):
    """The file and the crash record as the killed Blender left them; killed once for all cases of a role."""
    if role not in SEEN:
        path = T.crash(role)
        names = {f for f in glob.glob(path[:-6] + "*") if os.path.isfile(f)} | {persistence.journal_path(path)}
        SEEN[role] = path, {f: open(f, "rb").read() for f in names}
        return path
    T.R.setup()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    path, files = SEEN[role]
    for f, data in files.items():
        with open(f, "wb") as fh:
            fh.write(data)
    return path


def by_object():
    return {tuple(h.members): [e.seq for e in h.entries] for h in runtime.reg().all()}


def end():
    if runtime.use_global():
        return len(runtime._groups(runtime._visible_uids()))
    h = runtime.history_of(bpy.context.view_layer.objects.active)
    return len(h.entries) if h is not None else 0


def slide(pos):
    try:
        runtime.goto(bpy.context, pos)
    except Exception as e:
        print("SAY slider", repr(e)[:80])


def push(message="x"):
    return bpy.ops.ed.undo_push(message=message) == {"FINISHED"}


def play(role, bad, ops):
    """What went wrong, in words ("" for nothing). With Blender's own undo its first step is the file, as in a window."""
    if "u" not in ops:
        return played(role, bad, ops, T.opened)
    with mock.patch.object(datarec, "push_undo", push):
        return played(role, bad, ops, lambda path: T.opened(path, push), push)


def played(role, bad, ops, opened, after=lambda: None):
    path, out = left(role), []
    with T.failing(bad):
        opened(path)
    before, other = by_object(), next(n for n in "CBA" if n not in bad and n in bpy.data.objects)
    mine = runtime.obj_uid(bpy.data.objects[bad[0]])
    for last, op in zip(" " + ops, ops):
        ob = bpy.data.objects.get(other if op == "b" else bad[0])
        if ob is not None:
            bpy.context.view_layer.objects.active = ob
        # with global history a stroke cuts what was undone before it, as ever, but nothing that waits; and what waits
        # goes to its end with the first stroke, by a step of its own
        cut, ended = set(), set()
        if op in "ab" and runtime.use_global():
            for h in runtime.reg().all():
                if not h.waits:
                    cut.update(e.seq for e in h.entries[h.cursor:])
                else:
                    ended.add(tuple(h.members))
        touched = runtime.obj_uid(ob) if ob is not None and op in "abr" else None
        if op in "ab":
            T.strokes(ob, 1)
            after()
        elif op == "s":
            shown = {o.name: H.snapshot(o) for o in bpy.data.objects if o.type == "MESH"}
            bpy.ops.wm.save_mainfile()
        elif op == "q":
            path = path[:-6] + "-2.blend"
            bpy.ops.wm.save_as_mainfile(filepath=path)
        elif op == "o":
            opened(path)
            if "us" in ops:
                for n, mesh in shown.items():
                    H.assert_same(H.snapshot(bpy.data.objects[n]), mesh, f"{n}, as saved after Ctrl+Z")
        elif op == "x":
            persistence.current_journal().flush()
            with mock.patch.object(persistence, "_left", lambda: None):
                opened(path)
        elif op == "r":
            bpy.data.objects.remove(ob)
            datarec.commit("Delete")
        elif op in "uy":
            assert (bpy.ops.ed.undo if op == "u" else bpy.ops.ed.redo)() == {"FINISHED"}, op
        elif op in "zfe":
            slide({"z": 0, "f": 1}.get(op, end()))
        elif op == "d":
            for p in [end(), 0, 1, end(), 2, 0, end()]:
                slide(p)
        now = by_object()
        for m, seqs in before.items():
            here = now.get(m, [])
            gone, new = set(seqs) - set(here) - cut, set(here) - set(seqs)
            if gone:
                out.append(f"'{op}' lost {len(gone)} of {'the failed one' if mine in m else 'another one'}")
            if last + op == "us" and m != (mine,):      # #1018: the save first keeps what Ctrl+Z showed, in one step
                labels = [e.meta.get("label") for h in runtime.reg().all() for e in h.entries if e.seq in new]
                if labels not in ([], ["Undo in Blender"]):
                    out.append(f"'s' after Ctrl+Z made {labels}")
            elif new and touched not in m and op != "r" and m not in ended:
                out.append(f"'{op}' made {len(new)} on {'the failed one' if mine in m else 'another one'}")
        before = now
    return "; ".join(out)


def check(role, bad, cases):
    wrong = {}
    for ops in cases:
        try:
            said = play(role, bad, ops)
        except Exception as e:
            said = "raised " + repr(e)[:200]
        print("SAY", role, bad, ops, said or "held", flush=True)
        if said:
            wrong[ops] = said
    assert not wrong, (role, bad, wrong)


def test_nothing_goes_and_nothing_is_made():
    check("kept", "A", CASES)


def test_the_same_with_global_history():
    # sozbxa without global history only: a stroke made at 0 is lost by the next crash with it, with and without #628
    check("kept global", "A", [c for c in CASES if c != "sozbxa"])


def test_the_middle_the_last_and_two_of_them():
    wrong = []
    for role in ("kept", "kept global"):
        for bad in ("B", "C", "AC"):
            try:
                check(role, bad, ["ax", "sobsoa", "sobxa", "sob"])
            except AssertionError as e:
                wrong.append(e.args[0])
    assert not wrong, wrong


if __name__ == "__main__":
    only = sys.argv[1] if sys.argv[0].endswith(".py") and len(sys.argv) > 1 else ""     # in Blender itself these are its own options
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn) and only in name:
                H.run(fn)
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    H.finish()
