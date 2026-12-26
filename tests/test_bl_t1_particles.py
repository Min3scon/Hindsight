"""D137: with Record everything, a particle system's settings (count, hair length, emission, display,
...) are recorded with the object, and settings several objects share are recorded once, by the first
of them by name."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

C = bpy.context


def add_system(ob):
    m = ob.modifiers.new("Hair", "PARTICLE_SYSTEM")
    return m.particle_system.settings


def test_particle_settings_come_back():
    L.fresh_scene()
    a = bpy.data.objects["A"]
    st = add_system(a)
    st.type = "HAIR"
    L.track_all()
    L.tick_like("baseline")
    read = lambda: (st.count, round(st.hair_length, 4), st.display_step, st.emit_from)
    states = [read()]
    for label, fn in (("count", lambda: setattr(st, "count", 321)),
                      ("length", lambda: setattr(st, "hair_length", 0.6)),
                      ("display", lambda: setattr(st, "display_step", 4)),
                      ("emit", lambda: setattr(st, "emit_from", "VERT"))):
        fn()
        L.tick_like(label)
        states.append(read())
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(a)
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert read() in states, (pos, read())
    runtime._goto_history(h, 0, True)
    assert read() == states[0], (read(), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert read() == states[-1], (read(), states[-1])


def test_shared_settings_recorded_once():
    L.fresh_scene()
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    st = add_system(a)
    mb = b.modifiers.new("Hair", "PARTICLE_SYSTEM")
    mb.particle_system.settings = st
    L.track_all()
    L.tick_like("baseline")
    hb = runtime.history_of(b)
    nb = len(hb.entries) if hb else 0
    st.count = 77
    L.tick_like("count")
    hb = runtime.history_of(b)
    assert (len(hb.entries) if hb else 0) == nb, "recorded once, with A"
    h = runtime.history_of(a)
    runtime._goto_history(h, h.cursor - 1, True)
    assert st.count != 77


def test_the_particles_material_is_no_change_when_another_object_is_active():
    """material_slot names the ACTIVE object's slot on 4.2: with another object active the next slider move recorded that
    as a change and dropped the steps ahead (#832). older: a recording that still has the value in it."""
    from hindsight.bl.adapters import particles
    skip = particles._PART_SKIP
    for older in (False, True):
        L.fresh_scene()
        C.scene.hindsight.use_global = True
        a, st = bpy.data.objects["A"], add_system(bpy.data.objects["A"])
        a.data.materials.clear()
        for n in ("M1", "M2"):
            a.data.materials.append(bpy.data.materials.new(n))
        b = bpy.data.objects.new("Other", bpy.data.meshes.new("Other"))
        for n in ("M2", "M1"):
            b.data.materials.append(bpy.data.materials[n])
        C.collection.objects.link(b)
        C.view_layer.objects.active = a
        particles._PART_SKIP = skip - {"material_slot"} if older else skip
        try:
            L.track_all()
            L.tick_like("baseline")
        finally:
            particles._PART_SKIP = skip
        count = lambda: sum(len(h.entries) for h in runtime.reg().all())
        def place():
            vis = runtime._visible_uids()
            return runtime._gpos(vis, runtime._groups(vis))
        n, seen = count(), [(place(), st.material)]
        for label, fn in (("slot", lambda: setattr(st, "material_slot", "M2")), ("count", lambda: setattr(st, "count", 321)),
                          ("slot back", lambda: setattr(st, "material", 1))):
            C.view_layer.objects.active = a
            fn()
            L.tick_like(label)
            seen.append((place(), st.material))
        assert [m for _, m in seen] == [1, 2, 2, 1] and count() == n + 3, (older, seen, count() - n)
        for at, want in seen[::-1] + seen:
            C.view_layer.objects.active = b
            st.id_data.update_tag(); a.update_tag()
            runtime.goto(C, at)
            L.tick_like("nothing")
            assert (st.material, count()) == (want, n + 3), (older, at, st.material, want, count() - n)


if __name__ == "__main__":
    H.run(test_particle_settings_come_back)
    H.run(test_shared_settings_recorded_once)
    H.run(test_the_particles_material_is_no_change_when_another_object_is_active)
    H.finish()
