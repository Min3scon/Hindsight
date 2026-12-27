"""jp_two.py: two Blenders on one file with ONE private folder, both trees. RESULT lines"""
import os, sys
sys.argv = ["p22_lab.py", "none"]
exec(open(os.path.dirname(os.path.abspath(__file__)) + "/p22_lab.py").read().rsplit("\npart(", 1)[0])
for t, e, n in T:
    d = f"/tmp/p22secret_{n}"; os.makedirs(d + "/private")
    E["TMPDIR"], E["HS_TEST_TMP_OWNER"] = d + "/private", "1"     # tests/harness.py makes no folder of its own then
    me = HERE + "/p22_play.py"
    end(start(t, e, me, "first", d), n + " first")
    ps = [(start(t, e, me, "one", d, x), f"{n} Blender {x}") for x in "AB"]
    for p in ps: end(*p)
    print("RESULT private", n, sorted(os.listdir(d + "/private")), flush=True)
print("RESULT LAB END", flush=True)
