"""Data adapters: the shared helpers, the generic RNA adapter and the property-struct readers (see ADAPTERS.md)."""
from __future__ import annotations

import bpy
import contextlib
import math
import struct
from ...core.types import MISSING
from .. import idmap, log
from .keys import ANIMATED


# ID type (bl_rna identifier) -> ((path, kind, category), ...). kind: "value" or "ref" (ID pointer).
# category: the data kind the user can switch off in the Advanced panel (KINDS). Rows are written in
# this order: parenting first, modes before the values they convert.
ALLOWLIST: dict = {
    "Object": (
        ("data", "ref", "objects"),           # which mesh (or other data) it uses (D44: Make Single User)
        ("parent", "ref", "parenting"), ("parent_type", "value", "parenting"),
        ("parent_bone", "value", "parenting"), ("parent_vertices", "value", "parenting"),
        ("matrix_parent_inverse", "value", "parenting"),
        ("location", "value", "transforms"), ("rotation_mode", "value", "transforms"),
        ("rotation_euler", "value", "transforms"), ("rotation_quaternion", "value", "transforms"),
        ("rotation_axis_angle", "value", "transforms"), ("scale", "value", "transforms"),
        ("delta_location", "value", "transforms"), ("delta_rotation_euler", "value", "transforms"),
        ("delta_rotation_quaternion", "value", "transforms"), ("delta_scale", "value", "transforms"),
        ("hide_viewport", "value", "visibility"), ("hide_render", "value", "visibility"),
        ("hide_select", "value", "visibility"),
        ("name", "value", "names"),
    ),
}

# Data kinds the user can switch off (Undo History > Advanced). id -> label
KINDS = {
    "transforms": "Transforms",
    "parenting": "Parenting",
    "visibility": "Visibility",
    "names": "Names",
    "collections": "Collections",
    "constraints": "Constraints",
    "edit_steps": "Edit Mode step by step",
    "objects": "Adding and deleting objects",
    "scene_collections": "Making and deleting collections",
}


# Writing these paths makes Blender change others as a side effect (setting rotation_mode converts
# the rotation), so after writing one, its dependents are written again from the recorded state.
DEPENDENTS: dict = {
    "rotation_mode": ("rotation_euler", "rotation_quaternion", "rotation_axis_angle"),
    # D38: setting the parent or the parent bone resets the parent inverse to identity in Blender
    # (ED_object_parent), so the recorded inverse is written again after it
    "parent": ("matrix_parent_inverse",),
    "parent_bone": ("matrix_parent_inverse",),
}


def _fcurves(action, slot) -> list:
    if action is None:
        return []
    with contextlib.suppress(Exception):
        from bpy_extras import anim_utils
        cb = anim_utils.action_get_channelbag_for_slot(action, slot)
        if cb is not None:
            return list(cb.fcurves)
        return []
    try:                                                    # Blender 4.x: legacy actions
        return list(action.fcurves)
    except Exception:
        return []


def _live(f) -> bool:
    """An F-curve that sets its property: not muted, not in a muted group."""
    if getattr(f, "mute", False):
        return False
    g = getattr(f, "group", None)
    return not (g is not None and getattr(g, "mute", False))


def driven_slots(idb) -> dict:
    """RNA path -> the array indices a driver sets on this datablock (a muted or invalid driver sets nothing)."""
    out = {}
    for f in getattr(getattr(idb, "animation_data", None), "drivers", ()):
        drv = getattr(f, "driver", None)
        if _live(f) and getattr(f, "is_valid", True) and (drv is None or getattr(drv, "is_valid", True)):
            out.setdefault(f.data_path, set()).add(int(getattr(f, "array_index", 0)))
    return out


_DRIVEN_OF: dict = {}        # a cache and its key -> what drivers set on the datablock when its record was read


