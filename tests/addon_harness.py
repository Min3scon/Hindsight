"""#15: Record everything with real add-ons. Each add-on is switched on beside Hindsight, with Record
everything on; its common operators run headless (tests/addons/scenarios.py, by module name) and then
every setting it keeps on a datablock is changed, one step each (the sweep). Checked, per add-on:

  record         every operation that changed something is a step (no lost steps)
  scrub          every position of the global timeline puts back exactly the state after that step
  reload         the same after a save and reopen
  addon missing  reopened with the add-on switched off: no step, no error, every position can be
                 reached, and a save then a reopen with it on again still has its data and history
  addon state    the add-on is still on and its preferences are as they were

plus: no Hindsight feature switched itself off (guard), and no crash (the driver sees the process die).

Driver (any Python; one Blender process per add-on and Blender):
    python tests/addon_harness.py                        # bundled add-ons, every Blender 4.2+ found here
    python tests/addon_harness.py --addons-dir DIR       # every add-on in DIR (.zip, folder or .py) instead
    python tests/addon_harness.py --blender EXE ...      # these only: a blender.exe, or a Python with bpy
    python tests/addon_harness.py --only rigify,cycles --max-props 0 --out results.jsonl
Inside one Blender (what the driver runs):
    blender -b --factory-startup --python tests/addon_harness.py -- --addon MODULE [--import-from FOLDER]

Add-ons in DIR are third-party code: run only ones the owner approved. Nothing is installed: each is
unpacked into a scratch folder and imported from there.
"""
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SESSION_ONLY = {"WindowManager", "Screen", "WorkSpace"}       # not saved in the .blend: no history
POSE_SKIP = None          # set with bpy: the oracle's skips plus a pose bone's evaluated matrices
PHASES = ("record", "scrub", "reload", "addon missing", "addon state")
# #245: reads that are not document state, each an exact (collection, property) of the add-on state, with why
NOT_STATE = {
    ("objects", "select"): "mmd_tools' Object.select is a SKIP_SAVE get/set proxy of select_get(): view-layer "
                           "selection, which the recorder does not record by design (datarec.py) and the oracle skips",
    ("scenes", "muv_align_uv_cursor_cursor_loc"): "Magic UV's getter reads the UV Editor's 2D cursor (op/align_uv_cursor.py) "
                                                  "and raises with no Image Editor open: a value of the editor, not the file",
}
# #245: a family of get/set proxies, (collection, property-name prefix) -> why
NOT_STATE_PREFIX = {
    ("scenes", "mpfb_macropanel_"): "mpfb's macro sliders read and write the active object's human settings "
                                    "(ui/model/_macrosubpanel.py); those settings are compared on the object itself",
}
# #245: compared by the index stored in the datablock, not by its read: a dynamic enum whose items come from
# the active object (selection, again), so the read changes with what is active while the stored value does not
STORED_ONLY = {("scenes", "MPFB_MC_available_groups"), ("scenes", "MPFB_MW_vertex_group")}
# #15 sweep: one setting inside an add-on's Object property group, (group, property) -> why; dropped from the object's
# RNA dump and from __addon__, the group's other settings stay compared
GROUP_NOT_STATE = {
    ("mmd_root", "active_mesh_index"): "mmd_tools' getter returns the active object's scene index and writes it back "
                                       "on read (properties/root.py): selection, which the recorder does not record",
    ("sun_pos_properties", "coordinates"): "Sun Position's text getter formats latitude and longitude, or returns the "
                                           "parse error of the last text set (sun_calc.py): a read, not file state",
}


def _not_state(coll, ident):
    return (coll, ident) in NOT_STATE or any(c == coll and ident.startswith(p) for c, p in NOT_STATE_PREFIX)


def _drop_group_not_state(group, value):
    """value: an Object property group's dump; the GROUP_NOT_STATE settings of `group` taken out (a copy)."""
    if not isinstance(value, dict):
        return value
    return {k: v for k, v in value.items() if (group, k) not in GROUP_NOT_STATE}
