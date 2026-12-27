"""us4_lab.py VARIANT: a copy of the product with one variant of the crash cure of b476b966, then the red tests, the
linked-copy file and the evenings on it. RESULT lines only."""
import os, re, shutil, subprocess, sys
V, W, HERE = sys.argv[1], os.environ["HS_W"], os.path.dirname(os.path.abspath(__file__))
SEP = os.pathsep
if V == "base":
    T, eng = os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]
else:
    T, eng = os.path.abspath("us4_" + V), os.environ["HS_ENG"]
    shutil.copytree(W, T, ignore=shutil.ignore_patterns(".git"))
    f = os.path.join(T, "hindsight", "bl", "datarec.py")
    s = open(f, encoding="utf-8").read()
    HEAD = "        elif (own := rt._STATES.get(_MESH_OWNER[me.as_pointer()])) is not None and own.counts and st.counts:\n"
    assert s.count(HEAD) == 1
    NOHIST = " \\\n                and not ((h := rt.reg().history_for(uid)) and any(e.target == uid and e.meta.get(\"kind\") != DATA for e in h.entries))"
    SAME = " \\\n                and rt._observe(ob, own, True, label, \"OBJECT\", me=me, deep=\"corners\") is None"
    add = {"now": "", "off": " and False", "hist": NOHIST, "same": SAME, "both": NOHIST + SAME}[V]
    open(f, "w", encoding="utf-8").write(s.replace(HEAD, HEAD[:-2] + add + ":\n"))
env = dict(os.environ, HS_T=T, HS_PREVIEWS="1", BROWSER="true", PYTHONPATH=T + SEP + eng)


def run(tag, *cmd):
    try:
        r = subprocess.run([sys.executable, *cmd], env=env, cwd=T, capture_output=True, text=True, errors="replace", timeout=700)
        return r.returncode, (r.stdout + r.stderr).splitlines()
    except subprocess.TimeoutExpired:
        return "timeout", []


for t in ("test_bl_no_silent_loss", "test_bl_old_uv_list", "test_bl_t1_outside", "test_bl_linked_dup"):
    if not os.path.exists(os.path.join(T, "tests", t + ".py")):
        print("RESULT", V, t, "not in this tree", flush=True); continue
    rc, out = run(t, os.path.join(T, "tests", t + ".py"))
    print("RESULT", V, t, "rc", rc, "pass", sum(x.startswith("PASS") for x in out), [x[:90] for x in out if x.startswith("FAIL")],
          "WHY", [x[:400] for x in out if x.startswith("AssertionError")][:4], flush=True)
for seed in (102, 103, 104, 106, 109, 111):
    rc, out = run(seed, os.path.join(HERE, "us2_one.py"), "even", str(seed))
    prod = [x for x in out if x.startswith("PRODUCT")]
    assert prod and os.path.basename(T) in prod[0], prod
    for x in out:
        if x.startswith("RESULT EVENING"):
            print("RESULT", V, re.sub(r" LOG .*", "", x[7:])[:700], flush=True)
