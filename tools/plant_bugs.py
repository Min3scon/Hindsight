"""Measure how many planted bugs the Blender tests catch: 60 small believable bugs, one at a time.

    python tools/plant_bugs.py list                                  # the 60 bugs (same list for the same code)
    python tools/plant_bugs.py cover --blender EXE --out DIR [--shard 0/4]
    python tools/plant_bugs.py run --blender EXE --cover DIR --out FILE.tsv [--shard 0/15] [--only 3,7]
    python tools/plant_bugs.py plant 7                               # leave bug 7 in the code (undo: git checkout)

`cover` runs every test file and notes which lines of hindsight/ it executes. `run` plants each bug,
runs the test files that execute that line plus the ones that start other processes, fastest first,
and stops at the first red one. A red file is run again on the clean code: if it is red there too it proves nothing.
"""
import argparse
import ast
import glob
import os
import random
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
SEED = 60
KNOWN_RED = {"test_bl_t1_migrate.py"}       # needs the beta 1 zip, not in the repository
R, D = "bl/runtime.py", "bl/datarec.py"
# area: (how many, {file: functions, None = all of them})
AREAS = {
    "record": (12, {D: "on_update tick finish_operation _edit_step _same_values _diff _data_diff _moves_only _mesh_step "
                       "flush_pending commit _commit place _settle_time catch_up capture baseline _operation_running",
                    R: "commit commit_edit _observe _deltas_match _inverse_matches _read_back _apply_to_state can_record "
                       "check_mode_transition _on_depsgraph _tick_once _commit_dirty read_mesh_snapshot _clamp_state_weights",
                    "core/step.py": None, "core/delta.py": None, "bl/guard.py": None}),
    "back and forward": (10, {R: "_goto_history goto global_goto _crossings _multires_stops _owner_merge _after_mesh_write "
                                 "_write_state mesh_changed step set_global _groups _extend_groups _entry _pos_index "
                                 "_plan_index _gpos _position _leave_edit_for_push _reenter_edit _switch_to delete_past",
                              D: "write split_keys _sync_hidden_keys resolve_missing_refs sync_missing_refs",
                              "core/history.py": None, "core/globaltl.py": None, "bl/meshio.py": None}),
    "save and load": (12, {"bl/persistence.py": None, "core/persist.py": None, "core/journal.py": None,
                           "core/framing.py": None, "core/store.py": None,
                           R: "on_load_post _bridge_from_backup check_outside_changes"}),
    "undo matching": (8, {D: "push_undo note_jump recorded_values drop_undone_jumps _jump_candidate _jump_matches on_undo "
                             "_on_undo _left_crossed _step_matches _records_match left_at can_push rebaseline",
                          R: "_put_back_after_native_undo _after_native_undo on_undo on_redo _revert",
                          "bl/idmap.py": None}),
    "objects made and deleted": (6, {"bl/adapters/objects.py": None, "bl/adapters/scene.py": None,
                                     "bl/adapters/colls.py": None, "bl/joinsep.py": None, "bl/dupsep.py": None,
                                     "bl/cleanup.py": None,
                                     D: "_scene_deleted _scenes_made find_deleted bring_back refresh_bodies _pack_body _body"}),
    "Movie Mode": (6, {"bl/movie.py": None, "bl/camrig.py": None, "bl/morph.py": None}),
    "panel buttons": (6, {"bl/ops_core.py": None, "bl/ui_panel.py": None, "bl/ui_menu.py": None, "bl/scrubber.py": None}),
}
KINDS = ("condition", "off by one", "missing call", "wrong default", "swallowed error", "not restored")
FLIP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
        ast.In: ast.NotIn, ast.NotIn: ast.In}
QUIET = re.compile(r"log|print|debug|warn|perf|report|label|separator|tag_redraw|_note", re.I)


def _name(call):
    return ast.unparse(call.func)


