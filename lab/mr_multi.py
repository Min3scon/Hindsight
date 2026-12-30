"""The multires shape while the slider is back, every place told."""
import os, sys, traceback
sys.path.insert(0, os.environ["HS_W"] + "/tests")
import bpy
from tests import harness as H
run0, fin0 = H.run, H.finish
H.run = H.finish = lambda *a: None
from tests import test_bl_back_place as B
H.run, H.finish = run0, fin0
from hindsight.bl import runtime
from hindsight.core import globaltl
import mr_patch
C = bpy.context


def short(s):
    return [(o[0], o[1], o[2][0], str(o[3])[-5:]) for o in s[0]]


def steps():
    return " | ".join("%s at %d: %s" % ((h.members or ["?"])[0][:4], h.cursor, " ".join("%s:%s:%s%s" % (
        globaltl._group_key(e), str(e.meta.get("label")).replace(" ", "_")[:22], e.meta.get("kind"), " mr" if (e.meta.get("extra") or {}).get("multires") else "") for e in h.entries)) for h in runtime.reg().all())


class K(B.Kinds):
    def do(self, act, label):
        r = super().do(act, label)
        print("SAY do", label, "global", C.scene.hindsight.use_global, "slider", B.info(), short(self.scene()), "new", {k: [e.meta.get("label") for e in v] for k, v in r.items()}, flush=True)
        return r

    def look(self, tag, screen=None):
        n = len(self.bad)
        super().look(tag, screen)
        s = self.scene()
        print("SAY look", tag, "slider", B.info(), "key", self.key(), short(s), "SAME" if len(self.bad) == n else "BAD want " + str(short(self.want[self.key()]) if self.key() in self.want else None)
              + (" screen want " + str(short(screen)) if screen is not None and screen != s else ""), flush=True)


B.Kinds = K
for glob in (False, True):
    print("SAY === global", glob, flush=True)
    try:
        bad = B.play_kind("multires", glob)
    except Exception:
        bad = [traceback.format_exc()[-600:].replace("\n", " | ")]
    print("SAY bad", len(bad), bad[:6], flush=True)
    print("SAY steps", steps(), flush=True)
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
