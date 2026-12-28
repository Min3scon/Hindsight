"""parted(): where the held state isn't the recorded state of the slider's place. Values: from the steps themselves; meshes: as held when the newest step was made."""
import numpy as np
from hindsight.bl import datarec, runtime as rt, adapters
M = datarec.MISSING
MADE = {}       # (history, newest step at the place) -> {member: its mesh as held when that step was made}
def mesh(st):
    return (dict(st.counts), {k: np.array(v) for k, v in st.arrays.items()}) if st.counts else None
def same_mesh(a, b):
    return a is None or b is None or a[0] == b[0] and all(a[1][k].shape == b[1][k].shape and np.array_equal(a[1][k], b[1][k]) for k in set(a[1]) & set(b[1]))
def parted():
    out = []
    for h in list(rt.reg().histories.values()):
        want, at = {}, h.cursor
        for i in range(len(h.entries)):
            s = h.step(i)
            for r in (s.records if s else ()):
                for p, (o, n) in r.changes.items():
                    if p.startswith("body:"): continue
                    if i < at: want[r.target, r.adapter, p] = n
                    else: want.setdefault((r.target, r.adapter, p), o)
        for (u, a, p), v in want.items():
            x = rt._STATES[u].values.get((a, p), M) if u in rt._STATES else M
            if (x is M) != (v is M) or x is not M and not adapters.same(x, v, p): out.append((h.uid[:4], u[:4], at, len(h.entries), p, str(x)[:50], str(v)[:50]))
        now = {m: mesh(rt._STATES[m]) for m in h.members if m in rt._STATES}
        k = (h.uid, id(h.entries[at - 1]) if at else 0)
        if k not in MADE: MADE[k] = now, h.entries[at - 1] if at else None
        for m, x in now.items():
            if not same_mesh(MADE[k][0].get(m), x): out.append((h.uid[:4], m[:4], at, len(h.entries), "MESH", x[0], MADE[k][0][m][0]))
    return out
