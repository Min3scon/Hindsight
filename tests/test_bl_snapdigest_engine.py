"""#168 (24.14): the digest of a file-level datablock's .blend snapshot runs in the engine. bl/adapters/snapdigest.py's
_heads, _dna_info, _ptr_words, _digest and _dna_digest (the engine's) against tests/reference/snapdigest.py, bit for bit
through tests/equiv.py (the same result, the same exception class and message), and _dna_digest's cache (_DINFO) the
same afterwards: snapshots this Blender writes of every kind the loose recorder snapshots, with custom properties (the
blocks the digest leaves out); then hostile ones: cut short, flipped bytes (seeded and hypothesis), huge lengths and
counts, indices past the DNA's lists, a struct that holds itself, blocks with one address, heads of the other header,
and things that aren't bytes. A RecursionError's message depends on where Python's limit is hit, so only its start
is compared.
Run: <bpy python> tests/test_bl_snapdigest_engine.py (or tests/run_tests.py)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import copy
import random

import bpy
from hypothesis import HealthCheck, given, settings, strategies as st

import tests.harness as H
from tests import equiv
from tests.reference import snapdigest as ref
from hindsight.bl import multires
from hindsight.bl.adapters import loose, snapdigest as sd
from hindsight.core.native import ENGINE as N

D = bpy.data
_SNAPS = []


def _datablocks():
    """One datablock of each kind it can make in this Blender, each with custom properties (IDProperty blocks)."""
    made = []

    def add(make):
        try:
            idb = make()
        except Exception:       # a kind this Blender doesn't have, or makes another way
            return
        idb["hs_text"] = "x" * 40
        idb["hs_nums"] = [1, 2, 3]
        idb["hs_group"] = {"a": 1.5, "s": "text", "inner": {"i": 7, "f": [0.5, 0.25]}}
        made.append(idb)

    def mesh(name, n):
        me = D.meshes.new(name)
        me.from_pydata([(x, y, 0) for y in range(n) for x in range(n)], [],
                       [(y * n + x, y * n + x + 1, y * n + x + n + 1, y * n + x + n) for y in range(n - 1)
                        for x in range(n - 1)])
        return me

    def nodes():
        m = D.materials.new("SDMatNodes")
        m.use_nodes = True
        return m

    def action():
        ob = D.objects.new("SDKeyed", None)
        bpy.context.scene.collection.objects.link(ob)
        ob.keyframe_insert("location", frame=1)
        ob.location.x = 2
        ob.keyframe_insert("location", frame=9)
        return ob.animation_data.action

    def obj():
        me = mesh("SDObMesh", 6)
        me.materials.append(D.materials.new("SDObMat"))
        ob = D.objects.new("SDOb", me)
        bpy.context.scene.collection.objects.link(ob)
        ob.modifiers.new("Sub", "SUBSURF")
        ob.constraints.new("COPY_LOCATION")
        return ob

    def palette():
        p = D.palettes.new("SDPalette")
        p.colors.new().color = (0.2, 0.4, 0.6)
        return p

    def text():
        t = D.texts.new("SDText")
        t.write("print('hello')\n" * 20)
        return t

    def curve():
        c = D.curves.new("SDCurve", "CURVE")
        c.splines.new("BEZIER").bezier_points.add(3)
        return c

    for make in (lambda: D.images.new("SDImage", 8, 8), lambda: D.materials.new("SDMat"), nodes,
                 lambda: D.worlds.new("SDWorld"), lambda: D.textures.new("SDTex", "CLOUDS"),
                 lambda: D.brushes.new("SDBrush"), palette, lambda: D.linestyles.new("SDLine"),
                 lambda: D.masks.new("SDMask"), action, lambda: D.particles.new("SDPart"),
                 lambda: D.collections.new("SDColl"), lambda: mesh("SDMesh", 40), curve,
                 lambda: D.metaballs.new("SDMeta"), lambda: D.lattices.new("SDLat"),
                 lambda: D.armatures.new("SDArm"), lambda: D.cameras.new("SDCam"),
                 lambda: D.lights.new("SDLight", "POINT"), lambda: D.speakers.new("SDSpeaker"),
                 lambda: D.node_groups.new("SDNodes", "ShaderNodeTree"), text,
                 lambda: D.grease_pencils.new("SDGP"), lambda: D.hair_curves.new("SDHair"),
                 lambda: D.pointclouds.new("SDPoints"), lambda: D.volumes.new("SDVolume"),
                 lambda: D.fonts.load("<builtin>"), obj):
        add(make)
    return made


def _snaps():
    """[(name, raw, blocks)] of the datablocks above, written once per run."""
    if not _SNAPS:
        H.fresh(register=False)
        for idb in _datablocks():
            raw = multires.snapshot_bytes(idb)
            _SNAPS.append((f"{type(idb).__name__}:{idb.name}", raw, multires.blend_blocks(raw)))
        assert len(_SNAPS) >= 20 and all(b for _n, _r, b in _SNAPS), [(n, len(b)) for n, _r, b in _SNAPS]
    return _SNAPS


def _raised(f, args):
    try:
        f(*copy.deepcopy(args))
    except Exception as e:      # noqa: BLE001 - the exception is what is compared
        return e
    return None


def same(rf, ef, *args):
    """equiv.check, but a RecursionError only by its class and the start of its message (where Python's limit is hit
    decides the rest)."""
    try:
        return equiv.check(rf, ef, *args)
    except AssertionError as e:
        if "RecursionError" not in str(e):
            raise
        r, g = _raised(rf, args), _raised(ef, args)
        assert type(r) is type(g) is RecursionError and str(r).startswith(str(g)), (r, g)
        assert str(g) == "maximum recursion depth exceeded", g
        return r


def same_dna_digest(raw, blocks, before=None):
    """_dna_digest's result and its cache afterwards, from the same cache before."""
    ref._DINFO.clear()
    sd._DINFO.clear()
    ref._DINFO.update(copy.deepcopy(before or {}))
    sd._DINFO.update(copy.deepcopy(before or {}))
    same(ref._dna_digest, sd._dna_digest, raw, blocks)
    where = equiv._diff(ref._DINFO, sd._DINFO)
    assert where is None, f"_DINFO differs at {where}"


