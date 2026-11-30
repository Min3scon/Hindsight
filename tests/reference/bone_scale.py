"""REFERENCE COPY (tests only; nothing under hindsight/ may import it). The matrix math of hindsight/bl/camrig.py's
`_bone_scale` at ee6f61c (24.10, #138), the matrices given as arrays: each deforming bone's pose matrix times the
inverse of its rest matrix, and the largest scale (the 2-norm of the 3x3 part), at least 1. camrig.py keeps reading
the Armature modifier and its pose bones and names the engine's camrig_bone_scale."""
import numpy as np


def bone_scale(pairs) -> float:
    """`pairs`: (pose matrix, rest matrix) of each deforming bone, as `_np_matrix` gives them."""
    s = 1.0
    for pose, rest in pairs:
        d = pose @ np.linalg.pinv(rest)
        s = max(s, float(np.linalg.norm(d[:3, :3], 2)))
    return s
