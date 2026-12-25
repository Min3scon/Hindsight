"""chk-708: planted faults. argv: version, tag, worktree, indexes (comma) or all. Prints RESULT lines only."""
import os, re, shutil, subprocess, sys, tempfile, time
import bpy
v = bpy.app.version_string
W, which = os.environ["HS_W"], sys.argv[1]
T = tempfile.mkdtemp() + "/t"
if which == "dyn":
    for who in ("W", "BASE"):
        t, e = os.environ["HS_" + who], os.environ["HS_ENG" if who == "W" else "HS_BASE_ENG"]
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "dyn708.py")], cwd=t, env=dict(os.environ, HS_T=t, HS_WHO=who, PYTHONPATH=t + os.pathsep + e), capture_output=True, text=True, errors="replace")
        o = p.stdout + p.stderr; got = [l for l in o.splitlines() if l.startswith("RESULT")]
        print("\n".join(got) or "RESULT NOTHING " + who + o[-900:], flush=True)
    sys.exit()
shutil.copytree(W, T, ignore=shutil.ignore_patterns("__pycache__", ".git"))
RT, PS, PF, TY = "hindsight/bl/runtime.py", "hindsight/core/persist.py", "hindsight/bl/prefs.py", "hindsight/core/types.py"
CALL = "                if not after_recovered(h, label, True):\n                    return None\n                log.info(KEPT"
F = [
    ("0 control: no fault", RT, "", ""),
    ("1 the stroke at the place, not the end", RT, CALL,
     "                rest = h.entries[h.cursor:]\n                h.push(step)\n                h.entries.extend(rest)\n"
     "                _apply_to_state(st, step)\n                x.waits = False\n                return step\n                log.info(KEPT"),
    ("2 limit one lower (9)", RT, "thr > 0 and fut >= thr:", "thr > 0 and fut >= thr - 1:"),
    ("3 default 11 in types", TY, "truncation_threshold: int = 10 ", "truncation_threshold: int = 11 "),
    ("4 default 9 in the preferences", PF, "        default=10, min=1, soft_max=1000, update=_update)", "        default=9, min=1, soft_max=1000, update=_update)"),
    ("5 waits not written into the file", PS, "**({} if (at := h.waits_at()) is None else {\"waits\": at})", "**({} if (at := h.waits_at()) is None else {})"),
    ("6 the sentence is not shown", RT, "                    flash_status(\"Hindsight: \" + KEPT_LATER_TEXT.format(n=fut), 10.0)", "                    pass"),
    ("7 later steps not played first", RT, "                h.goto(h.reach()[1], states, join_hook=joinsep.join_states)\n                short", "                h.cursor = h.reach()[1]\n                short"),
    ("8 the step loses its name", RT, "                if not after_recovered(h, label, True):\n                    return None\n                log", "                if not after_recovered(h, None, True):\n                    return None\n                log"),
    ("9 a history that is off is played too", RT, "if x.enabled and x.future_count() and not x.waits:", "if x.future_count() and not x.waits:"),
    ("10 Dyntopo flag not put back", RT, "                _DYN_LAST[uid] = was\n", ""),
    ("11 commit returns nothing", RT, "10.0)\n                return h.step(len(h.entries) - 1)", "10.0)\n                return None"),
    ("12 no fault, _revert back", RT, 'def _flush_dyntopo(obj) -> bool:', 'def _revert(obj, st: MeshState, step: Step) -> None:\n    if step.kind == DELTA:\n        _write_state(obj, st, {d.key for d in step.deltas} | set(st.removed))\n    else:\n        _write_state(obj, st, {"__TOPO__"})\n\n\ndef _flush_dyntopo(obj) -> bool:'),
]
pick = range(len(F)) if which == "all" else [int(i) for i in which.split("+")]
files = ["no_silent_loss", "recorder", "panels", "dyntopo"]
for i in pick:
    name, rel, a, b = F[i]
    p = os.path.join(T, rel)
    src = open(p, encoding="utf-8", newline="").read()
    nl = "\r\n" if "\r\n" in src else "\n"
    a, b = a.replace("\n", nl), b.replace("\n", nl)
    if a:
        assert src.count(a) == 1, (name, src.count(a))
        open(p, "w", encoding="utf-8", newline="").write(src.replace(a, b))
    env = dict(os.environ, PYTHONPATH=T + os.pathsep + os.environ["HS_ENG"], PYTHONHASHSEED="0")
    got = []
    for f in files:
        r = subprocess.run([sys.executable, f"tests/test_bl_{f}.py"], cwd=T, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=400)
        if r.returncode:
            bad = [l for l in (r.stdout + r.stderr).splitlines() if re.match(r"FAIL|\w*Error", l)]
            got.append(f + ": " + ", ".join(b.split(" ", 1)[-1][:75] for b in (bad or ["exit " + str(r.returncode)])[:5]))
    open(p, "w", encoding="utf-8", newline="").write(src)
    print(f"RESULT {v} {name}: {'NOTICED ' + ' | '.join(got) if got else 'green'}", flush=True)
