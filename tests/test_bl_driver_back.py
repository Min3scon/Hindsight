"""#681, #682: a driver is there at every place it was there, with its expression and variables, and at the places before
it the value is what it was. On each kind of property, with an object's own history and the Global one, also after saving
and opening the file in between."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
from unittest import mock
import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, idmap, prefs, runtime

C, D = bpy.context, bpy.data
A = lambda: D.objects["A"]
NODES = lambda: D.materials["Paint"].node_tree
KEYS = lambda: D.shape_keys["Keys"]
# name -> the object whose history it is in, the datablock with the driver, the path and the index
TARGETS = {
    "location": ("A", A, "location", -1),
    "one axis": ("A", A, "delta_location", 1),
    "modifier": ("A", A, 'modifiers["Bevel"].width', -1),
    "shape key": ("A", KEYS, 'key_blocks["Smile"].value', -1),
    "node": ("A", NODES, 'nodes["Value"].outputs[0].default_value', -1),
    "constraint": ("A", A, 'constraints["Copy"].influence', -1),
    "property": ("A", A, '["power"]', -1),
    "light": ("Lamp", lambda: D.lights["Lamp"], "energy", -1),
}


def scene(glob):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = glob
    for n, x in (("B", 3), ("A", 0)):
        bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0))
        C.object.name = n
    a = A()
    a.modifiers.new("Bevel", "BEVEL").width = 0.25
    a.constraints.new("COPY_ROTATION").name = "Copy"
    a.constraints["Copy"].influence = 0.25
    a["power"] = 0.25
    a.shape_key_add(name="Basis")
    a.shape_key_add(name="Smile").value = 0.25
    a.data.shape_keys.name = "Keys"
    m = D.materials.new("Paint")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeValue").outputs[0].default_value = 0.25
    a.data.materials.append(m)
    lamp = D.objects.new("Lamp", D.lights.new("Lamp", "POINT"))
    C.scene.collection.objects.link(lamp)
    C.view_layer.update()
    datarec.set_file_tracked(True)
    runtime._tick_once()
    done("Start")


def done(label):
    C.view_layer.update()
    runtime._tick_once()
    datarec.finish_operation(label)
    C.view_layer.update()


def drivers(idb):
    ad = idb.animation_data
    return sorted((f.data_path, f.array_index, f.mute, f.driver.type, f.driver.expression,
                   tuple((v.name, v.type, tuple((t.id.name if t.id else None, t.data_path, t.transform_type)
                                                for t in v.targets)) for v in f.driver.variables))
                  for f in ad.drivers) if ad else []


def fcurves(idb):
    ad = idb.animation_data
    return [(f.data_path, f.array_index, [tuple(k.co) for k in f.keyframe_points])
            for f in adapters._fcurves(ad.action, getattr(ad, "action_slot", None))] if ad and ad.action else []


def value(idb, path):
    v = idb.path_resolve(path)
    return tuple(round(x, 4) for x in v) if hasattr(v, "__len__") else round(v, 4)


def seen(name):
    _ob, idb, path, _i = TARGETS[name]
    b = D.objects.get("B")
    b = tuple(b.location) if b is not None and b.name in C.scene.objects else None
    return value(idb(), path), drivers(idb()), fcurves(idb()), round(A().location.z, 4), b


class Session:
    def __init__(self, name, glob):
        self.name, self.glob = name, glob
        scene(glob)
        self.places = {self.at(): seen(name)}
        self.first, self.wrong = self.at(), []

    def history(self):
        return runtime.history_of(D.objects[TARGETS[self.name][0]])

    def at(self):
        if self.glob:
            vis = runtime._visible_uids()
            return runtime._gpos(vis, runtime._groups(vis))
        h = self.history()
        return h.cursor if h else 0

    def steps(self):
        return sum(len(h.entries) for h in runtime.reg().all())

    def do(self, label, fn, n=1):
        """One action; it makes n steps."""
        was = self.at()
        fn()
        done(label)
        if self.at() != was + n:
            self.wrong.append(f"{label}: {self.at() - was} steps, expected {n}")
        self.places[self.at()] = seen(self.name)

    def go(self, k):
        if not self.glob:
            C.view_layer.objects.active = D.objects[TARGETS[self.name][0]]
        runtime.goto(C, k)
        C.view_layer.update()

    def look(self, k, when=""):
        try:
            self.go(k)
        except Exception as e:
            self.wrong.append(f"{when}{k}: {type(e).__name__} {e}")
            return
        now = seen(self.name)
        if self.at() != k:
            self.wrong.append(f"{when}{k}: not reached, at {self.at()}")
        elif now != self.places[k]:
            self.wrong.append(f"{when}{k}: " + "; ".join(f"{a} was {b}" for a, b in zip(now, self.places[k]) if a != b))
        runtime._tick_once()        # nothing the timer sees now is a step

    def walk(self, when=""):
        n = self.steps()
        ks = sorted(self.places)
        for k in [*ks[::-1], *ks[1:], ks[-2], ks[-1], ks[0], ks[-1], ks[len(ks) // 2], ks[-1]]:
            self.look(k, when)
        done("Change")
        if self.steps() != n:
            self.wrong.append(f"{when}{self.steps() - n} steps nobody made")

    def reopen(self, k):
        """Saved at place k and opened."""
        self.go(k)
        p = os.path.join(tempfile.mkdtemp(), "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=p)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=p)
        runtime._tick_once()
        C.view_layer.update()

    def check(self):
        self.walk()
        ks = sorted(self.places)
        for k in (ks[-1], ks[len(ks) // 2], ks[0]):
            self.reopen(k)
            self.walk(f"opened at {k}, ")
        return self.wrong


def add(name, text="0.75", source=None):
    _ob, idb, path, i = TARGETS[name]
    f = idb().driver_add(path, i) if i >= 0 else idb().driver_add(path)
    for f in f if isinstance(f, list) else [f]:
        if source:
            v = f.driver.variables.new()
            v.name, v.type = "far", "TRANSFORMS"
            v.targets[0].id, v.targets[0].transform_type = D.objects[source], "LOC_X"
        f.driver.expression = text


def each(name, what):
    for f in TARGETS[name][1]().animation_data.drivers:
        what(f)


def put(name, v):
    _ob, idb, path, i = TARGETS[name]
    head, _dot, last = path.rpartition(".")
    if path.startswith("["):
        idb()["power"] = v
        idb().update_tag()
    elif i >= 0:
        getattr(idb(), path)[i] = v
    else:
        setattr(idb().path_resolve(head) if head else idb(), last, (v, v, v) if path == "location" else v)


def expression(name, text):
    each(name, lambda f: setattr(f.driver, "expression", text))
    TARGETS[name][1]().update_tag()


def fewest(s):
    """#682, then #681: the driver's step is the last one."""
    s.do("Move", lambda: setattr(A().location, "z", 1.0), 0 if TARGETS[s.name][0] != "A" and not s.glob else 1)
    s.do("Add Driver", lambda: add(s.name))