def check_all(raw, blocks, info=None, ptr_words=False):
    """Every function on one snapshot (blocks may be another raw's: stale)."""
    same(ref._heads, sd._heads, raw)
    same(ref._dna_info, sd._dna_info, raw, blocks)
    same(ref._digest, sd._digest, raw, blocks)
    if info is not None:
        same(ref._digest, sd._digest, raw, blocks, info)
        if ptr_words:
            hs, so = ref._heads(raw)
            for p, _c, n in blocks:
                s = int.from_bytes(raw[p + so:p + so + 4], "little", signed=True)
                same(ref._ptr_words, sd._ptr_words, n - hs, info, s)
    same_dna_digest(raw, blocks)


def test_names_the_engine():
    assert sd._heads is N.snapdigest_heads and sd._dna_info is N.snapdigest_dna_info
    assert sd._ptr_words is N.snapdigest_ptr_words
    for name in ("_DINFO", "_digest", "_dna_digest", "_dna_info", "_heads"):
        assert getattr(loose, name) is getattr(sd, name), name


def test_real_snapshots():
    """Every kind, with its own DNA's layout, the default one and another snapshot's DNA cached first."""
    snaps = _snaps()
    for _name, raw, blocks in snaps:
        check_all(raw, blocks, ref._dna_info(raw, blocks), ptr_words=True)
    raw0, blocks0 = snaps[0][1:]
    did = ref._dna_digest(raw0, blocks0)[1]
    other = {did: (5, {}), "x": (-1, {})}         # a cached layout that isn't this DNA's (another Blender's)
    for _name, raw, blocks in snaps[:6]:
        same_dna_digest(raw, blocks, other)
        same_dna_digest(raw, [], other)


def _flip(raw, at, mask):
    b = bytearray(raw)
    b[at % len(b)] ^= mask or 1
    return bytes(b)


def _dna_at(raw, blocks):
    p, _c, n = next(x for x in blocks if x[1] == b"DNA1")
    return p + ref._heads(raw)[0], p + n


