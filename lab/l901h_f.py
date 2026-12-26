import os, sys, subprocess, shutil, tempfile
W, ENG = os.environ["HS_W"], os.environ["HS_ENG"]
R, D = "hindsight/bl/runtime.py", "hindsight/bl/datarec.py"
SAME = 'was.replace("\\\\", "/") == now.replace("\\\\", "/")'
FAULTS = [
    ("0 none", R, "", ""),
    ("1 any text counts as a path", R, "name in adapters.core.PATHS and ", ""),
    ("2 small and capital letters are the same", R, SAME, SAME.replace('"/")', '"/").lower()')),
    ("3 all histories to their end for turned slashes", R, "datarec._state(u).values = was = turned(was, now)", "datarec._state(u).values = was"),
    ("4 one history that is back", R, "            st.values = turned(st.values, now)\n", ""),
    ("5 the step at an opening", D, "                st.values = rt.turned(st.values, new)\n", "                pass\n"),
    ("6 after our own write", D, "        st.values = rt.turned(st.values, now)", "        pass"),
    ("7 objects made again", D, "    while adapters.objects.AGAIN:", "    while False:"),
    ("8 the cores", R, '            was = {**was, "threads": now["threads"]}', "            pass"),
    ("9 the cores also when fixed", R, ' and was.get("threads_mode") == now.get("threads_mode") == "AUTO"', ' and "threads" in now'),
    ("10 slashes by hand swallowed at any time", D, "            if label == rt.OUTSIDE_LABEL:\n                st.values = rt", "            if True:\n                st.values = rt"),
    ("11 extra: the ocean not on the list", D, '"OCEAN", ', ""),
    ("12 extra: relative and absolute are the same", R, SAME, SAME.replace('"/")', '"/").lstrip("/")')),
    ("13 network and beside the file are the same", R, 'was.startswith("\\\\\\\\") == now.startswith("\\\\\\\\")', "True"),
    ("14 custom properties count", R, "not in _TEXT and k in now", "is not None and k in now"),
]
for i in map(int, sys.argv[1:]):
    name, f, a, b = FAULTS[i]
    t = os.path.join(tempfile.mkdtemp(), "w")
    shutil.copytree(W, t, ignore=shutil.ignore_patterns(".git"))
    p = os.path.join(t, f)
    s = open(p, encoding="utf-8").read()
    assert not a or s.count(a) == 1, (name, s.count(a))
    open(p, "w", encoding="utf-8").write(s.replace(a, b) if a else s)
    env = dict(os.environ, PYTHONPATH=t + os.pathsep + ENG)
    r = subprocess.run([sys.executable, "tests/test_bl_other_slashes.py"], cwd=t, env=env, capture_output=True, text=True)
    red = [l[:230] for l in (r.stdout + r.stderr).splitlines() if l.startswith(("FAIL", "AssertionError")) or "Error:" in l]
    print("RESULT fault", name, "| exit", r.returncode, "|", "NOTICED" if r.returncode else "not noticed", red[:2], flush=True)
