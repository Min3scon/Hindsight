"""Smallest possible Unity history, measured outside the product (lab only, #273).
python unity_small_steps.py steps <engine.journal>...   one-object steps: today against sealed blocks, bit for bit
python unity_small_steps.py checkpoints <journal>...    whole scenes against differences from the one before
python unity_small_steps.py assets <.hindsight/assets>  stored copies: zlib, zstd, difference from the version before
"""
import collections, json, os, random, struct, sys, time, uuid, zlib
import numpy as np
import zstandard as zs
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from unity_size_map import records, what

C19 = zs.ZstdCompressor(level=19)
C3 = zs.ZstdCompressor(level=3)


def dump(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode()


def varint(n):
    n = n * 2 if n >= 0 else -n * 2 - 1
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


class Names(dict):
    """Every text once per file; a step holds its number."""
    def of(self, s):
        return self.setdefault(s, len(self))


AXIS = {"m_LocalPosition": "localPosition", "m_LocalScale": "localScale", "m_LocalRotation": "localRotation"}


def moved(state, props):
    """The state after a step, from the state before and its changed fields; what the recorder's JSON holds twice."""
    out = dict(state)
    for p in props:
        head, _, axis = p["path"].partition(".")
        if head in AXIS and axis:
            v = dict(out[AXIS[head]])
            v[axis] = float(np.float32(p["after"]))
            out[AXIS[head]] = v
    return out


def label_of(state, props):
    head = props[0]["path"].partition(".")[0] if props else ""
    if head not in ("m_LocalPosition", "m_LocalScale"):
        return None
    v = state[AXIS[head]]
    return "Set %s to (%.2f, %.2f, %.2f) in %s" % (head[7:], v["x"], v["y"], v["z"], state["name"])


class Packer:
    """Columns of one block; `known` is the chain: what the step before left behind. `raw` holds what does not fit."""
    def __init__(self):
        self.names, self.states, self.values = Names(), {}, {}
        self.kinds = collections.Counter()

    def block(self, steps):
        col = collections.defaultdict(bytearray)
        last = 0
        # A block opens alone (random access), so it may only look back inside itself: the first touch writes in full.
        states, values = {}, {}
        for h, p in steps:
            if not self.one(col, states, values, h, p, last):
                col["flag"].append(255)
                col["raw"] += struct.pack("<II", len(h), len(p)) + h + p
                self.kinds["raw"] += 1
            else:
                self.kinds["packed"] += 1
            last = json.loads(h)["ticks"]
        blob = b"".join(struct.pack("<I", len(c)) + c for c in col.values())
        return {k: len(C19.compress(bytes(v))) for k, v in col.items()}, C19.compress(blob)

    def one(self, col, states, values, h, p, last):
        m, b = json.loads(h), json.loads(p)
        o = b.get("objects") or []
        if len(o) != 1 or o[0]["change"] != "changed" or o[0]["componentsAdded"] or o[0]["componentsRemoved"] or b["assets"]:
            return False
        o, i, n = o[0], b["objectId"], self.names
        after = moved(o["before"], o["properties"])
        label = label_of(after, o["properties"])
        flag = (o["after"] != after) | (b["name"] != label) << 1 | (states.get(i) != o["before"]) << 2
        # Built again from what is kept, the way the reader would; any difference keeps the step raw.
        again = {"schemaVersion": 2, "name": b["name"], "objectId": i, "before": o["before"], "after": o["after"],
                 "objects": [{"objectId": i, "change": "changed", "before": o["before"], "after": o["after"],
                              "properties": o["properties"], "componentsAdded": [], "componentsRemoved": []}], "assets": []}
        meta = {k: m[k] for k in ("id", "ticks", "scene", "branch", "kind", "schema", "hasAssets", "assets")}
        if dump(again) != p or dump(meta) != h:
            return False
        col["flag"].append(flag)
        col["time"] += varint(m["ticks"] - last)
        col["id"] += bytes.fromhex(m["id"])
        col["object"] += varint(n.of(i))
        col["same"] += varint(n.of(json.dumps([m["scene"], m["branch"], m["kind"], m["schema"], m["hasAssets"], m["assets"]])))
        col["same"] += varint(len(o["properties"]))
        if flag & 1:
            col["state"] += dump(o["after"])
        if flag & 2:
            col["label"] += b["name"].encode() + b"\0"
        if flag & 4:
            col["state"] += dump(o["before"])
        for q in o["properties"]:
            key = (i, q["component"], q["path"])
            col["field"] += varint(n.of(q["component"] + "\0" + q["path"]))
            for s in ([] if values.get(key) == q["before"] else [q["before"]]) + [q["after"]]:
                f = self.number(s)
                col["value"] += (b"\1" + f) if f else b"\0" + s.encode() + b"\0"
            col["chain"].append(values.get(key) == q["before"])
            values[key] = q["after"]
        states[i] = o["after"]
        return True

    @staticmethod
    def number(s):
        try:
            f = np.float32(s)
        except ValueError:
            return None
        return struct.pack("<f", f) if np.isfinite(f) and np.format_float_positional(f, trim="-") == s else None


def cubes(real, n, objects=500, seed=1):
    """n moves made from one real recorded move: its JSON, with other objects, ids, times and full-precision values."""
    r = random.Random(seed)
    h, p = real
    m, b = json.loads(h), json.loads(p)
    m["assets"] = []
    base = b["objects"][0]["before"]
    ids = ["session-object:" + uuid.UUID(int=r.getrandbits(128)).hex for _ in range(objects)]
    state = [dict(base, name="Cube (%d)" % k, siblingIndex=k) for k in range(objects)]
    t, k = m["ticks"], 0
    text = lambda f: np.format_float_positional(np.float32(f), trim="-")
    for _ in range(n):
        if r.random() < .3:
            k = r.randrange(objects)
        t += int(r.lognormvariate(1, 1) * 1e7)
        old = state[k]
        ax = r.choice("xyz")
        v = float(np.float32(old["localPosition"][ax] + r.gauss(0, 2)))
        q = {"component": "UnityEngine.Transform#0", "path": "m_LocalPosition." + ax,
             "before": text(old["localPosition"][ax]), "after": text(v)}
        new = moved(old, [q])
        state[k] = new
        o = {"objectId": ids[k], "change": "changed", "before": old, "after": new, "properties": [q], "componentsAdded": [], "componentsRemoved": []}
        yield (dump(dict(m, id=uuid.UUID(int=r.getrandbits(128)).hex, ticks=t)),
               dump({"schemaVersion": 2, "name": label_of(new, [q]), "objectId": ids[k], "before": old, "after": new, "objects": [o], "assets": []}))


def report(title, steps, block=256):
    t0 = time.perf_counter()
    n = len(steps)
    head, body = sum(len(h) for h, _ in steps), sum(len(p) for _, p in steps)
    print("== %s: n=%d journal %.1f B/step (frame 21, header %.1f, payload %.1f)" % (title, n, 21 + (head + body) / n, head / n, body / n))
    whole = [h + p for h, p in steps]
    parts, part = [], bytearray()
    for w in whole:
        part += w
        if len(part) >= 4 << 20:
            parts.append(part); part = bytearray()
    parts.append(part)
    print("  .hindsight file, 4 MB zlib parts: %.1f B/step" % (sum(len(zlib.compress(x, 6)) for x in parts[:12]) * len(parts) / min(12, len(parts)) / n), flush=True)
    for size in (64, 256, 1024):
        joined = [b"".join(whole[i:i + size]) for i in range(0, n, size)]
        print("  JSON as it is, blocks of %d: zstd3 %.1f, zstd19 %.1f B/step" % (
            size, sum(len(C3.compress(j)) for j in joined) / n, sum(len(C19.compress(j)) for j in joined[:12]) / min(n, 12 * size)))
    pk, cols, total = Packer(), collections.Counter(), 0
    for i in range(0, n, block):
        c, blob = pk.block(steps[i:i + block])
        cols.update(c)
        total += len(blob)
    table = len(C19.compress("\0".join(pk.names).encode()))
    print("  columns, blocks of %d, zstd19: %.1f B/step + names once %d B = %.1f; %s" % (block, total / n, table, (total + table) / n, dict(pk.kinds)))
    print("  per column B/step: " + ", ".join("%s %.1f" % (k, v / n) for k, v in cols.most_common()), "(%.0f s)" % (time.perf_counter() - t0))


if __name__ == "__main__":
    mode, paths = sys.argv[1], sys.argv[2:]
    if mode == "steps":
        kinds = collections.defaultdict(list)
        for path in paths:
            for t, h, p in records(path):
                if t == 1:
                    kinds[what(h, p)[0]].append((h, p))
        for k in ("changed x1", "created x1", "deleted x1", "changed x2-20", "changed x>20", "created x>20", "asset", "scene event"):
            if kinds[k]:
                report("real " + k, kinds[k][:3000] if "x>" not in k else kinds[k][:3])
        cube = next(s for s in kinds["changed x1"] if b"m_LocalPosition.x" in s[1] and json.loads(s[1])["name"].startswith("Set Position"))
        for n in (1000, 100000):
            report("built from one real move, %d steps, 500 objects" % n, list(cubes(cube, n)))
    elif mode == "checkpoints":
        now = one = diff = raw = pairs = 0
        for path in paths:
            prev = {}
            for t, h, p in records(path):
                m = json.loads(h) if t == 6 else {}
                if m.get("kind") != "checkpoint" or p[:1] != b"\3" or m["raw"] < 2000:
                    continue
                data = zs.ZstdDecompressor().decompress(p[1:], max_output_size=m["raw"])
                before = prev.get(m["scene"])
                prev[m["scene"]] = data
                if before is None:
                    continue
                d = zs.ZstdCompressionDict(before, dict_type=zs.DICT_TYPE_RAWCONTENT)
                delta = zs.ZstdCompressor(level=19, dict_data=d).compress(data)
                assert zs.ZstdDecompressor(dict_data=d).decompress(delta, max_output_size=len(data)) == data
                pairs += 1; print(len(data), len(p), len(delta), max(data.count(b"session-object:"), data.count(b"GlobalObjectId_V1"))); raw += len(data); now += len(p); one += len(C19.compress(data)); diff += len(delta)
        print("checkpoints with one before them: %d, raw %d, now %d, zstd19 %d, difference from the one before %d" % (pairs, raw, now, one, diff))
    elif mode == "assets":
        for root in paths:
            files = [os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs]
            files.sort(key=os.path.getmtime)
            tot = collections.Counter()
            seen = {}
            for f in files:
                blob = open(f, "rb").read()
                if blob[:1] not in (b"\0", b"\5"):
                    tot["other"] += len(blob); continue
                data = blob[1:] if blob[:1] == b"\0" else zlib.decompress(blob[1:])
                tot["n"] += 1; tot["raw"] += len(data); tot["now"] += len(blob); tot["on disk, 4 KB clusters"] += -(-len(blob) // 4096) * 4096
                z = min(len(C19.compress(data)), len(data))
                tot["zstd19"] += z
                key = data[:40]
                if key in seen:
                    d = zs.ZstdCompressionDict(seen[key], dict_type=zs.DICT_TYPE_RAWCONTENT)
                    z = min(z, len(zs.ZstdCompressor(level=19, dict_data=d).compress(data)))
                seen[key] = data
                tot["zstd19 or difference from the last alike"] += z
            print(root[-60:], dict(tot))
        # A texture painted ten times, uncompressed (TGA, PSD, EXR alike) and as PNG.
        rng = np.random.default_rng(1)
        y, x = np.mgrid[0:1024, 0:1024]
        img = np.stack([(np.sin(x / 90) + np.cos(y / 70)) * 50 + 128 + rng.normal(0, 3, x.shape) for _ in range(4)], -1).clip(0, 255).astype(np.uint8)
        versions = []
        for k in range(10):
            img = img.copy()
            a, b = rng.integers(0, 900, 2)
            img[a:a + 100, b:b + 100, :3] = (img[a:a + 100, b:b + 100, :3] // 2 + 60)
            versions.append(img.tobytes())
        png = [zlib.compress(v, 6) for v in versions]  # a PNG's body is a deflate stream too
        for name, vs in (("uncompressed", versions), ("PNG-like", png)):
            w = 27  # the window has to reach the version before
            full = [len(C19.compress(v)) for v in vs[:1]]
            pars = zs.ZstdCompressionParameters.from_level(12, window_log=w, enable_ldm=True)
            deltas = [len(zs.ZstdCompressor(compression_params=pars, dict_data=zs.ZstdCompressionDict(a, dict_type=zs.DICT_TYPE_RAWCONTENT)).compress(b)) for a, b in zip(vs, vs[1:])]
            print("texture x10 %s: raw %d, now %d, zstd12 whole %d, first whole + 9 differences %d" % (
                name, sum(map(len, vs)), sum(len(zlib.compress(v, 6)) for v in vs), sum(len(zs.ZstdCompressor(level=12).compress(v)) for v in vs), full[0] + sum(deltas)))
