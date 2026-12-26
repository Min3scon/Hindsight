"""linux-901o. test | attack SCRIPT | nodes | faults N (each line of the block out once; 0 = the whole block, that is 877d233c)"""
import os, re, shutil, subprocess, sys, bpy
W, B, HERE, V = os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__)), bpy.app.version[:2]
def run(tag, cmd, tree=W, eng="HS_ENG", n=6):
    env = {**os.environ, "PYTHONPATH": tree + os.pathsep + os.environ[eng], "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, *cmd], cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    o = r.stdout + r.stderr
    print("SUM", sys.platform, V, tag, "exit", r.returncode, "pass", len(re.findall(r"^PASS", o, re.M)), "fail", re.findall(r"^FAIL (\S+)", o, re.M), flush=True)
    for l in re.findall(r"^AssertionError.*", o, re.M)[:n]: print("SUM   ", l[:260], flush=True)
    return o
mode, *rest = sys.argv[1:]
T = "/tests/test_bl_other_slashes.py"
if mode == "test":
    run("other_slashes", [W + T])
    if sys.platform == "linux" and V in ((5, 3), (4, 5), (4, 2)):
        for f in "evening_rest every_setting jump_silent_change no_silent_loss quick_two reopen_reads reopen_unused".split(): run(f, [f"{W}/tests/test_bl_{f}.py"])
elif mode in ("attack", "nodes"):
    shutil.copy(W + T, B + "/tests")
    o = subprocess.run([sys.executable, HERE + "/" + (rest or ["l901o_nodes.py"])[0]], cwd=W, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    for l in o.splitlines():
        if mode == "nodes" or l.startswith(("SUM", "DIFF")): print("SUM ", *rest, l.replace("SUM ", "", 1)[:420], flush=True)
else:
    D, O = "hindsight/bl/datarec.py", "hindsight/bl/adapters/objects.py"
    first = '    while adapters.objects.AGAIN:       # #901'
    s = open(W + "/" + D, encoding="utf-8").read()
    i = s.index(first); block = s[i:s.index("    if adapters.flush_loose_removals()", i)]
    F = [("whole block", D, block, ""), ("AGAIN.add", O, "    AGAIN.add(uid)\n", ""), ("adopting line", D, block.splitlines(True)[-1], "                pass\n"),
         ("the if: always", D, "if ob is not None and st is not None and st.values and any(m.type in WITH_PATH for m in ob.modifiers):", "if True:"),
         ("AGAIN never emptied", D, "u = adapters.objects.AGAIN.pop()", "u = adapters.objects.AGAIN.pop(); break"),
         *[(k, D, f'"{k}", ', "") for k in ("MESH_CACHE", "OCEAN", "FLUID", "NODES")]]
    for name, f, a, b in F:
        t = W + "x"; shutil.rmtree(t, ignore_errors=True); shutil.copytree(W, t, ignore=shutil.ignore_patterns(".git"))
        s = open(t + "/" + f, encoding="utf-8").read(); assert s.count(a) == 1, (name, s.count(a))
        open(t + "/" + f, "w", encoding="utf-8").write(s.replace(a, b)); run("FAULT " + name, [t + T], t, n=2)
sys.stdout.flush(); os._exit(0)
