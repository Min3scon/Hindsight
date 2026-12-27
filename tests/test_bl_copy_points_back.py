import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#870: a copy (Shift+D) points at what it pointed at when the slider went back over both and forward again: a curve's bevel
object, a text's curve, a camera's focus object and the rest of KINDS. Step by step and at once, whichever comes back first."""
import tempfile
import uuid
import bpy
import tests.harness as H
from tests import test_bl_evening_rest as E
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime

O, D = bpy.ops, bpy.data
circle, plane, empty = O.curve.primitive_bezier_circle_add, O.mesh.primitive_plane_add, O.object.empty_add


def lattice(): O.object.add(type="LATTICE")


def bevel(o, t): o.data.bevel_mode = "OBJECT"; o.data.bevel_object = t


def modifier(o, kind, **values):
    m = o.modifiers.new("M", kind)
    for k, v in values.items(): setattr(m, k, v)


def particles(o, t): o.modifiers.new("P", "PARTICLE_SYSTEM"); s = o.particle_systems[0].settings; s.render_type = "OBJECT"; s.instance_object = t


def hidden_collection(o, t): c = D.collections.new("Kept"); c.objects.link(t); o.instance_type = "COLLECTION"; o.instance_collection = c


# what is pointed at, what is copied, how it points, what to read
KINDS = {
    "bevel object": (circle, circle, bevel, lambda o: o.data.bevel_object),
    "taper object": (circle, circle, lambda o, t: setattr(o.data, "taper_object", t), lambda o: o.data.taper_object),
    "text's curve": (circle, O.object.text_add, lambda o, t: setattr(o.data, "follow_curve", t), lambda o: o.data.follow_curve),
    "camera's focus": (empty, O.object.camera_add, lambda o, t: setattr(o.data.dof, "focus_object", t), lambda o: o.data.dof.focus_object),
    "texture mesh": (plane, plane, lambda o, t: setattr(o.data, "texture_mesh", t.data), lambda o: o.data.texture_mesh),
    "bone's shape": (plane, O.object.armature_add, lambda o, t: setattr(o.pose.bones[0], "custom_shape", t), lambda o: o.pose.bones[0].custom_shape),
    "lattice modifier": (lattice, plane, lambda o, t: modifier(o, "LATTICE", object=t), lambda o: o.modifiers[0].object),
    "mirror modifier": (empty, plane, lambda o, t: modifier(o, "MIRROR", mirror_object=t), lambda o: o.modifiers[0].mirror_object),
    "constraint": (empty, plane, lambda o, t: setattr(o.constraints.new("COPY_LOCATION"), "target", t), lambda o: o.constraints[0].target),
    "parent": (empty, plane, lambda o, t: setattr(o, "parent", t), lambda o: o.parent),
    "particle object": (plane, plane, particles, lambda o: o.particle_systems[0].settings.instance_object),
    "custom property": (empty, plane, lambda o, t: o.__setitem__("who", t), lambda o: o["who"]),
    "instance": (plane, empty, hidden_collection, lambda o: o.instance_collection),
}
KNOWN = {"bone's shape": 751, "particle object": 1051, "instance": 1000}      # kind -> its issue: lost, and not what this file is about


def steps(): return {(h, e.meta.get("label"), e.meta.get("t"), i) for h, x in runtime.reg().histories.items() for i, e in enumerate(x.entries)}


def lost(kind, first, then=None):
    """What is wrong when the copy (first) or what it points at comes back first: the ids decide. then: another walk of the slider."""
    add, source, point, read = KINDS[kind]
    n, real = [2000 if first else 1000], uuid.uuid4
    def ids(): n[0] += -1 if first else 1; return uuid.UUID(int=n[0] << 112 | real().int >> 16)
    uuid.uuid4 = ids
    try:
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        L.track_all(); datarec.finish_operation("set up"); E.look()
        bpy.context.scene.hindsight.use_global = True
        def made(op, name): op(); bpy.context.object.name = name
        def copy():
            for o in bpy.context.scene.objects: o.select_set(o.name == "Source")
            bpy.context.view_layer.objects.active = D.objects["Source"]; O.object.duplicate(); bpy.context.object.name = "Copy"
        low, seen = (runtime.scrub_info(bpy.context) or {"pos": 0})["pos"], {}
        for act in (lambda: made(add, "Target"), lambda: made(source, "Source"), lambda: point(D.objects["Source"], D.objects["Target"]),
                    copy, lambda: setattr(D.objects["Copy"].location, "x", 3), lambda: setattr(D.objects["Target"].location, "y", 2)):
            E.act(act); seen[runtime.scrub_info(bpy.context)["pos"]] = who(read)
        if (idmap.uid_of(D.objects["Copy"]) < idmap.uid_of(D.objects["Target"])) != first: return ["the ids are not in the order asked for"]
        if then: return then(read)
        was, top, bad = steps(), max(seen), []
        for p in [*range(top - 1, low - 1, -1), *range(low + 1, top + 1), low, top, low, top - 1, top]:
            E.goto("global", p); E.look()
            if p in seen and who(read) != seen[p]: bad.append(f"place {p} of {top}: {who(read)}, was {seen[p]}")
            datarec.commit(label="Change", uids=None, mesh=True, settled=True); E.look()
            if steps() != was: return [*bad, f"place {p} of {top}: steps gone {[s[1] for s in was - steps()]}, made {[s[1] for s in steps() - was]}"]
        return bad
    finally:
        uuid.uuid4 = real


def together(read):
    """All three deleted in one step and back: what points comes back before what it points at in one of the two orders."""
    def kill(): D.batch_remove([D.objects[n] for n in ("Target", "Source", "Copy")])
    wanted = who(read); E.act(kill); was, top, bad = steps(), runtime.scrub_info(bpy.context)["pos"], []
    for p in (top - 1, top, top - 1):
        E.goto("global", p); E.look()
        if p < top and who(read) != wanted: bad.append(f"all back: {who(read)}, was {wanted}")
    return bad + ([] if steps() == was else ["the steps are not the same"])


def own(read):
    """Source's own slider over the pointer while Target is deleted, then the scene's own slider brings Target back."""
    def kill(): D.objects.remove(D.objects["Target"])
    wanted = who(read)["Source"]; E.act(kill); was = steps()
    mine, scene = (runtime.reg().history_for(idmap.uid_of(x)) for x in (D.objects["Source"], bpy.context.scene))
    for h, k in ((mine, 0), (mine, len(mine.entries) - 1), (scene, len(scene.entries) - 1)): runtime._goto_history(h, k, True); E.look()
    return ([] if who(read)["Source"] == wanted else [f"Target is back: {who(read)}, was {wanted}"]) + ([] if steps() == was else ["the steps are not the same"])


def third(): o = D.objects.new("Third", D.objects["Copy"].data); bpy.context.scene.collection.objects.link(o)


def depth_set(read, shared=False):
    """The bevel depth a person set stays (and the bevel object) when the scene's own slider goes back over the copy and forward.
    shared: another object uses the copy's curve, and the depth is set there: the bevel object stays lost, only the depth is looked at."""
    def deeper(): D.objects["Third" if shared else "Copy"].data.bevel_depth = 0.4
    if shared: E.act(third)
    E.act(deeper); h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene))
    for k in (*range(len(h.entries) - 1, -1, -1), *range(1, len(h.entries) + 1)): runtime._goto_history(h, k, True); E.look()
    d = D.objects["Copy"].data
    return [] if round(d.bevel_depth, 2) == 0.4 and (shared or read(D.objects["Copy"]) == D.objects["Target"]) else [f"depth {d.bevel_depth:.2f}, bevel object {d.bevel_object}"]