def kept(cache: dict, k, *idbs):
    """The kept record, unless drivers set other values of `idbs` now than when it was read: 4.2 tells nobody that one is
    removed."""
    now = [driven_slots(x) for x in idbs]
    if _DRIVEN_OF.get((id(cache), k), now) != now:
        cache.pop(k, None)
    _DRIVEN_OF[id(cache), k] = now
    return cache.get(k)


def without_driven(v, idx):
    """A value without what a driver sets: those items as ANIMATED, or ANIMATED where that is all of it."""
    if idx and isinstance(v, list) and not idx.issuperset(range(len(v))):
        return [ANIMATED if i in idx else x for i, x in enumerate(v)]
    return ANIMATED if idx else v


def with_current(v, cur):
    """A recorded value to write: what is ANIMATED in it stays what it is now."""
    if v == ANIMATED:
        return cur
    if isinstance(v, dict) and isinstance(cur, dict):
        return {k: with_current(x, cur.get(k, x)) for k, x in v.items()}
    if isinstance(v, list) and isinstance(cur, list) and len(v) == len(cur):
        return list(map(with_current, v, cur))
    return [c if x == ANIMATED else x for x, c in zip(v, cur)] if isinstance(v, list) and ANIMATED in v else v


def animated_slots(idb) -> dict:
    """RNA path -> the array indices an animation, an NLA strip or a driver sets on this datablock
    (muted F-curves, groups, tracks and strips and muted or invalid drivers set nothing)."""
    ad = getattr(idb, "animation_data", None)
    if ad is None:
        return {}
    out = driven_slots(idb)

    def add(f):
        out.setdefault(f.data_path, set()).add(int(getattr(f, "array_index", 0)))
    if ad.action is not None and getattr(ad, "action_influence", 1.0) > 0.0:
        for f in _fcurves(ad.action, getattr(ad, "action_slot", None)):
            if _live(f):
                add(f)
    if getattr(ad, "use_nla", True):
        for track in ad.nla_tracks:
            if getattr(track, "mute", False):
                continue
            for strip in track.strips:
                if getattr(strip, "mute", False):
                    continue
                for f in _fcurves(strip.action, getattr(strip, "action_slot", None)):
                    if _live(f):
                        add(f)
    return out


def driven_sockets(nt, anim) -> dict:
    """The sockets a driver sets, by pointer -> which items: a path can name a socket by number or by name. A list with
    only some items keyed counts too (what is keyed whole is not in here)."""
    out = {}
    driven = driven_slots(nt)
    for p, idx in anim.items():
        if p.endswith(".default_value"):
            with contextlib.suppress(Exception):        # its node or socket is gone, or one keyed number
                sock = nt.path_resolve(p.rpartition(".")[0])
                if p in driven or len(sock.default_value) > len(idx):
                    out.setdefault(sock.as_pointer(), set()).update(idx)
    return out


def animated_paths(idb) -> dict:
    """RNA paths an animation, an NLA strip or a driver sets on this datablock -> which items of them.
    Their values change with the frame, not with the user (Tier 4 records the animation itself)."""
    return animated_slots(idb)


def normalise(v):
    """A property value as a JSON value (exact)."""
    t = type(v)
    if t in _PLAIN:
        return v
    if t in _MATH_SEQ:
        return list(v[:])            # their items are always floats (the slice asks Blender once, not for each)
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, bpy.types.ID):
        return idmap.ref_of(v)
    if hasattr(v, "to_list") and hasattr(v, "col"):          # Matrix
        return [list(map(float, row)) for row in v]
    try:
        items = list(v)                                       # Vector, Euler, Quaternion, Color, arrays
    except TypeError:
        return str(v)
    for x in items:
        if type(x) not in _PLAIN:
            try:
                return [normalise(x) for x in items]
            except TypeError:
                return str(v)
    return items                                              # numbers: normalise(x) is x


_PLAIN = frozenset((float, int, bool, str))
try:
    import mathutils as _mu
    _MATH_SEQ = frozenset((_mu.Vector, _mu.Euler, _mu.Quaternion, _mu.Color))
