"""Write METADATA.md: everything Hindsight writes into a .blend or next to it, found from the code.

    blender -b --factory-startup --python tools/make_metadata.py

Runs inside Blender. The list of names comes from the code, not from memory: the properties Blender
gains when Hindsight registers (compared with before), the fields of its property groups, and the
names the code writes with (the id property, the Text datablock and its properties, a V1 history
folder and its files, the crash journal, the Movie Mode keyframes). Every name found must have a
description below and every description must belong to a name found, or this script fails.
tests/test_bl_metadata.py checks that a session that uses every feature writes nothing that isn't
listed in METADATA.md.
"""
import os
import sys

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

ID_TYPES = ("Scene", "Object", "Mesh", "Collection", "Material", "WindowManager", "Text", "World",
            "NodeTree", "Image", "Action", "Camera", "Light", "Curve", "Armature")

# name -> (kind, where, written when, removed by). "where": in the .blend, next to the .blend, or
# outside both. Kept short and plain: the user-facing list in the docs is made from this table.
DESCRIBE = {
    "_hindsight_uid": (
        "custom property (text, 16 characters)", "in the .blend, on objects, meshes, the scene, collections "
        "and materials Hindsight records or refers to",
        "when an object's first change is recorded (entering Sculpt or Vertex Paint Mode counts), when "
        "Record everything is switched on, and on data a recorded value refers to (a parent, a collection)",
        "Remove Hindsight data from this file (Advanced panel); deleting the object"),
    "Scene.hindsight": (
        "property group on the scene (Blender 5 keeps it with the scene's system properties, Blender 4 with "
        "its custom properties, as `hindsight`)", "in the .blend",
        "only once one of its settings is changed (Blender doesn't store unchanged defaults)",
        "Remove Hindsight data from this file"),
    "WindowManager.hindsight_step": (
        "slider property (computed, never stored), with one `hindsight_step_<last step>` per number of "
        "steps the slider has had", "nowhere: it reads and sets the history position",
        "never", "nothing to remove"),
    ".hindsight_history": (
        "Text datablock (fake user, empty text)", "in the .blend",
        "when a file that has history is saved", "Remove Hindsight data from this file"),
    ".hindsight_history[sidecar]": (
        "custom property (on/off)", "in the .blend, on the Text above",
        "when a file that has history is saved: on only while the file points at a history folder this "
        "version can't read (missing, or saved by a newer Hindsight), so its history comes back with the folder",
        "Remove Hindsight data from this file"),
    ".hindsight_history[save_id]": (
        "custom property (text: a random id of the save)", "in the .blend, on the Text above",
        "when a file that has history is saved: names the save of the history this file goes with, so crash "
        "recovery never uses steps from another save of the file", "Remove Hindsight data from this file"),
    ".hindsight_history[hindsight_data_bin]": (
        "custom property (bytes: the whole history, and how each recorded object was when saved: a fingerprint "
        "of its mesh and its recorded values, to notice changes made without Hindsight)", "in the .blend, on the "
        "Text above",
        "when a file that has history is saved", "Remove Hindsight data from this file"),
    ".hindsight_history[hindsight_data]": (
        "custom property (text: the same history as base64, written by 1.0.0-beta.2 and earlier)", "in the .blend, "
        "on the Text above",
        "never by this version: read when a file has it, and replaced by hindsight_data_bin at the next save",
        "the next save; Remove Hindsight data from this file"),
    ".hindsight_history[hindsight_data_unreadable]": (
        "custom property (bytes, or text from an earlier version)", "in the .blend, on the Text above",
        "only when an embedded history couldn't be read: it is kept, unchanged, in case it can be recovered",
        "Remove Hindsight data from this file"),
    "<file>_hindsight/": (
        "folder", "next to the .blend",
        "never by this version: 1.0.0-beta.2 and earlier saved the history there; it is read until the "
        "file's next save puts the history in the .blend; a missing folder, or a newer Hindsight's, stays pointed "
        "at after saves (see `.hindsight_history[sidecar]`), and once a missing one is back its histories go on "
        "for the objects the .blend has none for", "Remove Hindsight data (ticked) or "
        "deleting the folder; the .blend opens fine without it"),
    "<file>_hindsight/history.hsr": (
        "file (the history, and how each recorded object was when saved: a fingerprint of its mesh and its "
        "recorded values)", "in the folder above", "never by this version (see the folder)", "as the folder"),
    "<file>_hindsight/index.json": (
        "file (format, version, file name, time saved)", "in the folder above",
        "never by this version (see the folder)",
        "as the folder"),
    "<file>_hindsight/history.hsr.unreadable-<date>": (
        "file (a history file that couldn't be read, set aside)", "in the folder above",
        "only when the folder's history file couldn't be read: it is kept in case it can be recovered",
        "as the folder"),
    "journal/<id>.hsj": (
        "file (crash journal)", "outside: the extension's user data folder (or hindsight_journal in the "
        "system temp folder when that isn't available)",
        "while you record, so steps after the last save can be recovered after a crash",
        "emptied on every save; removed with the extension"),
    "journal/<id>.hsj.lock": (
        "file (a short code for this computer)", "next to the crash journal",
        "while you record, so a second Blender with the same file open leaves the journal alone",
        "stays; removed with the extension"),
    "journal/<id>-kept<n>.hsj": (
        "file (unsaved steps)", "next to the crash journal",
        "when unsaved steps belong to another save of the file than the one opened",
        'stays, also after "Remove Hindsight Data from This File"; removed with the extension'),
    "_hindsight_rig": (
        "custom property (text: camera, key, fill or rim)", "in the .blend, on the camera and the three sun "
        "lamps Hindsight adds for Movie Mode",
        "while Movie Mode is on with Camera or Lighting switched on",
        "switching Movie Mode off; Remove Hindsight data from this file; deleting the object"),
    **{name: (
        "object with its data (" + ("a camera" if role == "camera" else "a sun lamp") + ")",
        "in the .blend, in the scene's root collection",
        "while Movie Mode is on with " + ("Camera" if role == "camera" else "Lighting") + " switched on"
        + ("" if role == "camera" else " and the scene has no light of its own"),
        "switching Movie Mode or that switch off; Remove Hindsight data from this file")
       for role, name in (("camera", "Hindsight Camera"), ("key", "Hindsight Key"), ("fill", "Hindsight Fill"),
                          ("rim", "Hindsight Rim"))},
    "keyframes on hindsight.movie_step": (
        "animation keyframes on the scene", "in the .blend",
        "only when you use Create time lapse in Movie Mode", "deleting the keyframes; Remove Hindsight data"),
}


