
import os, shutil, subprocess, sys
E = os.environ; W, B, here = E["HS_W"], E["HS_BASE"], os.path.dirname(os.path.abspath(__file__))
def run(tree, eng, *cmd):
    r = subprocess.run([sys.executable, *cmd], env=dict(E, PYTHONPATH=tree + os.pathsep + E[eng]), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    return r.returncode, r.stdout
def show(tag, rc, out):
    print("LAB", tag, "exit", rc, flush=True)
    for l in out.splitlines():
        if "RESULT" in l or l.startswith(("FAIL", "PASS", "   ")) or "Error:" in l and "memory" not in l: print("  ", l[:420], flush=True)
P, O, S = "hindsight/bl/persistence.py", "hindsight/bl/adapters/objects.py", "hindsight/core/step.py"
F = {
 "1 never let go after a save": (P, "        text.pop(KEPT_PROP, None)\n    group = ", "        pass\n    group = "),
 "2 not let go on opening": (P, "embed\"]:\n        text.pop(KEPT_PROP, None)", "embed\"]:\n        pass"),
 "3 let go before the write": (P, "text[KEPT_PROP] = need", "text[KEPT_PROP] = need; del text[KEPT_PROP]"),
 "4 only the first": (P, "text[KEPT_PROP] = need", "text[KEPT_PROP] = dict(list(need.items())[:1])"),
 "5 the oldest step left out": (P, "reversed(h.entries)", "reversed(list(h.entries)[1:])"),
 "6 meshes too": (P, '- {"meshes", "volumes"}', '- {"volumes"}'),
 "7 a copy with its id": (P, " and idmap.find(u) == d}", "}"),
 "8 packed steps not read": (S, "    return {u.decode() for u in re.findall", "    return set() and {u.decode() for u in re.findall"),
 "9 every unused one": (P, "        need = {}\n", "        need = dict(left)\n"),
 "10 the first history only": (P, "for h in runtime.reg().all() for e in reversed", "for h in list(runtime.reg().all())[:1] for e in reversed"),
}
what, *a = sys.argv[1:]
if what == "tests": show("tests", *run(W, "HS_ENG", W + "/tests/test_bl_kinds_saved.py"))
elif what == "probe":
    for tree, eng, t in ((W, "HS_ENG", "new"), (B, "HS_BASE_ENG", "line")): show(t, *run(tree, eng, here + "/l817_a.py", tree, *a))
elif what == "cross":
    show("write new", *run(W, "HS_ENG", here + "/l817_b.py", W, "write_cross"))
    for tree, eng, t in ((B, "HS_BASE_ENG", "read line"), (W, "HS_ENG", "read new")): show(t, *run(tree, eng, here + "/l817_b.py", tree, "read_cross"))
    show("rest new", *run(W, "HS_ENG", here + "/l817_b.py", W, "nodetails", "comeback", "ids"))
elif what == "fault":
    for k in F:
        if k.split()[0] not in a: continue
        t = os.path.join(E["HS_OUT"], "..", "f" + k.split()[0]); shutil.copytree(W, t, ignore=shutil.ignore_patterns(".git"))
        f, x, y = F[k]; q = os.path.join(t, f); s = open(q, encoding="utf-8").read()
        if s.count(x) != 1: print("LAB fault", k, "NOT PLANTED", s.count(x)); continue
        open(q, "w", encoding="utf-8").write(s.replace(x, y))
        rc, out = run(t, "HS_ENG", t + "/tests/test_bl_kinds_saved.py"); show("fault " + k + (" NOTICED" if rc else " MISSED"), rc, "\n".join(l for l in out.splitlines() if l.startswith("FAIL")))
