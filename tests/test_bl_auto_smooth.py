import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Shade Auto Smooth puts a node group of Blender's own assets on the object: it is there again when the slider comes back,
and the slider makes and cuts no step. The same with every other group that comes from another file."""
import glob, tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded
from hindsight.bl import datarec, prefs, runtime

D, C, O = bpy.data, bpy.context, bpy.ops
DIR = tempfile.mkdtemp(prefix="hindsight_smooth_")
FILE, LIB = os.path.join(DIR, "a.blend"), os.path.join(DIR, "lib.blend")
PACK = {"pack": True} if bpy.app.version >= (5, 0, 0) else {}
ASSETS = sorted(glob.glob(os.path.join(bpy.utils.system_resource("DATAFILES", path="assets"), "**", "*.blend"), recursive=True))
which = lambda: {(h.uid, e.seq, e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}
mods = lambda: [(m.name, m.node_group and m.node_group.name) for m in D.objects["O"].modifiers]
SAVED = [int(x) for x in os.environ.get("AS_SAVED", "-1,0,1").split(",")]        # the place of the slider in the saved file: at 0 (auto: at -1 too) nothing uses the group
count = lambda: len(runtime._groups(runtime._visible_uids()))


def auto():
    O.object.shade_auto_smooth()


def shade():
    O.object.shade_flat() if D.objects["O"].data.polygons[0].use_smooth else O.object.shade_smooth()


def from_file(path, **how):
    def group():
        with D.libraries.load(path, **how) as (src, dst):
            dst.node_groups = src.node_groups[:1]
        D.objects["O"].modifiers.new("N", "NODES").node_group = dst.node_groups[0]
    return group


def case(name, put, saved=None):
    H.fresh()
    seeded(0)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    O.mesh.primitive_cube_add()
    C.object.name = "O"
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    look()
    seen = {count(): mods()}
    for f in (put, move, shade, move):
        n, was = count(), which()
        act(f)
        assert was <= which() and count() == n + 1, (name, f.__name__, was ^ which())
        seen[count()] = mods()
    was, places = which(), sorted(seen)
    linked = {g.name for g in D.node_groups if g.library and not getattr(g, "is_linked_packed", False)}
    assert any(g for _n, g in seen[places[1]]), (name, seen)
    for opened in (False, True)[:1 + (saved is not None)]:
        if opened:
            goto("global", places[saved])
            O.wm.save_as_mainfile(filepath=FILE)
            O.wm.open_mainfile(filepath=FILE)
            look()
            if linked and saved == 0:       # not packed: not kept. Its file can be missing by then, and Blender 4.5 and 5.0 crash on that
                assert which() == was and not linked & {g.name for g in D.node_groups if g.library}, (name, was ^ which(), list(D.node_groups))
                return
        for k in (*places[::-1], *places, places[0]):
            goto("global", k)
            assert (which(), mods()) == (was, seen[k]), (name, opened, k, was ^ which(), mods(), seen[k])


def test_group_from_another_file():
    H.fresh()
    D.node_groups.new("G", "GeometryNodeTree").use_fake_user = True
    O.wm.save_as_mainfile(filepath=LIB)
    puts = {"append": from_file(LIB, link=False), "link": from_file(LIB, link=True)}
    if PACK:            # (before 5.0 Shade Auto Smooth is CANCELLED in the bpy module and changes nothing)
        puts.update(auto=auto, pack=from_file(LIB, link=True, **PACK))
    puts.update({os.path.basename(p): from_file(p, link=True, **PACK) for p in ASSETS if "hair" in p.lower()})
    print("RESULT", bpy.app.version_string, list(puts))
    bad = []
    for name, put in puts.items():
        for saved in SAVED:
            try:
                case(name, put, saved)
            except Exception as e:
                bad.append((name, saved, repr(e)[:260]))
                print("RESULT", *bad[-1])
    assert not bad, len(bad)


if __name__ == "__main__":
    H.run(test_group_from_another_file)
    H.finish()
