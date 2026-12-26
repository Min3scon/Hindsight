import glob, os, subprocess, sys
W = os.environ["HS_W"]; k, n = map(int, sys.argv[1].split("/"))
must = "bar_drag_undo t1_real_undo far_undo shape_key_edit_mode t1_jumps jump_silent_change no_silent_loss quick_two evening_rest".split()
fs = sorted(os.path.basename(f) for f in glob.glob(W + "/tests/test_bl_*.py"))
fs = [f for f in fs if f[8:-3] in must or any(w in f for w in ("mode", "edit", "sculpt", "undo"))][k::n]
for f in fs:
    try: r = subprocess.run([sys.executable, "tests/" + f], cwd=W, capture_output=True, text=True, errors="replace", timeout=900); x, t = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired: x, t = "TIMEOUT", ""
    print("RESULT", f, "exit", x, "passed", t.count("\nPASS "), [l[:160] for l in t.splitlines() if "FAILED" in l][:3], flush=True)
print("RESULT END", len(fs), flush=True)