def depth_set_shared(read): return depth_set(read, True)


def in_use(read, recorded=True):
    """Another object uses the copy's curve and its bevel object is taken off after the copy was deleted: the copy that comes back leaves it.
    recorded False: its recording was switched off and the file saved and opened, so only Blender knows that it uses the curve."""
    def kill(): D.objects.remove(D.objects["Copy"])
    def off(): D.objects["Third"].data.bevel_object = None
    E.act(third)
    if not recorded: unrecorded_third()
    for f in (kill, off): E.act(f)
    h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene))
    runtime._goto_history(h, len(h.entries) - 1, True); E.look()
    d = D.objects["Third"].data
    return [] if (d.bevel_object, "Copy" in D.objects, d.users) == (None, True, 2) else [f"bevel object {d.bevel_object}, {sorted(D.objects.keys())}, users {d.users}"]


def in_use_unrecorded(read): return in_use(read, False)


def back_alone(read):
    """The same, and the other object is deleted too; one jump to before it was made: the copy is the only user, the bevel object stays off."""
    def kill(): D.objects.remove(D.objects["Copy"])
    def off(): D.objects["Third"].data.bevel_object = None
    def kill_third(): D.objects.remove(D.objects["Third"])
    for f in (third, kill, off, kill_third): E.act(f)
    h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene))
    runtime._goto_history(h, len(h.entries) - 3, True); E.look()
    d = D.objects["Copy"].data
    return [] if (d.bevel_object, "Third" in bpy.context.scene.objects, d.users) == (None, False, 1) else [f"bevel object {d.bevel_object}, {sorted(D.objects.keys())}, users {d.users}"]


