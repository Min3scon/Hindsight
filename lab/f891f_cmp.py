"""h891_rig's compare without rounding: numbers count as different from TOL on; MAX keeps the largest difference seen per key and how many a rounding to 3 places calls different."""
import os
import h891_rig as R

TOL = float(os.environ.get("TOL", "1e-4"))
MAX = {}
R.r4 = lambda v: [float(x) + 0.0 for x in v]


def walk(a, b, key, at, out):
    if isinstance(a, bool) or isinstance(b, bool) or not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in {**a, **b}: walk(a.get(k, "-none-"), b.get(k, "-none-"), key, at + "/" + str(k), out)
        elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            if len(a) != len(b): out.append(f"{key}{at}: length {len(a)} -> {len(b)}")
            else:
                for i, (x, y) in enumerate(zip(a, b)): walk(x, y, key, at + "/" + str(i), out)
        elif a != b: out.append(f"{key}{at}: {str(a)[:90]} -> {str(b)[:90]}")
        return
    d = abs(a - b); m = MAX.setdefault(key, [0.0, "", 0])
    if d > m[0]: m[:2] = [d, f"{at} {a!r} -> {b!r}"]
    if round(a, 3) != round(b, 3): m[2] += 1
    if d > TOL: out.append(f"{key}{at}: {a!r} -> {b!r}")


def diff(a, b):
    out = []
    for n in sorted(set(a) | set(b)):
        if n not in a or n not in b: out.append(n + (" GONE" if n in a else " EXTRA")); continue
        for k in {**a[n], **b[n]}: walk(a[n].get(k, "-none-"), b[n].get(k, "-none-"), f"{n}.{k}", "", out)
    return out


R.diff = diff
