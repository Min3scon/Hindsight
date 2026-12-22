"""Trace for #385 (not for merging): objects added, undone, saved, reopened: what the forward jump sees."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
from collections import Counter

import bpy
from tests import t1_gate_lib as L
from tests import test_bl_scene_links as S
from tests import test_bl_never_lost as N
from hindsight.bl import log, prefs, runtime, datarec, idmap
from hindsight.core import globaltl

D = bpy.data


def run(make):
    out = []

    def dump(tag):
        reg = runtime.reg()
        out.append(f"{tag}: max_seq={L.max_seq()}")
        n = Counter()
        for hid, h in reg.histories.items():
            n[(h.cursor, tuple(e.seq for e in h.entries), len(h.members), datarec._is_scene_uid(next(iter(h.members), "")))] += 1
        out.append("  hists (cursor, seqs, members, scene): " + str(sorted(n.items(), key=str))[:900])
        vis = runtime._visible_uids()
        groups = globaltl.global_groups(reg, vis)
        out.append(f"  groups={[[x[0] for x in g] for g in groups]} gpos={runtime._gpos(vis, groups)} vis={len(vis)}")
        out.append("  T objs (name, colls, fake): " + str([(o.name[2:], len(o.users_collection), o.use_fake_user)
                                                            for o in D.objects if o.name.startswith("T_")])[:700])
    keep = log.error_once, log.warn
    log.error_once = lambda key, text, exc=None: out.append("  ERROR " + str(text)[:200])
    log.warn = lambda text: out.append("  WARN " + str(text)[:200])
    try:
        S.setup()
        L.track_all()
        L.tick_like("baseline")
        s0 = L.max_seq()
        dump("baseline")
        make()
        L.tick_like("op 1")
        s1 = L.max_seq()
        dump("made")
        S.move_y()
        L.tick_like("op 2")
        dump("moved")
        L.goto_after(s0)
        dump("back at 0")
        path = os.path.join(tempfile.mkdtemp(prefix="hs_tr_"), "f.blend")
        for i in range(2):
            bpy.ops.wm.save_as_mainfile(filepath=path)
            dump(f"saved {i}")
            bpy.ops.wm.open_mainfile(filepath=path)
            prefs.FORCE["record_scope"] = "EVERYTHING"
            dump(f"opened {i}")
            for u, rec in (getattr(runtime.reg(), "saved", None) or {}).items():
                ob = idmap.find(u) or runtime.find_object(u)
                if ob is None or not isinstance(rec.get("values"), list):
                    continue
                was, now = {(x, y): v for x, y, v in rec["values"]}, datarec.capture(ob)
                for k in sorted(set(was) | set(now), key=str):
                    if was.get(k, "-") != now.get(k, "-"):
                        out.append(f"  DIFF {ob.name} {k}: {str(was.get(k, '-'))[:260]} NOW {str(now.get(k, '-'))[:260]}")
            out.append("  labels " + str(Counter(str(e.meta.get("label", getattr(e, "label", "")))[:30] for h in runtime.reg().histories.values() for e in h.entries))[:400])
        L.goto_after(s0)
        dump("goto 0")
        L.goto_after(s1)
        dump("goto 1")
    finally:
        log.error_once, log.warn = keep
    assert False, "TRACE\n" + "\n".join(out)


def plain():
    for n in ("T_EMPTY", "T_MESH"):
        ob = D.objects.new(n, D.meshes.new(n) if n == "T_MESH" else None)
        D.scenes["Scene"].collection.objects.link(ob)


def test_trace_plain():
    run(plain)


def test_trace_all():
    run(N.make_all)


if __name__ == "__main__":
    import tests.harness as H
    for _n, _f in list(globals().items()):
        if _n.startswith("test_"):
            H.run(_f)
    H.finish()
