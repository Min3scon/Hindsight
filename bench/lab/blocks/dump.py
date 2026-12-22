"""Lab: real steps as [u32 length][content] for blocks-lab, one file per set.
    python dump.py blender CAPTURE.pkl OUTDIR     (HS_ROOT, PYTHONPATH as for bench/lab/size_map.py)
    python dump.py unity OUTDIR JOURNAL...
Prints today's bytes a step beside each file."""
import collections, json, struct, sys
mode, a = sys.argv[1], sys.argv[2:]
def put(path, steps, now):
    with open(path, "wb") as f:
        for s in steps: f.write(struct.pack("<I", len(s)) + s)
    print("%s: %d steps, now %.1f B/step" % (path, len(steps), now / max(1, len(steps))), flush=True)
if mode == "blender":
    import pickle, size_map as M
    cap = pickle.load(open(a[0], "rb"))
    cap = cap if isinstance(cap, list) else cap.get("steps", cap)
    def content(b, m):
        r = M.row(b, m)
        return None if r is None else ("[%d,%r]\n%s" % (r[1], r[2], r[0])).encode()
    for name, src in (("b_real", ((x["uid"], x["strong"], x["meta"]) for x in cap)), ("b_20k", M.continued(cap, 20000))):
        out, now, left = [], 0, 0
        for _, b, m in src:
            s = content(b, m)
            if s is None: left += 1; continue
            out.append(s); now += len(b) + len(M.J(m)) + 12
        put(a[1] + "/" + name + ".bin", out, now); print("  not small steps, left out:", left)
else:
    import unity_small_steps as U
    kinds = collections.defaultdict(list)
    for p in a[1:]:
        for t, h, b in U.records(p):
            if t == 1: kinds[U.what(h, b)[0]].append((h, b))
    cube = next(s for s in kinds["changed x1"] if b"m_LocalPosition.x" in s[1] and json.loads(s[1])["name"].startswith("Set Position"))
    sets = {"u_moved": list(U.cubes(cube, 20000)), "u_changed1": kinds["changed x1"], "u_created1": kinds["created x1"],
            "u_deleted1": kinds["deleted x1"], "u_x2_20": kinds["changed x2-20"], "u_asset": kinds["asset"], "u_scene": kinds["scene event"][:3000]}
    for k, v in sets.items():
        assert not any(b"\n" in h for h, _ in v)
        put(a[0] + "/" + k + ".bin", [h + b"\n" + b for h, b in v], sum(21 + len(h) + len(b) for h, b in v))
