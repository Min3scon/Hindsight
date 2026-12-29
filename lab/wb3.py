"""wb3.py probe | kinds   (lab): one process per row, product beside base"""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.abspath(os.path.dirname(__file__))
ME = os.path.abspath(__file__)
P, B = (os.environ.get("HS_W"), os.environ.get("HS_ENG")), (os.environ.get("HS_BASE"), os.environ.get("HS_BASE_ENG"))
PROBE = ["fake:with Fake User", "anim"]
KINDS = ["mat by node", "mat by modifier", "node group", "image", "light", "light swapped", "action", "action given", "mat by slot"]


def child(a):
    sys.path[:0] = [os.getcwd(), HERE]
    import bpy
    import test_bl_world_back as T
    from hindsight.bl import datarec, runtime
    D, C = bpy.data, bpy.context
    M = datarec.MISSING
    n = lambda: len(runtime._groups(runtime._visible_uids()))

    def say(*x):
        print("ROW", *x, flush=True)

    def recs(last=99):
        out = []
        for h in runtime.reg().histories.values():
            for i in range(len(h.entries)):
                out.append((h.entries[i].seq, [p[:12] + ("+" if o is M else "-" if w is M else "") for r in h.step(i).records for p, (o, w) in r.changes.items()]))
        return sorted(out)[-last:]

    def start():
        T.H.fresh()
        T.seeded(1)
        T.prefs.FORCE["record_scope"] = "EVERYTHING"
        o = D.objects.new("O", D.meshes.new("M"))
        C.scene.collection.objects.link(o)
        return o

    def begin():
        T.L.track_all()
        datarec.finish_operation("start")
        C.scene.hindsight.use_global = True

    def worlds():
        return [(w.name, w.users, w.use_fake_user) for w in D.worlds]
    if ":" in a[0]:
        kind, name = a[0].split(":")
        if kind == "fake":
            from hindsight.bl import adapters
            old, left = adapters.flush_loose_removals, [3]

            def told():
                q = dict(adapters._LOOSE_GONE)
                r = old()
                if q and left[0]:
                    left[0] -= 1
                    say("flush", {k[:6]: v for k, v in q.items()}, "after", worlds(), sorted(k[:12] for k in datarec.group_steps(True) if "orld" in k or "lw" in k or "not" in k), adapters.loose._recorded_loose())
                return r
            adapters.flush_loose_removals = told
            b = T.play(name, 1)
            adapters.flush_loose_removals = old
            rest = [x for x in b if not (len(x) == 7 and x[3] == x[6][0] and x[2] < 2)]
            say(len(b), "rows; not only the World kept too early:", len(rest), str(rest[:2])[:300])
        start()
        begin()
        for f in (T.move, *T.ACTS[name], T.move):
            T.act(f)
        say("steps", recs())
        end = n()
        flags = lambda: sorted(k[:12] for k in datarec.group_steps(True) if "world" in k or "lw" in k or "not held" in k) if P[0] in os.getcwd() else ""
        for p in (0, end, 1, 2, end):
            T.goto("global", p)
            say("place", p, worlds(), "count", n(), flags())
        if kind == "loose":
            path = os.path.join(tempfile.mkdtemp(), "w.blend")
            T.goto("global", end)
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            T.look()
            say("opened", worlds(), n())
            for p in (0, end, 1, 2, 0, 2, 1, end, 0, end - 1, end, *range(end, -1, -1), *range(end + 1)):
                T.goto("global", p)
                if n() != end:
                    say("a step nobody made at", p, recs(2), worlds())
                    break
    elif a[0] == "anim":
        o = start()
        s = C.scene
        s["p"] = 1.0
        for f, v in ((1, 1.0), (20, 20.0)):
            s["p"] = v
            s.keyframe_insert('["p"]', frame=f)
            s.gravity[0] = v
            s.keyframe_insert("gravity", index=0, frame=f)
            o.location.y = v
            o.keyframe_insert("location", index=1, frame=f)
        s.render.driver_add("resolution_percentage").driver.expression = "frame + 10"
        s["q"] = 0.0
        s.driver_add('["q"]').driver.expression = "frame * 2"
        s.frame_set(1)
        begin()
        now = lambda: (s.frame_current, round(s["p"], 2), round(s["q"], 2), round(s.gravity[0], 2), s.render.resolution_percentage, s.world and s.world.name)
        T.act(T.move)
        say("start", now(), n())
        s.frame_set(10)
        T.look()
        datarec.finish_operation("frame")
        T.look()
        say("frame 10", now(), "steps", n())
        T.act(T.S)
        say("a World: steps", n(), recs(1))
        for i in range(n()):
            pass
        T.act(T.T)
        end = n()
        for p in (0, end, 1, 2, end):
            T.goto("global", p)
            say("place", p, now(), "count", n())
        s.frame_set(15)
        T.look()
        for p in (1, end):
            T.goto("global", p)
            say("frame 15, place", p, now(), "count", n())
    else:
        o = start()
        name = a[0]
        gn = D.node_groups.new("Pre", "GeometryNodeTree")
        gn.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        inp = gn.interface.new_socket("Ma", in_out="INPUT", socket_type="NodeSocketMaterial")
        sm = gn.nodes.new("GeometryNodeSetMaterial")
        md = o.modifiers.new("G", "NODES")
        md.node_group = gn
        base = D.materials.new("Base")
        base.use_nodes = True
        o.data.materials.append(base)
        tex = base.node_tree.nodes.new("ShaderNodeTexImage")
        li = D.objects.new("Li", D.lights.new("Old", "POINT"))
        C.scene.collection.objects.link(li)
        begin()

        def new_mat():
            m = D.materials.new("New")
            m.use_nodes = True
            m.diffuse_color = (0.25, 0.5, 0.75, 1)
            return m

        def new_group():
            g = D.node_groups.new("New", "GeometryNodeTree")
            g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
            g.nodes.new("GeometryNodeMeshCube").name = "Cu"
            return g

        def do():
            x = D.objects["O"]
            if name == "mat by node":
                sm.inputs["Material"].default_value = new_mat()
            elif name == "mat by modifier":
                x.modifiers["G"][inp.identifier] = new_mat()
            elif name == "node group":
                x.modifiers["G"].node_group = new_group()
            elif name == "image":
                i = D.images.new("New", 4, 4)
                i.generated_color = (0.25, 0.5, 0.75, 1)
                tex.image = i
            elif name == "light":
                l = D.lights.new("New", "SPOT")
                l.energy = 7
                C.scene.collection.objects.link(D.objects.new("NewO", l))
            elif name == "light swapped":
                l = D.lights.new("New", "POINT")
                l.energy = 7
                D.objects["Li"].data = l
            elif name == "action":
                x.location.z = 3
                x.keyframe_insert("location", index=2, frame=1)
            elif name == "action given":
                k = D.objects.new("tmp", None)
                k.keyframe_insert("location", index=2, frame=1)
                act = k.animation_data.action
                D.objects.remove(k)
                x.animation_data_create().action = act
            elif name == "mat by slot":
                x.data.materials[0] = new_mat()

        def shows():
            x, g = D.objects["O"], D.node_groups.get("Pre")
            if name == "mat by node":
                m = next(q for q in g.nodes if q.bl_idname == "GeometryNodeSetMaterial").inputs["Material"].default_value
            elif name == "mat by modifier":
                m = x.modifiers["G"].get(inp_id)
            elif name == "node group":
                m = x.modifiers["G"].node_group
                return m and (m.name, sorted(q.name for q in m.nodes))
            elif name == "image":
                m = next(q for q in D.materials["Base"].node_tree.nodes if q.type == "TEX_IMAGE").image
                return m and (m.name, [round(v, 2) for v in m.generated_color])
            elif name.startswith("light"):
                q = D.objects.get("NewO" if name == "light" else "Li")
                return q and (q.data.name, q.data.type, q.data.energy)
            elif name.startswith("action"):
                q = x.animation_data and x.animation_data.action
                return q and (q.name, [round(v, 2) for v in q.frame_range])
            else:
                m = x.data.materials[0]
            return m and (m.name, [round(v, 2) for v in m.diffuse_color], m.node_tree and len(m.node_tree.nodes))
        inp_id = inp.identifier
        was = [shows()]
        for f in (T.move, do, T.T, T.move):
            T.act(f)
            was.append(shows())
        end = n()
        bad = [] if end == 4 else [("steps", end)]
        for p in (0, end, 1, 2, end, 0, 1, 2, 3, 4):
            T.goto("global", p)
            if end == 4 and shows() != was[p]:
                bad.append((p, shows(), "not", was[p]))
        if n() != end:
            bad.append(("steps nobody made", n(), end))
        say("KIND", name, "RED" if bad else "green", len(bad), str(bad[:3])[:400], recs()[1:2] if bad else "")
    sys.stdout.flush()
    os._exit(0)


def main(a):
    if a[0] in ("acts", "old"):
        import wb2
        return wb2.main(a)
    import bpy
    v = bpy.app.version_string.split()[0]

    def one(j):
        who, t, x = j
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((*t, HERE)), PYTHONHASHSEED="1", HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        q = subprocess.run([sys.executable, "-u", ME, "child", x], cwd=t[0], env=env, capture_output=True, text=True, errors="replace", timeout=900)
        rows = [r[4:] for r in q.stdout.splitlines() if r.startswith("ROW ")]
        return "".join(f"{v} {who} {x} | {r}\n" for r in rows + ([] if q.returncode == 0 else ["rc " + str(q.returncode) + repr((q.stdout + q.stderr)[-500:])]))
    with ThreadPoolExecutor(4) as ex:
        for x in ex.map(one, [(w, t, x) for x in (PROBE if a[0] == "probe" else KINDS) for w, t in (("PRODUCT", P), ("BASE", B))]):
            print(x, end="", flush=True)


if __name__ == "__main__":
    child(sys.argv[2:]) if sys.argv[1] == "child" else main(sys.argv[1:])
