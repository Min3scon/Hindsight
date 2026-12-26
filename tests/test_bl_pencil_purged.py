"""#809: a Grease Pencil object deleted, and an annotation unlinked, whose unused data was then purged: the Global
slider moved one place at a time shows them as they were at every place, the object also after saving and opening at each
place, and no step is cut. (A jump over several places can still leave them out; the annotation saved past the purge too.)"""
import os
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
from hindsight.core.types import SETTINGS
C, D = bpy.context, bpy.data
OLD = bpy.app.version < (4, 3)
LINK = "annotation" if hasattr(C.scene, "annotation") else "grease_pencil"


def tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()
    C.view_layer.update()


def steps():
    hs = runtime.reg().histories
    return [hs[g[0][1]].entries[g[0][2]].meta["label"] for g in runtime._groups(runtime._visible_uids())]


def strokes(g):
    if len(g.layers) and hasattr(g.layers[0], "info"):
        return [(la.info, [len(f.strokes) for f in la.frames]) for la in g.layers]
    return [(la.name, [len(f.drawing.attributes["position"].data) if "position" in f.drawing.attributes else 0
                       for f in la.frames]) for la in g.layers]


def look():
    a = getattr(C.scene, LINK)
    return a and (a.name, strokes(a)), sorted((o.name, strokes(o.data) if "PENCIL" in o.type else "") for o in C.scene.objects)


def go(p):
    runtime.goto(C, p)
    tick()
    datarec.commit(label="Change", uids=None, mesh=True, settled=True)      # what a look at the scene finds is a step
    tick()


def purge():
    D.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)


def cube():
    bpy.ops.mesh.primitive_cube_add()


def draw():
    f = C.object.data.layers[-1].frames[0]
    f.strokes.new().points.add(7) if OLD else f.drawing.add_strokes([7])
    C.object.data.update_tag()


def note():
    a = (D.annotations if hasattr(D, "annotations") else D.grease_pencils).new("Note")
    f = a.layers.new("Lay").frames.new(1)
    if hasattr(f.strokes, "new"):
        f.strokes.new().points.add(2)
    setattr(C.scene, LINK, a)


PENCIL = (("Add", lambda: (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type="STROKE")),
          ("Draw", draw), ("Delete", lambda: bpy.ops.object.delete()), ("Purge", purge), ("Cube", cube))
NOTE = (("Note", note), ("Unlink", lambda: setattr(C.scene, LINK, None)), ("Purge", purge), ("Cube", cube))


def make(what):
    """The steps made; what each place showed then."""
    H.fresh()
    SETTINGS.save_mode = "EMBED"
    L.track_all()
    datarec.set_file_tracked(True)
    runtime.set_global(C, True)
    tick()
    L.tick_like("Start")
    tick()
    seen = [look()]
    for label, f in what:
        n = len(steps())
        f()
        tick()
        L.tick_like(label)
        tick()
        seen[n + 1 if len(steps()) > n else n:] = [look()]
    return steps(), seen


def walk(was, seen, start):
    n = len(was)
    for p in (*range(start, n + 1), *range(n - 1, -1, -1), *range(1, n + 1), *range(n - 1, -1, -1)):
        go(p)
        assert steps() == was, f"place {p}: steps {steps()}, were {was}"
        assert look() == seen[p], f"place {p}: {look()}, was {seen[p]}"


def session(what):
    was, seen = make(what)
    if what is PENCIL:
        assert was == [x for x, _ in PENCIL], was
    walk(was, seen, len(was))


def saved(what):
    n = len(make(what)[0])
    for k in range(n + 1):
        was, seen = make(what)
        for p in range(n, k - 1, -1):
            go(p)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            P = os.path.join(tmp, "p.blend")
            bpy.ops.wm.save_as_mainfile(filepath=P)
            bpy.ops.wm.open_mainfile(filepath=P)
            tick()
            walk(was, seen, k)


def test_purged_pencil_in_the_session():
    session(PENCIL)


def test_purged_pencil_saved_at_every_place():
    saved(PENCIL)


def test_purged_annotation_in_the_session():
    session(NOTE)


if __name__ == "__main__":
    # shortcut: 4.3 to 4.5 keep no copy of an object's unused pencil data (grease_pencils_v3), take them in when they do
    if not hasattr(D, "grease_pencils_v3"):
        H.run(test_purged_pencil_in_the_session)
        H.run(test_purged_pencil_saved_at_every_place)
    if not hasattr(D, "annotations"):       # 5.0 on: an annotation a script made and linked is no step
        H.run(test_purged_annotation_in_the_session)
    H.finish()