def unrecorded_third():
    """Third's recording is switched off and the file saved and opened: only Blender knows which data it uses."""
    datarec.set_tracked(D.objects["Third"], False); E.look()
    with tempfile.TemporaryDirectory() as t: O.wm.save_as_mainfile(filepath=t + "/a.blend"); O.wm.open_mainfile(filepath=t + "/a.blend")
    E.look()


def moved_on(read, recorded=True):
    """Another object uses the copy's data; the copy is deleted, a number set through the other one, which then gets other data. Nobody else
    uses the copy's data when the copy comes back: only its empty pointer is filled, the number stays as the person left it."""
    def number(d): return (d.dof, "aperture_fstop") if hasattr(d, "dof") else (d, "bevel_depth")
    def kill(): D.objects.remove(D.objects["Copy"])
    def change(): setattr(*number(D.objects["Third"].data), 0.6)
    def other(): D.objects["Third"].data = D.objects["Source"].data
    E.act(third)
    if not recorded: unrecorded_third()
    for f in (kill, change, other): E.act(f)
    h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene))
    runtime._goto_history(h, len(h.entries) - 1, True); E.look()
    d = D.objects["Copy"].data
    return [] if (round(getattr(*number(d)), 2), d.users) == (0.6, 1) else [f"number {getattr(*number(d)):.2f}, users {d.users}"]


def moved_on_unrecorded(read): return moved_on(read, False)


def other_and_back(read):
    """The copy itself gets other data and then its own again before it is deleted together with Target: nobody else used it, so it points again when it comes back."""
    copy, mine = D.objects["Copy"], D.objects["Copy"].data
    def kill(): D.batch_remove([D.objects[n] for n in ("Target", "Copy")])
    for f in (lambda: setattr(copy, "data", D.objects["Source"].data), lambda: setattr(copy, "data", mine), kill): E.act(f)
    h, was = runtime.reg().history_for(idmap.uid_of(bpy.context.scene)), steps()
    runtime._goto_history(h, len(h.entries) - 1, True); E.look()
    return ([] if who(read)["Copy"] == "Target" else [f"the copy is back: {who(read)}"]) + ([] if steps() == was else ["the steps are not the same"])


def changed_away(read):
    """The slider is before the copy was made and a script changes the copy's data, which nobody uses: the copy comes back with its own number."""
    def number(d): return (d.dof, "aperture_fstop") if hasattr(d, "dof") else (d, "bevel_depth")
    data, was, top = D.objects["Copy"].data, steps(), runtime.scrub_info(bpy.context)["pos"]
    wanted = getattr(*number(data)), who(read)
    E.goto("global", top - 3); E.look(); setattr(*number(data), 0.7); E.look()
    E.goto("global", top); E.look(); now = getattr(*number(D.objects["Copy"].data)), who(read)
    return ([] if now == wanted else [f"the copy is back: {now}, was {wanted}"]) + ([] if steps() == was else ["the steps are not the same"])