def found_names() -> dict:
    """name -> where it was found in the code (property registration or a constant)."""
    import hindsight
    before = {t: {p.identifier for p in getattr(bpy.types, t).bl_rna.properties}
              for t in ID_TYPES if hasattr(bpy.types, t)}
    hindsight.register()
    out = {}
    try:
        for t, props in before.items():
            for p in getattr(bpy.types, t).bl_rna.properties:
                if p.identifier not in props:
                    out[f"{t}.{p.identifier}"] = "registered property"
        from hindsight.bl import idmap, movie, persistence, runtime
        from hindsight.core import persist
        assert idmap.UID_PROP == runtime.UID_PROP
        out[idmap.UID_PROP] = "hindsight/bl/idmap.py UID_PROP"
        out[persistence.TEXT_NAME] = "hindsight/bl/persistence.py TEXT_NAME"
        for const in ("SIDECAR_PROP", "DATA_BIN_PROP", "DATA_PROP", "UNREADABLE_PROP", "SAVE_ID_PROP"):
            out[f"{persistence.TEXT_NAME}[{getattr(persistence, const)}]"] = f"persistence.{const}"
        folder = os.path.basename(persist.sidecar_dir("<file>.blend")) + "/"
        out[folder] = "persist.sidecar_dir"
        out[folder + persist.HSR_NAME] = "persist.HSR_NAME"
        out[folder + persist.INDEX_NAME] = "persist.INDEX_NAME"
        out[folder + persist.HSR_NAME + ".unreadable-<date>"] = "persist.set_aside"
        j = persistence.journal_path("x.blend")
        assert os.path.basename(os.path.dirname(j)) in ("journal", "hindsight_journal"), j
        out[f"journal/<id>{os.path.splitext(j)[1]}"] = "persistence.journal_path"
        out[f"journal/<id>{os.path.splitext(j)[1]}.lock"] = "core.journal.hold"
        out["journal/<id>-kept<n>.hsj"] = "persistence._set_aside"
        out[f"keyframes on {movie.DATA_PATH}"] = "movie.DATA_PATH"
        from hindsight.bl import camrig, rigmark
        out[rigmark.RIG_PROP] = "hindsight/bl/rigmark.py RIG_PROP"
        for role in rigmark.ROLES:
            out[camrig.NAMES[role]] = "camrig.NAMES"
    finally:
        hindsight.unregister()
    return out


def table() -> str:
    names = found_names()
    missing = sorted(set(names) - set(DESCRIBE))
    stale = sorted(set(DESCRIBE) - set(names))
    if missing or stale:
        raise SystemExit(f"make_metadata: no description for {missing}; described but not in the code: {stale}")
    rows = ["| Name | Kind | Where | Written | Removed by |", "|---|---|---|---|---|"]
    for name in sorted(DESCRIBE, key=lambda n: (DESCRIBE[n][1].startswith("next") or "folder" in DESCRIBE[n][1],
                                                 n.lower())):
        kind, where, when, removed = DESCRIBE[name]
        rows.append(f"| `{name}` | {kind} | {where} | {when} | {removed} |")
    return "\n".join(rows)


HEADER = """# What Hindsight adds to a file

Generated by `tools/make_metadata.py` from the code (the properties Hindsight registers and the names
it writes with). Do not edit by hand. `tests/test_bl_metadata.py` fails if Hindsight writes anything
into a .blend or next to it that isn't listed here.

- Opening a file with Hindsight doesn't change it. Nothing is written until recording starts on an
  object (entering Sculpt or Vertex Paint Mode on it, or switching on Record everything) or you change
  a Hindsight setting, and nothing reaches the disk until you save.
- While Movie Mode is on, Hindsight keeps a camera and, when the scene has no light of its own, three
  sun lamps in the scene. They are ordinary objects, never recorded, and go again when Movie Mode is
  switched off. Your own camera and light objects are never moved or deleted.
- Saving a file that has no history writes nothing of Hindsight's: no Text, no journal. No save writes
  a history folder next to the .blend; one saved by 1.0.0-beta.2 or earlier is only read.
- A file saved with Hindsight data opens fine without Hindsight: the id properties and the Text stay
  as plain data and do nothing.
- Undo History > Advanced > Remove Hindsight data from this file takes all of it out again (the
  history folder from an earlier version only if you tick it). Geometry and your other settings
  aren't touched.

"""


def main():
    text = HEADER + table() + "\n"
    with open(os.path.join(ROOT, "METADATA.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print("make_metadata: wrote METADATA.md")


if __name__ == "__main__":
    main()
