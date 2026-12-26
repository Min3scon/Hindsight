"""#832: a commit reads the settings inside a modifier once for an object's step and its kept copy. That is only right while
nothing writes a setting during a commit: here a handler, a driver, two commits in a row, two objects with the same modifier,
a modifier made and changed at once and a first key try to break it. And the new settings: first key, first driver, playback, undo."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, idmap, prefs, runtime
from hindsight.bl.adapters import core

C, D = bpy.context, bpy.data
plain = core.struct_values
READS, OLD, INSIDE = [0], [], []


def checked(st, *a, **k):
    """What a commit gets, beside what is there now."""
    out, fc = plain(st, *a, **k), idmap.frame_cache() or {}
    once = fc.pop("structs", None)
    if once is not None:
        READS[0] += 1
        if out != plain(st, *a, **k):
            OLD.append((st.id_data.name, st.bl_rna.identifier))
        fc["structs"] = once
    return out


for _m in vars(adapters).values():
    if getattr(_m, "struct_values", None) is plain and _m is not core:
        _m.struct_values = checked


def start():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    for x, n in enumerate("AB"):
        bpy.ops.mesh.primitive_cube_add(location=(3 * x, 0, 0))
        C.object.name = n
        C.object.modifiers.new("Cloth", "CLOTH").settings.quality = 5
        C.object.modifiers.new("Soft", "SOFT_BODY")
    datarec.set_file_tracked(True)
    done("Start")


def done(label):
    C.view_layer.update()
    runtime._tick_once()
    datarec.finish_operation(label)
    datarec.tick()
    runtime._tick_once()


def place():
    vis = runtime._visible_uids()
    return runtime._gpos(vis, runtime._groups(vis))


count = lambda: sum(len(h.entries) for h in runtime.reg().all())
cloth = lambda n: D.objects[n].modifiers["Cloth"].settings


def test_nothing_writes_a_setting_while_a_commit_reads():
    start()
    look = lambda: [(m.name, m.settings.quality, round(m.settings.effector_weights.gravity, 4)) if m.type == "CLOTH" else
                    (m.name, round(m.settings.damping, 4)) if m.type == "COLLISION" else m.name
                    for n in "AB" for m in D.objects[n].modifiers]
    said, rows = [0], []

    def other_addon(*_):                        # changes settings whenever Blender evaluates, a limited number of times
        INSIDE.append("structs" in (idmap.frame_cache() or {}))
        if said[0]:
            said[0] -= 1
            cloth("A").quality += 1
            cloth("B").effector_weights.gravity *= 0.5

    def op(label, fn, left=0):
        said[0] = left
        fn()
        done(label)
        while said[0]:                          # what the handler did after the reading is there at the next one
            D.objects["A"].update_tag()
            done(label)
        for n in "AB":
            o = D.objects[n]
            u = idmap.uid_of(o)
            assert datarec._state(u).values == datarec.capture(o), (label, n)
        rows.append((label, place(), look()))

    def twice():
        with idmap.frame():
            for q in (20, 21):
                cloth("A").quality = q
                datarec.finish_operation("Twice")
                rows.append((f"Twice {q}", place(), look()))

    def new():
        for n, x in (("A", 0.75), ("B", 0.25)):
            D.objects[n].modifiers.new("Hit", "COLLISION").settings.damping = x

    def swap():                                 # Blender may give the new modifier the old one's place in memory
        o = D.objects["B"]
        o.modifiers.remove(o.modifiers["Cloth"])
        o.modifiers.new("Cloth", "CLOTH").settings.quality = 11

    def both():
        cloth("A").quality, cloth("B").quality = 30, 31

    def key():
        cloth("A").quality = 40
        assert D.objects["A"].keyframe_insert("location", frame=1)

    def drive():
        cloth("B").quality = 41
        d = cloth("B").effector_weights.driver_add("gravity").driver
        v = d.variables.new()
        v.name, v.targets[0].id, v.targets[0].data_path = "x", D.objects["A"], "modifiers[\"Cloth\"].settings.quality"
        d.expression = "x / 100"
        D.objects["B"].update_tag()

    bpy.app.handlers.depsgraph_update_post.append(other_addon)
    try:
        for n in (1, 2, 3, 4):
            op(f"Handler {n}", lambda: setattr(D.objects["A"].location, "z", n), n)
        op("Twice", twice)
        for label, fn in (("Both", both), ("New", new), ("Swap", swap), ("Key", key), ("After Key", lambda: setattr(cloth("A"), "quality", 42)),
                          ("Drive", drive), ("Source", lambda: setattr(cloth("A"), "quality", 50)),
                          ("Delete", lambda: D.objects["A"].modifiers.remove(D.objects["A"].modifiers["Soft"]))):
            op(label, fn)
    finally:
        bpy.app.handlers.depsgraph_update_post.remove(other_addon)
    assert INSIDE and not any(INSIDE), "a handler ran while a commit was reading"
    assert READS[0] > 50 and not OLD, (READS, OLD[:5])
    n = count()
    wrong = []
    for label, k, want in rows[::-1] + rows:
        runtime.goto(C, k)
        C.view_layer.update()
        if look() != want:
            wrong.append((label, k, want, look()))
    runtime._tick_once(); datarec.tick()
    assert not wrong and count() == n, (len(wrong), wrong[:2], count() - n)


def paint():
    m = D.materials.get("Paint") or D.materials.new("Paint")
    if not D.objects["A"].data.materials:
        m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeTexNoise").name = "Noise"
        D.objects["A"].data.materials.append(m)
    return m


NEW = {"cloth's weights": (lambda: cloth("A").effector_weights, "gravity", 0.75, 0.25),
       "soft body's weights": (lambda: D.objects["A"].modifiers["Soft"].settings.effector_weights, "wind", 0.75, 0.25),
       "scene's weights": (lambda: C.scene.rigidbody_world.effector_weights, "gravity", 0.75, 0.25),
       "rigid body": (lambda: D.objects["A"].rigid_body, "friction", 0.75, 0.25),
       "node's colours": (lambda: paint().node_tree.nodes["Noise"].color_mapping, "brightness", 1.5, 0.5),
       "line art": (lambda: paint().lineart, "mat_occlusion", 3, 7)}


def test_first_key_first_driver_playback_and_undo_of_new_settings():
    wrong = []
    for name, (get, prop, a, b) in NEW.items():
        start()
        bpy.ops.rigidbody.world_add()
        C.view_layer.objects.active = D.objects["A"]
        bpy.ops.rigidbody.object_add()
        paint()
        done("Paint")
        val, rows = lambda: round(getattr(get(), prop), 4), []

        def op(label, fn, steps=1):
            before = place()
            fn()
            get().id_data.update_tag()
            done(label)
            if place() - before != steps:
                wrong.append((name, label, "steps", place() - before))
            rows.append((label, place(), val()))

        def play(label):
            n, seen = count(), []
            for f in (5, 10, 15, 20, 1):
                C.scene.frame_set(f)
                seen.append(val())
                done("Change")
            if count() != n or len(set(seen)) < 3:
                wrong.append((name, label, "playback", count() - n, seen))

        def keys(f, v):
            C.scene.frame_set(f)
            setattr(get(), prop, v)
            assert get().keyframe_insert(prop, frame=f)

        def drive():
            get().driver_add(prop).driver.expression = f"{b} + frame * 0" if isinstance(b, int) else f"{b} + frame / 100"

        op("Value", lambda: setattr(get(), prop, a))
        bpy.ops.ed.undo_push(message="Value")
        op("Second", lambda: setattr(get(), prop, b))
        bpy.ops.ed.undo_push(message="Second")
        n = count()
        for go, want in ((bpy.ops.ed.undo, a), (bpy.ops.ed.redo, b)):
            go()
            runtime._tick_once(); datarec.tick()
            C.view_layer.update()
            if val() != want or count() != n:
                wrong.append((name, go.idname(), val(), want, count() - n))
        if name not in ("node's colours", "line art"):      # Blender has no key for the first, #716: a material's own keys and drivers are in no step
            op("First Key", lambda: keys(1, a))
            op("Second Key", lambda: keys(20, b))
            play("keyed")
            op("Keys Off", lambda: (get().id_data.animation_data_clear(), setattr(get(), prop, a)))
            op("Driver", drive)
        n = count()
        done("Again")
        if count() != n:
            wrong.append((name, "Driver", "a step more"))
        C.scene.frame_set(1)
        done("Frame")
        n = count()
        for label, k, want in rows[::-1] + rows:
            if label in ("First Key", "Second Key", "Driver"):
                continue                        # there the frame decides
            runtime.goto(C, k)
            C.view_layer.update()
            if val() != want:
                wrong.append((name, label, "at its place", val(), want))
        runtime._tick_once(); datarec.tick()
        if count() != n:
            wrong.append((name, "going there made steps", count() - n))
    assert not wrong, f"{len(wrong)}:\n" + "\n".join(map(str, wrong))


if __name__ == "__main__":
    H.run(test_nothing_writes_a_setting_while_a_commit_reads)
    H.run(test_first_key_first_driver_playback_and_undo_of_new_settings)
    H.finish()
