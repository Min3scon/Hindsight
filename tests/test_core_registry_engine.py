"""#134 (24.6): the registry and the reading of formats 1 to 4 run in the engine. hindsight/core/registry.py's Registry
and new_uid and hindsight/core/persist.py's registry_from_bytes, _FileBytes, _settings_from_doc, _entry, _put_history,
_clamp_hist and the history folder readers (the engine's) against tests/reference/registry.py and format4_reader.py,
bit for bit (dev/RUST_PLAN.md rule 2): every format 1 to 4 file of the corpus, its damaged copies and wrong types, and
hypothesis-drawn files with hostile headers, steps and lengths give the same registry (every step's bytes, CRC and
meta, which metas share their strings, cursors, settings, the load report) or the same exception (class and message),
from bytes and from a history file; random sequences of Registry calls leave the same state. The format 4 writer
left hindsight/ for tests/reference/format4_writer.py and writes the bytes it wrote before the move.
The corpus's histories inside .blend files need bpy to be read out: tests/test_core_corpus_engine.py has them.
Run: <bpy python> tests/test_core_registry_engine.py"""
import ast
import copy
import errno
import hashlib
import json
import os
import pickle
import shutil
import struct
import sys
import tempfile
import time
import zlib

import numpy as np
from hypothesis import HealthCheck, given, settings, strategies as st

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tests.runner as R  # noqa: E402
from tests import corpus as C, equiv  # noqa: E402
from tests.reference import format4_reader as ref, format4_writer, history as rhistory, registry as rregistry  # noqa: E402
from hindsight.core import history, persist, registry  # noqa: E402
from hindsight.core.types import Entry  # noqa: E402

FAST = settings(max_examples=250, deadline=None, suppress_health_check=list(HealthCheck))
RS = ("histories", "by_object", "next_seq", "use_global", "preserve_modes", "disabled", "everything", "file_default",
      "everything_chosen", "unnamed_on", "named_off", "load_report", "saved", "parts")
SHARED = ("label", "mode", "target", "kind")
OLD = [(p, k) for p, k, f in C.FILES if k in ("registry", "text")]      # formats 1 to 4


def full(reg):
    """Everything a read registry holds: its settings, the load report, each history (uid, members, cursor, enabled,
    morph target, unknown) and each step (bytes, CRC, meta, still packed), and which metas share a string object."""
    out = {n: getattr(reg, n) for n in RS if n != "histories"}
    out["save_id"], out["replay_report"] = getattr(reg, "save_id", "<unset>"), getattr(reg, "replay_report", "<unset>")
    ids, shape = {}, []
    hs = []
    for uid, h in reg.histories.items():
        steps = []
        for e in h.entries:
            m = e.meta
            steps.append((*e.blob_crc(), m, e.step is None))
            if type(m) is dict:
                for k in SHARED + ("extra",):
                    if k in m:
                        shape.append((k, ids.setdefault(id(m[k]), len(ids))))
        hs.append((uid, h.uid, list(h.members), h.cursor, h.enabled, h.morph_target, getattr(h, "unknown", None), steps))
    out["histories"], out["shared"] = hs, shape
    return out


def same_read(data):
    """Both readers on `data`: from bytes, and from a history file when `data` is bytes."""
    r = equiv.check(ref.registry_from_bytes, persist.registry_from_bytes, data, key=full)
    if isinstance(data, (bytes, bytearray)):
        d = tempfile.mkdtemp(prefix="hs134_")
        try:
            blend = os.path.join(d, "scene.blend")
            os.makedirs(ref.sidecar_dir(blend))
            with open(ref.sidecar_file(blend), "wb") as fh:
                fh.write(data)
            equiv.check(ref.load_sidecar, persist.load_sidecar, blend, key=lambda r: None if r is None else full(r))
        finally:
            shutil.rmtree(d, ignore_errors=True)
    return r