def _sites(fn):
    """(kind, node to replace, new text) for one function, nested functions left to themselves."""
    a = fn.args
    for d in a.defaults + [k for k in a.kw_defaults if k is not None]:
        if isinstance(d, ast.Constant) and isinstance(d.value, bool):
            yield "wrong default", d, str(not d.value)
    todo = [(s, False) for s in fn.body]
    while todo:
        n, final = todo.pop()
        if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(n, ast.Try):
            todo += [(s, True) for s in n.finalbody]
            todo += [(s, final) for s in n.body + n.handlers + n.orelse]
            continue
        todo += [(c, final) for c in ast.iter_child_nodes(n)]
        if final and isinstance(n, (ast.Assign, ast.Expr)):
            yield "not restored", n, "pass"
        elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and not QUIET.search(_name(n.value)):
            yield "missing call", n, "pass"
        elif isinstance(n, ast.Raise):
            yield "swallowed error", n, "pass"
        elif isinstance(n, ast.ExceptHandler) and not isinstance(n.body[0], (ast.Pass, ast.Raise, ast.Continue)):
            if len(n.body) == 1 and not isinstance(n.body[0], ast.Return):
                yield "swallowed error", n.body[0], "pass"
        elif isinstance(n, ast.BoolOp):
            for i in range(len(n.values)):      # one condition forgotten
                rest = n.values[:i] + n.values[i + 1:]
                new = rest[0] if len(rest) == 1 else ast.BoolOp(n.op, rest)
                yield "condition", n, f"({ast.unparse(new)})"
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            yield "condition", n, f"({ast.unparse(n.operand)})"
        elif isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in FLIP:
            new = ast.Compare(n.left, [FLIP[type(n.ops[0])]()], n.comparators)
            order = isinstance(n.ops[0], (ast.Lt, ast.LtE, ast.Gt, ast.GtE))
            yield ("off by one" if order else "condition"), n, f"({ast.unparse(new)})"
        elif isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub)) and \
                isinstance(n.right, ast.Constant) and n.right.value == 1:
            yield "off by one", n, f"({ast.unparse(n.left)})"
        elif isinstance(n, ast.Call):
            for k in n.keywords:
                if isinstance(k.value, ast.Constant) and isinstance(k.value.value, bool):
                    yield "wrong default", k.value, str(not k.value.value)


def _functions(tree, path=()):
    for n in ast.iter_child_nodes(tree):
        here = path + (n.name,) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) else path
        if isinstance(n, ast.FunctionDef):
            yield here, n
        yield from _functions(n, here)


def _mutate(src, node, new):
    """`src` (bytes) with the text of `node` replaced; ast counts columns in UTF-8 bytes."""
    lines = src.splitlines(keepends=True)
    a = sum(map(len, lines[:node.lineno - 1])) + node.col_offset
    b = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    return src[:a] + new.encode() + src[b:], src[a:b].decode()


def bugs():
    """The planted bugs: per area, kinds in turn, a random function that has none yet, a random place in it."""
    rng, out = random.Random(SEED), []
    for area, (count, files) in AREAS.items():
        pool = {}                            # kind: {(file, function): [(node, new)]}
        for rel, names in files.items():
            with open(os.path.join(ROOT, "hindsight", rel), "rb") as fh:
                src = fh.read()
            for path, fn in _functions(ast.parse(src)):
                if names is not None and not set(names.split()) & set(path):
                    continue
                stmts = [s for s in ast.walk(fn) if isinstance(s, ast.stmt) and s is not fn]
                for kind, node, new in _sites(fn):
                    out_src, old = _mutate(src, node, new)
                    ast.parse(out_src)       # must still be valid Python
                    holder = [s.lineno for s in stmts if s.lineno <= node.lineno and s.end_lineno >= node.end_lineno]
                    first = max(holder) if holder else fn.body[0].lineno
                    last = node.end_lineno if holder else fn.body[-1].end_lineno
                    pool.setdefault(kind, {}).setdefault((rel, ".".join(path)), []).append(
                        dict(area=area, file=rel, line=node.lineno, fn=".".join(path), kind=kind, old=old, new=new,
                             src=out_src, reach=(first, last)))
        kinds, used = [k for k in KINDS if k in pool], set()
        rng.shuffle(kinds)
        turn = 0
        while count:
            free = [f for f in sorted(pool[kinds[turn % len(kinds)]]) if f not in used]
            turn += 1
            if free:
                f = rng.choice(free)
                used.add(f)
                out.append(rng.choice(pool[kinds[(turn - 1) % len(kinds)]][f]))
                count -= 1
    for i, b in enumerate(out, 1):
        b["n"] = i
    return out


TRACER = '''
import os, sys
_seen, _out = set(), open(os.environ["PLANT_TRACE"], "a", buffering=1, encoding="utf-8")
_base, _m = os.environ["PLANT_BASE"], sys.monitoring
def _line(code, line):
    f = code.co_filename.replace(os.sep, "/")
    i = f.find("/hindsight/")
    if i >= 0 and (f, line) not in _seen and f.startswith(_base):
        _seen.add((f, line))
        _out.write(f"{os.path.abspath(f)[len(_base) + 11:].replace(os.sep, '/')}\\t{line}\\n")
    return _m.DISABLE
_m.use_tool_id(_m.COVERAGE_ID, "plant_bugs")
_m.register_callback(_m.COVERAGE_ID, _m.events.LINE, _line)
_m.set_events(_m.COVERAGE_ID, _m.events.LINE)
'''


