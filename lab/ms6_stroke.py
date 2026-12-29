"""ms6_stroke.py: #1107's play on 4.2 on three trees: which history gets which step, and does the stroke's shape stay (slider back, forward)"""
import os, subprocess, sys, tempfile
if len(sys.argv) > 1:
    s = open(os.environ["HS_1107"], encoding="utf-8").read().replace('sys.argv[1] == "drawn"', "False").replace("H.finish()", "")
    s = s.replace('had = steps()', 'had = steps(); z = lambda: [round(v.co.z, 2) for v in b.data.vertices][3]; print("RESULT before the save", [(h.uid[:4], h.kind if hasattr(h, "kind") else type(h).__name__, [(e.seq, e.meta.get("label")) for e in h.entries]) for h in runtime.reg().histories.values()], flush=True)')
    exec(compile(s, "p", "exec"))
    print("RESULT after it", [(h.uid[:4], [(e.seq, e.meta.get("label")) for e in h.entries]) for h in runtime.reg().histories.values()])
    C.scene.hindsight.use_global = True
    n = runtime.scrub_info(C)["len"]; out = []
    for p in (*range(n, -1, -1), *range(n + 1)):
        runtime.global_goto(C, p); look()
        m = D.meshes[0]; out.append((p, len(D.objects), round(m.vertices[3].co.z, 2)))
    print("RESULT walk", out, flush=True)
    H.finish()
else:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    W, B, E, BE = (os.environ[k] for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG"))
    N = tempfile.mkdtemp()
    for c in (["init", "-q", N], ["-C", N, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", "53dbe7758e1bde1c26d935edae972b619155e485"], ["-C", N, "checkout", "-q", "FETCH_HEAD"]):
        subprocess.run(["git", *c], check=True)
    for name, t, e in (("bd63d2a9", B, BE), ("53dbe775", N, E), ("cure", W, E)):
        env = dict(os.environ, PYTHONPATH=t + os.pathsep + e, PYTHONHASHSEED="808", HS_1107=os.path.dirname(os.path.abspath(__file__)) + "/ms5_1107.py")
        q = subprocess.run([sys.executable, os.path.abspath(__file__), "child"], env=env, capture_output=True, text=True, errors="replace")
        print("RESULT ==", name, *([l for l in q.stdout.splitlines() if l.startswith("RESULT")] or [q.stderr[-500:]]), sep="\n", flush=True)
