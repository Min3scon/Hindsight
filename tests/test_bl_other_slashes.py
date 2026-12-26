"""#901: Blender on Linux and macOS writes the paths of a file from Windows with its own slashes as it opens the file. That
is no change: no step, and the slider stays where it was saved. A path really changed elsewhere still is one."""
import os
import tempfile

import tests.harness as H
import bpy
from hindsight.bl import datarec, prefs, runtime

OTHER = "\\" if os.sep == "/" else "/"
F = os.path.join(tempfile.mkdtemp(), "slashes.blend")


def opened_with(path):
    """Saved at position 0 with the other system's slashes; opened with `path` there, before Hindsight looks. The first
    opening writes the other slashes back: every Blender turns them as it opens a file, also one of its own."""
    paths = [OTHER + "x" + OTHER, path]
    @bpy.app.handlers.persistent
    def as_blender(*_a):
        bpy.context.scene.render.filepath = paths.pop(0)
    state = lambda: sorted((h.uid, h.cursor, len(h.entries)) for h in runtime.reg().histories.values())
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.save_as_mainfile(filepath=F)
    bpy.app.handlers.load_post.insert(0, as_blender)
    bpy.ops.wm.open_mainfile(filepath=F)
    for do in (lambda: None, bpy.ops.mesh.primitive_cube_add, lambda: setattr(bpy.context.object, "location", (2, 0, 0)),
               lambda: runtime.global_goto(bpy.context, 0)):
        do()
        bpy.context.view_layer.update()
        runtime._tick_once()
        datarec.tick(flush=True)
    was = state()
    assert was and all(c == 0 for _u, c, _n in was), was
    assert bpy.context.scene.render.filepath == OTHER + "x" + OTHER, bpy.context.scene.render.filepath
    bpy.ops.wm.save_as_mainfile(filepath=F)
    bpy.ops.wm.open_mainfile(filepath=F)
    bpy.app.handlers.load_post.remove(as_blender)
    return was, state()


def test_turned_slashes_are_no_change_another_path_is():
    for end, more in (("", 0), ("other", 1)):
        was, now = opened_with(os.sep + "x" + os.sep + end)
        assert more or now == was, (was, now)
        assert sum(n for _u, _c, n in now) == sum(n for _u, _c, n in was) + more, (was, now)


def test_only_paths_and_as_blender_leaves_them():
    """Windows keeps the first two characters of a path, Linux and macOS those of \\\\server; any other text was changed."""
    for a, b in (("/tmp/", "/tmp\\"), ("//tex/a.png", "//tex\\a.png"), ("\\\\pc\\a.png", "\\\\pc/a.png")):
        for name, same in (("filepath", True), ("cache_directory", True), ("body", False), ("expression", False), ("default_value", False)):
            for was, now in (({("scene", name): a}, {("scene", name): b}), ({("scene", "x"): [{name: a}]}, {("scene", "x"): [{name: b}]})):
                assert runtime.turned(was, now) == (now if same else was), (name, a, b)


if __name__ == "__main__":
    H.run(test_turned_slashes_are_no_change_another_path_is)
    H.run(test_only_paths_and_as_blender_leaves_them)
    H.finish()
