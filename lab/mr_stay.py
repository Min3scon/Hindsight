"""test_bl_steps_stay with Global history on: after every act, what each object really has beside what the record says it has; and what every step made by the slider holds."""
import os, sys, traceback
sys.path.insert(0, os.environ["HS_W"] + "/tests")
import bpy
from tests import harness as H
from tests import test_bl_steps_stay as S
from hindsight.bl import runtime, datarec, idmap
import mr_patch
D, acts = bpy.data, []


def short(v):
    return str(v).replace("\n", " ")[:90]


def told(h, i):
    e, s = h.entries[i], h.step(i)
    out = ["%s of %s '%s' %s extra %s" % (e.seq, h.members[0][:4], e.meta.get("label"), e.meta.get("kind"), {k: v for k, v in (e.meta.get("extra") or {}).items() if not k.startswith("_") and k != "snapshots"})]
    for r in getattr(s, "records", None) or ():
        for k, ch in r.changes.items():
            out.append("%s %s: %s -> %s" % (r.adapter if hasattr(r, "adapter") else "?", k, short(ch[0]), short(ch[1])))
    for d in getattr(s, "deltas", None) or ():
        out.append("mesh %s" % (d.key,))
    if getattr(s, "before", None) is not None:
        out.append("whole %s -> %s" % (s.before.counts, s.after.counts))
    return " ; ".join(out)[:1200]


def unlike():
    """What is on Box and is not in its state: (value, state, on it)."""
    o = D.objects.get("Box")
    if o is None:
        return "no Box"
    uid = runtime.obj_uid(o)
    st = runtime._STATES.get(uid)
    if st is None:
        return "no state"
    out = []
    try:
        now = datarec.capture(o)
        if now is not None:
            for k, ch in datarec._diff(st.values, now, {}).items():
                out.append("%s: %s | %s" % (k, short(ch[0]), short(ch[1])))
    except Exception as e:
        out.append("read failed " + repr(e)[:150])
    a = st.arrays.get("position|POINT|FLOAT_VECTOR") if hasattr(st, "arrays") else None
    x = o.data.vertices[0].co[0]
    out.append("x0 mesh %.3f state %s" % (x, None if a is None else "%.3f" % float(a.reshape(-1)[0])))
    out.append("bevel %.3f" % o.modifiers["Bevel"].width if "Bevel" in o.modifiers else "no bevel")
    return " ; ".join(out)[:700]


def where():
    return " ".join("%s:%d/%d" % (h.members[0][:4], h.cursor, len(h.entries)) for h in runtime.reg().all())


seen = set()


def note(tag):
    new = [(h, i) for h in runtime.reg().all() for i, e in enumerate(h.entries) if (h.uid, e.seq) not in seen]
    print("SAY", len(acts), tag, "| info", runtime.scrub_info(bpy.context) and {k: runtime.scrub_info(bpy.context)[k] for k in ("pos", "len")}, where(), "| undo", datarec.can_push() if hasattr(datarec, "can_push") else "", "| Box", unlike(), flush=True)
    for h, i in new:
        seen.add((h.uid, h.entries[i].seq))
        print("SAY    NEW", told(h, i), flush=True)


done0, go0, undo0 = S.K.done, S.K.go, None


def done(*a):
    note("before done %s" % (a[:1],))
    r = done0(*a)
    acts.append(a[0] if a else "-")
    note("after done %s" % (a[:1],))
    return r


def go(p):
    note("before go %s" % p)
    r = go0(p)
    note("after go %s" % p)
    return r


S.K.done, S.K.go = done, go
scene_of0 = S.scene_of


def scene_of(own):
    seen.clear()
    print("SAY === own", own, flush=True)
    return scene_of0(own)


S.scene_of = scene_of
try:
    S.test_no_act_changes_a_recorded_step()
    print("SAY GREEN", flush=True)
except BaseException as e:
    print("SAY RED", type(e).__name__, str(e)[:700].replace("\n", " "), flush=True)
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
