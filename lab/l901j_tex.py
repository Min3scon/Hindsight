"""Item 1: the name of a texture's output node (plain text called filepath) changed a/b to a\\b without Hindsight."""
import tests.harness as H
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import runtime
print("RESULT", bpy.app.version_string, hindsight.__file__)


def make():
    t = bpy.data.textures.new("Tex", "NONE")
    t.use_fake_user = t.use_nodes = True
    if not [n for n in t.node_tree.nodes if n.bl_idname == "TextureNodeOutput"]:
        t.node_tree.nodes.new("TextureNodeOutput")


def out():
    return next(n for n in bpy.data.textures["Tex"].node_tree.nodes if n.bl_idname == "TextureNodeOutput")


for b in ("a\\b", "a/b", "other"):
    a = "a/b" if b != "a/b" else "a\\b"
    T.fresh(); make(); T.tick(); out().filepath = a; T.tick(); bpy.context.scene.frame_end = 77; T.tick()
    was = T.steps()
    T.reopen(lambda: setattr(out(), "filepath", b))
    new = [s[2] for s in set(T.steps()) - set(was)]
    n = T.steps()
    got = []
    for at in (1, 0, T.END):
        T.slider(at)
        got.append(bpy.data.textures.get("Tex") and out().filepath)
    print("RESULT tex", ascii(a), "to", ascii(b), "made", new, "gone", len(set(was) - set(n)), "slider", ascii(got), "steps the same", T.steps() == n, "subtype", out().bl_rna.properties["filepath"].subtype, flush=True)
H.finish()
