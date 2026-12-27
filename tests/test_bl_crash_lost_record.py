"""#637: any ONE record of the crash record is missing, wherever it stood: every step that comes back has the shape it was made
with, and a step that doesn't come back is said. Two ways: "gone" (nobody knew: only the reader can see it) and "full" (no room on
the disk for it: the next record says so, persistence._write)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import errno
import hashlib

import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core import journal
from tests import test_bl_crash_branch as C
from tests import test_bl_first_crash as F
from tests import test_bl_recovery as R

# saved, then what the person did until the crash; "open": a crash there, and opened again
SESSIONS = {"branch": "sA sB sA sB save 1 sA sB open end sB 2 sA", "drop": "sA sB sA save sA sB drop sA sB",
            "clear": "sA sB save sA clear sA sB", "outside": "sA sB save outside open sA sB"}


def sha(s):
    return hashlib.sha1(b"".join(k.encode() + str((v.dtype, v.shape)).encode() + v.tobytes() for k, v in sorted(s.items()))).hexdigest()


def on(name, mode):
    ob = bpy.data.objects[name]
    if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.objects.active = ob
    if mode != "OBJECT":
        H.enter(ob, mode)
    return ob


def crash(path):
    """Blender ends here: both files stay as they are now."""
    persistence.drain_journal_writer()
    kept = {f: open(f, "rb").read() for f in (path, persistence.current_journal().path)}
    H.fresh()
    put(kept)
    return kept


def put(kept):
    for f, data in kept.items():
        with open(f, "wb") as fh:
            fh.write(data)


def session(tag, ops, glob):
    path, shapes, seed = F.new(tag), {}, 10
    H.fresh()
    R.setup()
    for name in C.NAMES:
        shapes[name] = sha(H.snapshot(H.make_mesh(1500, name=name)))
    runtime.set_global(bpy.context, glob)
    for op in ops.split():
        if op == "save":
            on("A", "OBJECT")
            bpy.ops.wm.save_as_mainfile(filepath=path)
        elif op == "outside":
            crash(path)
            assert F.python(os.path.abspath(__file__), "outside", path).wait(60) == 0
        elif op == "open":
            if persistence.current_journal() is not None:
                crash(path)
            C.opened(path)
            for name in C.NAMES:
                h = runtime.history_of(bpy.data.objects[name])
                shapes.setdefault(h.entries[h.cursor - 1].seq, sha(H.snapshot(bpy.data.objects[name])))
        elif op == "end":
            for h in runtime.reg().all():
                runtime._goto_history(h, len(h.entries), True)
        elif op == "drop":
            runtime.delete_past(bpy.context, on("A", "OBJECT"))
        elif op == "clear":
            runtime.reset_history(bpy.context, on("A", "OBJECT"))
        elif op.isdigit():
            on("A", "OBJECT")
            runtime.goto(bpy.context, int(op))
        else:
            seed, got = seed + 1, {}
            R.stroke(on(op[1], "SCULPT"), seed, got)
            shapes.update({k: sha(v) for k, v in got.items()})
    was = C.state()
    record = persistence.current_journal().path
    return path, record, crash(path), shapes, was


def write(record, recs, i, full):
    """The record again without number i; full: written as Blender does when there is no room for it."""
    os.remove(record)
    j, append = journal.Journal(record), journal.Journal.append
    rest = getattr(persistence, "_write", lambda j, t, h, p: j.append(t, h, p()))      # builds without #640: nothing said so
    def one(j, t, h, p):
        return j.room_for_last() if "last" in h else rest(j, t, h, p)       # as Blender writes it: a lost step's number goes there
    lost = persistence._J.get("lost", {})
    lost.clear()
    for n, (t, h, p) in enumerate(recs):
        if n != i:
            one(j, t, h, lambda p=p: p)
        elif full:
            def none(self, *a, **k):
                raise OSError(errno.ENOSPC, "No space left on device")
            journal.Journal.append = none
            try:
                one(j, t, h, lambda p=p: p)
            except OSError:
                pass
            finally:
                journal.Journal.append = append
    lost.clear()
    j.close()


def judge(shapes, was):
    now, notes, bad = C.state(), R.notes(), []
    for name in C.NAMES:
        ob = on(name, "OBJECT")
        h = runtime.history_of(ob)
        for i in range(len(h.entries), -1, -1) if h is not None else ():
            runtime._goto_history(h, i, True)
            want = shapes.get(h.entries[i - 1].seq) if i else None
            if h.cursor != i or (sha(H.snapshot(ob)) != want if want else sha(H.snapshot(ob)) not in shapes.values()):
                bad.append(f"{name}: step {h.entries[i - 1].seq if i else 0} is not what it was")
    gone = {n: [s for s in was[n] if s not in now[n]] for n in was}
    if any(gone.values()) and not notes:
        bad.append("silent")
    return bad, f"{was} -> {now} notes {len(notes)}"


def known(tag, kind, last, what):
    """The issue of a case that is wrong on the version before #637 too, or None."""
    if tag == "outside" and what == "wrong" and kind in ("STEP", "META file_at", "META saved"):
        return "#656"
    return "#657" if last and what == "silent" else None


def lost_one(tag, ops, glob):
    path, record, kept, shapes, was = session(tag, ops, glob)
    recs = [tuple(r[:3]) for r in journal.headers(record, True)]
    first = max(i for i, r in enumerate(recs) if r[0] == "SAVE") + 1
    red, n = [], 0
    for i in range(first, len(recs)):
        t, h = recs[i][:2]
        kind = t + "".join(f" {k}" for k in ("branch", "file_at", "saved", "members", "resync", "enabled") if k in h)
        for full in (False, True):
            H.fresh()
            put(kept)
            write(record, recs, i, full)
            C.opened(path)
            bad, text = judge(shapes, was)
            n += 1
            what = "wrong" if any("step" in b for b in bad) else "silent" if bad else "said" if C.state() != was else "right"
            print(f"CASE {tag}{' global' if glob else ''}|{'full' if full else 'gone'}|{i - first} {kind}{' LAST' if i == len(recs) - 1 else ''}|{what}")
            if bad and (issue := known(tag, kind, i == len(recs) - 1 and not full, what)):
                print(f"KNOWN {issue}: {tag}, {i - first} {kind}")
            elif bad:
                red.append(f"{tag}{' global' if glob else ''}, {'full' if full else 'gone'}, {i - first} {kind}: {bad} {text}")
    print(f"RESULT {tag}{' global' if glob else ''}: {n - len(red)} of {n}; {[r[0] for r in recs[first:]]}", *red, sep="\nRESULT   ")
    assert not red, f"{len(red)} of {n}"


for _tag, _ops in SESSIONS.items():
    for _glob in (False, True):
        globals()[f"test_{_tag}{'_global' if _glob else ''}"] = lambda t=_tag, o=_ops, g=_glob: lost_one(t, o, g)


if __name__ == "__main__":
    if "outside" in sys.argv:
        blend = sys.argv[-1]
        bpy.ops.wm.open_mainfile(filepath=blend)
        for v in bpy.data.objects["B"].data.vertices[:50]:
            v.co.z += .3
        bpy.ops.wm.save_as_mainfile(filepath=blend)
    else:
        only = sys.argv[1] if sys.argv[0].endswith(".py") and len(sys.argv) > 1 else ""
        for name, fn in list(globals().items()):
            if name.startswith("test_") and only in name:
                fn.__name__ = name
                H.run(fn)
        H.finish()
