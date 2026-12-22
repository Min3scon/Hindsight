"""#175 phase 1, second pass: the follow-up questions size_ideas.py left (see OPTIMISATION_LOG.md, #175 phase 1).

    <python with numpy + zstandard> bench/lab/size_ideas2.py [scenario ...]

- metas and the index part's JSON through zstd at levels 3, 9 and 19, with the time per save;
- the raw steps a save writes: quick (today), normal effort at the plain level, strong;
- snapshot delta coding at level 19 on both sides (is it the same gain as level 19 alone?).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import size_ideas as I                                                     # noqa: E402
from size_ideas import B, stepmod, zc                                  # noqa: E402


def metas_levels(index, metas):
    out = {"now": sum(len(m) for m in metas) + 2 * len(index)}
    for lv in (3, 9, 19):
        t = time.perf_counter()
        n = sum(len(zc(m, lv)) for m in metas) + 2 * len(zc(index, lv))
        out[f"z{lv}"] = n
        out[f"z{lv} s/part"] = (time.perf_counter() - t) / max(1, len(metas))
    return out


def raw_forms(reg):
    out = {"quick": 0, "normal": 0, "strong": 0, "quick s": 0.0, "normal s": 0.0, "strong s": 0.0}
    for h in reg.histories.values():
        for e in h.entries:
            if e.step is None:
                continue
            for name, args in (("quick", ("auto", 0)), ("normal", ("auto", stepmod.NORMAL)),
                               ("strong", ("auto", stepmod.NORMAL, True))):
                b, t = I.timed(stepmod.step_to_bytes, e.step, *args)
                out[name] += len(b)
                out[name + " s"] += t
    return out


def snapdelta19(blobs):
    plain = new = 0
    for b in blobs:
        h, _comp, _raw = I.body(b)
        if not (h["before"] or h["after"]):
            continue
        st = stepmod.step_from_bytes(b)
        bef = dict(I._arrays(st.before))
        p = b"".join(a.tobytes() for s in (st.before, st.after) for _k, a in I._arrays(s))
        e = b"".join(I._enc_array(a, None) for _k, a in I._arrays(st.before)) + \
            b"".join(I._enc_array(a, bef.get(k)) for k, a in I._arrays(st.after))
        plain += len(zc(p, 19, len(p) > (1 << 20)))
        new += len(zc(e, 19, len(e) > (1 << 20)))
    return {"plain19": plain, "delta19": new, "gain": plain - new}


def main(argv):
    names = argv or ["objects", "modelling", "sculpt_100k", "timelapse"]
    for scn in names:
        reg = B.registry_of(B.SCENARIOS[scn]())
        index, blobs, metas, total = I.parts_of(reg)
        r = {"total": total, "metas": metas_levels(index, metas), "raw": raw_forms(reg)}
        if scn == "modelling":
            r["snapdelta19"] = snapdelta19(blobs)
        print(scn, json.dumps(r, default=lambda o: round(o, 4)), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