except Exception:
    _MATH_SEQ = frozenset()


def to_rna(v):
    """A recorded value ready to assign: matrices go back as mathutils.Matrix (Blender reads a plain
    nested list assigned to a matrix property column by column, which would transpose it)."""
    if isinstance(v, list) and len(v) in (2, 3, 4) and isinstance(v[0], list) and all(isinstance(r, list) and len(r) == len(v) for r in v):
        import mathutils
        return mathutils.Matrix(v)
    return v


DRIVERS_WRITTEN = [0]        # how many drivers were put back or changed by a jump
NEAREST = [0]        # how many values can only be near what was recorded (put_value): no message, its state all the same
REFUSED = []         # the paths of values Blender didn't take (None: not known which): datarec.write looks what the object really has


def refused(key=None, text: str = "", exc=None, path=None) -> None:
    """#653: a recorded value Blender doesn't take. Every catch in a write calls this, or the next look makes a step of it."""
    REFUSED.append(path)
    if key is not None:
        log.error_once(key, text, exc)


_COMPUTED = {"order_u", "order_v", "active_textbox"}     # their limit is a count of points or boxes, a new one is over it


def _nearest(owner, attr: str, now, v) -> bool:
    """Did Blender only round v to now, or can nobody set v: a number under the property's own least, which Blender
    itself gives some new items (the seed of a Build modifier is 0, its least is 1)? Over its most is refused: the most
    can be too much for this computer (a Subdivision Surface of 11 levels crashed 4.2)."""
    if isinstance(v, list):
        return isinstance(now, list) and len(now) == len(v) and all(map(_nearest, [owner] * len(v), [attr] * len(v), now, v))
    if type(now) is not type(v) or type(v) not in (int, float) or not math.isfinite(v):
        return False
    p = owner.bl_rna.properties[attr]
    return math.isclose(now, v, rel_tol=1e-6, abs_tol=1e-6) or attr in _COMPUTED or v < p.hard_min


_FREE = {"location", "rotation_euler", "scale"}      # of an object: no limits, and Blender only stores them
_F32 = struct.Struct("<3f")


def put_value(owner, attr: str, v, was=None) -> None:
    """Set a recorded value. A number that Blender sets to another one, though it is in its limits, is refused too: as
    it was, and an error (see put_each). was: what it is now, from a caller that just read it."""
    if not isinstance(v[0] if isinstance(v, list) and v else v, (int, float, list)):
        setattr(owner, attr, v)
        return
    if attr in _FREE and type(owner) is bpy.types.Object and all(map(math.isfinite, v)) and _F32.unpack(_F32.pack(*v)) == tuple(v):
        setattr(owner, attr, v)      # it takes exactly these: no need to read before and after (1,000 objects: 5 %)
        return
    if was is None:
        was = normalise(getattr(owner, attr))
    setattr(owner, attr, to_rna(v))
    if not same(now := normalise(getattr(owner, attr)), v):
        if _nearest(owner, attr, now, v):
            NEAREST[0] += 1
            return
        setattr(owner, attr, to_rna(was))
        raise ValueError(f"{attr} is out of its limits")


def put_each(items, put, failed) -> None:
    """put(item) for each, and again for what Blender refused as long as that helps: values can limit each other (a
    start that can't be after the end). What it never takes goes to failed(item, error)."""
    while items:
        left = []
        for item in items:
            try:
                put(item)
            except Exception as e:
                left.append((item, e))
        if len(left) == len(items):
            for item, e in left:
                failed(item, e)
            return
        items = [item for item, _e in left]