def life(s):
    """Added, changed, muted, a value by hand while it is muted, on again, removed."""
    n = s.name
    s.do("Value", lambda: put(n, 0.5))
    s.do("Add Driver", lambda: add(n))
    s.do("Expression", lambda: expression(n, "0.125 * 3"))
    s.do("Mute", lambda: each(n, lambda f: setattr(f, "mute", True)))
    s.do("By Hand", lambda: put(n, 0.625))
    s.do("Unmute", lambda: (each(n, lambda f: setattr(f, "mute", False)), TARGETS[n][1]().update_tag()))
    s.do("Remove Driver", lambda: TARGETS[n][1]().driver_remove(TARGETS[n][2], TARGETS[n][3]))
    s.do("Value After", lambda: put(n, 0.0625))


def source_goes(s):
    """A variable reads B, which is moved, deleted, and comes back with the slider."""
    n = s.name
    s.do("Add Driver", lambda: add(n, "far * 0.125", "B"))
    s.do("Move B", lambda: setattr(D.objects["B"].location, "x", 5.0))
    s.do("Delete", lambda: D.objects.remove(D.objects["B"]))
    s.do("Expression", lambda: expression(n, "0.25 + 0.5"))


def keyed(s):
    """A keyframe on the channel, then a driver on it too."""
    _ob, idb, path, i = TARGETS[s.name]
    s.do("Keyframe", lambda: idb().keyframe_insert(path, index=i, frame=1))
    s.do("Add Driver", lambda: add(s.name))
    s.do("Remove Driver", lambda: idb().driver_remove(path, i))
    s.do("Remove Keyframe", lambda: idb().keyframe_delete(path, index=i, frame=1))


def rows(only=None):
    """(what, kind of property, which history) -> what was wrong."""
    for what in (fewest, life, source_goes, keyed):
        for name in TARGETS:
            for glob in (False, True):
                if what is source_goes and not glob:
                    continue            # B's steps are in its own history and the scene's
                label = f"{what.__name__}, {name}, {'Global' if glob else 'own'}"
                if only and not any(o in label for o in only):
                    continue
                s = Session(name, glob)
                what(s)
                yield label, s.check()


# Not right yet, and no better before #681: the rows that start so -> their issue. They run too, and one that is right fails
# the test until it is off this list
KNOWN = {"source_goes, ": 697}
KNOWN.update({"keyed, ": 694, "life, light": 695} if bpy.app.version[:2] == (4, 2) else {"keyed, light": 696})


