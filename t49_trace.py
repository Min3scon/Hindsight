"""Prints in hindsight/bl/datarec.py why a jump isn't taken as undone (throwaway)."""
p = "hindsight/bl/datarec.py"
t = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
a = "def _jump_matches(j, seen: dict) -> bool:\n"
assert t.count(a) == 1
t = t.replace(a, '''def _jump_matches(j, seen: dict) -> bool:
    ok = _jump_matches0(j, seen)
    try:
        _say_jump(j, seen, ok)
    except Exception as e:
        print("SAID: JM error", repr(e), flush=True)
    return ok


def _say_jump(j, seen, ok):
    rt, back = _rt(), not j["undone"]
    print("SAID: JM", "undo" if back else "redo", "MATCH" if ok else "NO MATCH", bpy.context.mode, "jumps", len(_JUMPS), flush=True)
    if ok:
        return
    for hid, (cb, ca, *ids) in j["hists"].items():
        h = rt.reg().histories.get(hid)
        if h is None or h.cursor != (ca if back else cb) or max(cb, ca) > len(h.entries) or [h._id(cb), h._id(ca)] != ids:
            print("SAID: JM hist", hid[:6], "jump", cb, ca, "now", h and (h.cursor, len(h.entries)), "ids", ids, flush=True)
    want = j["vb"] if back else j["va"]
    nm = lambda u: (type(idmap.find(u)).__name__, getattr(idmap.find(u), "name", None))
    for uid, vals in want.items():
        d = _data_diff(vals, seen[uid]) if uid in seen else "NOT SEEN"
        if d:
            print("SAID: JM value", uid[:6], nm(uid), repr(d)[:330], flush=True)
    for uid in set(j["va"] if back else j["vb"]) - set(want):
        if seen.get(uid):
            print("SAID: JM still there", uid[:6], nm(uid), repr(seen[uid])[:200], flush=True)
    for uid, (fb, fa, *w) in j["meshes"].items():
        ob = rt.find_object(uid)
        now = ob and ob.type == "MESH" and rt.mesh_fingerprint(ob, me=_written(ob, w))
        if now != (fb if back else fa):
            print("SAID: JM mesh", uid[:6], nm(uid), "before", str(fb)[:12], "after", str(fa)[:12], "now", str(now)[:12],
                  sorted((x.name, x.domain, x.data_type) for x in ob.data.attributes) if ob else None, flush=True)


def _jump_matches0(j, seen: dict) -> bool:
''')
open(p, "w", encoding="utf-8", newline="").write(t)
