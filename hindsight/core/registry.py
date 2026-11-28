"""Registry of all histories in the open file: the engine's Registry and new_uid (24.6, #134; their Python is
tests/reference/registry.py).

A ``Registry`` holds the histories by uid, which history each object uid uses, the step counter and the file's
settings (see its attributes); ``create``, ``attach`` and ``remove_object`` keep the two maps in step. Its
methods run the reference's Python operations in order, so results and exceptions are the reference's; the
histories and the settings stay Python objects.
"""
from __future__ import annotations

import sys

from . import history as _history  # noqa: F401  (the engine's History is set up before a Registry makes one)
from .native import ENGINE as _N

new_uid = _N.new_uid
Registry = _N.Registry
_N.registry_module(sys.modules[__name__])     # Registry.create calls this module's new_uid
