import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#793: a slider jump moves A or N, and what looks at them follows: that is no step, and no recorded step is cut.
What the person changed just before the jump, not yet seen by Hindsight, gets its step all the same."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime

D, C = bpy.data, bpy.context
CLOCK = [100.0]


def look():
    C.view_layer.update()
    for _ in range(5):
        CLOCK[0] += 0.3
        runtime._tick_once()
        datarec.tick()


def steps():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def link(name, data=None):
    o = D.objects.new(name, data)
    C.scene.collection.objects.link(o)
    return o


def move(n="A", x=2):
    return lambda: setattr(D.objects[n], "location", (x, x, 0))


def turn(): D.objects["A"].rotation_euler = (0, 0, 1)
def hide(): D.objects["A"].hide_viewport = True
def new(): link("N", D.meshes.new("N"))
def gone(n="N"): return lambda: D.objects.remove(D.objects[n])


def prop(v):
    def f():
        D.objects["A"]["p"] = v
        D.objects["A"].update_tag()
    return f


def parent(n="A", inverse=False):
    def f():
        D.objects["B"].parent = D.objects[n]
        if inverse:
            D.objects["B"].matrix_parent_inverse = D.objects[n].matrix_world.inverted()
    return f


def con(t="COPY_LOCATION", n="A"): return lambda: setattr(D.objects["B"].constraints.new(t), "target", D.objects[n])
def mod(t, attr, n="A"): return lambda: setattr(D.objects["B"].modifiers.new(t, t), attr, D.objects[n])


def drive(owner, path, index=-1, src="A", data_path="location.x"):
    d = owner.driver_add(path, index).driver
    v = d.variables.new()
    v.name = d.expression = "v"
    v.targets[0].id, v.targets[0].data_path = D.objects[src], data_path


def drive_b(src="A"): return lambda: drive(D.objects["B"], "location", 0, src)


def drive_mod():
    D.objects["B"].modifiers.new("Bv", "BEVEL")
    drive(D.objects["B"], 'modifiers["Bv"].width', data_path='["p"]')


def drive_mat():
    D.objects["B"].data.materials.append(D.materials.new("M"))
    drive(D.materials["M"], "roughness")


def drive_key():
    D.objects["B"].shape_key_add(name="Basis")
    D.objects["B"].shape_key_add(name="K").data[0].co.z += 1
    drive(D.objects["B"].data.shape_keys, 'key_blocks["K"].value')


def drive_light(): drive(link("Li", D.lights.new("Li", "POINT")).data, "energy")


