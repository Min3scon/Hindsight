"""The multires shape while the slider is back, every place told, with the largest distance between the points (mr_bp = the play as it is on 29f8d4e8)."""
import os, sys, traceback
sys.path.insert(0, os.environ["HS_W"] + "/tests")
import bpy, hashlib
import numpy as np
from tests import harness as H
run0, fin0 = H.run, H.finish
H.run = H.finish = lambda *a: None
import mr_bp as B
H.run, H.finish = run0, fin0
from hindsight.bl import runtime, multires
from hindsight.core import globaltl
import mr_patch
C, PTS = bpy.context, {}
shapes0 = B.shapes


def points(o):
    me = o.evaluated_get(C.evaluated_depsgraph_get()).to_mesh()
    a = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", a)
    o.evaluated_get(C.evaluated_depsgraph_get()).to_mesh_clear()
    return a.reshape(-1, 3)


def shapes(glob, name="KA"):
    r = shapes0(glob, name)
    for t in r[0]:
        PTS.setdefault(t[3], points(bpy.data.objects[t[0]]))
    return r


B.shapes = shapes


def far(a, b):
    a, b = PTS[a], PTS[b]
    return "%d/%d points" % (len(a), len(b)) if len(a) != len(b) else "%.6f (%d over 0.001)" % (np.linalg.norm(a - b, axis=1).max(), (np.linalg.norm(a - b, axis=1) > .001).sum())


def short(s):
    return [(o[0], o[1], o[2][0], str(o[3])[-5:]) for o in s[0]]


def apart(s, w):
    w = {o[0]: o for o in w[0]}
    return {o[0]: far(o[3], w[o[0]][3]) for o in s[0] if o[0] in w and o != w[o[0]]}


def dig(raw):
    return hashlib.md5(raw).hexdigest()[:5]


def held(o):
    """What the object's own Multires data is now, and what the visit's base says."""
    b = multires._BASE.get(runtime.obj_uid(o))
    m = multires.modifier(o)
    return "mode " + o.mode + " lv %s verts-hash %s now %s base %s" % ((m.levels, m.sculpt_levels, m.render_levels, m.total_levels), dig(np.array([v.co[:] for v in o.data.vertices], np.float32).tobytes()),
        multires.hash_of(multires._mesh_bytes(o)).hex()[:5], b and b[0].hex()[:5]) if m else "-"


def steps():
    out = []
    for h in runtime.reg().all():
        for i, e in enumerate(h.entries):
            x = ""
            if (e.meta.get("extra") or {}).get("multires"):
                s = h.step(i)
                x = " mr " + " > ".join(multires.hash_of(multires.unpack(z.arrays[multires.MR_KEY])).hex()[:5] if z and multires.MR_KEY in z.arrays else str(z and sorted(z.arrays)[:3]) for z in (s.before, s.after))
            out.append("%s at %d: %s:%s:%s%s" % ((h.members or ["?"])[0][:4], h.cursor, globaltl._group_key(e), str(e.meta.get("label")).replace(" ", "_")[:22], e.meta.get("kind"), x))
    return " | ".join(out)


class K(B.Kinds):
    def do(self, act, label):
        r = super().do(act, label)
        print("SAY do", label, "slider", B.info(), short(self.scene()), held(bpy.data.objects["KA"]), "new", {k: [e.meta.get("label") for e in v] for k, v in r.items()}, flush=True)
        return r

    def look(self, tag, screen=None):
        n = len(self.bad)
        super().look(tag, screen)
        s = self.scene()
        w = self.want.get(self.key())
        print("SAY look", tag, "slider", B.info(), "key", self.key(), short(s), held(bpy.data.objects["KA"]), "SAME" if len(self.bad) == n else "BAD",
              "" if w is None or w == s else "APART %s" % apart(s, w), "" if screen is None or screen == s else "SCREEN APART %s" % apart(s, screen), flush=True)


B.Kinds = K
for glob in (False, True):
    print("SAY === global", glob, flush=True)
    try:
        bad = B.play_kind("multires", glob)
    except Exception:
        bad = [traceback.format_exc()[-600:].replace("\n", " | ")]
    print("SAY bad", len(bad), bad[:6], flush=True)
    try:
        print("SAY steps", steps(), flush=True)
    except Exception as e:
        print("SAY steps failed", repr(e), flush=True)
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
