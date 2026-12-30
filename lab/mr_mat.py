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
