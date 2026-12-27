"""raw bytes of a .blend: which paths does it name that no ID block of Blender's own names?"""
import os
from hindsight.bl import multires
WORDS = ("paths20", os.environ["USERNAME"].lower(), "hindsight_mr_")


def names(low):
    got = set()
    for w in WORDS:
        n, i = w.encode(), 0
        while (i := low.find(n, i)) >= 0:
            a = max(low.rfind(b"\0", 0, i), low.rfind(b'"', 0, i)) + 1
            z = min(x for x in (low.find(b"\0", i), low.find(b'"', i), len(low)) if x >= 0)
            got.add(low[a:z].decode("latin1").replace("\\\\", "/").replace("\\", "/"))
            i = max(z, i + 1)
    return got


def beyond(b):
    """-> (names no block of Blender's own has, how many UTF-16 names)"""
    low, own = b.lower(), set()
    for p, c, m in multires.blend_blocks(b):
        if c.strip(b"\0") != b"DATA":
            own |= names(low[p:p + m])
    return sorted(x[-110:] for x in names(low) if x not in own), sum(low.count(w.encode("utf-16-le")) for w in WORDS)