# #245: add-on preferences the add-on itself rewrites, (module's last part, property) -> why
PREFS_NOT_COMPARED = {
    ("vrm", "addon_version"): "vrm's own load_post migration (editor/migration.py) writes its version here on "
                              "every file load: its bookkeeping, not ours and not in the .blend",
}


EXT_PREFIX = "bl_ext.user_default."      # where Blender puts an extension installed into the user repository


def find_addons(folder):
    """(module, folder to import it from) for every add-on in `folder`: a package (__init__.py or
    blender_manifest.toml), a single .py, or a .zip of either (unpacked into its own scratch folder)."""
    out = []
    for name in sorted(os.listdir(folder)):
        p = os.path.join(folder, name)
        if name.endswith(".zip"):
            with zipfile.ZipFile(p) as z:
                names = z.namelist()
                if "blender_manifest.toml" in names:             # an extension: installed by Blender's own API in the run
                    mod = tomllib.loads(z.read("blender_manifest.toml").decode())["id"]
                    out.append((EXT_PREFIX + mod, "zip:" + os.path.abspath(p)))
                    continue
                dest = tempfile.mkdtemp(prefix="hs_addon_zip_")
                mod = names[0].split("/")[0]
                z.extractall(dest)
            if os.path.exists(os.path.join(dest, mod, "__init__.py")):
                out.append((mod, dest))
        elif os.path.isdir(p) and any(os.path.exists(os.path.join(p, f)) for f in ("__init__.py", "blender_manifest.toml")):
            out.append((name, folder))
        elif name.endswith(".py") and not name.startswith("_"):
            out.append((name[:-3], folder))
    return out


# ----------------------------------------------------------------------------- inside Blender
def _bpy_side():
    """Imports that need bpy, done once on first use (the driver half of this file runs without it)."""
    global bpy, addon_utils, H, L, O, SC, datarec, guard, persistence, prefs, runtime, C
    import bpy
    import addon_utils
    import tests.harness as H
    from tests import oracle as O, t1_gate_lib as L
    from tests.addons import scenarios as SC
    from hindsight.bl import datarec, guard, persistence, prefs, runtime
    C = bpy.context
    global POSE_SKIP
    POSE_SKIP = O.SKIP_PROPS | {"matrix", "matrix_basis", "matrix_channel"}


def _id_types():
    return [n for n in dir(bpy.types)
            if isinstance(getattr(bpy.types, n, None), type) and issubclass(getattr(bpy.types, n), bpy.types.ID)]


def _props():
    return {n: {p.identifier for p in getattr(bpy.types, n).bl_rna.properties} for n in _id_types()}


def _collections():
    """bpy.data collection name for each ID type name (Object -> objects, Light -> lights)."""
    return {p.fixed_type.identifier: p.identifier for p in bpy.data.bl_rna.properties
            if p.type == "COLLECTION" and p.fixed_type is not None and p.fixed_type.identifier != "ID"}   # not 5.3's all_ids


def _in_use():
    """Datablocks the scene uses, directly or not: not ones kept aside in case they come back (the
    armature of a rig that was taken away, the widgets collection of a rig not made yet)."""
    uses = {}
    for idb, users in bpy.data.user_map().items():
        for u in users:
            uses.setdefault(u, []).append(idb)
    seen, todo = set(), [C.scene]
    while todo:
        x = todo.pop()
        if x not in seen:
            seen.add(x)
            todo += uses.get(x, ())
    return seen


def _owned(new):
    """The add-on's properties on the datablocks in use now: [(collection, name, prop id)]."""
    colls, out, used = _collections(), set(), _in_use()
    for tname, idents in new.items():
        if tname in SESSION_ONLY:
            continue
        cls = getattr(bpy.types, tname)
        for coll in set(colls.values()):
            for idb in getattr(bpy.data, coll, ()):
                if isinstance(idb, cls) and type(idb).__name__ not in SESSION_ONLY and idb in used:
                    out.update((coll, idb.name, i) for i in idents)
    return sorted(out)


