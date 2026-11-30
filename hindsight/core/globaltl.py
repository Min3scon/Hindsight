"""Global timeline: every history's steps on one timeline, in step-number order.

A position on the global timeline is one operation: the steps one user operation made in several
histories (moving two objects at once, M > New Collection on a recorded scene) carry the number of
its first step in extra["op"] and are one position, applied or undone together. Steps without it
(sculpt strokes, single-history operations) are a position each.

The engine's since 24.9 (#137, native/src/globaltl.rs), with bl/runtime.py's kept groups (kept_groups, extend_groups,
hist_sig: its _GROUPS, _GROUPS_VER and registry passed in); their Python is tests/reference/globaltl.py.
"""
from __future__ import annotations

from .native import ENGINE as _N

_visible_histories = _N.visible_histories
_group_key = _N.group_key
global_groups = _N.global_groups        # (reg, visible=None) -> [[(seq, history uid, index)], ...]
global_length = _N.global_length        # (reg, visible=None, groups=None)
position_index = _N.position_index      # R055: (groups) -> {history uid: first group not applied, per cursor}
global_position = _N.global_position    # (reg, visible=None, groups=None, index=None)
plan_index = _N.plan_index              # R059: (groups) -> {history uid: (group indices, cursors)}
plan_global_goto = _N.plan_global_goto  # (reg, g, visible=None, groups=None, index=None) -> {history uid: cursor}
transition = _N.transition              # (reg, g, visible=None, groups=None, index=None) -> [(history uid, cursor)]
_stroke = _N.stroke_step                # R056: a stroke's step, whose moves commute with other histories' strokes
pivot_entry = _N.pivot_entry            # (reg, old_g, new_g, visible=None, groups=None) -> (history uid, index)
hist_sig = _N.hist_sig
kept_groups = _N.kept_groups            # (state, ver, reg, vis): global_groups kept in state, ver[0] counts builds
extend_groups = _N.extend_groups        # (state, reg, vis, sigs): the kept groups and one step more, or None
