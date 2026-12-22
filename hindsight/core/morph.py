"""Morph History brush math: target positions from the history, the engine's (24.10, #138; its Python is
tests/reference/morph.py). The blend is the engine's `morph_dab` (R083; its oracle is tests/reference/morph_dab.py).
"""
from __future__ import annotations

from .native import ENGINE as _N

target_positions = _N.morph_target_positions
