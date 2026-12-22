"""Where the bytes of real Unity histories go (lab only): python unity_size_map.py <engine.journal>..."""
import collections, json, struct, sys


def records(path):
    data = open(path, "rb").read()
    i = 0
    while i + 17 <= len(data) and data[i:i + 4] == b"HSJ1":
        t, h, p = struct.unpack_from("<BIQ", data, i + 4)
        end = i + 17 + h + p + 4
        if end > len(data):
            break
        yield t, data[i + 17:i + 17 + h], data[i + 17 + h:end - 4]
        i = end


def what(header, payload):
    """The kind of a step, split the way a person would: a changed field, an add, a delete, an asset, a scene event."""
    m = json.loads(header)
    try:
        b = json.loads(payload)
    except ValueError:
        return "not json", m, None
    objects = b.get("objects") or []
    kind = m["kind"]
    if b.get("scene"):
        kind = "scene event"
    elif b.get("assets"):
        kind = "asset"
    elif objects:
        ch = collections.Counter(o.get("change") for o in objects)
        kind = "+".join(sorted(ch)) + (" x1" if len(objects) == 1 else " x2-20" if len(objects) <= 20 else " x>20")
    return kind, m, b


if __name__ == "__main__":
    size, count, steps = collections.Counter(), collections.Counter(), collections.defaultdict(list)
    for path in sys.argv[1:]:
        for t, h, p in records(path):
            if t == 1:
                k, _, _ = what(h, p)
                steps[k].append((len(h), len(p)))
                k = "step"
            else:
                k = "type %d %s" % (t, json.loads(h).get("kind") if h[:1] == b"{" else "")
            size[k, "header"] += len(h)
            size[k, "payload"] += len(p)
            size[k, "frame"] += 21
            count[k] += 1
    total = sum(size.values())
    print("total", total)
    for k, n in count.most_common():
        print("%-24s n=%-6d %5.1f%%  header %d  payload %d  frame %d" % (
            k, n, 100 * sum(size[k, x] for x in ("header", "payload", "frame")) / total,
            size[k, "header"], size[k, "payload"], size[k, "frame"]))
    for k, v in sorted(steps.items(), key=lambda kv: -sum(map(sum, kv[1])))[:22]:
        s = sorted(map(sum, v))
        print("  %-26s n=%-6d bytes/step median %-7d mean %-8d header mean %d" % (
            k, len(v), s[len(s) // 2] + 21, sum(s) // len(s) + 21, sum(a for a, _ in v) // len(v)))