# ------------------------------------------------------------------------------ the facades
def test_facades_name_the_engine():
    """registry.py holds no function, class or loop; persist.py's moved names are the engine's; nothing under
    hindsight/ writes format 4 any more (no registry_to_bytes, registry_parts or _hist_steps anywhere)."""
    tree = ast.parse(open(registry.__file__, encoding="utf-8").read())
    for node in tree.body:
        assert not isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.For, ast.While, ast.If)), \
            f"registry.py still has {type(node).__name__} at line {node.lineno}"
    N = persist._N
    assert registry.Registry is N.Registry and registry.new_uid is N.new_uid
    names = {"registry_from_bytes": "registry_from_bytes", "_FileBytes": "_FileBytes",
             "_settings_from_doc": "settings_from_doc", "_entry": "registry_entry", "_put_history": "put_history",
             "_clamp_hist": "clamp_hist", "sidecar_dir": "sidecar_dir", "load_sidecar": "load_sidecar",
             "sidecar_file": "sidecar_file", "set_aside": "set_aside", "sidecar_missing": "sidecar_missing"}
    for py, eng in names.items():
        assert getattr(persist, py) is getattr(N, eng), py
    for name in ("registry_to_bytes", "registry_parts", "_hist_steps"):
        assert not hasattr(persist, name), name
    for d, _dirs, files in os.walk(os.path.join(ROOT, "hindsight")):
        for f in files:
            if f.endswith(".py"):
                text = open(os.path.join(d, f), encoding="utf-8").read()
                for name in ("registry_to_bytes", "registry_parts", "_hist_steps"):
                    assert name not in text, (f, name)
    assert (persist.REG_MAGIC, persist.FORMAT_VERSION, persist.TRAILER, persist.HSR_NAME) == \
        (ref.REG_MAGIC, ref.FORMAT_VERSION, ref.TRAILER, ref.HSR_NAME)


# ------------------------------------------------------------------------------ the corpus and hostile input
def read_corpus(files):
    """Each (path, kind) of the corpus and each damaged copy: the same registry or error. The number of copies."""
    n = 0
    for path, kind in files:
        data = C.payload(path, kind)
        reg = same_read(data)
        assert reg.histories and reg.load_report["format"] == C.header_format(data), path
        for i, (_name, bad) in enumerate(C.damaged(data, kind)):
            (same_read if i % 5 == 0 else lambda b: equiv.check(ref.registry_from_bytes, persist.registry_from_bytes,
                                                               b, key=full))(bad)
            n += 1
    return n