def nodes(n="A"):
    def f():
        g = D.node_groups.new("G", "GeometryNodeTree")
        g.interface.new_socket("Obj", in_out="INPUT", socket_type="NodeSocketObject")
        for way in ("INPUT", "OUTPUT"):
            g.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
        i, o, k = (g.nodes.new(t) for t in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeObjectInfo"))
        g.links.new(i.outputs[0], k.inputs[0])
        g.links.new(k.outputs["Geometry"], o.inputs[0])
        m = D.objects["B"].modifiers.new("GN", "NODES")
        m.node_group = g
        sid = g.interface.items_tree["Obj"].identifier
        try:
            m[sid] = D.objects[n]
        except Exception:       # 5.2 on: no custom properties on it
            getattr(m.properties.inputs, sid).value = D.objects[n]
        D.objects["B"].update_tag()
    return f


def instance():
    c = D.collections.new("Cc")
    c.objects.link(D.objects["A"])
    e = link("I")
    e.instance_type, e.instance_collection = "COLLECTION", c


def camera():
    c = link("Cam", D.cameras.new("Cam"))
    c.data.dof.focus_object = D.objects["A"]
    c.constraints.new("TRACK_TO").target = D.objects["A"]


def curve():
    c = D.curves.new("Cu", "CURVE")
    c.splines.new("POLY").points.add(1)
    c.splines[0].points[1].co = (3, 0, 0, 1)
    c.use_path = True
    link("Cu", c)
    con("FOLLOW_PATH", "Cu")()


def curve_point():
    D.curves["Cu"].splines[0].points[1].co.y = 2
    D.curves["Cu"].update_tag()


def group():
    c = D.collections.new("Cd")
    C.scene.collection.children.link(c)
    c.objects.link(D.objects["B"])


CASES = {       # name: (what is there before, what the person does)
    "parent": ([parent()], [move(), turn, hide]),
    "parent set": ([], [move(), parent(inverse=True), move(x=4), move("B")]),
    "parent new": ([], [new, move("N"), parent("N"), move("N", 5)]),
    "parent removed": ([parent()], [move(), move("B"), gone("A")]),
    "parent new, removed": ([], [new, parent("N"), move("N"), gone(), move("B")]),
    "constraint": ([con()], [move(), turn]),
    "constraint set": ([], [new, con(n="N"), move("N"), gone()]),
    "child of": ([con("CHILD_OF")], [move(), move("B"), gone("A")]),
    "driver": ([drive_b()], [move(), move(x=5)]),
    "driver set": ([], [drive_b(), move(), move(x=5)]),
    "driver of a new one": ([], [new, drive_b("N"), move("N"), gone()]),
    "driver removed": ([drive_b()], [move(), gone("A")]),
    "driven modifier": ([prop(1), drive_mod], [prop(2), prop(5)]),
    "driven material": ([drive_mat], [move(x=.3), move(x=.6)]),
    "driven shape key": ([drive_key], [move(x=.3), move(x=.6)]),
    "driven light": ([drive_light], [move(x=3), move(x=6)]),
    "driver, material, parent": ([drive_b(), drive_mat, parent()], [move(x=.3), move(x=.6), move(x=.9)]),
    "mirror": ([mod("MIRROR", "mirror_object")], [move(), gone("A")]),
    "shrinkwrap": ([], [new, mod("SHRINKWRAP", "target", "N"), move("N"), gone()]),
    "boolean": ([mod("BOOLEAN", "object")], [move(), hide]),
    "nodes": ([nodes()], [move(), turn]),
    "nodes set": ([], [new, nodes("N"), move("N"), gone()]),
    "instance": ([instance], [move(), turn, gone("A")]),
    "instance set": ([], [instance, move(), hide]),
    "camera": ([camera], [move(), gone("A")]),
    "path": ([curve], [move("Cu"), curve_point]),
    "path set": ([], [curve, move("Cu"), curve_point]),
    "collection": ([parent()], [move(), group, move(x=5)]),
}
B = lambda: D.objects["B"]
LATE = {        # what the person does right before the jump, no look between: (it, a word of its path)
    "move B": (move("B", 7), "location"),
    "turn A": (turn, "rotation_euler"),
    "property": (lambda: B().__setitem__("q", 1), "idprops"),
    "modifier": (lambda: B().modifiers.new("Q", "BEVEL"), "Q"),
    "hide B": (lambda: B().hide_set(True), "hide"),
    "hide_viewport A": (hide, "hide_viewport"),
    "collection": (group, "collections"),
    "slot": (lambda: B().data.materials.append(D.materials.new("Q")), "mat"),
    "scene": (lambda: setattr(C.scene.render, "resolution_x", 77), "settings"),
    "new": (lambda: link("Q"), "objects"),
}


def start(own, before, acts):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for n in "AB":
        H.make_mesh(8, name=n)
    for f in before:
        f()
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = not own
    for f in acts:
        f()
        C.view_layer.update()
        datarec.finish_operation("act")
        look()


def jump(own, k):
    if not own:
        runtime.global_goto(C, min(k, len(runtime._groups(runtime._visible_uids()))))
        return look()
    for h in sorted(runtime.reg().histories.values(), key=lambda h: not isinstance(idmap.find(h.members[0]) if h.members else None, bpy.types.Scene)):
        if h.entries:
            runtime._goto_history(h, min(k, len(h.entries)), True)
            look()


def test_lookers():
    red = []
    for own in (True, False):
        for name, (before, acts) in CASES.items():
            start(own, before, acts)
            want = steps()
            for k in (0, 1, 0, 2, 99):
                jump(own, k)
                if not (steps() == want):
                    red.append(f"{name}, {'own' if own else 'global'} slider to {k}: the same steps")
            n = sum(map(len, want.values()))
            move("B", 7)()
            C.view_layer.update()
            datarec.finish_operation("act")
            look()
            if not (sum(map(len, steps().values())) == n + 1):
                red.append(f"{name}: a new move after it is one step")
    assert not red, "\n  ".join(red)


def test_late_changes():
    red = []
    for own in (True, False):
        for name, (f, word) in LATE.items():
            start(own, [parent(), con()], [move(), move(x=4)])
            had = {(u, q) for u, l in steps().items() for q in l}
            a = next(h for h in runtime.reg().histories.values() if idmap.uid_of(D.objects["A"]) in h.members)
            f()
            if own:
                runtime._goto_history(a, 0, True)
            else:
                runtime.global_goto(C, 0)
            look()
            made = [p for h in runtime.reg().histories.values() for i, e in enumerate(h.entries) if (h.uid, e.seq) not in had
                    for r in h.step(i).records or () for p in r.changes]
            if not (any(word in p for p in made)):
                red.append(f"{name} before a jump of the {'own' if own else 'global'} slider has its step, not {made}")
    assert not red, "\n  ".join(red)


if __name__ == "__main__":
    datarec._now = lambda: CLOCK[0]
    for t in (test_lookers, test_late_changes):
        H.run(t)
    H.finish()
