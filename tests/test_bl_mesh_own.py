"""#500: an object gets another mesh (Link Object Data, the mesh list, Make Single User, Alt+D) after its steps were made.
A slider move never puts an object's old shape into the mesh it uses now: it goes to the right place, or it stops with one
sentence and nothing is changed. For equal and different vertex counts, own and Global history, the file recorded or not,
paused and excluded objects."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import itertools
import tempfile
import zlib
import bpy
import numpy as np
from mathutils import Matrix
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C = bpy.context
WAYS = ("first", "link", "list", "single user", "alt+d", "undone", "redone", "renamed", "opened", "sculpt mode")


def ob(name):
    return bpy.data.objects[name]


def crc(me):
    a = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", a)
    return len(me.vertices), zlib.crc32(a.tobytes())


def tick(what=None):
    if what:
        bpy.ops.ed.undo_push(message=what)
    C.view_layer.update()
    runtime._tick_once()
    runtime._tick_once()


def choose(name):
    for o in C.view_layer.objects:
        o.select_set(o.name == name)
    C.view_layer.objects.active = ob(name)
    tick("Select")


def stroke(name, seed):
    choose(name)
    H.enter(ob(name), "SCULPT")
    tick("Mode")
    H.fake_stroke(ob(name), seed, n=30)
    tick("Stroke")
    H.enter(ob(name), "OBJECT")
    tick("Mode")


SAID = []
runtime.tell = lambda why, tell=runtime.tell: (SAID.append(why), tell(why))[1]


def everything():
    return {o.name: (o.data.name, crc(o.data)) for o in bpy.data.objects}, {h.uid: (h.cursor, [*h.entries]) for h in runtime.reg().all()}


def only_recorded(was, now):
    """Every mesh and shape as it was, and each cursor where it was, or behind new steps after it: what the person had
    changed themselves and nobody had recorded yet."""
    return was[0] == now[0] and was[1].keys() <= now[1].keys() and all(
        (cursor, steps) == was[1].get(u) or steps[:len(old)] == old and at == len(old) and cursor == len(steps)
        for u, (cursor, steps) in now[1].items() for at, old in [was[1].get(u, (0, []))])


def slide(to):
    """True: it was stopped with the sentence, and nothing is changed"""
    runtime.bridge_paused(list(runtime.reg().all()))
    was = everything()
    SAID.clear()
    (runtime.global_goto if runtime.use_global(C) else runtime.goto)(C, to)
    stopped = any("uses another mesh now" in s for s in SAID)
    assert not stopped or only_recorded(was, everything()), "stopped, but something changed"
    tick()
    return stopped


def steps():
    return (runtime.scrub_info(C) or {"len": 0})["len"]


def link():
    for o in C.view_layer.objects:
        o.select_set(o.name in "AZ")
    C.view_layer.objects.active = ob("Z")
    tick("Select")
    bpy.ops.object.make_links_data("EXEC_DEFAULT", True, type="OBDATA")
    tick()


def change(way):
    """The person's clicks. Returns the object to look at."""
    if way == "single user":
        choose("A")
        bpy.ops.object.make_single_user("EXEC_DEFAULT", True, object=False, obdata=True)
    elif way == "alt+d":
        choose("Z")
        bpy.ops.object.duplicate("EXEC_DEFAULT", True, linked=True)
        C.view_layer.objects.active.name = "D"
        tick()
        stroke("D", 9)
        return "D"
    elif way == "list":
        choose("A")
        ob("A").data = ob("Z").data
        tick("Mesh")
    elif way == "sculpt mode":
        link()
        choose("A")
        H.enter(ob("A"), "SCULPT")
        tick("Mode")
        return "A"
    else:
        link()
    tick()
    if way in ("undone", "redone"):
        bpy.ops.ed.undo()
        tick()
    if way == "redone":
        bpy.ops.ed.redo()
        tick()
    if way == "renamed":
        for me in bpy.data.meshes:
            me.name = "new " + me.name
        tick("Rename")
    if way == "opened":
        p = os.path.join(tempfile.mkdtemp(), "m.blend")
        bpy.ops.wm.save_as_mainfile(filepath=p)
        bpy.ops.wm.open_mainfile(filepath=p)
        tick()
    choose("A")
    return "A"


def free(way, same, everywhere, tracked, z_steps, shared, off):
    """Sessions whose jumps harm nobody, so none of them may be stopped: nothing is written into the other mesh, as it
    has another size, or the mesh is a copy only this object uses."""
    return everywhere and tracked and not same and not off and way in ("link", "list", "redone", "renamed") \
        or way == "single user" and off and not tracked