def test_corpus_formats_1_to_4():
    """Every format 1 to 4 history file of the corpus, each damaged copy and each wrong type: the same registry or
    error. The ones in a .blend's history Text need bpy to be read: test_core_corpus_engine reads those."""
    files = [(p, k) for p, k in OLD if k == "registry"]
    n = read_corpus(files)
    data = C.payload("beta2/folder/scene_hindsight/history.hsr", "registry")
    a = np.frombuffer(data, np.uint8)
    odd = data[:len(data) // 4 * 4]
    hostile = C.wrong_types("registry") + [
        ("2-D, one byte a row", a.reshape(-1, 1)), ("2-D", a[:len(a) // 2 * 2].reshape(-1, 2)),
        ("int32", np.frombuffer(odd, "<i4")), ("strided", memoryview(data)[::2]), ("0-dim", np.array(5, np.uint8)),
        ("empty", b""), ("magic only", b"HSR1"), ("huge header", b"HSR1" + struct.pack("<I", 0xFFFFFFFF) + b"{}"),
        ("huge step", b"HSR1" + struct.pack("<I", 2) + b"{}" + struct.pack("<Q", 1 << 63) + b"x")]
    for _name, x in hostile:
        equiv.check(ref.registry_from_bytes, persist.registry_from_bytes, x, key=full)
        n += 1
    print(f"  test_corpus_formats_1_to_4 ({len(files)} files, {n} damaged or hostile inputs)")


JS = st.recursive(st.none() | st.booleans() | st.integers(-2 ** 70, 2 ** 70) | equiv.floats(st) | st.text(max_size=5),
                  lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=4), c, max_size=3), max_leaves=6)
SMALL = st.integers(-3, 8) | st.sampled_from(["3", 2.5, None, [1], "x", True])     # counts: never a huge range()
WORD = st.sampled_from(["Sculpt", "SCULPT", "Cube", "DELTA", "TOPO"])
META = st.none() | st.dictionaries(st.sampled_from(["label", "mode", "target", "kind", "seq", "extra"]),
                                   WORD | JS, max_size=5) | JS
STEPS = []


def _steps():
    if not STEPS:
        STEPS.extend(list(C.steps())[::7][:40])
    return STEPS


def _maybe(draw, d, keep=()):
    """d with some keys (not those in `keep`) left out."""
    return {k: v for k, v in d.items() if k in keep or draw(st.integers(0, 5))}


META_SANE = st.none() | st.fixed_dictionaries({"label": WORD, "mode": WORD, "target": WORD, "kind": WORD,
                                               "seq": st.integers(0, 99)}, optional={"extra": JS})


@st.composite
def files(draw):
    """A history blob drawn whole: real or random steps; the CRCs right, wrong, missing or of the wrong type; a
    trailer right or wrong; three files in four well-formed but for that, one in four with hostile settings and
    histories anywhere; then maybe cut short or a byte flipped."""
    wild = draw(st.integers(0, 3)) == 0

    def v(sane, hostile=JS):
        return draw(hostile) if wild and draw(st.integers(0, 2)) == 0 else draw(sane)
    body, hists = [], []
    for k in range(draw(st.integers(0, 3))):
        n = draw(st.integers(0, 5))
        bl = [draw(st.sampled_from(_steps()) | st.binary(max_size=30)) for _ in range(n)]
        crcs = [zlib.crc32(b) for b in bl]
        crcs = v(st.sampled_from([crcs, crcs, crcs[:-1], [c ^ 1 for c in crcs]]), st.lists(JS, max_size=n) | JS)
        hd = {"uid": v(st.just(f"H{k}")), "members": v(st.just([f"o{k}"])),
              "cursor": v(st.integers(-1, n + 1), SMALL | JS), "enabled": v(st.booleans()),
              "morph_target": v(st.none() | st.integers(-1, n + 1), SMALL | JS),
              "n_entries": v(st.just(n) | st.integers(0, n + 2), SMALL),
              "metas": v(st.lists(META_SANE, min_size=n, max_size=n) | st.lists(META, max_size=n + 1)), "crcs": crcs}
        hists.append(_maybe(draw, hd, () if wild else ("uid", "n_entries")))
        body += [struct.pack("<Q", len(b)) + b for b in bl]
    doc = {"format": v(st.sampled_from([1, 2, 3, 4]), SMALL | JS), "version": v(st.sampled_from([1, 4])),
           "writer": v(st.text(max_size=8)), "next_seq": v(st.integers(0, 50), SMALL | JS),
           "use_global": v(st.booleans()), "preserve_modes": v(st.booleans()),
           "by_object": v(st.dictionaries(st.text(max_size=3), st.text(max_size=3), max_size=3)),
           "saved": v(st.dictionaries(st.text(max_size=3), JS, max_size=2)), "save_id": v(st.none() | st.text(max_size=6)),
           "disabled": v(st.lists(st.text(max_size=3), max_size=3)), "everything": v(st.lists(st.text(max_size=3), max_size=3)),
           "everything_chosen": v(st.booleans()), "histories": v(st.just(hists))}
    doc = v(st.just(_maybe(draw, doc)))
    js = json.dumps(doc).encode()
    out = b"HSR1" + struct.pack("<I", len(js)) + js + b"".join(body)
    out += draw(st.sampled_from([b"", b"HSRT" + struct.pack("<I", zlib.crc32(js)), b"HSRT\0\0\0\0"]))
    if draw(st.integers(0, 3)) == 0 and out:
        i = draw(st.integers(min(8, len(out) - 1), len(out) - 1) | st.integers(0, len(out) - 1))
        out = draw(st.sampled_from([out[:i], out[:i] + bytes([out[i] ^ 0x41]) + out[i + 1:]]))
    return out


def test_hypothesis_files():
    @FAST
    @given(files())
    def run(data):
        equiv.check(ref.registry_from_bytes, persist.registry_from_bytes, data, key=full)
    run()


def _lying(n, bad_crc=False, **hd):
    """A format 2 file holding two steps whose first history claims `n` (a second history claims `n` too): the rest
    are missing. A cut format 3 or 4 file skips the header CRC, so a damaged file can say the same."""
    bl = _steps()[:2]
    crcs = [zlib.crc32(b) ^ (bad_crc and i == 0) for i, b in enumerate(bl)]
    hists = [dict({"uid": "H0", "members": ["o0"], "n_entries": n, "crcs": crcs}, **hd),
             {"uid": "H1", "members": ["o1"], "n_entries": n, "cursor": 1}]
    js = json.dumps({"format": 2, "histories": hists}).encode()
    return b"HSR1" + struct.pack("<I", len(js)) + js + b"".join(struct.pack("<Q", len(b)) + b for b in bl)


def test_lying_step_count():
    """A header's n_entries far past the steps the file holds (review of #134, problem 3): the reference's registry
    wherever the reference can hold its list of missing steps, with no such list (no memory or time that grows with
    the count), and the reference's MemoryError past the most steps a Python list can hold."""
    import tracemalloc
    n = 20_000
    for c in (None, -1, 0, 1, 2, 3, n - 1, n, n + 5):
        for mt in (None, 0, 1, 2, 3, n):
            for bad in (False, True):
                hd = {} if c is None else {"cursor": c}
                equiv.check(ref.registry_from_bytes, persist.registry_from_bytes, _lying(n, bad, morph_target=mt,
                                                                                         **hd), key=full)
    tracemalloc.start()
    try:
        t = time.perf_counter()
        persist.registry_from_bytes(_lying(10 ** 7, cursor=1))
        peak, t = tracemalloc.get_traced_memory()[1], time.perf_counter() - t
    finally:
        tracemalloc.stop()
    assert peak < 1 << 20 and t < 0.5, (peak, t)         # the list of 10**7 missing steps was 80 MB
    big = 10 ** 15
    reg = persist.registry_from_bytes(_lying(big, cursor=1))
    assert [len(h.entries) for h in reg.histories.values()] == [2, 0], reg.histories
    assert reg.load_report["damaged"] == [
        {"uid": "H0", "members": ["o0"], "kept": 2, "lost": big - 2, "before_saved": False, "lost_before": 0},
        {"uid": "H1", "members": ["o1"], "kept": 0, "lost": big, "before_saved": True, "lost_before": 1}]
    for n in (sys.maxsize // 8 + 1, 2 ** 64, 2 ** 70):
        try:
            persist.registry_from_bytes(_lying(n))
            raise AssertionError(f"read a file claiming {n} steps")
        except MemoryError as e:
            assert str(e) == "", e


def test_gc_frees_cycles_through_a_registry():
    """The cycle collector reaches what a registry holds (gc.get_referents) and a cycle through one is freed: through
    a field, through save_id and replay_report (which settings_from_doc, persistence.py and the journal replay set) and
    through a Python subclass's own attribute, as the reference's are (review of #134, problem 2)."""
    import gc
    import weakref

    class W:
        pass

    class Sub(registry.Registry):
        pass

    def save_id(w):
        r = registry.Registry()
        r.save_id = w
        return r

    def replay_report(w):
        r = registry.Registry()
        r.replay_report = {"stopped": w}
        return r

    def sub(w):
        s = Sub()
        s.extra = w
        return s

    def reach(o, w):
        near = gc.get_referents(o)              # the object's fields, its __dict__ or the dict's values
        return any(x is w for x in near + [y for x in near for y in gc.get_referents(x)])

    def held_and_freed(make):
        w = W()
        o = make(w)
        found = reach(o, w)
        w.o, r = o, weakref.ref(w)
        del o, w
        gc.collect()
        return found, r() is None

    def saved(w):
        r = registry.Registry()
        r.saved = {"x": w}
        return r

    for name, make in (("saved", saved), ("save_id", save_id), ("replay_report", replay_report), ("subclass", sub)):
        assert held_and_freed(make) == (True, True), name


# ------------------------------------------------------------------------------ the helpers format 5 and replay use
class H:
    """A duck-typed history for _clamp_hist and _put_history: whatever entries, cursor and morph target it is given."""
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_helpers_hostile():
    """_settings_from_doc, _put_history, _entry and _clamp_hist called directly (as format 5 and the journal replay
    call them) with hostile values: the same results, the same changes to their arguments, the same errors."""
    sides = ((ref, rregistry.Registry, rhistory.History), (persist, registry.Registry, history.History))

    @FAST
    @given(JS | st.dictionaries(st.sampled_from(["writer", "next_seq", "use_global", "preserve_modes", "by_object",
                                                  "saved", "save_id", "disabled", "everything", "everything_chosen"]),
                                 JS, max_size=8), st.integers(1, 5), st.booleans())
    def settings_doc(doc, found, plain):
        def run(side):
            m, Reg, _H = side
            reg = Reg() if not plain else H(next_seq=0)
            return m._settings_from_doc(reg, copy.deepcopy(doc), found), {k: v for k, v in vars(reg).items()} \
                if plain else full(reg)
        equiv.check(lambda: run(sides[0]), lambda: run(sides[1]))

    @FAST
    @given(st.lists(st.booleans(), max_size=8), JS | st.dictionaries(
        st.sampled_from(["cursor", "morph_target", "enabled"]), SMALL | JS, max_size=3))
    def put(holes, hd):
        def run(side):
            m, Reg, Hist = side
            reg, h = Reg(), Hist("H0", ["o"])
            slots = [None if x else Entry(blob=b"s%d" % i, meta={"seq": i}) for i, x in enumerate(holes)]
            report = {"damaged": []}
            m._put_history(reg, h, copy.deepcopy(hd), slots, report)
            return report, full(reg)
        equiv.check(lambda: run(sides[0]), lambda: run(sides[1]))

    @FAST
    @given(st.sampled_from(_steps()) | st.binary(max_size=30), META, st.sampled_from([[0], [7], [], None, (3,)]),
           st.sampled_from([{}, {"Sculpt": "Sculpt"}]))
    def entry(blob, meta, max_seq, strings):
        def run(side):
            ms, ss = copy.deepcopy(max_seq), dict(strings)
            e = side[0]._entry(blob, copy.deepcopy(meta), zlib.crc32(blob), ss, ms)
            return (None if e is None else (*e.blob_crc(), e.meta)), ms, ss
        equiv.check(lambda: run(sides[0]), lambda: run(sides[1]))

    @FAST
    @given(st.integers(0, 4), SMALL | JS, st.sampled_from(["none", "attr"]) | SMALL | JS)
    def clamp(n, cursor, mt):
        def run(side):
            h = H(entries=[0] * n, cursor=cursor) if mt == "none" else H(entries=[0] * n, cursor=cursor, morph_target=mt)
            side[0]._clamp_hist(h)
            return vars(h)
        equiv.check(lambda: run(sides[0]), lambda: run(sides[1]))

    for t in (settings_doc, put, entry, clamp):
        t()


# ------------------------------------------------------------------------------ the registry's own calls
@st.composite
def calls(draw):
    uids = st.sampled_from(["a", "b", "c", "d"])
    ops = []
    for _ in range(draw(st.integers(1, 25))):
        op = draw(st.sampled_from(["create", "attach", "remove_object", "new_seq", "history_for", "all", "clear",
                                   "set", "copy"]))
        if op == "set":
            ops.append((op, draw(st.sampled_from(["next_seq", "by_object", "histories"])),
                        draw(st.integers(-3, 3) | st.sampled_from([1.5, "x", None, [1], {}, {"a": "Hx"}]))))
        else:
            ops.append((op, draw(uids), draw(uids)))
    return ops


def _norm(x, names):
    """A call's result with histories as ("History", the order their uids were first seen in, members)."""
    if isinstance(x, (rhistory.History, history.History)):
        return ("History", names.setdefault(x.uid, len(names)), list(x.members))
    if isinstance(x, list):
        return [_norm(y, names) for y in x]
    return x


def _state(reg, names):
    out = {n: getattr(reg, n) for n in RS if n not in ("histories", "by_object")}
    out["by_object"] = {k: names.setdefault(v, len(names)) if isinstance(v, str) else v for k, v in reg.by_object.items()} \
        if isinstance(reg.by_object, dict) else reg.by_object
    out["histories"] = [(names.setdefault(k, len(names)), _norm(h, names)) for k, h in reg.histories.items()] \
        if isinstance(reg.histories, dict) else reg.histories
    out["save_id"], out["replay_report"] = getattr(reg, "save_id", "<unset>"), getattr(reg, "replay_report", "<unset>")
    return out


def run_calls(Reg, Hist, ops):
    reg, names, log = Reg(), {}, []
    reg.save_id, reg.replay_report = "kept by clear()", {"stopped": {"kept": 1}}
    for op, a, b in ops:
        try:
            if op == "set":
                setattr(reg, a, copy.deepcopy(b))
                r = None
            elif op == "attach":
                h = reg.history_for(b)
                r = reg.attach(a, h if h is not None else Hist("H" + b, [b]))
            elif op == "copy":
                reg = copy.deepcopy(reg) if a < "c" else pickle.loads(pickle.dumps(reg))
                r = None
            elif op in ("new_seq", "all", "clear"):
                r = getattr(reg, op)()
            else:
                r = getattr(reg, op)(a)
            log.append(("ok", _norm(r, names)))
        except Exception as e:      # noqa: BLE001 (compared: class and message)
            log.append(("raised", type(e).__name__, str(e)))
        log.append(_state(reg, names))
    return log


def test_registry_calls():
    """Random sequences of create, attach, remove_object, new_seq, history_for, all, clear, copies and hostile
    attributes: each call's result or exception and the registry after it are the same (uids by first sighting:
    new_uid is random). new_uid is 16 hex digits, the 13th a 4 (uuid4's), as uuid.uuid4().hex[:16] is."""
    @FAST
    @given(calls())
    def run(ops):
        a = run_calls(rregistry.Registry, rhistory.History, ops)
        b = run_calls(registry.Registry, history.History, ops)
        w = equiv._diff(a, b)
        assert w is None, (w, ops)
    run()
    for _ in range(200):
        u = registry.new_uid()
        assert type(u) is str and len(u) == 16 and int(u, 16) >= 0 and u[12] == "4", u
    assert len({registry.new_uid() for _ in range(1000)}) == 1000


def test_history_for_reads_dict_subclasses():
    """history_for reads exact dicts by str id directly (#141's object-mode redraws: 3 to 4 calls a redraw); a dict
    subclass's own get is still called, as by_object.get and histories.get are in the Python (red with the exact-dict
    check loosened), and other ids give the same results and errors."""
    seen = []

    class Spy(dict):
        def get(self, k, d=None):
            seen.append(k)
            return dict.get(self, k, d)

    out = []
    for Reg, Hist in ((rregistry.Registry, rhistory.History), (registry.Registry, history.History)):
        r = Reg()
        h = r.create("a")
        r.by_object.update({5: h.uid, ("t",): h.uid, "e": "", "n": "gone"})
        seen.clear()
        out.append([r.history_for(k) is h for k in ("a", "zz", 5, ("t",), "e", "n", 1.5, None)])
        out[-1].append(r.history_for("n"))
        for k in ([1], {}):
            try:
                r.history_for(k)
            except TypeError as e:
                out[-1].append(str(e))
        r.by_object, r.histories = Spy(r.by_object), Spy(r.histories)
        out[-1] += [r.history_for("a") is h, r.history_for("zz"), list(seen) == ["a", h.uid, "zz"]]
    assert out[0] == out[1] and out[0][-1] is True and out[0][0] is True, out


def test_create_takes_new_uid_from_its_module():
    """Registry.create names a new history with the module's new_uid, looked up when it is called, as the reference's
    global was: tests make uids repeatable by setting registry.new_uid."""
    for mod in (rregistry, registry):
        real = mod.new_uid
        mod.new_uid = lambda: "fixed0123456789a"
        try:
            h = mod.Registry().create("obj")
        finally:
            mod.new_uid = real
        assert h.uid == "fixed0123456789a", (mod.__name__, h.uid)


# ------------------------------------------------------------------------------ the history folder
def test_history_folder():
    """sidecar_dir, sidecar_file and sidecar_missing of many paths and wrong types; set_aside's new names (a fixed
    clock, names already taken) and the files it leaves; load_sidecar with no file, a folder where the file should
    be, and a damaged file."""
    paths = ["scene.blend", "a/b/scene.blend", "/abs/x.blend", "C:\\d\\e.v2.blend", "noext", ".blend", "dir/",
             "", "x.blend.blend", "ü n i/ç.blend", b"bytes.blend", 5, None, ["x"]]
    for p in paths:
        for f in ("sidecar_dir", "sidecar_file"):
            equiv.check(getattr(ref, f), getattr(persist, f), p)
        for exp in (True, False, 0, "", [1]):
            equiv.check(ref.sidecar_missing, persist.sidecar_missing, p, exp)
    real = time.strftime
    time.strftime = lambda fmt, *a: "20261128-120000"
    try:
        # a lone surrogate: bpy.data.filepath decodes a non-UTF-8 name with surrogateescape (review of #134, problem 1)
        for taken, name in [(t, n) for t in (0, 1, 3) for n in ("history.hsr", "caf\udce9_x.hsr")]:
            outs = []
            for m in (ref, persist):
                d = tempfile.mkdtemp(prefix="hs134_")
                try:
                    p = os.path.join(d, name)
                    try:
                        open(p, "wb").write(b"x")
                    except OSError as e:        # macOS holds only UTF-8 names, so no .blend there has this one
                        if e.errno != errno.EILSEQ:
                            raise
                        outs.append(("refused", m.set_aside(p)))
                        continue
                    for k in range(taken):
                        open(p + ".unreadable-20261128-120000" + ("" if k == 0 else f"-{k + 1}"), "wb").close()
                    r = m.set_aside(p)
                    outs.append((os.path.relpath(r, d), sorted(os.listdir(d)), m.set_aside(p),
                                 m.set_aside(os.path.join(d, "nothing"))))
                finally:
                    shutil.rmtree(d, ignore_errors=True)
            assert outs[0] == outs[1], outs
    finally:
        time.strftime = real
    equiv.check(ref.set_aside, persist.set_aside, None)
    d = tempfile.mkdtemp(prefix="hs134_")
    try:
        blend = os.path.join(d, "s.blend")
        equiv.check(ref.load_sidecar, persist.load_sidecar, blend)              # no folder
        os.makedirs(os.path.join(ref.sidecar_dir(blend), "history.hsr"))
        equiv.check(ref.load_sidecar, persist.load_sidecar, blend)              # a folder in the file's place
        for p in (5, None):
            equiv.check(ref.load_sidecar, persist.load_sidecar, p)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    same_read(b"HSR1" + struct.pack("<I", 2) + b"{}" + struct.pack("<Q", 9) + b"cut")


# ------------------------------------------------------------------------------ the format 4 writer moved
F4_BEFORE = "08dafff557ff710dbb3d2288532461ae7f279c6af45cb338ece6446480f24258"   # persist.py's writer at ee6f61c


def test_format4_writer_writes_what_it_wrote():
    """tests/reference/format4_writer.py writes the bytes persist.py's writer wrote before the move: the corpus's
    format 1 to 4 registries in every codec, and a registry of raw steps with every setting, whole and in parts.
    Quick zstd was level 3 then (R116 made it 9), so the engine writes at level 3 here (`_quick_level`)."""
    from hindsight.core import native
    native.ENGINE._quick_level(3)
    try:
        _format4_writer_writes_what_it_wrote()
    finally:
        native.ENGINE._quick_level(0)


def _format4_writer_writes_what_it_wrote():
    h = hashlib.sha256()
    for path, kind, _fmt in C.FILES:
        if kind != "registry":
            continue
        reg = persist.registry_from_bytes(C.payload(path, kind))
        for codec in ("auto", "zstd", "lz4", "zlib", "none"):
            h.update(format4_writer.registry_to_bytes(reg, codec))
    rng = np.random.default_rng(7)
    reg = registry.Registry()
    a = history.History("0123456789abcdef", ["objA"])
    a.entries = [Entry(step=s) for s in C._steps(rng, 40, "objA", nv=3000)]
    a.cursor, a.morph_target = 30, 5
    reg.histories = {a.uid: a}
    reg.by_object = {"objA": a.uid}
    reg.next_seq, reg.disabled, reg.everything, reg.save_id, reg.everything_chosen = 41, {"objD"}, {"matE"}, "a1b2", True
    reg.saved = {"objA": {"mesh": "ff", "values": [["obj", "location", [1.0, -0.0, 2.5]]]}}
    for codec in ("auto", "zstd", "none"):
        h.update(format4_writer.registry_to_bytes(reg, codec))
        h.update(b"".join(format4_writer.registry_parts(reg, codec)))
    assert h.hexdigest() == F4_BEFORE, h.hexdigest()


def main():
    for t in (test_facades_name_the_engine, test_corpus_formats_1_to_4, test_hypothesis_files, test_lying_step_count,
              test_gc_frees_cycles_through_a_registry, test_helpers_hostile,
              test_registry_calls, test_history_for_reads_dict_subclasses, test_create_takes_new_uid_from_its_module,
              test_history_folder, test_format4_writer_writes_what_it_wrote):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