def _run(exe, env, test, timeout, before=()):
    """(green, seconds, the lines that say why not) for one test file in Blender; green as in run_tests.py."""
    t = time.time()
    try:
        r = subprocess.run([exe, "-b", "--factory-startup", "--python-exit-code", "1", *before, "--python", test],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return False, time.time() - t, f"no end after {timeout:.0f} s"
    out = r.stdout + r.stderr
    ok = r.returncode == 0 and "FAIL " not in out and "PASS " in out
    why = [line for line in out.splitlines() if line.startswith("FAIL ")][:3] or [f"rc={r.returncode}"]
    err = [line for line in out.splitlines() if re.match(r"\w*(Error|Exception)\b", line)][:1]
    return ok, time.time() - t, "" if ok else "; ".join(why + err)


def _tests():
    return sorted(f for f in glob.glob(os.path.join(ROOT, "tests", "test_*.py")) if os.path.basename(f) not in KNOWN_RED)


def cover(exe, env, out, shard):
    os.makedirs(out, exist_ok=True)
    tracer = os.path.join(out, "tracer.py")
    with open(tracer, "w", encoding="utf-8") as fh:
        fh.write(TRACER)
    for f in _tests()[shard[0]::shard[1]]:
        name = os.path.basename(f)
        dst = os.path.join(out, name[:-3] + ".cov")
        e = dict(env, PLANT_TRACE=dst, PLANT_BASE=ROOT.replace(os.sep, "/"))
        ok, secs, why = _run(exe, e, f, 3600, ("--python", tracer))
        with open(dst, "a", encoding="utf-8") as fh:
            fh.write(f"#secs\t{secs:.1f}\n")
        print(f"{'ok  ' if ok else 'FAIL'} {name} {secs:.1f}s {why}", flush=True)
    os.remove(tracer)


def run(exe, env, covdir, out, shard, only):
    reach, secs = {}, {}
    for p in glob.glob(os.path.join(covdir, "**", "*.cov"), recursive=True):
        name = os.path.basename(p)[:-4] + ".py"
        with open(p, encoding="utf-8") as fh:
            for row in fh:
                a, b = row.rstrip("\n").split("\t")
                if a == "#secs":
                    secs[name] = float(b)
                else:
                    reach.setdefault((a, int(b)), set()).add(name)
    tests = {os.path.basename(f): f for f in _tests()}
    assert set(secs) == set(tests), f"no coverage for {sorted(set(tests) - set(secs))}"
    spawn = {n for n, f in tests.items() if re.search(r"subprocess|Popen", open(f, encoding="utf-8").read())}
    with open(out, "w", encoding="utf-8") as fh:
        for b in [b for b in bugs() if not only or b["n"] in only][shard[0]::shard[1]]:
            path = os.path.join(ROOT, "hindsight", b["file"])
            with open(path, "rb") as src:
                clean = src.read()
            lines = range(b["reach"][0], b["reach"][1] + 1)
            hit = set().union(*(reach.get((b["file"], n), ()) for n in lines))
            verdict, by, why, t0 = "missed" if hit else "missed (line never runs)", "", "", time.time()
            for name in sorted(hit | spawn, key=lambda n: secs[n]):
                limit = 120 + 5 * secs[name]
                try:
                    with open(path, "wb") as dst:
                        dst.write(b["src"])
                    ok, _s, why_ = _run(exe, env, tests[name], limit)
                finally:
                    with open(path, "wb") as dst:
                        dst.write(clean)
                if not ok and _run(exe, env, tests[name], limit)[0]:
                    verdict, by, why = "caught", name, why_
                    break
            row = [b["n"], b["area"], f"{b['file']}:{b['line']}", b["fn"], b["kind"], b["old"], b["new"], len(hit),
                   verdict, by, why, f"{time.time() - t0:.0f}"]
            fh.write("\t".join(" ".join(str(c).split())[:200] for c in row) + "\n")
            fh.flush()
            print(*row[:5], verdict, by, why, sep=" | ", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("list", "cover", "run", "plant"))
    ap.add_argument("number", nargs="?", type=int)
    ap.add_argument("--blender")
    ap.add_argument("--cover")
    ap.add_argument("--out")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    if a.what == "list":
        for b in bugs():
            print(b["n"], b["area"], f"{b['file']}:{b['line']}", b["fn"], b["kind"],
                  " ".join(b["old"].split())[:90] + "  ->  " + b["new"][:80], sep=" | ")
    elif a.what == "plant":
        b = next(b for b in bugs() if b["n"] == a.number)
        with open(os.path.join(ROOT, "hindsight", b["file"]), "wb") as fh:
            fh.write(b["src"])
        print("planted", b["n"], f"{b['file']}:{b['line']}", b["old"], "->", b["new"])
    else:
        import run_tests
        exe, env = os.path.abspath(a.blender), run_tests._sandbox_env("plant")
        i, n = map(int, a.shard.split("/"))
        if a.what == "cover":
            cover(exe, env, os.path.abspath(a.out), (i, n))
        else:
            run(exe, env, a.cover, a.out, (i, n), {int(x) for x in a.only.split(",") if x})


if __name__ == "__main__":
    main()
