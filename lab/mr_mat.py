"""test_bl_steps_stay, Global history on: what the material 'Paint' holds on screen, in the state and in the step at the cursor, after every act; every new step's FULL difference (only the keys that differ)."""
import os, sys
sys.path.insert(0, os.environ["HS_W"] + "/tests")
import bpy
from tests import harness as H
from tests import test_bl_steps_stay as S
from hindsight.bl import runtime, datarec, idmap
import mr_patch
D, n = bpy.data, [0]


def deep(a, b, at=""):
    """[(path, a, b)] of what differs, down to the single value."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in list(a) + [k for k in b if k not in a]:
            if k not in a or k not in b:
                out.append((at + "/" + str(k)[:40], str(a.get(k, "-"))[:120], str(b.get(k, "-"))[:120]))
            else:
                out += deep(a[k], b[k], at + "/" + str(k)[:40])
        return out
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b):
        return [x for i, (p, q) in enumerate(zip(a, b)) for x in deep(p, q, at + "[%d]" % i)]
    try:
        same = bool(a == b)
    except Exception:
        same = repr(a) == repr(b)
    return [] if same and type(a) is type(b) else [(at, str(a)[:160], str(b)[:160])]


def paint(d):
    """The 'Paint' record in a {(adapter, path): value}."""
    for k, v in d.items():
        p = k[1] if isinstance(k, tuple) else k
        if str(p).startswith("@mat:") and isinstance(v, dict) and v.get("values", {}).get("name") == "Paint":
            return v
    return None


def told(h, i):
    s, e = h.step(i), h.entries[i]
    out = ["%s of %s '%s' %s extra %s" % (e.seq, h.members[0][:4], e.meta.get("label"), e.meta.get("kind"), {k: str(v)[:60] for k, v in (e.meta.get("extra") or {}).items() if not k.startswith("_") and k != "snapshots"})]
    for r in getattr(s, "records", None) or ():
        for k, ch in r.changes.items():
            out.append("%s: %s" % (k, deep(ch[0], ch[1])[:12]))
    return " ; ".join(out)[:2500]


seen = set()


def note(tag):
    n[0] += 1
    o = D.objects.get("Box")
    st = runtime._STATES.get(runtime.obj_uid(o)) if o else None
    h = runtime.history_of(o) if o else None
    rec = None
    if h is not None:
        for i in range(h.cursor):
            for r in getattr(h.step(i), "records", None) or ():
                rec = paint({k: ch[1] for k, ch in r.changes.items()}) or rec
    now = paint(datarec.capture(o) or {}) if o else None
    was = paint(st.values) if st else None
    a = K_out()
    line = "frame %s value %s keyed %s" % (bpy.context.scene.frame_current, a[0], a[1])
    if now is not None and was is not None:
        line += " | state->screen %s" % deep(was, now)[:8]
    if rec is not None and was is not None:
        line += " | last step->state %s" % deep(rec, was)[:8]
    print("SAY", n[0], tag, "cursor", h and (h.cursor, len(h.entries)), line[:1500], flush=True)
    for h in runtime.reg().all():
        for i, e in enumerate(h.entries):
            if (h.uid, e.seq) not in seen:
                seen.add((h.uid, e.seq))
                print("SAY    NEW", told(h, i), flush=True)


def K_out():
    try:
        t = D.materials["Paint"].node_tree
        ad = t.animation_data
        return round(S.K.out().default_value, 4), [(f.data_path[-30:], [tuple(round(c, 3) for c in p.co) for p in f.keyframe_points]) for f in runtime_curves(ad)][:3]
    except Exception as e:
        return "?", repr(e)[:80]


def runtime_curves(ad):
    act = ad and ad.action
    if not act:
        return []
    if hasattr(act, "fcurves"):
        return list(act.fcurves)
    return [f for la in act.layers for st in la.strips for bag in st.channelbags for f in bag.fcurves]


from hindsight.bl.adapters import keyed


def num(rec):
    v = rec.get("tree", {}).get("node", {}).get("Value") if isinstance(rec, dict) else None
    return None if not isinstance(v, dict) or "out" not in v else ("%.4f" % v["out"]) + ("c" if "curve" in v else "")


def nums(vals):
    return next((num(v) for k, v in vals.items() if isinstance(v, dict) and str(k[1]).startswith("@mat:") and num(v)), None)


def owns():
    return [(num(r), {n: str(v)[:7] for n, v in o.items()}) for r, o in keyed._OWN.values()]


def wrap(name, before, after):
    f = getattr(keyed, name)

    def g(*a, **k):
        x = before(*a, **k)
        r = f(*a, **k)
        if x is not None:
            print("SAY  .", name, x, "=>", after(r, *a, **k), "own", owns(), "end", [(str(e[0])[:0] + str(getattr(e[0][0], "seq", "?")), e[0][1], e[1]) for e in keyed._END.values()], flush=True)
        return r
    setattr(keyed, name, g)


def ch(changes):
    return [(k[1][:12], num(a), num(b)) for k, (a, b) in changes.items()]


wrap("take_curves", lambda idb, uid, vals, new: (idb.name, nums(vals), nums(new)) if nums(new) else None, lambda r, idb, uid, vals, new: (r, nums(vals)))
wrap("own_numbers", lambda uid, vals, changes, new: (nums(vals), ch(changes)) if nums(new) and changes else None, lambda r, uid, vals, changes, new: ch(changes))
wrap("settle_curves", lambda uid, vals, k, nt, h: (num(vals[k]), K_out()[0]) if num(vals[k]) else None, lambda r, uid, vals, k, nt, h: (num(vals[k]), K_out()[0]))
ap0 = datarec.MeshState.apply_record if hasattr(datarec, "MeshState") else None
if ap0:
    def ap(self, r, fwd, *a, **k):
        was = nums(self.values)
        x = ap0(self, r, fwd, *a, **k)
        if was != nums(self.values):
            print("SAY  . apply_record", fwd, was, "=>", nums(self.values), flush=True)
        return x
    datarec.MeshState.apply_record = ap


from hindsight.bl.adapters import materials
import traceback as TB
for mod in (materials, keyed):
    def wrapw(f=mod._set_socket):
        def g(sock, v, *a, **k):
            r = f(sock, v, *a, **k)
            if sock.node.name == "Value" and n[0] > 100:
                print("SAY  . written", str(v)[:7], "|", " < ".join("%s:%s" % (x.name, x.lineno) for x in reversed(TB.extract_stack()[:-1]) if "hindsight" in x.filename)[:500], flush=True)
            return r
        return g
    mod._set_socket = wrapw()
done0, go0, frame0 = S.K.done, S.K.go, None


def done(*a):
    note("changed %s" % (a[:1],))
    r = done0(*a)
    note("done %s" % (a[:1],))
    return r


def go(p):
    r = go0(p)
    note("went %s" % p)
    return r


S.K.done, S.K.go = done, go
scene_of0 = S.scene_of


def scene_of(own):
    if own:
        raise SystemExit
    seen.clear()
    r = scene_of0(own)
    note("start")
    return r


S.scene_of = scene_of
try:
    S.test_no_act_changes_a_recorded_step()
    print("SAY GREEN", flush=True)
except SystemExit:
    print("SAY GREEN with Global history on", flush=True)
except BaseException as e:
    import traceback
    print("SAY RED", type(e).__name__, str(e)[:500].replace("\n", " "), [(os.path.basename(x.filename), x.lineno) for x in traceback.extract_tb(e.__traceback__)[-3:]], flush=True)
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
