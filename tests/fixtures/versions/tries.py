"""Throwaway: tries for the jump in a file of another version. make OUT | pass IN OUT | check IN"""
import glob, hashlib, json, os, sys, traceback
sys.path.insert(0, os.getcwd())
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
C = bpy.context
V = "%d.%d" % bpy.app.version[:2]
ARGS = sys.argv[sys.argv.index("--") + 1:]
RES = {}


PLACED = []


def short(st):
    d = [f"{c.channel} {getattr(c, 'count', '')}" if hasattr(c, "channel") else str(c)[:80] for c in st.deltas][:4]
    r = []
    for x in st.records[:4]:
        r += [f"{x.adapter}:{k} {str(v[0])[:90]} -> {str(v[1])[:90]}" for k, v in list(x.changes.items())[:4]]
    o = idmap.find(st.target)
    return f"[{st.seq} {st.label!r} {st.mode} {st.kind} on {o.name if o else 'gone ' + st.target[:6]} extra {[k for k in st.extra]} deltas {d} records {len(st.records)}: {r}]"


_real = runtime.step_payload


def _payload(entry):
    PLACED.append(short(entry.step))
    return _real(entry)


runtime.step_payload = _payload


def steps():
    return sorted(e.seq for h in runtime.reg().histories.values() for e in h.entries)


def select():
    LAST[0] = pending() or LAST[0]
    datarec.finish_operation("Select")


LAST = [[]]


def pending():
    """What the next comparison would take for a change, per datablock"""
    C.view_layer.update()
    out = []
    for u in datarec.tracked_uids():
        i = idmap.find(u)
        held = datarec._state(u).values
        d = datarec._diff(held, datarec.capture(i)) if i is not None else {}
        if d:
            out.append(f"{type(i).__name__} {i.name} held {len(held)} differs {len(d)}: " + "; ".join(
                f"{k[0]}:{k[1]} {str(a)[:40]} -> {str(b)[:40]}" for k, (a, b) in list(d.items())[:5]))
    return out


def snap():
    out = {}
    for o in bpy.data.objects:
        w = b""
        if o.type == "MESH":
            co = np.empty(len(o.data.vertices) * 3, "f4"); o.data.vertices.foreach_get("co", co)
            w = co.round(4).tobytes() + repr([[(g.group, round(g.weight, 4)) for g in v.groups] for v in o.data.vertices]).encode()
        out[o.name] = [[round(x, 4) for x in o.location], hashlib.md5(w).hexdigest()[:8], sorted(s.name for s in o.users_scene)]
    return out


def is_global():
    return bool(runtime.global_on(C)) if hasattr(runtime, "global_on") else GLOB[0]


GLOB = [True]


def lines():
    """(object or None, number of steps) of every slider there is"""
    if GLOB[0]:
        return [(None, len(steps()))]
    out = []
    for o in list(C.view_layer.objects):
        h = runtime.reg().histories.get(idmap.uid_of(o))
        if h is not None and h.entries:
            out.append((o.name, len(h.entries)))
    return out


def go(name, g, final=True, more=False):
    LAST[0] = []
    if name is not None:
        C.view_layer.objects.active = bpy.data.objects[name]
    runtime.goto(C, g, final, more)
    C.view_layer.update()