def same(a, b) -> bool:
    """Exact equality for normalised values: floats bit for bit (so -0.0 differs from 0.0 and a NaN
    equals the same NaN), lists element by element, everything else by type and value."""
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return a == b != 0.0 or _F64.pack(a) == _F64.pack(b)      # (equal and not zero: the bits are the same)
    if isinstance(a, list):
        return len(a) == len(b) and all(map(same, a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b


ENABLED_KINDS = [None]       # set of kind ids, or None for all (datarec keeps this up to date)
MISSING_REFS: dict = {}      # D37: object uid -> {path: (referenced id, adapter, adapter path)}
WANTED: dict = {}            # D60: (object uid, adapter, adapter path) -> the recorded value MISSING_REFS
REF_NAMES: dict = {}         # D57: id -> how the sidebar named it when the file was saved
NAME_TAKEN: dict = {}        # D47: uid -> the name it should have, which another datablock holds


def note_name(idb, wanted) -> None:
    """After giving a datablock a recorded name: Blender adds .001 when another one has that name."""
    u = idmap.uid_of(idb)
    if u is None or not isinstance(wanted, str):
        return
    if idb.name != wanted:
        NAME_TAKEN[u] = wanted
    else:
        NAME_TAKEN.pop(u, None)


def name_taken(idb):
    """The name idb should have at this step when another datablock holds it, else None."""
    w = NAME_TAKEN.get(idmap.uid_of(idb))
    return w if w is not None and idb.name != w else None


def _note_ref(owner, path: str, ref, found, aid: str, apath: str) -> None:
    """Remember a recorded reference that couldn't be put back because the object it points to is
    deleted now (the sidebar says so, datarec.resolve_missing_refs puts it in when that object is
    back); forget it once a write of that path succeeds."""
    ou = idmap.uid_of(owner) if owner is not None else None
    if ou is None:
        return
    if ref and found is None:
        MISSING_REFS.setdefault(ou, {})[path] = (ref, aid, apath)
    else:
        d = MISSING_REFS.get(ou)
        if d is not None:
            d.pop(path, None)
            if not d:
                MISSING_REFS.pop(ou, None)


def drop_changed_refs(ou, changes) -> None:
    """D60: a path the user changed since its reference couldn't be put back keeps their change: the
    recorded reference isn't put in when the object it points to comes back."""
    d = MISSING_REFS.get(ou)
    if not d:
        return
    for path, (_ref, aid, apath) in list(d.items()):
        if (aid, apath) in changes:
            d.pop(path, None)
            WANTED.pop((ou, aid, apath), None)
    if not d:
        MISSING_REFS.pop(ou, None)


def missing_refs(owner) -> list:
    """[(path, referenced id)] this object's last restore couldn't set, still deleted now."""
    ou = idmap.uid_of(owner) if owner is not None else None
    d = MISSING_REFS.get(ou) or {}
    return sorted((p, r) for p, (r, _a, _ap) in d.items() if idmap.find(r) is None)


def kind_on(kind: str) -> bool:
    k = ENABLED_KINDS[0]
    return k is None or kind in k


class Adapter:
    """Base class. Subclasses set `id` and `id_types` and implement capture() and write()."""
    id = ""
    id_types: tuple = ()
    budget_ms = 2.0          # capture() limit on the test models, per datablock (tests enforce it)

    def handles(self, idb) -> bool:
        return getattr(getattr(idb, "bl_rna", None), "identifier", None) in self.id_types

    def capture(self, idb) -> dict:
        raise NotImplementedError

    def write(self, idb, values: dict, recorded=None) -> None:
        """values: path -> value, or MISSING to remove (adapters that support removal).
        recorded(path) gives the recorded value of any other path (for side effects)."""
        raise NotImplementedError

    def changed(self, path: str, old, new) -> bool:
        """True if a recorded value differs from the one read now, outside what an animation or driver sets
        (a step from before #715 holds the number a driver had set)."""
        return _without_animated(old, new)


_MAY_LACK = {"in": [], "extrapolation": ANIMATED, "modified": ANIMATED}      # a record without it: no rows; not known


def _without_animated(a, b) -> bool:
    """True if a and b differ outside what an animation sets (ANIMATED, at any depth)."""
    if a == ANIMATED or b == ANIMATED or same(a, b):
        return False
    if {type(a), type(b)} == {bool, int} and bpy.app.version < (5, 2):
        return a != b       # those two save a custom True as 1: opening the file is no change
    if isinstance(a, dict) and isinstance(b, dict) and a.keys() ^ b.keys() <= _MAY_LACK.keys():
        return any(_without_animated(a.get(k, _MAY_LACK.get(k)), b.get(k, _MAY_LACK.get(k))) for k in a.keys() | b.keys())
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):        # a step from before #715 has no row for a node's input with one driven item
            a, b = ([x for x in rows if not _partly_driven(x)] for rows in (a, b))
        return len(a) != len(b) or any(map(_without_animated, a, b))
    return True


def _partly_driven(row) -> bool:
    return isinstance(row, list) and len(row) == 2 and isinstance(row[1], list) and ANIMATED in row[1]


_SIMPLE_PATH: dict = {}      # RNA path -> True when it is one attribute name (no dot, no index)


class RNAAdapter(Adapter):
    """Properties from ALLOWLIST, read and written by RNA path."""
    id = "rna"

    def changed(self, path, old, new) -> bool:
        # Keying a value, or a driver taking it over, is not a change the user made: it isn't a step
        return _without_animated(old, new)

    changed.equal_means_unchanged = True    # identical values are never a change (datarec's fast path)

    @property
    def id_types(self):
        return tuple(ALLOWLIST)

    def rows(self, idb):
        return ALLOWLIST.get(idb.bl_rna.identifier, ())

    def capture(self, idb) -> dict:
        out = {}
        anim = animated_slots(idb)
        on = ENABLED_KINDS[0]
        for path, _kind, cat in self.rows(idb):
            if on is not None and cat not in on:
                continue
            try:
                s = _SIMPLE_PATH.get(path)
                if s is None:
                    s = _SIMPLE_PATH[path] = "." not in path and "[" not in path
                v = getattr(idb, path) if s else idb.path_resolve(path)    # a plain name needs no path parsing
                if type(v) not in _PLAIN:
                    v = normalise(v)
            except Exception:
                continue
            idx = anim.get(path)
            if idx:
                # What the animation sets is never recorded: the whole value, or (a vector with only
                # some items keyed) those items, which stand in as ANIMATED and are never written
                if isinstance(v, list) and len(idx) < len(v) and all(0 <= i < len(v) for i in idx):
                    v = [ANIMATED if i in idx else x for i, x in enumerate(v)]
                else:
                    v = ANIMATED
            out[path] = v
        if out.get("parent_type") == "" and getattr(idb, "parent", 1) is None:
            # Blender 4.2: Clear Parent keeps a vertex parent type with no parent; RNA reads it as ''
            # and accepts only OBJECT without a parent. OBJECT is what it can be put back as, and what
            # Blender 5 reads after the same operation.
            out["parent_type"] = "OBJECT"
        return out

    def write(self, idb, values: dict, recorded=None) -> None:
        # In allowlist order: modes before the values they convert (setting rotation_mode makes
        # Blender convert the rotation, so the recorded rotation values are written after it).
        values = dict(values)
        if recorded is not None:
            for path in list(values):
                for dep in DEPENDENTS.get(path, ()):
                    if dep not in values:
                        values[dep] = recorded(dep)

        def put(row):
            path, kind, _cat = row
            v = values[path]
            owner, attr = _split(idb, path)
            if isinstance(v, list) and ANIMATED in v:
                cur = getattr(owner, attr)            # only the items the animation doesn't set
                for i, x in enumerate(v):
                    if x != ANIMATED and i < len(cur):
                        cur[i] = x
                return
            if kind == "ref":
                ref = v
                v = idmap.find(v) if v else None
                _note_ref(idb, path, ref, v, self.id, path)
            put_value(owner, attr, v)
            if path == "name":
                note_name(idb, v)
        put_each([r for r in self.rows(idb) if r[0] in values and values[r[0]] is not MISSING and values[r[0]] != ANIMATED],
                 put, lambda row, e: refused(("rna_write", row[0], str(e)), f"could not restore {row[0]}: {e}", e, row[0]))


def _split(idb, path: str):
    """(owner struct, attribute) for an RNA path such as 'location' or 'constraints["A"].influence'."""
    dot = path.rfind(".")
    if dot < 0 or path.rfind("]") > dot:
        return idb, path
    return idb.path_resolve(path[:dot]), path[dot + 1:]


# ----------------------------------------------------------------------------- structs
# Properties that are UI state, not data: never recorded.
# set_inverse_pending (Child Of) is a one-shot request Blender consumes on the next evaluation:
# putting it back would recompute the inverse instead of restoring the recorded one.
_UI_PROPS = frozenset({"rna_type", "show_expanded", "is_override_data_editable", "is_valid", "active",
                       "error_location", "error_rotation", "is_override_data", "show_in_editmode",
                       "show_on_cage", "show_viewport_toggle", "is_active", "set_inverse_pending"})
_PROPS: dict = {}         # (struct type, skip set, skip prefixes) -> ((identifier, type, is_enum_flag), ...)


def _props(st, skip, skip_prefix):
    """The editable, recordable properties of a struct's type (cached: reading bl_rna.properties is
    the slow part of reading a struct)."""
    key = (st.bl_rna.identifier, id(skip), skip_prefix)
    rows = _PROPS.get(key)
    if rows is None:
        rows = []
        for prop in st.bl_rna.properties:
            ident = prop.identifier
            if ident not in skip and prop.type == "POINTER" and prop.fixed_type.identifier in _CURVE_TYPES:
                rows.append((ident, "CURVE", False))
                continue
            if ident in skip or prop.is_readonly or prop.type == "COLLECTION" or ident.startswith(skip_prefix):
                continue
            rows.append((ident, prop.type, bool(getattr(prop, "is_enum_flag", False))))
        rows = _PROPS[key] = tuple(rows)
    return rows


def _anim_base(st, anim):
    """The struct's RNA path prefix when its owner has animated paths, else None."""
    if not anim:
        return None
    try:
        return st.path_from_id()
    except Exception:
        return None


_CURVE_TYPES = {"ColorRamp": 32, "CurveMapping": 32767, "CurveProfile": 511}      # (and the most points Blender takes in one)
_CURVE_NAMES = {"ColorRamp": {"color_mode", "hue_interpolation", "interpolation"}, "ColorRampElement": {"color", "position"},      # (all that is ever written)
                "CurveMapping": {"black_level", "clip_max_x", "clip_max_y", "clip_min_x", "clip_min_y", "extend", "tone", "use_clip", "white_level"}, "CurveMapPoint": {"handle_type", "location"},
                "CurveProfile": {"preset", "use_clip", "use_sample_even_lengths", "use_sample_straight_edges"}, "CurveProfilePoint": {"handle_type_1", "handle_type_2", "location"}}
_CURVE_SKIP = frozenset(_UI_PROPS | {"select", "alpha"})      # (alpha is the colour's fourth number)


def _curve_lists(cv) -> list:
    """The point lists of a colour ramp (its handles), a curve mapping (one for each curve) or a bevel profile."""
    if hasattr(cv, "curves"):
        return [c.points for c in cv.curves]
    return [cv.elements if hasattr(cv, "elements") else cv.points]


def curve_values(cv, anim=None) -> dict:
    """A colour ramp, a curve mapping or a bevel profile as one value: its settings and its points."""
    return {"set": struct_values(cv, _CURVE_SKIP, anim=anim),
            "points": [[struct_values(p, _CURVE_SKIP, anim=anim) for p in pts] for pts in _curve_lists(cv)]}


def set_curve_values(cv, want: dict) -> None:
    most = _CURVE_TYPES[cv.bl_rna.identifier]      # (a KeyError for all but a ramp, a curve and a profile)
    if any(len(rows) > most for rows in want["points"]):      # (before anything is written)
        raise ValueError("more points than a curve can have")
    set_struct_values(cv, want["set"])
    for i, rows in enumerate(want["points"]):
        pts = _curve_lists(cv)[i]
        while len(pts) > len(rows):
            pts.remove(pts[len(pts) - 1])
        for _ in range(len(rows) - len(pts)):
            pts.add(1.0, 1.0) if hasattr(pts, "add") else pts.new(*(1.0,) * (1 if hasattr(cv, "elements") else 2))
        if len(pts) != len(rows):       # (this Blender takes fewer)
            raise ValueError("fewer points than the record has")
        for p, row in zip(pts, rows):
            set_struct_values(p, row)
    if hasattr(cv, "segments"):
        cv.initialize(len(cv.segments))     # (update() would take away a point closer than 1% to the one before it)
    elif hasattr(cv, "update"):
        cv.update()
    cv.id_data.update_tag()     # (a point's own values tell the depsgraph nothing)


def struct_values(st, skip=_UI_PROPS, skip_prefix: tuple = (), anim=None) -> dict:
    """Every editable value of an RNA struct (a constraint, a modifier, ...) as JSON values. ID
    pointers become Hindsight ids. Nested structs (but a ramp or a curve) and collections are left out. Values in `anim`
    (RNA paths an animation or driver sets -> which items) are recorded as ANIMATED."""
    out = {}
    base = _anim_base(st, anim)
    for ident, ptype, is_flag in _props(st, skip, skip_prefix):
        try:
            v = getattr(st, ident)
        except Exception:
            continue
        if base is not None and f"{base}.{ident}" in anim:
            out[ident] = ANIMATED if is_flag else without_driven(normalise(v), anim[f"{base}.{ident}"])
            continue
        if ptype == "CURVE":
            if v is not None:
                out[ident] = curve_values(v, anim)
            continue
        if ptype == "POINTER":
            if v is None or isinstance(v, bpy.types.ID):
                out[ident] = {"ref": idmap.ref_of(v)} if v is not None else {"ref": None}
            continue
        if is_flag:
            out[ident] = sorted(v)
            continue
        out[ident] = normalise(v)
    return out


def set_struct_values(st, values: dict, owner=None, prefix: str = "", apath: str = "constraints") -> None:
    """Set recorded values back on a struct: ID pointers first (other values may depend on them),
    curves last (the view's curve is there once its switch is on). owner and prefix: the object the struct belongs to and its path there (for D37); apath: the object's
    recorded path that writes them again once a missing datablock is back."""
    items = sorted(values.items(), key=lambda kv: (0 if "ref" in kv[1] else 2) if isinstance(kv[1], dict) else 1)

    def put(item):
        ident, v = item
        if ident not in _CURVE_NAMES.get(st.bl_rna.identifier, (ident,)):
            raise KeyError(ident)
        if v == ANIMATED:
            return
        cur = getattr(st, ident)
        if isinstance(v, dict) and "points" in v:
            if cur is not None:
                set_curve_values(cur, v)
            return
        if cur is v:
            return                # (most are bools and small numbers)
        v = with_current(v, cur)
        if isinstance(v, dict) and "ref" in v:
            ref = v["ref"]
            v = idmap.find(ref) if ref else None
            _note_ref(owner, prefix + ident, ref, v, "object", apath)
            if cur == v:
                return            # unchanged: no write (Blender reports some writes as errors)
        elif isinstance(v, list) and getattr(st.bl_rna.properties.get(ident), "is_enum_flag", False):
            if sorted(cur) == sorted(v):
                return
            v = set(v)
        elif same(cur := normalise(cur), v):
            return
        put_value(st, ident, v, cur)
    put_each(items, put, lambda _item, _e: refused())


_F64 = struct.Struct("<d")
