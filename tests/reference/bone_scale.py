"""REFERENCE COPY (tests only; nothing under hindsight/ may import it). The matrix math of hindsight/bl/camrig.py's
`_bone_scale` at ee6f61c (24.10, #138), the matrices given as arrays: each deforming bone's pose matrix times the
inverse of its rest matrix, and the largest scale (the 2-norm of the 3x3 part), at least 1; and the factor
`_similarity_error` multiplied it by (camrig.py at 7e11abb). camrig.py keeps reading the Armature modifier, its pose
bones and the two world matrices, and names the engine's camrig_bone_scale and camrig_similarity_error."""
import numpy as np


def bone_scale(pairs) -> float:
    """`pairs`: (pose matrix, rest matrix) of each deforming bone, as `_np_matrix` gives them."""
    s = 1.0
    for pose, rest in pairs:
        d = pose @ np.linalg.pinv(rest)
        s = max(s, float(np.linalg.norm(d[:3, :3], 2)))
    return s


def similarity_error(arm_world, ob_world) -> float:
    """1 when the armature's and the mesh's transforms keep shapes (uniform scale); else how much
    the change between their spaces can stretch one direction against another."""
    m = np.linalg.pinv(arm_world) @ ob_world
    sv = np.linalg.svd(m[:3, :3], compute_uv=False)
    return float(sv[0] / sv[-1]) if sv[-1] > 1e-12 else 1e6
