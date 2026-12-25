"""f.py N..: plants fault N (-1: none) in a copy of HS_W, runs the whole tests/test_bl_ramps.py; RESULT lines."""
import os, shutil, subprocess, sys, tempfile
A = "hindsight/bl/adapters/"; C, M, S = A + "core.py", A + "materials.py", A + "settings.py"
D, R, W, H = "hindsight/bl/datarec.py", "hindsight/bl/runtime.py", "hindsight/bl/warnings.py", "hindsight/core/history.py"
F = [
 ("_props: bevel profile forgotten", C, '"CurveMapping": 32767, "CurveProfile": 511}', '"CurveMapping": 32767}'),
 ("_curve_lists: the combined curve forgotten", C, "[c.points for c in cv.curves]", "[c.points for c in cv.curves[:3]]"),
 ("curve_values: keyed points read as values", C, "struct_values(p, _CURVE_SKIP, anim=anim)", "struct_values(p, _CURVE_SKIP)"),
 ("set_curve_values: one point removed, not all", C, "        while len(pts) > len(rows):", "        if len(pts) > len(rows):"),
 ("set_curve_values: no update()", C, "        cv.update()\n", "        pass\n"),
 ("set_curve_values: Blender not told", C, "    cv.id_data.update_tag()", "    pass"),
 ("struct_values: keyed curve read as values", C, "curve_values(v, anim)", "curve_values(v)"),
 ("set_struct_values: curves first", C, '(0 if "ref" in kv[1] else 2)', "0"),
 ("capture_tree: keyed Normal read as a value", M, "ov = ANIMATED if keyed else ", "ov = "),
 ("write_tree: ANIMATED written", M, ' and rec["out"] != ANIMATED:', ":"),
 ("settings_of: only a light with its nodes on", S, "bpy.types.Light) and idb.node_tree is not None:", "bpy.types.Light) and idb.use_nodes:"),
 ("write_settings: use_nodes left on", S, '                idb.use_nodes = v["use_nodes"]\n', ""),
 ("_diff: not kept", D, "a = old[k] = whole ", "a = whole "),
 ("write: read only after a failure", D, "    if failed or any(type(st.values.get((aid, p))) is dict for aid, ps in data_keys.items() for p in ps):", "    if failed:"),
 ("_saved_or_dropped: first step counts", R, "for i in reversed(range(len(h.entries) if h is not None and old else 0)):", "for i in range(len(h.entries) if h is not None and old else 0):"),
 ("_saved_or_dropped: only before the position", R, "reversed(range(len(h.entries) if", "reversed(range(h.cursor if"),
 ("_saved_or_dropped: another object's step", R, "        if e.target == u and e.meta.get(\"label\") == OUTSIDE_LABEL and _take", "        if e.meta.get(\"label\") == OUTSIDE_LABEL and _take"),
 ("_back_together: filled in is the same", R, " \\\n                            and was == datarec._state(u).values:", ":"),
 ("_back_together: saved values only", R, "                    was = _saved_or_dropped(rec, u, left)", "                    was = _saved_values(rec)"),
 ("_check_outside: saved values only", R, "    old, outside = _saved_or_dropped(rec, u, left), False", "    old, outside = _saved_values(rec), False"),
 ("everything_notes: from two strips", W, 'else se.sequences):', 'else se.sequences) > 1:'),
 ("_later: Normal direction forgotten", H, '(key, at) in (("out", _NODE), ("node_tree", "data.values"))', '(key, at) in (("node_tree", "data.values"),)'),
 ("known: a damaged record raises", H, "    except Exception:       # a damaged record: compared as it is\n        return old", "    except ZeroDivisionError:\n        return old"),
 ("_known: other type under the name", H, " if types.get(n) == t}", "}"),
 ("_known: order into one socket ignored", H, "lambda r: r[2:4]", "None"),
 ("_known: order of nodes is a change", H, '(("nodes", None), (', '((('),
 ("apply_record: not filled in", H, "known(v, self.values.get(k), path)", "v"),
 ("_later: a light's nodes forgotten", H, '(key, at) in (("out", _NODE), ("node_tree", "data.values"))', '(key, at) in (("out", _NODE),)'),
 ("own: a full ramp is refused", C, "any(len(rows) > _CURVE", "any(len(rows) >= _CURVE"),
 ("own: a point too few isn't said", C, "        if len(pts) != len(rows): ", "        if False: "),
 ("own: the profile isn't made again", C, "        cv.initialize(len(cv.segments)) ", "        pass "),
 ("own: the profile by update()", C, "        cv.initialize(len(cv.segments)) ", "        cv.update() "),
]
if __name__ == "__main__":
    v = "%d.%d" % __import__("bpy").app.version[:2]
    for i in map(int, sys.argv[1:]):
        t = tempfile.mkdtemp() + "/w"
        shutil.copytree(os.environ["HS_W"], t, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        name, f, a, b = F[i] if i >= 0 else ("CONTROL", H, "MeshState", "MeshState")
        s = open(f"{t}/{f}", encoding="utf-8").read()
        if i >= 0 and s.count(a) != 1:
            print("RESULT", v, i, name, "| PATTERN", s.count(a)); continue
        open(f"{t}/{f}", "w", encoding="utf-8").write(s.replace(a, b))
        p = subprocess.run([sys.executable, "tests/test_bl_ramps.py"], cwd=t, env=dict(os.environ, PYTHONPATH=t + os.pathsep + os.environ["HS_ENG"]), capture_output=True, text=True, errors="replace")
        ls = (p.stdout + p.stderr).splitlines()
        print("RESULT", v, i, name, "|", "NOTICED" if p.returncode else "green", sum(l.startswith("PASS") for l in ls), "|", *[l[5:75] for l in ls if l.startswith("FAIL ")][:3], flush=True)
        shutil.rmtree(t, ignore_errors=True)
