"""#912: the number of a keyed Value node is Blender's: the slider cuts no step for it, also when two materials play one
action slot. A number the person drags or types there without a key is still a step."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
C, D, P = bpy.context, bpy.data, 'nodes["Value"].outputs[0].default_value'
def done(label=None):
    C.view_layer.update(); runtime._tick_once(); datarec.tick()
    if label: datarec.finish_operation(label)
    C.view_layer.update()
def size(): return (runtime.scrub_info(C) or {"len": 0})["len"]
def out(i): return D.materials[f"M{i}"].node_tree.nodes["Value"].outputs[0]
def move(i): D.objects[f"O{i}"].location.z += 1; done("Move")
def slide(n):
    for p in (*range(n, -1, -1), *range(n + 1)): runtime.goto(C, p); done(); done()
    assert size() == n, f"the slider made {n} steps {size()}"
def begin():
    H.fresh()
    for i in (0, 1):
        bpy.ops.mesh.primitive_cube_add(location=(i, 0, 0)); C.object.name = f"O{i}"; m = D.materials.new(f"M{i}"); m.use_nodes = True
        C.object.data.materials.append(m); t = m.node_tree; t.nodes.new("ShaderNodeValue")
        for frame, v in ((1, 0.0), (20, 1.0)): out(i).default_value = v; t.keyframe_insert(P, frame=frame)
    prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True; datarec.set_file_tracked(True)
def test_shared_slot_cuts_nothing():
    begin(); a, b = (D.materials[f"M{i}"].node_tree.animation_data for i in (0, 1)); act, slot = a.action, getattr(a, "action_slot", None)
    def on():
        b.action = act
        if slot is not None: b.action_slot = slot
    def key(v): k = act.fcurves[0] if hasattr(act, "fcurves") else act.layers[0].strips[0].channelbag(slot).fcurves[0]; k.keyframe_points[-1].co[1] = v; k.update(); act.update_tag(); D.materials["M0"].node_tree.update_tag()
    on(); done("Start"); key(5); done("Key"); move(1); b.action = None; done("Off"); key(7); done("Key"); on(); done("On"); move(0); assert size() >= 5; slide(size())
def test_a_drag_without_a_key_is_a_step():
    begin(); done("Start"); C.view_layer.update(); C.scene.frame_set(1); done("Frame"); n = size(); move(0)
    out(0).default_value = 0.7; done("Drag"); assert size() == n + 2, "the drag made no step"
    move(1); assert size() == n + 3
def test_curves():
    """A modifier on the curve is Blender's too, a muted curve gives nothing: any number there is the person's."""
    begin(); a = D.materials["M0"].node_tree.animation_data; slot = getattr(a, "action_slot", None)
    f = a.action.fcurves[0] if hasattr(a.action, "fcurves") else a.action.layers[0].strips[0].channelbag(slot).fcurves[0]
    m = f.modifiers.new("GENERATOR"); m.use_additive = True; m.coefficients = (0.25, 0.0); f.update(); a.action.update_tag(); C.scene.frame_set(1); done("Start"); n = size()
    C.scene.frame_set(20); done(); assert abs(out(0).default_value - 1.25) < 1e-5 and size() == n, (out(0).default_value, size() - n)
    f.mute = True; a.action.update_tag(); done("Mute"); n = size(); out(0).default_value = 0.4; done("Drag"); assert size() == n + 1; slide(size())
def typed(*numbers):
    for v in numbers:
        n = size(); out(0).default_value = v; done("Type"); done(); assert size() == n + 1, f"{v} typed: {size() - n} steps"
    v = out(0).default_value; slide(size()); assert out(0).default_value == v, (v, out(0).default_value)
def test_the_curves_own_number_typed():
    """Who wrote it counts, not what it is: 0.0 is the curve's number at frame 1, 1.0 at frame 20; 5e-7 is not 0."""
    begin(); C.scene.frame_set(1); done("Start"); done("Start"); typed(0.7, 0.0); move(0); typed(0.7); move(1); typed(0.0, 5e-7, 0.0)
    n = size(); C.scene.frame_set(5); done(); C.scene.frame_set(20); done(); C.scene.frame_set(1); done(); move(0); assert size() == n + 1, "a frame made a step"
    C.scene.frame_set(20); done(); move(0); typed(0.4, 1.0)
def test_a_key_on_the_current_number():
    begin(); C.scene.frame_set(1); done("Start"); done("Start"); C.scene.frame_set(10); done(); v = out(0).default_value; n = size()
    D.materials["M0"].node_tree.keyframe_insert(P, frame=10); done("Key"); done(); assert size() == n + 1
    slide(size()); assert abs(out(0).default_value - v) < 1e-6, (v, out(0).default_value)
if __name__ == "__main__":
    for t in (test_shared_slot_cuts_nothing, test_a_drag_without_a_key_is_a_step, test_curves, test_the_curves_own_number_typed,
              test_a_key_on_the_current_number): H.run(t)
    H.finish()
