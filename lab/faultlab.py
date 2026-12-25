"""lab part: faults [i::n] of faults.json, one after another; each against its files until one is red that is green without the fault."""
import json, os, re, shutil, subprocess, sys, time
i, n = int(sys.argv[1]), int(sys.argv[2]); only = sys.argv[3].split(",") if len(sys.argv) > 3 else None
W, d, HERE = os.environ["HS_W"], os.path.join(os.environ["HS_OUT"], "..", "copy"), os.path.dirname(os.path.abspath(__file__))
F = [f for f in json.load(open(os.path.join(HERE, "faults.json"))) if not only or f[0].split()[0] in only][i::n]
REST = ["slider_change_of_mesh", "slider_held", "other_mesh", "brought_back", "object_back", "shared_jump", "multires", "position_cases", "position_true",
        "undo_position", "t1_real_undo", "linked_mesh", "driver_back", "position_keeps", "jump_adds_nothing", "t1_added", "crash_damaged", "persistence", "own_ids"]
shutil.copytree(W, d, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True); d = os.path.abspath(d)
def run(t):
    f = os.path.join(d, "tests", f"test_{t}.py" if t.startswith("core_") else f"test_bl_{t}.py")
    if not os.path.exists(f): return set(), set(), "NO FILE", ""
    env = dict(os.environ, PYTHONPATH=d + os.pathsep + os.environ["HS_ENG"], PYTHONIOENCODING="utf-8")
    try: q = subprocess.run([sys.executable, f], cwd=d, capture_output=True, env=env, timeout=420); x, why = (q.stdout + q.stderr).decode("utf-8", "replace"), ""
    except subprocess.TimeoutExpired as e: x, why = (e.stdout or b"").decode("utf-8", "replace"), "TIME"
    err = [l[:170] for l in x.splitlines() if "Error" in l]
    return set(re.findall(r"^FAIL (\S+)", x, re.M)), set(re.findall(r"^PASS (\S+)", x, re.M)), why, err[-1] if err else ""
control = {}
for name, m, a, r, first in F:
    p = os.path.join(d, "hindsight", *m.split("/")); s = open(p, encoding="utf-8").read(); assert s.count(a) == 1, name
    res, t0, seen = "NOT NOTICED", time.time(), []
    for t in first + [t for t in REST if t not in first and len(sys.argv) < 5]:
        open(p, "w", encoding="utf-8", newline="\n").write(s.replace(a, r))
        try: bad, ok, why, err = run(t)
        finally: open(p, "w", encoding="utf-8", newline="\n").write(s)
        seen.append(f"{t}:{len(ok)}")
        if not (bad or why or not ok): continue
        if t not in control: control[t] = run(t)
        cb, cok, cwhy, _e = control[t]
        gone = (bad - cb) | (cok - ok)
        if cwhy or not cok: seen[-1] += "(control %s)" % (cwhy or "none passed"); continue
        if gone: res = f"RED {t}: {sorted(gone)[:2]} control {len(cok)} passed {len(cb)} failed {why} {err}"; break
    print("RESULT", name, "|", res, "| %.0fs" % (time.time() - t0), "" if res[:3] == "RED" else " ".join(seen), flush=True)
