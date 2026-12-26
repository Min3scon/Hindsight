"""In the lab: 300 bones, joined tree (44215c9c + join.patch) and 49e1682d in turn, five times, the middle one."""
import os, subprocess, sys, statistics as st
if len(sys.argv) > 1 and sys.argv[1] == "one":
    from h891_rig import *
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; ops.mesh.primitive_cube_add(); tick(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick()
    def ms(f): t = time.perf_counter(); f(); return (time.perf_counter() - t) * 1000
    def step(l, f): f(); C.view_layer.update(); return ms(lambda: (L.tick_like(l), tick()))
    out = {"add": step("Add", lambda: rig(300))}; out["pose"] = st.median([step("Pose", lambda i=i: pose(i)) for i in range(7)])
    out["delete"] = step("Delete", lambda: x("Rig")); n = length(); b, f = [], []
    for i in range(7): b.append(ms(lambda: runtime.goto(C, n - 1))); tick(); f.append(ms(lambda: runtime.goto(C, n))); tick()
    out["back"], out["forward"] = st.median(b), st.median(f); print("ONE", *[f"{k}={v:.3f}" for k, v in out.items()], flush=True); os._exit(0)
here = os.path.dirname(os.path.abspath(__file__)); W, B = os.environ["HS_W"], os.environ["HS_BASE"]
print("apply", subprocess.run(["git", "apply", "--whitespace=nowarn", os.path.join(here, "join.patch")], cwd=W).returncode)
R = {"j": [], "n": []}
for i in range(5):
    for t, w, e in (("j", W, os.environ["HS_ENG"]), ("n", B, os.environ["HS_BASE_ENG"])):
        o = subprocess.run([sys.executable, __file__, "one"], env=dict(os.environ, PYTHONPATH=os.pathsep.join([w, e, here])), capture_output=True, text=True)
        l = [q for q in o.stdout.splitlines() if q.startswith("ONE")]
        if not i: print([q for q in o.stdout.splitlines() if "RESULT file" in q])
        if l: R[t].append({k: float(v) for k, v in (z.split("=") for z in l[0].split()[1:])})
        else: print(t, "NO", (o.stdout + o.stderr)[-400:])
for k in R["j"][0]: j, n = (st.median([r[k] for r in R[t]]) for t in "jn"); print(f"RESULT {k}: next-868 {n:.1f} joined {j:.1f} ms, {j - n:+.1f} ms, {(j / n - 1) * 100:+.0f} %")