def taken_off(how):
    """The copy is deleted, what it pointed at taken off through another object with the same data, which then gets other data (moved) or
    is in another scene (scene). The scene's own slider, then the other one's, then Global: off where it was off, on where it was on."""
    def walk(read):
        def third(): (D.scenes.new("Other") if how == "scene" else bpy.context.scene).collection.objects.link(D.objects.new("Third", D.objects["Copy"].data))
        def pointer(d): return (d.dof, "focus_object") if hasattr(d, "dof") else (d, "bevel_object")
        def on(): return getattr(*pointer(data)) is not None
        def kill(): D.objects.remove(D.objects["Copy"])
        def off(): setattr(*pointer(D.objects["Third"].data), None)
        def other(): D.objects["Third"].data = D.objects["Source"].data
        data = D.objects["Copy"].data
        for f in (third, kill, off, *((other,) if how == "moved" else ())): E.act(f)
        was, bad = steps(), []
        def look(place, wanted=False):
            E.look()
            if on() != wanted: bad.append(f"{place}: {'on' if on() else 'off'}")
        mine, scene = (runtime.reg().history_for(idmap.uid_of(x)) for x in (D.objects["Third"], bpy.context.scene))
        for k in (-1, 0, -1): runtime._goto_history(scene, len(scene.entries) + k, True); look(f"the scene's slider {k}")
        if how == "moved":
            for k, wanted in ((1, False), (0, True), (1, False), (2, False)): runtime._goto_history(mine, k, True); look(f"the other one's slider at {k}", wanted)
            E.goto("global", 10 ** 6); top = runtime.scrub_info(bpy.context)["pos"]
            for k, wanted in ((1, False), (2, True), (1, False), (0, False)): E.goto("global", top - k); look(f"Global {k} back", wanted)
        return bad + ([] if steps() == was else ["the steps are not the same"])
    walk.__name__ = f"taken_off {how}"
    return walk


def switched_off(read):
    """The copy is back and points again; its recording is switched off and what it points at taken off: the next slider move leaves that."""
    def kill(): D.objects.remove(D.objects["Copy"])
    E.act(kill); h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene)); top = len(h.entries)
    runtime._goto_history(h, top - 1, True); E.look()
    copy, back = D.objects["Copy"], who(read)["Copy"]
    datarec.set_tracked(copy, False)
    if hasattr(copy.data, "dof"): copy.data.dof.focus_object = None
    else: copy.data.bevel_object = None
    E.look(); mine = runtime.reg().history_for(idmap.uid_of(D.objects["Target"]))
    for k in (0, len(mine.entries)): runtime._goto_history(mine, k, True); E.look()
    return [] if (back, who(read)["Copy"]) == ("Target", None) else [f"back: {back}, taken off, after the slider: {who(read)['Copy']}"]


def set_later(read):
    """Depth and bevel object set through another object after the copy was deleted, then that one deleted too: the scene's own slider keeps them."""
    def kill(): D.objects.remove(D.objects["Copy"])
    def deeper(): d = D.objects["Third"].data; d.bevel_depth = 0.6; d.bevel_object = D.objects["Source"]
    def kill_third(): D.objects.remove(D.objects["Third"])
    for f in (third, kill, deeper, kill_third): E.act(f)
    h, bad = runtime.reg().history_for(idmap.uid_of(bpy.context.scene)), []
    top = len(h.entries)
    for k in (*range(top - 1, top - 5, -1), *range(top - 3, top)):       # to before the copy: Source stays
        runtime._goto_history(h, k, True); E.look()
        d = D.objects["Third"].data if "Third" in D.objects else None
        if d and (round(d.bevel_depth, 2), d.bevel_object) != (0.6, D.objects["Source"]): bad.append(f"place {k} of {top}: depth {d.bevel_depth:.2f}, bevel object {d.bevel_object}")
    return bad


