"""Attack driver (throwaway branch brk/scenes): record real operators, save and reopen in the middle,
walk the global timeline in random jumps, compare every position with an independent snapshot."""
import os
import random
import sys
import tempfile
import time
import traceback

import bpy
import numpy as np

import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from hindsight.bl import prefs

C = bpy.context
TMP = tempfile.mkdtemp(prefix="brk_")


# ---- independent snapshot -------------------------------------------------------------------
def fcurves(act):
    if act is None:
        return []
    if hasattr(act, "layers") and len(act.layers):
        return [f for la in act.layers for st in la.strips for bag in st.channelbags for f in bag.fcurves]
    return list(getattr(act, "fcurves", []))


def anim(idb):
    ad = getattr(idb, "animation_data", None)
    if ad is None:
        return None
    out = {"action": ad.action.name if ad.action else None,
           "curves": sorted((f.data_path, f.array_index, tuple(tuple(k.co) + (k.interpolation,) for k in f.keyframe_points))
                            for f in fcurves(ad.action)),
           "drivers": sorted((f.data_path, f.array_index, f.driver.type, f.driver.expression,
                              tuple((v.name, v.type, tuple((t.id.name if t.id else None, t.data_path) for t in v.targets))
                                    for v in f.driver.variables)) for f in ad.drivers),
           "nla": [(t.name, t.mute, t.is_solo, [(s.name, s.action.name if s.action else None, s.frame_start, s.frame_end,
                                                 s.scale, s.repeat, s.blend_type, s.influence, s.mute) for s in t.strips])
                   for t in ad.nla_tracks]}
    return out if any(out.values()) else None


def tree(nt):
    if nt is None:
        return None
    return {"nodes": {n.name: (n.bl_idname, n.mute, tuple(round(x, 3) for x in n.location),
                               tuple((s.identifier, O._norm(s.default_value)) for s in n.inputs if hasattr(s, "default_value")))
                      for n in nt.nodes},
            "links": sorted((k.from_node.name, k.from_socket.identifier, k.to_node.name, k.to_socket.identifier) for k in nt.links)}


def keys(me):
    sk = getattr(me, "shape_keys", None)
    if sk is None:
        return None
    out = {"anim": anim(sk), "relative": sk.use_relative}
    for i, k in enumerate(sk.key_blocks):
        a = np.empty(len(k.data) * 3, np.float32)
        k.data.foreach_get("co", a)
        out[f"{i}:{k.name}"] = (O._digest(a), O._norm(k.value), k.mute, k.relative_key.name, k.vertex_group,
                                O._norm(k.slider_min), O._norm(k.slider_max))
    return out


def layer_tree(lc):
    return (lc.name, lc.exclude, lc.hide_viewport, lc.holdout, lc.indirect_only, tuple(layer_tree(c) for c in lc.children))


def deep(derived=True):
    C.view_layer.update()
    out = {"scenes": {}, "colls": {c.name: (c.hide_viewport, c.hide_render, c.hide_select, c.color_tag,
                                            tuple(c.instance_offset)) for c in C.scene.collection.children_recursive}}
    for sc in bpy.data.scenes:
        out["scenes"][sc.name] = dict(O.scene_state(sc), render=O.rna_dump(sc.render, 0), world=sc.world.name if sc.world else None,
                                      camera=sc.camera.name if sc.camera else None, frame=(sc.frame_start, sc.frame_end),
                                      view=O.rna_dump(sc.view_settings, 0),
                                      layers={v.name: layer_tree(v.layer_collection) for v in sc.view_layers})
    obs = {o.name_full: o for sc in bpy.data.scenes for o in sc.objects}
    out["obs"] = {}
    for n, ob in obs.items():
        st = O.object_state(ob, derived=derived)
        st["anim"] = anim(ob)
        d = ob.data
        if d is not None:
            st["dataname"] = d.name_full
            st["data_anim"] = anim(d) if hasattr(d, "animation_data") else None
            if ob.type not in {"MESH"}:
                st["data"] = O.rna_dump(d, 2, O.SKIP_PROPS | {"animation_data", "shape_keys", "edit_bones"})
            st["keys"] = keys(d)
        if ob.type == "ARMATURE":
            st["bones"] = {b.name: (O._norm(b.head_local), O._norm(b.tail_local), b.parent.name if b.parent else None)
                           for b in d.bones}
            st["pose"] = {b.name: O._norm(b.matrix_basis) for b in ob.pose.bones} if ob.pose else None
        st["mats"] = {s.material.name: (O.rna_dump(s.material, 0), tree(s.material.node_tree))
                      for s in ob.material_slots if s.material}
        st["groups"] = {m.node_group.name: tree(m.node_group) for m in ob.modifiers
                        if m.type == "NODES" and m.node_group}
        if ob.override_library is not None:
            st["override"] = True
        out["obs"][n] = st
    return out


