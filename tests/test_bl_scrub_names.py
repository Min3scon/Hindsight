"""Copy diagnostics holds no name a person gave (#353): objects, materials, bones, scenes, images and the
rest become "object 1", "material 2", the same name the same number in one report. Paths: test_core_scrub."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import contextlib
import io
import re
import time
import unicodedata

import bpy

import tests.harness as H
from hindsight.bl import log, selfcheck

C = bpy.context
# Every telling word that is planted; none may be left in the whole report.
SECRETS = ("Klant", "Müller", "Zoë", "geheim", "Prototype", "Launch", "jan@", "Schlüssel", "Fassade", "Rücken", "Entwurf")


def scene_of_secrets():
    """{kind: names} of a file in which everything has a telling name."""
    H.fresh()
    log._LINES.clear()
    log.forget()
    d = bpy.data
    objects = ["Klant Müller", "Klant Müller Prototype X", "geheim (v2).final", "jan@klant-mueller.nl",
               "D:\\Klant\\geheim map", "textures/Klant map", 'Zoë\'s "Prototype"']  # precheck: allow (made-up names)
    for n in objects:
        ob = d.objects.new(n, None)
        C.scene.collection.objects.link(ob)
    mesh = d.meshes.new("Klant Fassade")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    body = d.objects.new("Entwurf 7", mesh)
    C.scene.collection.objects.link(body)
    body.vertex_groups.new(name="Rücken links")
    body.modifiers.new("Prototype Hülle", "SUBSURF")
    body.shape_key_add(name="Basis")
    body.shape_key_add(name="geheim offen")
    mesh.uv_layers.new(name="Klant UV")
    mat = d.materials.new("Launch Rot 2027")
    mat.use_nodes = True
    mat.node_tree.nodes.new("ShaderNodeRGB").name = "Klant Farbe"
    d.node_groups.new("geheim Knoten", "ShaderNodeTree")
    d.images.new("klant_logo.final", 4, 4).name = "Klant Logo"
    d.images.new("x", 4, 4).name = "geheim bild.kra"
    d.scenes.new("Launch Szene")
    d.collections.new("Klant Sammlung")
    d.actions.new("Prototype Lauf")
    arm = d.armatures.new("Klant Rig")
    rig = d.objects.new("Zoë Rig", arm)
    C.scene.collection.objects.link(rig)
    C.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for n in ("Schlüsselbein L", "Rücken"):
        b = arm.edit_bones.new(n)
        b.tail = (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")
    return {"object": [*objects, "Entwurf 7", "Zoë Rig"], "material": ["Launch Rot 2027"], "bone": ["Schlüsselbein L", "Rücken"],
            "scene": ["Launch Szene"], "image": ["Klant Logo", "geheim bild.kra"],
            "other": ["Klant Fassade", "Rücken links", "Prototype Hülle", "geheim offen", "Klant UV", "Klant Farbe",
                      "geheim Knoten", "Klant Sammlung", "Prototype Lauf", "Klant Rig"]}


def assert_no_secret(text):
    flat = unicodedata.normalize("NFC", text).lower()
    left = [(s, [ln for ln in flat.splitlines() if s.lower() in ln][:3]) for s in SECRETS if s.lower() in flat]
    assert not left, left


def report(want=()):
    text = selfcheck.diagnostics_text()
    assert_no_secret(text)
    missing = [w for w in want if not re.search(w, text)]
    assert not missing, (missing, text[-700:])
    return text


def test_no_name_in_the_file_reaches_the_report():
    names = scene_of_secrets()
    for kind, group in names.items():
        for i, n in enumerate(group):
            log.error(f"could not restore {n}: step 12 of 40")
            log.error_once(("names", kind, i), f"could not give {n!r} its own history: {n}", ValueError(f"bad value in {n}"))
            text = report([rf"could not restore {'' if kind == 'other' else kind}[a-z ]* ?\d+: step 12 of 40", "ValueError: bad value in"])
            assert f"Blender {bpy.app.version_string}" in text and "  objects with history: " in text, text
            log._LINES.clear()
            log.forget()


def test_the_same_name_has_the_same_number():
    scene_of_secrets()
    log.warn("Klant Müller was made after this point but can't be taken away")
    log.warn("Klant Müller Prototype X can't be brought back")
    log.warn("could not record Klant Müller: Launch Rot 2027 and Klant Müller Prototype X")
    report([r"object 1 was made after this point but can't be taken away", r"object 2 can't be brought back",
            r"could not record object 1: material 1 and object 2"])


def test_a_name_that_is_gone_by_then_is_still_hidden():
    """Deleted, renamed, another file: the line was logged before that."""
    scene_of_secrets()
    log.warn("could not record Klant Müller: busy")
    log.warn("could not record Entwurf 7: busy")
    bpy.data.objects.remove(bpy.data.objects["Klant Müller"])
    bpy.data.objects["Entwurf 7"].name = "Other"
    report(["could not record object 1: busy", "could not record object 2: busy"])
    bpy.ops.wm.read_homefile(use_empty=True)
    report(["could not record object 1: busy", "could not record object 2: busy"])


def test_what_was_deleted_before_it_failed_is_hidden():
    """The add-on's own lines about things only its history still knows, and Blender's words for a missing name."""
    from hindsight.bl.adapters import objects
    scene_of_secrets()
    objects._recreate_object(C.scene, "987654", {"name": "Klant alt", "type": "MESH"}, None)
    gone = "Klant weg"
    for i, look in enumerate((lambda: bpy.data.objects[gone], lambda: {}[gone],
                              lambda: C.scene.path_resolve(f'["{gone}"]'))):
        try:
            look()
        except Exception as e:
            log.error_once(("gone", i), f"could not restore a driver: {e}", e)
    log.error("Error: Object 'Zoë's geheim' can't be selected because it is not in View Layer 'Klant'!")
    log.error('could not restore modifiers["Prototype Hülle weg"].levels: read-only')
    report(["object 1 can't be brought back: its data is gone", r'key "<name>" not found', "read-only",
            r"can't be selected because it is not in View Layer"])


def test_the_error_and_the_console_stay_as_they_are():
    scene_of_secrets()
    for n in ("line", "in", "12", "Object"):        # names that are also words of every report
        bpy.data.objects.new(n, None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            bpy.data.objects["Klant Müller"].vertices
        except Exception as e:
            log.error_once("stays", f"could not restore the shape of Klant Müller: {e}", e)
    assert "could not restore the shape of Klant Müller: " in out.getvalue(), out.getvalue()
    text = report([r"could not restore the shape of object \d+: 'Object' object has no attribute 'vertices'",
                   r"AttributeError: 'Object' object has no attribute 'vertices'", r'  File .*, line \d+, in test_the_error'])
    assert re.search(r"[\d:]{8} ERROR could", text), text


def test_a_big_file_does_not_make_a_log_line_slow():
    H.fresh()
    for i in range(5000):
        bpy.data.objects.new(f"Klant {i}", bpy.data.meshes.new(f"Klant Fassade {i}"))
    t = time.perf_counter()
    log.warn("could not record Klant 4999: busy")
    took = time.perf_counter() - t
    print(f"one log line with 5000 objects in the file: {took * 1000:.0f} ms")
    assert took < 1.0, took
    report([r"could not record object \d+: busy"])


for fn in (test_no_name_in_the_file_reaches_the_report, test_the_same_name_has_the_same_number,
           test_a_name_that_is_gone_by_then_is_still_hidden, test_what_was_deleted_before_it_failed_is_hidden,
           test_the_error_and_the_console_stay_as_they_are, test_a_big_file_does_not_make_a_log_line_slow):
    H.run(fn)
H.finish()
