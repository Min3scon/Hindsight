"""Movie Mode camera framing and lighting math: the engine's (24.10, #138; its Python is tests/reference/framing.py).

World axes are Blender's: Z up, the model's front faces -Y. Angles are radians.
A view basis is a (3,3) matrix whose COLUMNS are the camera's right (local X), up (local Y)
and back (local Z) in world space; the camera looks along -back. Extents are
[max(x+z*tx), max(-x+z*tx), max(y+z*ty), max(-y+z*ty), min z, max z] with x,y,z = points @ basis.
"""
from __future__ import annotations

import math

import numpy as np

from .native import ENGINE as _N

# ------------------------------------------------------------------ light rig tuning (the engine has the same)
KEY_AZIMUTH = math.radians(-40.0)
KEY_ELEVATION = math.radians(35.0)
KEY_STRENGTH = 3.2
KEY_ANGLE = math.radians(15.0)
KEY_COLOR = (1.0, 0.96, 0.9)

FILL_AZIMUTH = math.radians(50.0)
FILL_ELEVATION = math.radians(5.0)
FILL_STRENGTH = 0.9
FILL_ANGLE = math.radians(40.0)
FILL_COLOR = (0.86, 0.92, 1.0)

RIM_AZIMUTH = math.radians(140.0)
RIM_ELEVATION = math.radians(30.0)
RIM_STRENGTH = 2.4
RIM_ANGLE = math.radians(10.0)
RIM_COLOR = (1.0, 1.0, 1.0)

LIGHT_DISTANCE = 3.0     # lamp location = center + (toward lamp) * LIGHT_DISTANCE * radius

_LIGHTS = (
    ("key", KEY_AZIMUTH, KEY_ELEVATION, KEY_STRENGTH, KEY_ANGLE, KEY_COLOR),
    ("fill", FILL_AZIMUTH, FILL_ELEVATION, FILL_STRENGTH, FILL_ANGLE, FILL_COLOR),
    ("rim", RIM_AZIMUTH, RIM_ELEVATION, RIM_STRENGTH, RIM_ANGLE, RIM_COLOR),
)

MAX_MARGIN = 0.9
MAX_GROUPS = 64
MAX_OFFSETS = 64
_START = (-np.inf, -np.inf, -np.inf, -np.inf, np.inf, -np.inf)     # extents of no point (merge identity)

view_basis = _N.framing_view_basis
lens_tangents = _N.framing_lens_tangents
shrink = _N.framing_shrink
extents = _N.framing_extents
shifted = _N.framing_shifted
merge = _N.framing_merge
fit = _N.framing_fit
bounds = _N.framing_bounds
merge_bounds = _N.framing_merge_bounds
light_rig = _N.framing_light_rig
extents_multi = _N.framing_extents_multi
plus = _N.framing_plus
ball_extents = _N.framing_ball_extents
box_from_extents = _N.framing_box_from_extents
envelope = _N.framing_envelope
directions = _N.framing_directions
reach = _N.framing_reach
extents_radii = _N.framing_extents_radii
history_vertex_reach = _N.framing_history_vertex_reach
history_extents_multi = _N.framing_history_extents_multi