def test_flipped_bytes_seeded():
    rng = random.Random(168)
    for _name, raw, blocks in _snaps()[::3]:
        info = ref._dna_info(raw, blocks)
        d0, d1 = _dna_at(raw, blocks)
        for i in range(12):
            at = rng.randrange(d0, d1) if i % 2 else rng.randrange(len(raw))
            bad = _flip(raw, at, 1 << rng.randrange(8))
            same(ref._dna_info, sd._dna_info, bad, blocks)
            same(ref._digest, sd._digest, bad, blocks, info)
            same_dna_digest(bad, multires.blend_blocks(bad))


@settings(max_examples=60, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.data())
def _flipped_bytes_hypothesis(data):
    snaps = _snaps()
    _name, raw, blocks = snaps[data.draw(st.integers(0, len(snaps) - 1))]
    d0, d1 = _dna_at(raw, blocks)
    at = data.draw(st.one_of(st.integers(d0, d1 - 1), st.integers(0, len(raw) - 1)))
    bad = _flip(raw, at, data.draw(st.integers(1, 255)))
    same(ref._dna_info, sd._dna_info, bad, blocks)
    same(ref._digest, sd._digest, bad, blocks, ref._dna_info(raw, blocks))
    same_dna_digest(bad, multires.blend_blocks(bad))


def test_flipped_bytes_hypothesis():
    _flipped_bytes_hypothesis()


def test_cut_short():
    for _name, raw, blocks in _snaps()[::4]:
        info = ref._dna_info(raw, blocks)
        d0, d1 = _dna_at(raw, blocks)
        for cut in (0, 7, 9, 16, 40, d0 - 3, d0 + 9, (d0 + d1) // 2, d1 - 1, len(raw) // 3, len(raw) - 30,
                    len(raw) - 1):
            short = raw[:max(cut, 0)]
            check_all(short, blocks, info)                     # its blocks (stale)
            check_all(short, multires.blend_blocks(short), info)


def _strc(raw, blocks):
    """Where the DNA's lists are: {name: absolute offset} and [(offset, type, [(offset, field type, field name)])]."""
    d0, d1 = _dna_at(raw, blocks)
    d = raw[d0:d1]
    at = {}
    i = d.index(b"NAME") + 8
    at["names"] = d0 + i - 4
    names = []
    for _ in range(int.from_bytes(d[i - 4:i], "little")):
        j = d.index(b"\0", i)
        names.append(d[i:j])
        i = j + 1
    i = d.index(b"TYPE", i) + 8
    at["types"] = d0 + i - 4
    ntypes = int.from_bytes(d[i - 4:i], "little")
    types = []
    for _ in range(ntypes):
        j = d.index(b"\0", i)
        types.append(d[i:j])
        i = j + 1
    i = d.index(b"TLEN", i) + 4
    at["tlen"] = d0 + i
    i = d.index(b"STRC", i + 2 * ntypes) + 8
    at["strc"] = d0 + i - 4
    structs = []
    for _ in range(int.from_bytes(d[i - 4:i], "little")):
        m = int.from_bytes(d[i + 2:i + 4], "little")
        fields = [(d0 + i + 4 + 4 * f, int.from_bytes(d[i + 4 + 4 * f:i + 6 + 4 * f], "little"),
                   int.from_bytes(d[i + 6 + 4 * f:i + 8 + 4 * f], "little")) for f in range(m)]
        structs.append((d0 + i, int.from_bytes(d[i:i + 2], "little"), fields))
        i += 4 + 4 * m
    return at, names, types, structs


def _put(raw, at, value, size):
    b = bytearray(raw)
    b[at:at + size] = value.to_bytes(size, "little", signed=value < 0)
    return bytes(b)


