"""args: N; plants fault N into HS_W (0 = none) and runs the changed test file there"""
import os, subprocess, sys
D, S, R = "hindsight/bl/datarec.py", "hindsight/bl/adapters/scene.py", "hindsight/bl/runtime.py"
F = [None,
     (S, "if idmap.uid_of(idb) not in datarec._KEPT:", "if True:"),
     (D, "        _after_movie(True)\n", "        pass\n"),
     (D, " or all(h.cursor == len(h.entries) for h in rt.reg().histories.values())", ""),
     (D, "return {_SETTINGS: _KEPT[uid][0]} if uid in _KEPT else {}", "return {}"),
     (D, "                _KEPT.setdefault(uid, [a, a, None])\n", "                pass\n"),
     (D, "[adapters.scene_settings(idb), held, None])[1] = held", "[held, held, None])[1] = held"),
     (D, "{uid: _KEPT.pop(uid)[1] for uid in now}", "{uid: _KEPT[uid][1] for uid in now}")]
w, n = os.environ["HS_W"], int(sys.argv[1])
if n:
    p, a, b = F[n]; p = os.path.join(w, p); s = open(p, encoding="utf-8").read()
    assert s.count(a) == 1, (n, s.count(a)); open(p, "w", encoding="utf-8", newline="\n").write(s.replace(a, b))
q = subprocess.run([sys.executable, "tests/test_bl_movie_off_steps.py"], cwd=w, env=dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONPATH=w + os.pathsep + os.environ["HS_ENG"]), capture_output=True, text=True, errors="replace")
o = q.stdout + q.stderr
print("RESULT fault", n, F[n] and F[n][1].strip()[:50], "exit", q.returncode); print("\n".join("RESULT   " + l.strip()[:170] for l in o.splitlines() if l.lstrip().startswith("FAIL")) or "RESULT   no FAIL line " + o[-200:].replace("\n", " "))
print("RESULT END"); sys.stdout.flush(); os._exit(0)