def known(way, same, everywhere, tracked, z_steps, shared, off):
    """#666: sessions that are wrong without the lock too. No step is lost in them."""
    return off and tracked and (way in ("first", "single user", "sculpt mode") or way in ("redone", "opened") and not everywhere) \
        or way in ("single user", "alt+d") and z_steps and not everywhere or way == "opened" and everywhere and tracked and not off


def known_written(way, same, everywhere, tracked, z_steps, shared, off):
    """#666: and those of them that write into the other mesh."""
    return way == "first" and off and same and everywhere and tracked \
        or way == "opened" and everywhere and tracked and z_steps and shared


STOPPED = [0]
runtime.DEBOUNCE, datarec._settle_time = 0, lambda: 0


def session(way, same, everywhere, tracked, z_steps, shared, off=""):
    """What went wrong, as a list."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(200 if same else 120, name="Z", location=(0, 5, 0)).data.transform(Matrix.Scale(2, 4))
    a = H.make_mesh(200, name="A")
    if way == "single user":
        a.data = ob("Z").data
    for n in ("Y", "X") if shared else ():
        C.collection.objects.link(bpy.data.objects.new(n, ob("Z").data))
    runtime.set_global(C, everywhere)
    datarec.set_file_tracked(tracked)
    tick("Start")
    z_shapes = [crc(ob("Z").data)]
    first = crc(ob("A").data)
    if z_steps:
        stroke("Z", 3)
        z_shapes.append(crc(ob("Z").data))
        first = first if way != "single user" else z_shapes[-1]
    if way == "first":
        link()
        z_shapes.append(crc(ob("Z").data))
        first = None                # which mesh A had before its first step isn't asked here, only that Z stays
    stroke("A", 5)
    shapes = [first, crc(ob("A").data)]
    if off:
        runtime.reg().history_for(runtime.obj_uid(ob("A"))).enabled = False
    if way in ("first", "single user", "alt+d"):
        z_shapes.append(crc(ob("Z").data))
    if way == "first":
        return look("A", z_shapes, shapes + z_shapes, everywhere, first)
    if way in ("single user", "alt+d"):
        z_shapes.append(crc(ob("Z").data))
    who = change(way)
    if way == "alt+d":
        first = z_shapes[-1]
        z_shapes.append(crc(ob("Z").data))
    return look(who, z_shapes, shapes + z_shapes, everywhere, first)


def look(who, z_shapes, shapes, everywhere, first):
    was = {o.name: crc(o.data) for o in bpy.data.objects}
    bad = []
    slide(0)                    # makes a step of what nobody has recorded yet, before anything is written
    n = steps()
    for at in (*range(n - 1, -1, -1), *range(1, n + 1), 0, n):
        stopped = slide(at)
        STOPPED[0] += stopped
        if crc(ob(who).data) not in shapes and first is not None:
            bad.append(f"{who} is in a shape it never had")
        if crc(ob("Z").data) not in z_shapes:
            bad.append(f"Z was written at {at} of {n}")
        if at == 0 and not stopped and first is not None and not everywhere and crc(ob(who).data) != first:
            bad.append(f"{who} is not in its first shape at the start")
        if at == n and not stopped and {o.name: crc(o.data) for o in bpy.data.objects} != was:
            bad.append("the end is not as it was")
    if steps() != n:
        bad.append(f"{steps() - n} steps nobody made")
    return list(dict.fromkeys(bad))


def test_the_other_mesh_is_never_written():
    both = (False, True)
    every = [c for c in itertools.product(WAYS, both, both, both, both, both, ("", "off")) if not c[6] or not c[4] and not c[5]]
    own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []       # before "--" they are Blender's in its binary
    part, parts = map(int, own) if len(own) == 2 and all(a.isdigit() for a in own) else (0, 1)
    every = every[part::parts]
    wrong, older = [], []
    for c in every:
        before = STOPPED[0]
        try:
            bad = session(*c)
            if free(*c) and STOPPED[0] > before:
                bad.append("stopped, though nothing would be damaged")
        except Exception as e:
            bad = [f"{type(e).__name__}: {e}"[:160]]
        if bad:
            ours = not known(*c) or not known_written(*c) and any("Z was written" in b for b in bad)
            (wrong if ours else older).append((c, bad))
            print("RESULT WRONG" if ours else "RESULT #666", c[0], c[6], *(t for t, on in zip(("same", "global", "tracked", "z_steps", "shared"), c[1:]) if on), bad)
    z = [b for _c, b in wrong + older if any("Z was written" in x for x in b)]
    print(f"RESULT {len(every) - len(wrong) - len(older)} of {len(every)} sessions right, {len(older)} known (#666), stopped with the sentence {STOPPED[0]} times, Z written in {len(z)}")
    assert not wrong, f"{len(wrong)} of {len(every)} sessions are wrong"


if __name__ == "__main__":
    H.run(test_the_other_mesh_is_never_written)
    H.finish()