def right(what):
    bad = []
    for label, wrong in rows([what + ","]):
        issue = next((n for start, n in KNOWN.items() if label.startswith(start)), None)
        if issue:
            print(f"KNOWN #{issue} {label}: {wrong[:1]}")
            wrong = [] if wrong else [f"right now: take it off KNOWN (#{issue})"]
        bad += [f"{label}: {w}" for w in wrong[:2]]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad)


def test_a_driver_that_is_the_last_step():
    right("fewest")


def test_a_driver_changed_muted_and_removed():
    right("life")


def test_a_driver_on_a_keyed_channel():
    right("keyed")


def test_a_driver_whose_source_is_deleted():
    right("source_goes")


def test_a_step_from_before_681_is_not_cut():
    """Such a step has the driver and not the value it took over, and the last value known is the one before it."""
    s = Session("location", False)
    fewest(s)
    step = s.history().step(1)
    own = next(r for r in step.records if r.adapter == "rna").changes["location"][0]
    step.records = [r for r in step.records if r.adapter != "rna"]
    datarec._state(idmap.uid_of(A())).values[("rna", "location")] = own
    s.walk()
    assert not s.wrong, s.wrong


def test_a_step_from_before_681_leaves_a_hidden_object_as_driven():
    """The driver is there before and after the step, and Blender doesn't evaluate a hidden object: a value put there stays."""
    s = Session("location", False)
    with mock.patch.object(datarec, "_plays", lambda path: False):      # recorded as before #681
        s.do("Move", lambda: setattr(A().location, "z", 1.0))
        s.do("Add Driver", lambda: add("location"))
        s.do("Hide", lambda: setattr(A(), "hide_viewport", True))
        s.do("Expression", lambda: expression("location", "0.375"))
    s.look(3)
    assert not s.wrong, s.wrong


def test_a_modifier_with_a_keyframe_keeps_what_its_driver_left():
    """4.2 too, walked, saved and opened: the value is recorded, and following the keyframe again would put the keyframe's there."""
    bad = []
    for name in ("modifier", "node"):
        s = Session(name, False)
        keyed(s)
        s.walk()
        s.reopen(4)
        s.walk("opened, ")
        bad += [f"{name}: {w}" for w in s.wrong if w.startswith("opened, 3:")]     # 4.2: other places are wrong, #694
    assert not bad, bad


def test_a_keyed_channel_follows_its_key_beside_a_modifiers_driver():
    s = Session("location", False)
    s.do("Keyframe", lambda: A().keyframe_insert("location", frame=1))
    s.do("Modifier Driver", lambda: add("modifier"))
    s.do("Add Driver", lambda: add("location"))
    s.look(2)
    assert not s.wrong, s.wrong


def test_a_step_with_a_driver_holds_no_value_that_stayed():
    """An adapter that compares in its own way sends every value through _diff."""
    s = Session("one axis", False)
    with mock.patch.object(datarec, "_fast_diff_ok", lambda: False):
        s.do("Add Driver", lambda: add(s.name))
    stayed = [(r.adapter, p) for r in s.history().step(0).records for p, ch in r.changes.items() if adapters.same(*ch)]
    assert not stayed, stayed


def test_a_driver_that_cannot_be_recorded_leaves_no_step():
    """Drivers aren't read once their adapter is switched off after an error: no step with only the value one took over."""
    s = Session("location", False)
    ok = datarec.adapter_ok
    with mock.patch.object(datarec, "adapter_ok", lambda aid: aid != "object" and ok(aid)):
        s.do("Add Driver", lambda: add("location"), 0)
    assert not s.wrong, s.wrong


if __name__ == "__main__":
    if sys.argv[1:2] == ["rows"]:       # in the Blender binary argv holds its own arguments
        for label, wrong in rows(sys.argv[2:]):
            print("RESULT", "WRONG" if wrong else "right", label, *[w[:260] for w in wrong[:4]], sep=" | ", flush=True)
        sys.stdout.flush()
        os._exit(0)
    for test in (test_a_driver_that_is_the_last_step, test_a_driver_changed_muted_and_removed,
                 test_a_driver_on_a_keyed_channel, test_a_driver_whose_source_is_deleted,
                 test_a_step_from_before_681_is_not_cut, test_a_step_from_before_681_leaves_a_hidden_object_as_driven,
                 test_a_modifier_with_a_keyframe_keeps_what_its_driver_left,
                 test_a_keyed_channel_follows_its_key_beside_a_modifiers_driver,
                 test_a_step_with_a_driver_holds_no_value_that_stayed,
                 test_a_driver_that_cannot_be_recorded_leaves_no_step):
        H.run(test)
    H.finish()