def _read(value):
    if hasattr(value, "bl_rna") and not isinstance(value, bpy.types.ID):
        return O.rna_dump(value, depth=3)
    return O._norm(value)


def _stored(idb, ident):
    """The value a Python-defined property keeps in the datablock (an enum's index), without its get/items."""
    get = getattr(idb, "bl_system_properties_get", None)        # 5.0+: kept apart from custom properties
    store = get() if get is not None else idb
    return None if store is None else O._norm(store.get(ident))


def _prefs(module, apref):
    out = O.rna_dump(apref, 2) if apref is not None else None
    for (mod, ident) in PREFS_NOT_COMPARED:
        if out is not None and module.rsplit(".", 1)[-1] == mod:
            out.pop(ident, None)
    return out


def _addon_state(owned, registered):
    """registered: the add-on's property names. Blender 4 keeps their values in the datablock's custom
    properties too: they are read through RNA (as the add-on sees them), and so is Hindsight's own group."""
    skip = set(registered) | {"hindsight"}
    out = {}
    for coll, name, ident in owned:
        if _not_state(coll, ident):
            continue
        idb = getattr(bpy.data, coll).get(name)
        value = None if idb is None else (_stored(idb, ident) if (coll, ident) in STORED_ONLY
                                          else _read(getattr(idb, ident, None)))
        value = _drop_group_not_state(ident, value)
        out[f"{coll}[{name}].{ident}"] = None if idb is None else {"value": value,
                                                                    "custom": {k: v for k, v in O.id_props(idb).items() if k not in skip}}
    for ob in C.scene.objects:          # armatures an add-on makes or edits (rigify, poses, imports)
        if ob.type == "ARMATURE":
            out[f"bones[{ob.name}]"] = tuple(
                (b.name, b.parent.name if b.parent else None, tuple(round(x, 4) for x in b.head_local),
                 tuple(round(x, 4) for x in b.tail_local)) for b in ob.data.bones)
            # the evaluated matrix (constraints, drivers) to 6 places, as Hindsight compares bones
            # with what depth 0 leaves out: the custom shape transform (a pose bone) and the constraint stack
            out[f"pose[{ob.name}]"] = {pb.name: {"rna": O.rna_dump(pb, depth=0, skip=POSE_SKIP), "custom": O.id_props(pb),
                                                 "matrix": tuple(round(x, 6) + 0.0 for r in pb.matrix for x in r),
                                                 "shape transform": getattr(pb.custom_shape_transform, "name", None),
                                                 "constraints": tuple((c.type, c.name, tuple(sorted(O.rna_dump(c, depth=1).items())))
                                                                      for c in pb.constraints)}
                                     for pb in ob.pose.bones}
    return out


def _leaves(owner, label, depth=2, chain=()):
    """Settable values under an add-on's property group (or the plain property itself): (attribute chain
    from `owner` to the value's owner, property id, property, label)."""
    for p in owner.bl_rna.properties:
        ident = p.identifier
        if ident in ("rna_type", "name") or ident.startswith("bl_"):
            continue
        try:
            v = getattr(owner, ident)
        except Exception:
            continue
        if p.type == "POINTER" and v is not None and not isinstance(v, bpy.types.ID):
            if depth:
                yield from _leaves(v, f"{label}.{ident}", depth - 1, chain + (ident,))
        elif p.type in ("BOOLEAN", "INT", "FLOAT", "ENUM", "STRING") and not p.is_readonly:
            yield chain, ident, p, f"{label}.{ident}"


def _changed(p, v):
    """Another valid value for property p (now v), or None."""
    if p.type == "BOOLEAN":
        return [not x for x in v] if p.array_length else not v
    if p.type in ("INT", "FLOAT"):
        d = 1 if p.type == "INT" else 0.25

        def bump(x):
            y = x + d if x + d <= p.hard_max else x - d
            return y if p.hard_min <= y <= p.hard_max else None
        if p.array_length:
            try:
                out = [bump(x) for x in v]
            except TypeError:           # a matrix
                return None
            return None if None in out else out
        return bump(v)
    if p.type == "ENUM":
        items = [i.identifier for i in p.enum_items]
        if p.is_enum_flag:
            return set(v) ^ {items[0]} if items else None
        other = [i for i in items if i != v]
        return other[0] if other else None
    if p.type == "STRING":
        return v + "_hs"
    return None