def make(out):
    os.makedirs(out, exist_ok=True)
    for sc in ("deleted", "otherscene"):
        for glob_on in (True,):
            for pos in ("start", "middle", "end"):
                H.fresh()
                ob = H.make_mesh(60, name="Head")
                ob.data.materials.append(bpy.data.materials.new("Skin"))
                lamp = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
                C.scene.collection.objects.link(lamp)
                col = bpy.data.collections.new("Side"); C.scene.collection.children.link(col)
                other = bpy.data.scenes.new("Other")
                C.view_layer.objects.active = ob; ob.select_set(True)
                datarec.set_file_tracked(True); runtime.set_global(C, glob_on); datarec.prime()
                for n in (0, 1):
                    g = ob.vertex_groups.get("Group") or ob.vertex_groups.new(name="Group")
                    g.add(list(range(n * 5, n * 5 + 20)), 0.3 + 0.1 * n, "REPLACE"); ob.data.update()
                    datarec.finish_operation("Paint")
                bpy.ops.object.duplicate(); datarec.finish_operation("Duplicate Objects")
                cp = C.view_layer.objects.active
                cp.location.x += 1.5; datarec.finish_operation("Move")
                if sc == "deleted":
                    bpy.data.objects.remove(ob); datarec.finish_operation("Delete")
                elif sc == "otherscene":
                    other.collection.objects.link(cp); C.scene.collection.objects.unlink(cp)
                    C.view_layer.objects.active = ob; datarec.finish_operation("Link")
                else:
                    col.objects.link(cp); C.scene.collection.objects.unlink(cp)
                    if sc == "hidden":
                        col.hide_viewport = True
                    else:
                        C.view_layer.layer_collection.children["Side"].exclude = True
                    C.view_layer.objects.active = ob; datarec.finish_operation("Move to Collection")
                GLOB[0] = glob_on
                select()
                truth = {}
                for name, n in lines():
                    seen = []
                    for g in range(n + 1):
                        go(name, g); seen.append(snap())
                    truth[str(name)] = seen
                    go(name, {"start": 0, "middle": n // 2, "end": n}[pos])
                path = os.path.join(out, f"{V}_{sc}_{'on' if glob_on else 'off'}_{pos}.blend")
                bpy.ops.wm.save_as_mainfile(filepath=path, compress=True)
                json.dump({"glob": glob_on, "steps": steps(), "truth": truth, "pos": pos}, open(path + ".json", "w"))
    print("OUTCOMES made", V, len(glob.glob(out + "/*.blend")))


def opened(path):
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=path)
    C.view_layer.update()
    info = json.load(open(path + ".json"))
    GLOB[0] = info["glob"]
    if C.view_layer.objects.active is None:
        C.view_layer.objects.active = next((o for o in C.view_layer.objects if o.type == "MESH"), None)
    return info


def part(what, path, fn):
    try:
        bad = fn()
    except Exception as e:
        bad = "%s: %s @%s" % (type(e).__name__, e, traceback.extract_tb(e.__traceback__)[-1].lineno)
    r = RES.setdefault(what, [0, []])
    r[0] += 1
    if bad:
        r[1].append(os.path.basename(path)[:-6]); print("BAD", what, os.path.basename(path), str(bad)[:420]); print("STEP", PLACED[-2:]); print("WHY", LAST[0][:4] or "nothing differs")


def is_sub(want, got):
    want = [w for i, w in enumerate(want) if not i or w != want[i - 1]]
    it = iter(got)
    return next((i for i, w in enumerate(want) if not any(w == g for g in it)), None)


def check(path, out=None):
    PLACED.clear()
    info = opened(path)
    first = steps()
    print("LABELS", os.path.basename(path), [(e.seq, e.meta.get("label"), e.seq in info["steps"]) for h in runtime.reg().histories.values() for e in h.entries][:20])

    def kept():
        lost = set(info["steps"]) - set(first)
        return lost and f"opening lost {len(lost)}"
    part("open", path, kept)
    RES.setdefault("added at opening", [0, []])[0] += len(set(first) - set(info["steps"]))

    def around():
        for name, n in lines():
            seen = {}
            for g in [*range(n, -1, -1), *range(1, n + 1), n - 1, n - 1, 0, n]:
                go(name, g); now = snap()
                if seen.setdefault(g, now) != now:
                    was = seen[g]
                    return f"{name}: position {g} is another: " + "; ".join(f"{k} {was.get(k)} -> {now.get(k)}" for k in {*was, *now} if was.get(k) != now.get(k))
                select()
                if steps() != first:
                    return f"{name}: at {g} of {n}, {len(first)} steps became {len(steps())}"
            miss = is_sub(info["truth"].get(str(name), []), [seen[g] for g in sorted(seen)])
            if miss is not None:
                return f"{name}: state {miss} of the maker isn't there"
    part("around", path, around)

    def drag():
        opened(path); f = steps()
        for name, n in lines():
            for i, g in enumerate([n, n - 1, 0, 1, n, 0, n // 2]):
                go(name, g, False, i > 0)
            go(name, n // 2, True, True); select()
            if steps() != f:
                return f"{name}: {len(f)} steps became {len(steps())}"
    part("drag", path, drag)

    def painting():
        opened(path); f = steps()
        o = C.view_layer.objects.active
        if o is None or o.type != "MESH":
            return
        bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        name, n = next((l for l in lines() if l[0] in (None, o.name)), (None, 0))
        for g in (max(n - 1, 0), max(n - 2, 0), n):
            go(name, g); select()
        if steps() != f:
            return f"{len(f)} steps became {len(steps())}"
    part("in Weight Paint", path, painting)

    def undo():
        opened(path); f = steps()
        real = datarec.push_undo
        datarec.push_undo = lambda m='jump': bool(bpy.ops.ed.undo_push(message=m))
        try:
            for name, n in lines():
                go(name, n); a = snap()
                bpy.ops.ed.undo_push(message="start")
                go(name, n - 1); b = snap()
                bpy.ops.ed.undo(); C.view_layer.update(); select()
                if steps() != f:
                    return f"{name}: undo: {len(f)} steps became {len(steps())}"
                if snap() != a:
                    return f"{name}: undo didn't take the jump back"
                bpy.ops.ed.redo(); C.view_layer.update(); select()
                if steps() != f or snap() != b:
                    return f"{name}: redo: {len(f)} -> {len(steps())}, same={snap() == b}"
        finally:
            datarec.push_undo = real
    part("undo right after", path, undo)

    def change():
        for back in (1, 2):
            opened(path); f = steps()
            for name, n in lines()[:1]:
                go(name, max(n - back, 0))
                o = bpy.data.objects[name] if name else next(o for o in C.view_layer.objects if o.type == "MESH")
                C.view_layer.objects.active = o
                was = o.location.y; o.location.y = 7.0
                datarec.finish_operation("Move"); select()
                new = set(steps()) - set(f)
                if len(new) != 1:
                    u = idmap.uid_of(o)
                    return (f"{len(new)} new steps after a move of {o.name} at {n - back}: tracked {u in datarec.tracked_uids()}, "
                            f"y {o.location.y}, held {len(datarec._state(u).values)}, scenes {[x.name for x in o.users_scene]}, in view layer {o.name in C.view_layer.objects}")
                m, key = dict(lines())[name], o.name
                ys = []
                for g in range(m + 1):
                    go(name, g); ys.append(round(bpy.data.objects[key].location.y, 4) if key in bpy.data.objects else None)
                select()
                if 7.0 not in ys or round(was, 4) not in ys[:ys.index(7.0)] or set(steps()) - set(f) != new:
                    return f"move at {n - back}: y {ys}"
    part("change right after", path, change)

    if out:
        def again():
            i = opened(path)
            for name, n in lines():
                go(name, {"start": 0, "middle": n // 2, "end": n}[info["pos"]])
            select()
            p = os.path.join(out, V + "_from_" + os.path.basename(path))
            bpy.ops.wm.save_as_mainfile(filepath=p, compress=True)
            i["steps"] = steps()
            json.dump(i, open(p + ".json", "w"))
        part("save", path, again)


if ARGS[0] == "make":
    make(os.path.abspath(ARGS[1]))
else:
    out = os.path.abspath(ARGS[2]) if len(ARGS) > 2 else None
    if out:
        os.makedirs(out, exist_ok=True)
    fs = sorted(glob.glob(os.path.abspath(ARGS[1]) + "/*.blend"))
    for p in fs:
        check(p, out)
    print("OUTCOMES", V, len(fs), "files |", " | ".join(f"{k} {n - len(b)}/{n}" + (" (" + ", ".join(x.split("from_")[-1].replace("4.2_", "") for x in b) + ")" if b else "") if k != "added at opening" else f"{k} {n}" for k, (n, b) in RES.items()))
