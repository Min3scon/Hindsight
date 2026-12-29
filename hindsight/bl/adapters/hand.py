"""Data adapters: what a hand typed over a keyed value (#944): a record beside its "~animated", read by a commit, written by a jump."""
from __future__ import annotations

import contextlib
import math
import time

import bpy

from .. import idmap
from .drivers import _fcurves, _live, driven_slots
from .idprops import _owns_data
from .materials import material_owner_map

KEY = ("hand", "body:hand")      # (an older Hindsight passes over what begins with "body:" and over an adapter it doesn't know)
PLAYS = [0]             # how many frames Blender has played
LOOKED: dict = {}       # uid -> (PLAYS then, was it evaluated, {slot: number typed}, {slot: number that stood})
HIDE_GEN = [None]       # runtime._GEN when what is hidden was looked at last
NOTE = [False]          # a file was opened, or Blender undid something: what stands now is nobody's change


@bpy.app.handlers.persistent
def frame_played(_scene, depsgraph=None) -> None:
    if depsgraph is None or depsgraph.mode == "VIEWPORT":
        PLAYS[0] += 1


def _blocks(idb) -> list:
    """The datablocks recorded with this one, each at its own place, and the data or material they belong to."""
    data = getattr(idb, "data", None)
    out = [(idb, None), (data, data), (getattr(data, "shape_keys", None), data), (getattr(idb, "node_tree", None), None)]
    for s in getattr(idb, "material_slots", ()):
        out += [(s.material, s.material), (getattr(s.material, "node_tree", None), s.material)]
    return out


def _owns(idb, x) -> bool:
    """Is this the one of its users that records it (two objects with one light: one step)."""
    if isinstance(x, bpy.types.Material):
        return material_owner_map().get(x.as_pointer()) == idmap.uid_of(idb)
    return x is None or _owns_data(idb, x)


def _slot(x, p: str) -> tuple:
    """Who holds what an F-curve plays, its name there, is it a custom property (its name stands in brackets)."""
    custom = p.endswith('"]')
    owner, _dot, name = p[:-2].rpartition('["') if custom else p.rpartition(".")
    return x.path_resolve(owner) if owner else x, bpy.utils.unescape_identifier(name) if custom else name, custom


def _played_as(x, p: str, v, c: float):
    """What Blender makes of the number a curve gives: a switch, a whole number and a choice are cut off, all are clamped."""
    r, name, custom = _slot(x, p)
    if type(v) is bool:
        return c > 1.0 - 1.2e-7
    if type(v) is str:
        return next((e.identifier for e in r.bl_rna.properties[name].enum_items if e.value == int(c)), v)
    if not custom:
        q = r.bl_rna.properties[name]
        lo, hi = (r.slider_min, r.slider_max) if hasattr(r, "slider_max") else (q.hard_min, q.hard_max)
        c = min(max(c, lo), hi)
    return int(c) if type(v) is int else c


def _look(idb) -> tuple:
    """Is all of it evaluated, {slot: (datablock, path, index, what stands, what its F-curve gives)}. Not where an NLA strip,
    an influence or a driver has a say: there the curve doesn't tell what Blender gave."""
    out, evaluated, dg = {}, True, bpy.context.view_layer.depsgraph
    for n, (x, of) in enumerate(_blocks(idb)):
        ad = getattr(x, "animation_data", None)
        if ad is None or ad.action is None or not _owns(idb, of):
            continue
        evaluated = evaluated and dg is not None and x.evaluated_get(dg).is_evaluated     # (None: nothing was played yet)
        if getattr(ad, "action_influence", 1.0) != 1.0 or ad.use_tweak_mode or ad.use_nla and any(not t.mute and t.strips for t in ad.nla_tracks):
            continue
        driven = driven_slots(x)
        for f in _fcurves(ad.action, getattr(ad, "action_slot", None)):
            p, i = f.data_path, f.array_index
            if _live(f) and i not in driven.get(p, ()) and not p.endswith(".outputs[0].default_value"):      # (Value nodes: keyed.py)
                with contextlib.suppress(Exception):    # a curve of something that is gone
                    v = x.path_resolve(p)
                    v = v if type(v) in (float, int, bool, str) else v[i]
                    c = _played_as(x, p, v, f.evaluate(bpy.context.scene.frame_current_final))
                    out[f"{n}|{i}|{p}"] = x, p, i, v, v if type(v) is float and math.isclose(v, c, rel_tol=1e-6, abs_tol=1e-6) else c
    return evaluated, out


def take(idb, uid: str, held: dict, others=()):
    """(held, typed now) if a hand changed a keyed value since the last look, or if another change (others) takes it along."""
    if NOTE[0] is True:         # a file is being opened: what was typed before it was saved is in its list already
        return None
    evaluated, slots = _look(idb)
    plays, was, before, stood = LOOKED.get(uid, (PLAYS[0], True, held, {}))
    typed = {s: v for s, (_x, _p, _i, v, c) in slots.items() if v != c and (was or s in before or stood.get(s) != v)}  # (hidden: not played)
    same = plays == PLAYS[0]
    stay = before if same or not was else {}
    hand = any(stay.get(s) != v for s, v in typed.items()) or same and was and any(s in slots and s not in typed for s in before)
    played = evaluated and all(v == c or s in typed for s, (_x, _p, _i, v, c) in slots.items())     # (shown again: not before a frame)
    LOOKED[uid] = PLAYS[0], played, typed, {s: x[3] for s, x in slots.items()}
    return (held, typed) if hand or others and typed != held else None


def first_looks(uids, dirty) -> None:
    """The first look at every datablock, 20 ms of each tick (5,000 objects: a third of a second); what changed meanwhile is a commit's."""
    if NOTE[0] is True:
        NOTE[0] = list(uids())
    end = time.perf_counter() + 0.02
    with idmap.frame():
        while NOTE[0] and time.perf_counter() < end:
            u = NOTE[0].pop()
            if u not in LOOKED and u not in dirty and (x := idmap.find(u)) is not None:
                take(x, u, {})


def note_hidden(gen, dirty) -> None:
    """What was hidden since the last tick: no frame plays it from now on, so what stands in it now is nobody's change later."""
    if gen == HIDE_GEN[0]:      # gen: runtime._GEN. Blender tells of everything that is hidden
        return
    HIDE_GEN[0] = gen
    for u, (plays, played, typed, stood) in list(LOOKED.items()):
        if played and stood and u not in dirty and isinstance(x := idmap.find(u), bpy.types.Object) and not x.visible_get():
            LOOKED[u] = PLAYS[0], False, typed if plays == PLAYS[0] else {}, {s: y[3] for s, y in _look(x)[1].items()}


def standing(idb, held: dict) -> dict:
    """What stands typed after Blender's undo, which plays nothing; of a hidden one, which no frame plays, what was held."""
    if isinstance(idb, bpy.types.Object) and not idb.visible_get():
        return held
    return {s: v for s, (_x, _p, _i, v, c) in _look(idb)[1].items() if v != c}


def write(idb, uid: str, typed: dict) -> None:
    """At the end of a jump, when Blender has played the keyframes: what was typed there, else what its F-curve gives."""
    for s, (x, p, i, v, c) in _look(idb)[1].items():
        w = typed.get(s, c if s in LOOKED.get(uid, (0, 0, ()))[2] else v)
        if w != v:
            r, name, custom = _slot(x, p)
            whole = r[name] if custom else getattr(r, name)
            if type(whole) not in (float, int, bool, str):
                whole[i] = w
            elif custom:
                r[name] = w
            else:
                setattr(r, name, w)
    LOOKED.pop(uid, None)
    take(idb, uid, typed)
