"""Whether an engine (hindsight_native) is the one this add-on ships, by the sha256 of its files in the RECORD of the
add-on's own wheels: two builds can share an API number, and even a version. Never imports the engine: Windows can't
replace a loaded one until Blender restarts. Pure Python, no bpy.
"""
from __future__ import annotations

import base64
import glob
import hashlib
import importlib
import os
import sys
import zipfile
from importlib.machinery import PathFinder

NAME = "hindsight_native"
RESTART = "Restart Blender to finish updating Hindsight."


def shipped() -> list:
    """The builds in the add-on's wheels folder, one per platform: {file: sha256}. Empty without wheels."""
    out = []
    for path in glob.glob(os.path.join(glob.escape(os.path.dirname(os.path.dirname(__file__))), "wheels", NAME + "-*.whl")):
        with zipfile.ZipFile(path) as z:
            record = next(n for n in z.namelist() if n.endswith(".dist-info/RECORD"))
            rows = [r.split(",") for r in z.read(record).decode("utf-8").splitlines()]
        out.append({r[0]: r[1] for r in rows if r[0].startswith(NAME + "/")})
    return out


def on_disk():
    """The shipped build that Python would import now, or None: another build, a half-removed one or none."""
    importlib.invalidate_caches()
    spec = PathFinder.find_spec(NAME)
    if spec is None or not spec.origin:         # no origin: a folder without __init__.py, what a locked file leaves
        return None
    site = os.path.dirname(os.path.dirname(spec.origin))

    def digest(name):
        try:
            with open(os.path.join(site, name), "rb") as f:
                return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(f.read()).digest()).rstrip(b"=").decode()
        except OSError:
            return None
    return next((b for b in shipped() if all(digest(n) == h for n, h in b.items())), None)


def check() -> None:
    """Raise ImportError when the engine that is loaded, or would be, is not this add-on's."""
    loaded = sys.modules.get(NAME)
    if loaded is not None:
        if getattr(loaded, "hindsight_build", None) not in shipped():      # none: loaded by a version without this check
            raise ImportError(RESTART)
    elif on_disk() is None:
        raise ImportError("Hindsight's engine is missing or from another version. Close every Blender window, then "
                          "start Blender again.")
