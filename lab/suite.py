# suite.py K/N : every Nth of the tests below from K, on base and on ours. Lines: FILE tree file rc pass/fail secs | RED tree file text
import glob, os, re, subprocess, sys, time
k, n = map(int, sys.argv[1].split("/"))
W, B, seed = os.environ["HS_W"], os.environ["HS_BASE"], str(100 + k)
ONLY = sys.argv[2:]
NAMES = """bl_mesh_kin bl_no_silent_loss bl_t1_added bl_beta2_upgrade bl_older_builds bl_never_drop bl_beta2_scenes bl_blender4_copy bl_crash_branch
bl_format5_damage bl_kinds_saved bl_old_uv_list bl_one_door bl_outside_change_limits bl_paused_work bl_persistence bl_points_saved bl_ramps bl_recorder
bl_recovery bl_t1_addon_props bl_t1_file_datablocks bl_t1_migrate bl_v1_move_in bl_history_held_once bl_morph bl_morph_box bl_morph_target_cache
bl_no_silent_loss_outside bl_shared_slot""".split()
files = ["test_" + x + ".py" for x in NAMES] + sorted(os.path.basename(p) for p in glob.glob(W + "/tests/test_core_*.py"))
if ONLY: files = [f"test_{x}.py" for x in ONLY]
files = files[k::n]
print("SUITE", sys.argv[1], "hash", seed, len(files), flush=True)
for f in files:
    for name, tree, eng in (("base", B, os.environ["HS_BASE_ENG"]), ("ours", W, os.environ["HS_ENG"])):
        if not os.path.exists(f"{tree}/tests/{f}"): continue
        e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true", HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath("r"))
        t = time.time()
        try:
            r = subprocess.run([sys.executable, "-u", f"{tree}/tests/{f}"], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=1200)
            rc, out = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired: rc, out = "TIMEOUT", ""
        last = [l for l in out.splitlines() if re.search(r"pass(ed)?\s*[=:]|\d+ passed", l)][-1:]
        print("FILE", name, f, rc, (last or [""])[0].strip()[:80], f"{time.time() - t:.0f}s", flush=True)
        if rc:
            os.makedirs(os.environ["HS_OUT"], exist_ok=True)
            open(f"{os.environ['HS_OUT']}/{name}_{f}.txt", "w").write(out)
        for l in out.splitlines():
            if re.match(r"\s*(\[?FAIL|ERROR|RED|CRASH)", l): print("RED", name, f, l.strip()[:200], flush=True)
print("END", sys.argv[1], flush=True)