def _sweep_ops(owned, max_props, notes):
    found = []
    for coll, name, ident in owned:
        idb = getattr(bpy.data, coll)[name]
        v = getattr(idb, ident, None)
        if hasattr(v, "bl_rna") and not isinstance(v, bpy.types.ID):
            found += [(coll, name, (ident,) + chain, *rest) for chain, *rest in _leaves(v, f"{coll}[{name}].{ident}")]
        else:
            p = idb.bl_rna.properties.get(ident)
            if p is not None and p.type in ("BOOLEAN", "INT", "FLOAT", "ENUM", "STRING") and not p.is_readonly:
                found.append((coll, name, (), ident, p, f"{coll}[{name}].{ident}"))
    if max_props and len(found) > max_props:
        notes.append(f"sweep: {max_props} of {len(found)} settings, evenly spread")
        found = [found[i * len(found) // max_props] for i in range(max_props)]

    def op(coll, name, chain, ident, p, label):
        def run():
            # #boolcrash: found again by name now, never a reference kept from before the operators ran: one into
            # a datablock an operator deleted since (Bool Tool's cutter) is freed memory, and reading it segfaults
            idb = getattr(bpy.data, coll).get(name)
            if idb is None:
                notes.append(f"sweep: {label}: its datablock is gone")
                return "skip"
            owner = idb
            for a in chain:
                owner = getattr(owner, a)
            new = _changed(p, getattr(owner, ident))
            if new is None:
                return "skip"
            setattr(owner, ident, new)
        return "set " + label, run
    return [op(*f) for f in found]


class _Op:
    """An operation for t1_gate_lib.Run: an add-on operator failing headless is the add-on's (noted), not ours."""

    def __init__(self, label, fn, notes):
        self.label, self.fn, self.notes, self.steps, self.edit, self.unset_corners = label, fn, notes, (), False, False
        self.ok = True

    def run(self):
        try:
            if self.fn() == "skip":
                self.ok = False
        except Exception as e:
            self.ok = False
            lines = [x.strip() for x in str(e).splitlines() if x.strip()]
            why = next((x for x in reversed(lines) if "Error" in x), lines[-1] if lines else "")   # not "Location: ..."
            self.notes.append(f"op failed: {self.label}: {type(e).__name__}: {why[:160]}")


def _walk(r, problems, phase, compare=True):
    sp = C.scene.hindsight
    sp.use_global = True
    try:
        n = len(r.states)
        for i in list(range(n - 1, -1, -1)) + list(range(n)):
            L.goto_after(r.seqs[i])
            if compare:
                got = L.snap()
                if got != r.states[i]:
                    what = r.ops[i - 1].label if i else "the start"
                    problems.append(f"{phase}: after {what!r}: {O.diff(r.states[i], got)[:3]}")
                    return
    except Exception as e:
        problems.append(f"{phase}: {type(e).__name__}: {e}")
    finally:
        try:
            L.goto_after(r.seqs[-1])
        finally:
            sp.use_global = False


def _guard(problems, phase):
    bad = guard.failed()
    if bad:
        problems.append(f"{phase}: Hindsight switched off {bad}")
        guard.reset()


def _reopen(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"


def run_addon(module, folder=None, ops=None, max_props=40, sweep=True):
    """Every check of the module docstring for one add-on; the result as a dict (status pass, fail or
    cannot load; problems are Hindsight's, notes are about the add-on or the run)."""
    _bpy_side()
    res = {"addon": module, "blender": bpy.app.version_string, "status": "pass", "problems": [], "notes": [],
           "phases": [], "ops": 0, "steps": 0, "swept": 0}
    problems, notes = res["problems"], res["notes"]
    zipped = bool(folder) and folder.startswith("zip:")
    if folder and not zipped and folder not in sys.path:
        sys.path.insert(0, folder)
    tmp = tempfile.mkdtemp(prefix="hs_addon_run_")
    newp = {}           # type name -> property ids the add-on registered on it
    real_snap = L.snap

    def setup():
        L.fresh_scene()
        mat = bpy.data.materials.new("HS Mat")
        bpy.data.objects["A"].data.materials.append(mat)
        C.scene.world = bpy.data.worlds.new("HS World")
        for name, data in (("HS Cam", bpy.data.cameras.new("HS Cam")),
                           ("HS Light", bpy.data.lights.new("HS Light", "AREA"))):
            C.scene.collection.objects.link(bpy.data.objects.new(name, data))
        if module in C.preferences.addons:          # on by default (cycles): off first, to see what it adds
            addon_utils.disable(module, default_set=True)
        if zipped:                                   # Blender's own install API, into the user repository
            r = bpy.ops.extensions.package_install_files(filepath=folder[4:], repo="user_default",
                                                         enable_on_install=False, overwrite=True)
            if r != {"FINISHED"}:
                raise RuntimeError(f"cannot load: install API gave {r}")
        before = _props()
        err = []
        addon_utils.enable(module, default_set=True, handle_error=lambda e: err.append(e))
        if err or module not in C.preferences.addons:
            raise RuntimeError(f"cannot load: {err[0] if err else 'not enabled'}")
        after = _props()
        new = {t: sorted(after[t] - before[t]) for t in after if after[t] - before.get(t, set())}
        session = sorted(f"{t}.{i}" for t in new if t in SESSION_ONLY for i in new[t])
        if session:
            notes.append(f"session-only (not in the .blend): {', '.join(session)[:200]}")
        newp.update(new)

    def snap():
        out = real_snap()
        registered = {i for v in newp.values() for i in v}
        for ob in C.scene.objects:
            st = out.get(ob.name)
            if not isinstance(st, dict):
                continue
            if C.view_layer.objects.get(ob.name) is None:
                for k in ("matrix_world", "matrix_local"):   # not evaluated (an excluded collection, like Rigify's
                    st["rna"].pop(k, None)                   # widgets): what was last evaluated, not data
            # Blender 4 keeps the add-on's groups in custom properties too, in an order a step back may change:
            # they are read by name, through RNA, in __addon__
            st["custom"] = {k: v for k, v in st.get("custom", {}).items() if k not in registered}
            for grp in {g for g, _ in GROUP_NOT_STATE} & set(st.get("rna", {})):
                st["rna"][grp] = _drop_group_not_state(grp, st["rna"][grp])
            for m in st.get("modifiers", {}).values():
                if isinstance(m, dict) and m.get("type") == "NODES":
                    m.pop("node_warnings", None)   # #245: read-only output of the last evaluation, not saved data
        out["__addon__"] = _addon_state(_owned(newp), registered)
        return out
    L.snap = snap
    try:
        try:
            r = L.Run([], setup=setup)
        except RuntimeError as e:
            res.update(status="cannot load")
            notes.append(str(e)[:300])
            return res
        apref = C.preferences.addons[module].preferences
        prefs_before = _prefs(module, apref)
        todo = list(ops) if ops is not None else SC.SCENARIOS.get(module, lambda t: [])(tmp)
        n_scen = len(todo)
        if sweep:
            todo += _sweep_ops(_owned(newp), max_props, notes)
        # record
        for i, (label, fn) in enumerate(todo):
            op = _Op(label, fn, notes)
            r.add(op)
            res["ops"] += 1
            res["swept"] += i >= n_scen and op.ok
            changed, stepped = r.states[-1] != r.states[-2], r.seqs[-1] != r.seqs[-2]
            if changed and not stepped:
                problems.append(f"record: lost step: {label!r} changed {O.diff(r.states[-2], r.states[-1])[:2]}")
            elif stepped and not changed:
                notes.append(f"step with no change the harness reads: {label!r}")
        res["steps"] = len([1 for a, b in zip(r.seqs, r.seqs[1:]) if b != a])
        _guard(problems, "record")
        res["phases"].append("record")
        _walk(r, problems, "scrub")
        _guard(problems, "scrub")
        res["phases"].append("scrub")
        # reload
        path = os.path.join(tmp, "f.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        _reopen(path)
        _walk(r, problems, "reload")
        _guard(problems, "reload")
        res["phases"].append("reload")
        # addon missing
        addon_utils.disable(module, default_set=True)
        try:
            _reopen(path)
            seq = L.max_seq()
            L.tick_like("reopened without the add-on")
            if L.max_seq() != seq:
                problems.append("addon missing: reopening without the add-on made a step")
            _walk(r, problems, "addon missing", compare=False)
            path2 = os.path.join(tmp, "without.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path2)
        finally:
            addon_utils.enable(module, default_set=True)
        _reopen(path2)
        _walk(r, problems, "addon missing, saved then reopened with it")
        _guard(problems, "addon missing")
        res["phases"].append("addon missing")
        # addon state
        if module not in C.preferences.addons:
            problems.append("addon state: the add-on is off")
        else:
            apref = C.preferences.addons[module].preferences
            now = _prefs(module, apref)
            if now != prefs_before:
                problems.append(f"addon state: preferences changed {O.diff(prefs_before, now)[:3]}")
        res["phases"].append("addon state")
    except Exception as e:
        import traceback
        problems.append(f"harness stopped: {type(e).__name__}: {e} | {traceback.format_exc().splitlines()[-3][:200]}")
    finally:
        L.snap = real_snap
        if module in C.preferences.addons:
            addon_utils.disable(module, default_set=True)
        if folder and folder in sys.path:
            sys.path.remove(folder)
        if zipped:
            try:
                repo = next(i for i, r in enumerate(C.preferences.extensions.repos) if r.module == "user_default")
                bpy.ops.extensions.package_uninstall(repo_index=repo, pkg_id=module[len(EXT_PREFIX):])
            except Exception as e:
                notes.append(f"uninstall: {e}")
    if problems:
        res["status"] = "fail"
    return res


def _inner(argv):
    import argparse
    for p in os.environ.get("PYTHONPATH", "").split(os.pathsep):   # real Blender ignores PYTHONPATH (the engine)
        if p and p not in sys.path:
            sys.path.insert(0, p)
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    ap = argparse.ArgumentParser()
    ap.add_argument("--addon", required=True)
    ap.add_argument("--import-from")
    ap.add_argument("--max-props", type=int, default=40)
    ap.add_argument("--no-sweep", action="store_true")
    a = ap.parse_args(argv)
    res = run_addon(a.addon, a.import_from, max_props=a.max_props, sweep=not a.no_sweep)
    print("RESULT " + json.dumps(res), flush=True)
    H.finish()


# ----------------------------------------------------------------------------- driver
def _bundled(exe, env, module_mode):
    """Module names of the add-ons that ship in this Blender (scripts/addons_core)."""
    code = ("import bpy, addon_utils;print('MODS', ','.join(sorted(m.__name__ for m in addon_utils.modules() "
            "if 'addons_core' in m.__file__)))")
    cmd = [exe, "-c", code] if module_mode else [exe, "-b", "--factory-startup", "--python-expr", code]
    out = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600, encoding="utf-8", errors="replace").stdout
    line = next((x for x in out.splitlines() if x.startswith("MODS ")), "MODS ")
    return [m for m in line[5:].split(",") if m]


def _version(exe, env, module_mode):
    code = "import bpy;print('VER', bpy.app.version_string)"
    cmd = [exe, "-c", code] if module_mode else [exe, "-b", "--factory-startup", "--python-expr", code]
    out = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600, encoding="utf-8", errors="replace").stdout
    return next((x[4:].split()[0] for x in out.splitlines() if x.startswith("VER ")), "?")


def table(rows):
    """Markdown: one line per add-on, one column per Blender."""
    vers = sorted({r["blender"] for r in rows}, key=lambda v: [int(x) for x in v.split(".")[:2] if x.isdigit()])
    cell = {(r["addon"], r["blender"]): r for r in rows}
    out = ["| Add-on | " + " | ".join(vers) + " |", "|---|" + "---|" * len(vers)]
    for a in sorted({r["addon"] for r in rows}):
        out.append(f"| `{a}` | " + " | ".join(
            (lambda r: "-" if r is None else f"{r['status']} ({r['ops']} ops, {r['steps']} steps)")(cell.get((a, v)))
            for v in vers) + " |")
    return "\n".join(out)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blender", action="append", default=[], help="blender.exe, or a Python with bpy (repeatable)")
    ap.add_argument("--addons-dir", help="folder of add-ons to test instead of the bundled ones")
    ap.add_argument("--only", default="", help="comma-separated module names")
    ap.add_argument("--max-props", type=int, default=40, help="settings swept per add-on (0: all)")
    ap.add_argument("--out", default=os.path.join(ROOT, ".tmp", "addon_results.jsonl"))
    ap.add_argument("--no-sweep", action="store_true", help="operators only (no settings sweep)")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds per add-on")
    a = ap.parse_args(argv)
    sys.path.insert(0, HERE)
    from run_tests import _sandbox_env
    targets = a.blender
    if not targets:
        sys.path.insert(0, os.path.join(ROOT, "tests_ui"))
        import hs_ui
        targets = [str(exe) for _, exe in hs_ui.select(hs_ui.find_blenders(), "all")]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    found = dict(find_addons(a.addons_dir)) if a.addons_dir else None     # unpacked once
    rows = []
    for exe in targets:
        module_mode = os.path.basename(exe).lower().startswith("python")
        env = _sandbox_env("addons-" + os.path.basename(os.path.dirname(os.path.dirname(exe)) if module_mode else os.path.dirname(exe)))
        ver = _version(exe, env, module_mode)
        mods = list(found) if found is not None else _bundled(exe, env, module_mode)
        if a.only:
            mods = [m for m in mods if m in a.only.split(",")]
        for mod in mods:
            args = ["--addon", mod, "--max-props", str(a.max_props)] + (["--no-sweep"] if a.no_sweep else []) + (["--import-from", found[mod]] if found else [])
            cmd = ([exe, __file__] if module_mode else
                   [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", __file__, "--"]) + args
            try:
                p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=a.timeout,
                                   encoding="utf-8", errors="replace")
                out, rc = p.stdout + p.stderr, p.returncode
            except subprocess.TimeoutExpired as e:
                out, rc = (e.stdout or "") if isinstance(e.stdout, str) else "", "timeout"
            line = next((x for x in out.splitlines() if x.startswith("RESULT ")), None)
            if line:
                res = json.loads(line[7:])
            else:   # died before reporting: a crash (or a hang)
                res = {"addon": mod, "blender": ver, "status": "crash" if rc != "timeout" else "timeout",
                       "problems": [f"rc={rc}: " + " | ".join(out.strip().splitlines()[-4:])[:400]], "notes": [],
                       "phases": [], "ops": 0, "steps": 0, "swept": 0}
            res["blender"] = ver
            rows.append(res)
            with open(a.out, "a", encoding="utf-8") as f:
                f.write(json.dumps(res) + "\n")
            print(f"{res['status']:12s} {ver:8s} {mod:24s} ops={res['ops']} steps={res['steps']} "
                  f"problems={len(res['problems'])} notes={len(res['notes'])}", flush=True)
    print(table(rows))
    sys.exit(1 if any(r["status"] in ("fail", "crash", "timeout") for r in rows) else 0)


if __name__ == "__main__":
    if "--addon" in sys.argv:
        _inner(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
    else:
        main(sys.argv[1:])
