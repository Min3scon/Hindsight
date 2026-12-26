"""linux-901o: which kinds hold a path, does Blender turn it at the opening, is an object made again right without / with the block.
Every path property (by its RNA subtype) of every modifier type is set, and the objects' data and node groups by hand."""
import os, subprocess, sys
if "GO" not in os.environ:
    for how, w, e in (("without", "HS_W", "HS_ENG"), ("with", "HS_BASE", "HS_BASE_ENG")):
        w, e = os.environ[w], os.environ[e]
        r = subprocess.run([sys.executable, os.path.abspath(__file__)], env=dict(os.environ, GO=how, PYTHONPATH=w + os.pathsep + e, PYTHONIOENCODING="utf-8"), cwd=w, capture_output=True, text=True, encoding="utf-8", errors="replace")
        for l in (r.stdout + r.stderr).splitlines():
            if l.startswith("RESULT"): print("SUM", how, l[:420], flush=True)
        print("SUM", how, "exit", r.returncode, flush=True)
        import collections, re
        for l, n in collections.Counter(re.findall(r"^\w+Error.*", r.stdout + r.stderr, re.M)).most_common(4): print("SUM", how, "ERR", n, l[:200], flush=True)
    os._exit(0)
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import datarec, idmap
print("RESULT", hindsight.__file__, bpy.app.version_string, flush=True)
P = T.PATHS[0] + "zz"
ON = [False]
FLAT = P.replace("\\", "/")
def walk(s, at="", deep=0):
    for p in s.bl_rna.properties:
        if p.identifier in ("rna_type", "id_data"): continue
        try: v = getattr(s, p.identifier)
        except Exception: continue
        if p.type == "STRING" and p.subtype in ("FILE_PATH", "DIR_PATH", "FILE_NAME"): yield s, p.identifier, at + p.identifier, p.is_readonly
        elif deep < 4 and p.type == "POINTER" and v is not None and not isinstance(v, bpy.types.ID): yield from walk(v, at + p.identifier + ".", deep + 1)
        elif deep < 4 and p.type == "COLLECTION" and not isinstance(p.fixed_type, bpy.types.ID):
            try: some = list(v[:2])
            except Exception: some = []
            for x in some:
                if not isinstance(x, bpy.types.ID): yield from walk(x, at + p.identifier + "[].", deep + 1)
def leaves(v, at=""):
    if isinstance(v, dict): return [x for k, w in v.items() for x in leaves(w, f"{at}.{k}")]
    if isinstance(v, (list, tuple)): return [x for i, w in enumerate(v) for x in leaves(w, f"{at}[{i}]")]
    return [(at, v)] if isinstance(v, str) and v.replace("\\", "/").startswith(FLAT) else []
def held(): return [(at, v) for k, w in datarec._state(idmap.uid_of(bpy.data.objects["Cube"])).values.items() for at, v in leaves(w, ":".join(k))]
def cube(): bpy.ops.mesh.primitive_cube_add()
def named(ob): bpy.context.scene.collection.objects.link(ob); return ob
def mod(kind):
    def make():
        cube()
        m = bpy.context.object.modifiers.new("m", kind)
        if kind == "FLUID": m.fluid_type = "DOMAIN"
        if kind == "NODES":
            g = m.node_group = bpy.data.node_groups.new("g", "GeometryNodeTree")
            g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"); g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
            g.links.new(g.nodes.new("NodeGroupInput").outputs[0], g.nodes.new("NodeGroupOutput").inputs[0])
            if hasattr(bpy.types, "GeometryNodeBake"): g.nodes.new("GeometryNodeBake")
        if kind == "DYNAMIC_PAINT":
            with bpy.context.temp_override(object=bpy.context.object): bpy.ops.dpaint.type_toggle(type="CANVAS")
        bpy.context.view_layer.update()
        for s, name, at, ro in walk(m):
            if not ro: setattr(s, name, P)
    return make
def text_socket():
    cube()
    m = bpy.context.object.modifiers.new("m", "NODES")
    g = m.node_group = bpy.data.node_groups.new("g", "GeometryNodeTree")
    s = g.interface.new_socket("File", in_out="INPUT", socket_type="NodeSocketString")
    try: s.subtype = "FILE_PATH"
    except Exception as e: print("RESULT  no file socket", repr(e)[:80])
    s.default_value = P
    try: m[s.identifier] = P
    except Exception: getattr(m.properties.inputs, s.identifier).value = P
def image_socket():
    cube()
    m = bpy.context.object.modifiers.new("m", "NODES")
    g = m.node_group = bpy.data.node_groups.new("g", "GeometryNodeTree")
    s = g.interface.new_socket("I", in_out="INPUT", socket_type="NodeSocketImage")
    i = bpy.data.images.new("i", 4, 4); i.source = "FILE"; i.filepath = P
    try: m[s.identifier] = i
    except Exception: getattr(m.properties.inputs, s.identifier).value = i
def volume():
    v = bpy.data.volumes.new("v"); v.filepath = P
    named(bpy.data.objects.new("Cube", v))
def picture():
    i = bpy.data.images.new("i", 4, 4); i.source = "FILE"; i.filepath = P
    o = named(bpy.data.objects.new("Cube", None)); o.empty_display_type = "IMAGE"; o.data = i