def light():
    """For thousands of objects or millions of vertices: names, matrices, data, hide, mesh digests once per mesh."""
    obs = sorted(C.scene.objects, key=lambda o: o.name)
    out = {"obs": {o.name: (O._norm(o.matrix_basis), o.data.name if o.data else None, o.parent.name if o.parent else None,
                            o.hide_get(), o.hide_viewport, tuple(c.name for c in o.users_collection),
                            tuple(s.material.name if s.material else None for s in o.material_slots),
                            tuple(m.name for m in o.modifiers), tuple(g.name for g in o.vertex_groups)) for o in obs}}
    ms = {o.data.name: o for o in obs if o.type == "MESH"}
    out["mesh"] = {n: O.read_mesh(o, O.mesh_state) for n, o in ms.items()} if len(ms) < 50 else \
        {n: O._digest(O._legacy(o.data.vertices, "co", len(o.data.vertices) * 3, np.float32)) for n, o in ms.items()}
    return out


def say(line):
    """run_suite prints only the end of a file's output: keep every line in the folder CI uploads."""
    print(line)
    os.makedirs("ci-out", exist_ok=True)
    with open("ci-out/brk.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---- driver ---------------------------------------------------------------------------------
class Attack:
    def __init__(self, name, snap=deep, reopen=True):
        self.name, self.snap, self.reopen = name, snap, reopen
        self.faults, self.slow, self.skipped = {}, [], []

    def fault(self, phase, i, a, b):
        for d in O.diff(a, b)[:40]:
            path = d.split(":")[0] if d.startswith("/scenes") else "/".join(d.split(":")[0].split("/")[:7])
            self.faults.setdefault((phase, path), [0, i, d])[0] += 1

    def crash(self, phase, i):
        tb = traceback.format_exc().strip().splitlines()
        t = sys.exc_info()[2]
        while t:
            if t.tb_frame.f_code.co_name == "_crossings":
                v = t.tb_frame.f_locals; h = v["h"]
                say(f"CROSS {self.name} {phase} {i} | cursor={h.cursor} pos={v['pos']} entries={len(h.entries)} of {[getattr(e, 'label', '') for e in h.entries][-4:]}")
            t = t.tb_next
        where = next((x.strip() for x in reversed(tb) if "hindsight" in x and x.strip().startswith("File")), "")
        self.faults.setdefault((phase, tb[-1][:160]), [0, i, tb[-1][:110] + " AT " + where[-110:]])[0] += 1

    def timed(self, what, fn):
        t = time.perf_counter()
        fn()
        dt = time.perf_counter() - t
        if dt > 1.0:
            self.slow.append((round(dt, 2), what))

    def go(self, seq):
        sp = C.scene.hindsight
        if not sp.use_global:
            sp.use_global = True
        L.goto_after(seq)

    def run(self, setup, ops):
        H.fresh()
        setup()
        L.track_all()
        L.tick_like("setup")
        states, seqs, labels = [self.snap()], [L.max_seq()], ["the start"]
        half = len(ops) // 2
        for i, (label, fn) in enumerate(ops):
            try:
                fn()
            except Exception as e:           # the attack's own mistake or a poll that fails without a window
                self.skipped.append(f"{label}: {str(e).strip()[:110]}")
                if C.mode != "OBJECT" and C.active_object:
                    bpy.ops.object.mode_set(mode="OBJECT")
            try:
                self.timed(f"record {label}", lambda: L.tick_like(label))
            except Exception:
                self.crash("record", label)
            s = self.snap()
            if L.max_seq() == seqs[-1] and s != states[-1]:
                self.fault("NOT RECORDED", label, states[-1], s)
                states[-1] = s                 # carry on from here
                continue
            states.append(s); seqs.append(L.max_seq()); labels.append(label)
            if i == half and self.reopen:
                p = os.path.join(TMP, self.name + ".blend")
                try:
                    self.timed("save", lambda: bpy.ops.wm.save_as_mainfile(filepath=p))
                    self.timed("open", lambda: bpy.ops.wm.open_mainfile(filepath=p))
                except Exception:
                    self.crash("save/open", label)
                prefs.FORCE["record_scope"] = "EVERYTHING"
                now = self.snap()
                if now != s:
                    self.fault("REOPEN", label, s, now)
                    states[-1] = now
        self.seqs = seqs
        n = len(states)
        order = random.Random(5).sample(range(n), n) + random.Random(6).sample(range(n), n) + [0, n - 1, 0, n - 1]
        prev = n - 1
        for i in order:
            try:
                self.timed(f"jump {prev}->{i}", lambda: self.go(seqs[i]))
            except Exception:
                self.crash("jump", f"{labels[prev]} -> {labels[i]}")
            got = self.snap()
            if got != states[i]:
                self.fault("JUMP", f"{prev}->{i} ({labels[i]})", states[i], got)
            prev = i
        say(f"CASE {self.name} steps={n - 1} jumps={len(order)} v={bpy.app.version_string}")
        for s in self.skipped:
            say(f"OPSKIP {self.name} | {s}")
        for dt, w in sorted(self.slow, reverse=True)[:8]:
            say(f"SLOW {self.name} | {dt}s | {w}")
        say(f"SLOWCOUNT {self.name} {len(self.slow)}")
        for (phase, path), (k, i, d) in list(self.faults.items())[:14]:
            say(f"BROKE {self.name} | {phase} x{k} | first at {i} | {d[:260]}")
        if len(self.faults) > 14:
            say(f"BROKE {self.name} | ... {len(self.faults) - 14} more kinds")
        assert not self.faults, f"{self.name}: {len(self.faults)} kinds of difference"
        say(f"HELD {self.name}")


# ---- small helpers for the cases ------------------------------------------------------------
def ob(name):
    return bpy.data.objects[name]


def sel(*names):
    for o in C.view_layer.objects:
        o.select_set(o.name in names)
    if names:
        C.view_layer.objects.active = C.view_layer.objects[names[0]]


def edit(name, fn, select="SELECT"):
    sel(name)
    H.enter(ob(name), "EDIT")
    bpy.ops.mesh.select_all(action=select) if ob(name).type == "MESH" else None
    fn()
    L.tick_like("edit " + name)
    H.enter(ob(name), "OBJECT")


def on(names, fn):
    def go():
        sel(*names)
        fn()
    return go


def setp(get, prop, val):
    return lambda: setattr(get(), prop, val)


def stroke(name, seed, n=50, channel="position"):
    def go():
        sel(name)
        H.enter(ob(name), "SCULPT")
        H.fake_stroke(ob(name), seed, n, channel)
        H.commit(ob(name))
        H.enter(ob(name), "OBJECT")
    return go


def cube(name, loc=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    C.active_object.name = name
    C.active_object.data.name = name + "Mesh"


def main(case, **kw):
    from tests import brk_cases
    setup, ops, opts = getattr(brk_cases, case)()
    fn = lambda: Attack(case, **opts).run(setup, ops)
    fn.__name__ = "brk_" + case
    H.run(fn)
    H.finish()
