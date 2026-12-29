"""runs in the real Blender: blender -b --factory-startup --python held_play.py -- TREE MODE
MODE alone: the one test; file: the whole test file, as the suite does. Prints what the set-aside data hold around the save."""
import os, runpy, sys
import bpy
tree, mode = sys.argv[sys.argv.index("--") + 1:][:2]
sys.path.insert(0, tree)
import tests.harness as H
import hindsight
from hindsight.bl.idmap import HELD


def held(when):
    for c in ("materials", "images"):
        for x in getattr(bpy.data, c):
            if x.name.startswith(HELD):
                by = [f"{type(o).__name__}:{o.name}" for o in bpy.data.user_map(subset=[x]).get(x, ())]
                print("HELD", when, c, x.name, "users", x.users, "fake", x.use_fake_user, "extra", x.use_extra_user,
                      "preview", bool(x.preview), "sid", x.session_uid, "by", by, flush=True)


@bpy.app.handlers.persistent
def first(*a): held("FIRST")


@bpy.app.handlers.persistent
def last(*a):
    held("LAST")
    print("HANDLERS", [getattr(h, "__name__", h) for h in bpy.app.handlers.save_pre])


@bpy.app.handlers.persistent
def post(*a): held("POST")


bpy.app.handlers.save_pre.insert(0, first)
bpy.app.handlers.save_pre.append(last)
bpy.app.handlers.save_post.append(post)
print("TREE", hindsight.__file__, bpy.app.version_string, bpy.app.build_hash.decode(), "seed", os.environ.get("PYTHONHASHSEED"))
file = os.path.join(tree, "tests", (mode if mode.startswith("test_") else "test_bl_bar_drag_undo") + ".py")
if mode == "file" or mode.startswith("test_"):
    runpy.run_path(file, run_name="__main__")
else:
    import tests.test_bl_bar_drag_undo as T
    H.run(T.test_what_blender_makes_a_picture_of_is_set_aside_not_removed)
    H.finish()