def sequence():
    cube()
    f = os.path.join(os.path.dirname(T.F), "c.abc")
    bpy.ops.wm.alembic_export(filepath=f, start=1, end=2)
    with bpy.context.temp_override(): bpy.ops.cachefile.open(filepath=f)
    m = bpy.context.object.modifiers.new("m", "MESH_SEQUENCE_CACHE"); m.cache_file = bpy.data.cache_files[0]; m.cache_file.filepath = P
def rigid():
    cube(); bpy.ops.rigidbody.object_add()
MORE = {"file text of a node group": text_socket, "image of a node group": image_socket, "volume object": volume, "picture empty": picture, "Mesh Sequence Cache file": sequence, "rigid body": rigid}
def case(name, make):
    T.fresh(); make(); T.tick(); bpy.context.scene.frame_end = 77; T.tick()
    before = held()
    T.reopen()
    now = [v for a, v in held()]
    bpy.data.objects["Cube"].location = (1, 2, 3); T.tick()
    was, out = T.steps(), []
    for at in (0, 1, T.END, 0, T.END):
        T.slider(at)
        ob = bpy.data.objects.get("Cube")
        if ob is not None: ob.update_tag()
        T.tick(); s = T.steps()
        if s != was: out.append((at, "cut", [x[2] for x in was if x not in s], "made", [x[2] for x in s if x not in was])); was = s
    ok = tuple(bpy.data.objects["Cube"].location) == (1, 2, 3)
    print("RESULT", name, "| recorded in", [a for a, v in before] or "nothing of the object", "| turned at opening", sum(v != P for v in now), "of", len(now), "|", "RED" if out or not ok else "green", out[:2], "" if ok else "CHANGE LOST", flush=True)
def leaf(a, b, at=""):
    if type(a) is type(b) and isinstance(a, dict):
        return next((x for k in a.keys() | b.keys() if (x := leaf(a.get(k), b.get(k), f"{at}.{k}"))), None)
    if type(a) is type(b) and isinstance(a, (list, tuple)) and len(a) == len(b):
        return next((x for i, (p, q) in enumerate(zip(a, b)) if (x := leaf(p, q, f"{at}[{i}]"))), None)
    return None if a == b else f"{at}: {str(a)[:40]!r} -> {str(b)[:40]!r}"
diff, commit, last = datarec._diff, datarec._commit, {}
def my_diff(old, new, hidden=None):
    out = diff(old, new, hidden)
    if out: last.clear(); last.update({k[1]: leaf(*v) if isinstance(v, tuple) and len(v) == 2 else v for k, v in out.items()})
    return out
def my_commit(label, uids, mesh, settled=False):
    last.clear()
    out = commit(label, uids, mesh, settled)
    if out and ON[0]: print("RESULT   trace", [(k[:14], str(v)[:150]) for k, v in list(last.items())[:3]], flush=True)
    return out
datarec._diff, datarec._commit = my_diff, my_commit
def bare():
    cube()
    m = bpy.context.object.modifiers.new("m", "NODES")
    g = m.node_group = bpy.data.node_groups.new("g", "GeometryNodeTree")
    g.interface.new_socket("F", in_out="INPUT", socket_type="NodeSocketFloat")
def usual():
    cube()
    m = bpy.context.object.modifiers.new("m", "NODES")
    g = m.node_group = bpy.data.node_groups.new("g", "GeometryNodeTree")
    for io in ("INPUT", "OUTPUT"): g.interface.new_socket("Geometry", in_out=io, socket_type="NodeSocketGeometry")
    g.links.new(g.nodes.new("NodeGroupInput").outputs[0], g.nodes.new("NodeGroupOutput").inputs[0])
def folder():
    usual(); bpy.context.object.modifiers["m"].bake_directory = P
def baked():
    usual(); bpy.context.object.modifiers["m"].node_group.nodes.new("GeometryNodeBake")
for turnedpath in (True, False):
    P = T.PATHS[0] + "zz" if turnedpath else FLAT
    for name, make in (("bare", bare), ("usual", usual), ("folder", folder), ("baked", baked), ("text", text_socket)):
        ON[0] = True
        try: case(f"{name} {'turned' if turnedpath else 'own'}", make)
        except Exception as e: print("RESULT", name, "ERROR", repr(e)[:170], flush=True)
print("RESULT end", flush=True); os._exit(0)
found = []
for kind in [i.identifier for i in bpy.types.Modifier.bl_rna.properties["type"].enum_items]:
    T.fresh(); cube()
    try:
        m = bpy.context.object.modifiers.new("m", kind)
        if m is None: continue
        if kind == "FLUID" and "FLUID" not in found: m.fluid_type = "DOMAIN"
        bpy.context.view_layer.update()
        ps = [at + (" (read-only)" if ro else "") for s, n, at, ro in walk(m)]
    except Exception as e: print("RESULT kind", kind, "ERROR", repr(e)[:90], flush=True); continue
    if ps: found.append(kind); print("RESULT kind", kind, sorted(set(ps)), flush=True)
for name, make in [(k, mod(k)) for k in dict.fromkeys(found + ["NODES", "DYNAMIC_PAINT"])] + list(MORE.items()):
    try: case(name, make)
    except Exception as e: print("RESULT", name, "ERROR", repr(e)[:170], flush=True)
print("RESULT end", flush=True); os._exit(0)
