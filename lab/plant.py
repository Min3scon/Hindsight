"""plant.py N: one planted fault in the lab's throwaway tree: do the tests notice it?"""
import os, subprocess, sys
W = os.environ["HS_W"]; C, D, M, R = "hindsight/bl/adapters/core.py", "hindsight/bl/datarec.py", "hindsight/bl/adapters/meshlists.py", "hindsight/bl/runtime.py"
F = [
 ("a nearest value is not made the baseline", D, "if (len(adapters.REFUSED), adapters.NEAREST[0]) != before:", "if len(adapters.REFUSED) != before[0]:"),
 ("what Blender only rounded is refused", C, "math.isclose(now, v, rel_tol=1e-6, abs_tol=1e-6) or attr", "attr"),
 ("under the least is refused", C, " or v < p.hard_min", ""),
 ("over the most is nearest too", C, "v < p.hard_min", "v < p.hard_min or v > p.hard_max"),
 ("no table of computed limits", C, 'attr in _COMPUTED or', ""),
 ("no second try", C, "        if len(left) == len(items):\n", "        if left:\n"),
 ("what depends on it is not looked at", D, "for p in (q, *adapters.DEPENDENTS.get(q, ()))}", "for p in (q,)}"),
 ("a shape beside it is not a part", D, "part = shape or any(", "part = any("),
 ("a refused number is not put back", C, "        setattr(owner, attr, to_rna(was))\n        raise", "        raise"),
 ("the shape key's value before its range", M, "dict(sorted(zip(_SK_FIELDS, b[1:1 + len(_SK_FIELDS)]), key=lambda fv: fv[0] == \"value\"))", "dict(zip(_SK_FIELDS, b[1:1 + len(_SK_FIELDS)]))"),
 ("0.0 and -0.0 are the same", C, "a == b != 0.0 or", "a == b or"),
 ("uid_tracked forgets the ones turned off", D, "    return uid in r.everything and uid not in r.disabled", "    return uid in r.everything"),
 ("a message for a nearest value", D, "bad = [k for k in left if failed[k[0]] & {None, k[1]}]", "bad = list(left)"),
 ("what is left is not the baseline", D, "        for k, b in left.items():\n            st.values.pop(k, None)", "        for k, b in ():\n            st.values.pop(k, None)"),
 ("an object's place is set without a look at the numbers", C, " and all(map(math.isfinite, v)) and _F32.unpack(_F32.pack(*v)) == tuple(v)", ""),
]
if __name__ == "__main__":
    name, path, a, b = F[int(sys.argv[1])]
    s = open(W + "/" + path, encoding="utf-8", newline="").read().replace("\r\n", "\n"); assert s.count(a) == 1, (name, s.count(a))
    open(W + "/" + path, "w", encoding="utf-8", newline="").write(s.replace(a, b))
    import glob
    first = [W + "/tests/test_bl_refused_value.py"]; rest = [f for f in sorted(glob.glob(W + "/tests/test_bl_*.py")) if f not in first and "perf" not in f and "migrate" not in f]
    red = []
    for f in first + rest:
        if red and f not in first: break
        r = subprocess.run([sys.executable, f], cwd=W, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
        if r.returncode: red += [os.path.basename(f)] + [x[5:90] for x in r.stdout.decode("utf-8", "replace").splitlines() if x.startswith("FAIL ")]
    print("RESULT", sys.argv[1], name, "->", "NOTICED" if red else "NOT NOTICED", red, flush=True)
