"""f918c_lab.py I K: part I of K of the test files that make, edit or go back over mesh topology; one RESULT line each."""
import os, re, subprocess, sys, time
NAMES = """empty_mesh object_back evening_rest jump_silent_change no_silent_loss quick_two dyntopo multires t0_gate camrig regressions
runtime_topo t1_geometry topo_extras topo_pack t1_meshdata t1_lists linked_dup never_drop edit_cap t1_outside face_offsets
far_undo join morph morph_target_cache kinds_saved recorder recovery recovery_faults t1_real_undo t1_settings t1_jumps
t1_added t1_warn t1_file_datablocks tier1 paused_work own_ids menu metadata panels ramps record_file refused_value
crash_damaged crash_attacks crash_objects crash_twice crash_waits first_crash dead_owner fingerprint every_setting warnings
damaged_record saveload_embed texture_paint custom_normals one_door runtime_groups runtime_caps t1_material_slots t1_loose_data
t1_comeback t1_bring_back t1_corrupt t1_faults t1_reload t0_reload t1_gate t1_scenes t1_names slots_back points_saved
outside_change_cases outside_change_limits outside_change_records outside_backup no_silent_loss_outside persistence reopen_reads
reopen_unused shapekey_points history_held_once datarec_fast_paths datarec_fast_writes datarec_perf_counts datarec_settle
two_blenders unused_kept older_builds off_save stress weight_paint t1_grease_pencil t1_hair_points t1_particles t1_pose t1_modifiers""".split()
i, k = int(sys.argv[1]), int(sys.argv[2])
only = sys.argv[3].split(",") if len(sys.argv) > 3 else None
tree = os.environ["HS_W"]
if only and only[0] == "base":
    tree, only = os.environ["HS_BASE"], only[1:]
eng = os.environ["HS_BASE_ENG" if tree == os.environ["HS_BASE"] else "HS_ENG"]
home = os.path.join(os.environ["HS_OUT"], "..", "home"); os.makedirs(home, exist_ok=True)
env = dict(os.environ, HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath(home), PYTHONPATH=tree + os.pathsep + eng)
for n in (only or NAMES)[i::k]:
    f = f"{tree}/tests/test_bl_{n}.py"
    if not os.path.exists(f):
        print("RESULT", n, "NO FILE", flush=True); continue
    t = time.time()
    try:
        p = subprocess.run([sys.executable, f], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=900)
        o, rc = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        o, rc = (e.stdout or b"").decode(errors="replace"), "TIMEOUT"
    open(os.path.join(os.environ["HS_OUT"], n + ".txt"), "w", encoding="utf-8").write(o)
    ok = len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M))
    bad = [l[:260] for l in o.splitlines() if re.search(r"^\s*FAIL|^\w*Error", l)]
    print("RESULT", n, "exit", rc, "passed", ok, "s", int(time.time() - t), "RED" if rc or bad else "", flush=True)
    for l in bad[:6]:
        print("   ", l, flush=True)