def test_hostile_dna():
    """Huge counts, indices past the lists, a struct that holds itself, a name's array size changed, the IDProperty
    type renamed, the DNA block renamed."""
    for _name, raw, blocks in _snaps()[::5]:
        at, names, types, structs = _strc(raw, blocks)
        own = {t for _p, t, _f in structs}
        nonptr = [(p, t, f) for p, t, fs in structs[1:] for f in fs if names[f[2]][:1] not in b"*("]
        p, t, (fp, ft, fn) = nonptr[len(nonptr) // 2]
        cases = [_put(raw, at["names"], 0xFFFFFFFF, 4), _put(raw, at["types"], 0xFFFFFFFF, 4),
                 _put(raw, at["strc"], 0xFFFFFFFF, 4), _put(raw, structs[3][0] + 2, 0xFFFF, 2),
                 _put(raw, at["tlen"] + 2 * t, 0xFFFF, 2), _put(raw, at["tlen"] + 2 * ft, 0, 2),
                 _put(raw, fp + 2, 0xFFFF, 2), _put(raw, fp, 0xFFFF, 2), _put(raw, p, 0xFFFF, 2),
                 _put(raw, p, structs[2][1], 2)]                      # one type twice in STRC
        emb = next(((p2, t2, f) for p2, t2, fs in structs[1:] for f in fs
                    if f[1] in own and names[f[2]][:1] not in b"*("), None)
        if emb:                                                       # a struct embedding itself
            cases.append(_put(raw, emb[2][0], emb[1], 2))
        arr = next((i for i, nm in enumerate(names) if b"[" in nm and nm[:1] not in b"*("), None)
        if arr is not None:
            n0 = raw.index(names[arr] + b"\0", at["names"])
            k = n0 + names[arr].index(b"[") + 1
            cases += [_put(raw, k, ord("9"), 1), _put(raw, k - 1, ord("x"), 1)]
        if b"IDProperty" in types:
            k = raw.index(b"IDProperty\0", at["types"])
            cases.append(_put(raw, k, ord("J"), 1))
        dp = next(x[0] for x in blocks if x[1] == b"DNA1")
        cases.append(_put(raw, dp, int.from_bytes(b"DNAX", "little"), 4))
        info = ref._dna_info(raw, blocks)
        for bad in cases:
            check_all(bad, blocks, info)
            check_all(bad, multires.blend_blocks(bad), info)


def test_hostile_blocks():
    """Blocks sharing an address (numpy's argsort decides which number a pointer gets), a block's SDNA number set to
    IDProperty's, -1 or 0, a huge length, and the other header's heads with these blocks."""
    for _name, raw, blocks in _snaps():
        if len(blocks) < 20:
            continue
        info = ref._dna_info(raw, blocks)
        hs, so = ref._heads(raw)
        addr = [raw[p + 8:p + 16] for p, _c, _n in blocks]
        bad = bytearray(raw)
        for i in range(3, len(blocks), 3):                              # each a copy of the address before
            p = blocks[i][0]
            bad[p + 8:p + 16] = addr[i - 1]
        check_all(bytes(bad), blocks, info)
        data = [p for p, c, _n in blocks if c == b"DATA"]
        for s in (info[0], -1, 0, 0x7FFFFFFF):
            for p in data[:4]:
                check_all(_put(raw, p + so, s, 4), blocks, info)
        lp = blocks[2][0] + (16 if hs == 32 else 4)
        check_all(_put(raw, lp, (1 << 40) if hs == 32 else 0x7FFFFFFF, 8 if hs == 32 else 4), blocks, info)
        other = raw[:7] + (b"-v" if hs == 32 else b"17") + raw[9:]
        check_all(other, blocks, info)
        break
    else:
        raise AssertionError("no snapshot with 20 blocks")


def test_wrong_types():
    raw, blocks = _snaps()[0][1:]
    info = ref._dna_info(raw, blocks)
    for r in (None, 5, "BLENDER17-01v0500", bytearray(raw), memoryview(raw)):
        same(ref._heads, sd._heads, r)
        same(ref._dna_info, sd._dna_info, r, blocks)
        same(ref._digest, sd._digest, r, blocks, info)
        same(ref._digest, sd._digest, r, [])
        same_dna_digest(r, blocks)
    for b in (None, [], ()):
        same(ref._dna_info, sd._dna_info, raw, b)
        same(ref._digest, sd._digest, raw, b, info)
        same_dna_digest(raw, b)
    for i in (None, (), (3,), (-1, None)):
        same(ref._digest, sd._digest, raw, blocks, i)
    same(ref._ptr_words, sd._ptr_words, 64, None, 1)
    same(ref._ptr_words, sd._ptr_words, 64, (0, {}), 1)
    same(ref._ptr_words, sd._ptr_words, -64, info, next(iter(info[1])))


def main():
    for t in (test_names_the_engine, test_real_snapshots, test_flipped_bytes_seeded, test_flipped_bytes_hypothesis,
              test_cut_short, test_hostile_dna, test_hostile_blocks, test_wrong_types):
        H.run(t)
    H.finish()


if __name__ == "__main__":
    main()