def through_third(change, *killed):
    """Another object uses the copy's data; the copy is deleted, the data changed through the other one, then killed deleted at once.
    The scene's own slider brings them back in jumps, whichever comes first: the data stays as the person left it.
    For a number the other one has the highest id: the copy can come back before both others (its old number came with the pointer)."""
    def walk(read):
        def pointer(d): return (d.dof, "focus_object") if hasattr(d, "dof") else (d, "bevel_object")
        def number(d): return (d.dof, "aperture_fstop") if hasattr(d, "dof") else (d, "bevel_depth")
        def look(d): return round(getattr(*number(d)), 2), getattr(getattr(*pointer(d)), "name", None)
        def set_it(): d = D.objects["Third"].data; setattr(*(pointer(d) if change == "off" else number(d)), None if change == "off" else 0.6)
        def kill_copy(): D.objects.remove(D.objects["Copy"])
        def kill(): D.batch_remove([D.objects[n] for n in killed])
        ids = uuid.uuid4
        if change == "number": uuid.uuid4 = lambda: uuid.UUID(int=5000 << 112 | ids().int >> 16)
        E.act(third); uuid.uuid4 = ids
        if change == "number" and idmap.uid_of(D.objects["Third"]) < max(idmap.uid_of(D.objects[n]) for n in ("Copy", "Target")): return ["the ids are not in the order asked for"]
        for f in (kill_copy, set_it): E.act(f)
        wanted, bad = look(D.objects["Third"].data), []
        E.act(kill); h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene)); top = len(h.entries)
        for k in (top - 2, top, 1, top - 2, top - 1, top, 0, top - 2):
            runtime._goto_history(h, k, True); E.look()
            for n in ("Copy", "Third"):
                if n in D.objects and n in bpy.context.scene.objects and (look(D.objects[n].data)[0] != wanted[0] or change == "off" and look(D.objects[n].data)[1]):
                    bad.append(f"place {k} of {top}: {n} {look(D.objects[n].data)}, left at {wanted}")
        return bad
    walk.__name__ = f"through_third {change}"
    return walk


def pointed_elsewhere(read):
    """Third and Fourth use the copy's data; the copy is deleted, Third points it at Source, both get other data. The scene's own
    slider brings them back with the data they were made with, their own last state is of the other data: it isn't written into this one."""
    def pointer(d): return (d.dof, "focus_object") if hasattr(d, "dof") else (d, "bevel_object")
    def fourth(): bpy.context.scene.collection.objects.link(D.objects.new("Fourth", D.objects["Copy"].data))
    def kill(): D.objects.remove(D.objects["Copy"])
    def change(): setattr(*pointer(D.objects["Third"].data), D.objects["Source"])
    def other(n): return lambda: setattr(D.objects[n], "data", D.objects["Source"].data)
    for f in (third, fourth, kill, change, other("Third"), other("Fourth")): E.act(f)
    data = next(d for d in (D.curves if hasattr(D.objects["Source"].data, "bevel_object") else D.cameras) if getattr(*pointer(d)) == D.objects["Source"])
    h, bad = runtime.reg().history_for(idmap.uid_of(bpy.context.scene)), []
    top = len(h.entries)
    for k in (top - 3, top - 1, top - 2, top):
        runtime._goto_history(h, k, True); E.look()
        if (now := getattr(getattr(*pointer(data)), "name", None)) != "Source": bad.append(f"place {k} of {top}: points at {now}, left at Source")
    return bad


def who(read):
    """The names of what Source and Copy point at, or no such object."""
    def one(o):
        try: return getattr(read(o), "name", None)
        except (IndexError, KeyError): return "nothing set"
    return {n: one(D.objects[n]) for n in ("Source", "Copy") if n in D.objects}


LATER = moved_on, moved_on_unrecorded, other_and_back, changed_away, switched_off, through_third("off", "Third"), through_third("number", "Third", "Target"), taken_off("moved"), taken_off("scene"), pointed_elsewhere


def test_a_copy_points_at_what_it_did():
    red = []
    for kind in KINDS:
        for first in (False, True):
            bad = lost(kind, first)
            print(f"{'ROW' if not bad else 'LOST'} {kind}, {'the copy' if first else 'the other'} comes back first:", *bad[:3])
            if bad and kind not in KNOWN: red.append(kind)
    assert not red, sorted({*red})


def test_what_points_comes_back_before_its_target():
    red = []
    for kind, walks in {"bevel object": (together, own, depth_set, depth_set_shared, in_use, in_use_unrecorded, back_alone, set_later, *LATER),
                        "camera's focus": (together, own, *LATER)}.items():
        for walk in walks:
            for first in (False, True):
                bad = lost(kind, first, walk)
                print(f"{'ROW' if not bad else 'LOST'} {kind}, {walk.__name__}, {'the copy' if first else 'the other'} has the lower id:", *bad)
                if bad: red.append((kind, walk.__name__, first))
    assert not red, red


if __name__ == "__main__":
    H.run(test_a_copy_points_at_what_it_did)
    H.run(test_what_points_comes_back_before_its_target)
    H.finish()
