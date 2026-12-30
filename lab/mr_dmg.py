"""The damaged steps of test_damaged_blobs: what each engine does at them, beside a twin that only went to the place where ours stopped."""
import os, sys
sys.path.insert(0, os.environ["HS_W"] + "/tests")
import numpy as np
from tests import test_core_native_steps as N
tc, stepmod = N.tc, N.stepmod
rng = np.random.default_rng(77)
entries, start, cur = N.build(9, n_steps=40, n=200, targets=("A",), mix=False)
tab = {}


def differ(a, b):
    out = []
    for t in a:
        for i, w in enumerate(("counts", "arrays", "removed", "values", "snaps")):
            if a[t][i] != b[t][i]:
                x, y = a[t][i], b[t][i]
                if w == "arrays":
                    x, y = {k[0]: k for k in x}, {k[0]: k for k in y}
                    x = [(k, "only one" if k not in x or k not in y else "%d bytes" % sum(p != q for p, q in zip(x[k][3], y[k][3]))) for k in sorted({*x, *y}) if x.get(k) != y.get(k)]
                    y = ""
                out.append((w, str(x)[:200], str(y)[:200]))
    return out


for i in range(300):
    at = int(rng.integers(5, 35))
    bad = list(entries)
    e = bad[at]
    b = tc._damaged(e.blob if e.blob is not None else stepmod.step_to_bytes(e.step, "zstd"), rng)
    if i % 3:
        b = tc._patch_crc(b)
    bad[at] = N.Entry(blob=b, meta=dict(e.meta))
    res = []
    for name, cls in N.ENGINES:
        h, states = N.twin(bad, start, 0, cls)
        o = N.outcome(lambda: N.goto(h, 40, states))
        res.append((name, o, h.cursor, N.state_key(states), h))
    ref = res[-1]
    for name, o, c, s, h in res[:-1]:
        h2, st2 = N.twin(entries, start, 0, N.ENGINES[-1][1])
        N.goto(h2, c, st2)
        clean = N.state_key(st2)
        row = (name, o[0], "stops" if c != 40 else "through", "beside it" if c == at else "elsewhere" if c != 40 else "", "ref " + str(ref[1][:2] if ref[1][0] == "err" else "ok"),
               "ours == ref" if s == ref[3] else "ours != ref", "ours == clean steps before" if s == clean else "ours != clean", "ref == clean" if ref[3] == clean else "ref != clean")
        tab.setdefault(row, []).append(i)
        if s != ref[3] and (ref[1][0] == "err" or c != 40):
            print("SAY", i, "at", at, name, "crc patched", bool(i % 3), "ours", c, o[0], "ref", ref[2], ref[1][1:] if ref[1][0] == "err" else "ok", flush=True)
            print("SAY    ref to clean:", differ(ref[3], clean), "ours to clean:", differ(s, clean), "sound", h.entries[at].sound, "stamp", h.entries[at].stamp, flush=True)
            try:
                st = bad[at].load()
                print("SAY    step", st.kind, [(d.key, len(d.idx), int(d.idx.max()) if len(d.idx) else None, d.op) for d in st.deltas], flush=True)
            except Exception as x:
                print("SAY    load", repr(x)[:200], flush=True)
for row, n in tab.items():
    print("SAY TAB", len(n), row, n[:6], flush=True)
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
