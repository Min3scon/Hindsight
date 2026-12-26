"""8f7ded24 (v2/undo-rule with b825fb8b) on 5.3 4.5 4.2: the named files, a red one on the base too; then files with a test
function OR a name with undo/mode/sculpt; X: undo off, 32 steps, the cost of one undo (hu7_x.py) on both trees"""
import glob, os, re, subprocess, sys
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
N = ("bar_drag_undo t1_real_undo far_undo t1_jumps shape_key_edit_mode old_uv_list jump_silent_change no_silent_loss "
     "no_silent_loss_outside quick_two evening_rest").split()
fs = [f"test_bl_{n}.py" for n in N]
more = sorted(os.path.basename(f) for f in glob.glob(W + "/tests/test_bl_*.py")
              if re.search("undo|mode|sculpt", os.path.basename(f)) or re.search(r"def test_\w*(undo|mode|sculpt)", open(f, encoding="utf-8").read()))
more = [f for f in more if f not in fs]; k = sys.argv[1]
fs = fs if k == "A" else more[int(k)::3]
def run(t, f, e):
    env = dict(os.environ, PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1", PYTHONPATH=t + os.pathsep + e)
    try: r = subprocess.run([sys.executable, f if os.path.isabs(f) else f"{t}/tests/{f}"], cwd=t, env=env, capture_output=True, text=True, errors="replace", timeout=600); o, c = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired as x: o, c = (x.stdout or b"").decode(errors="replace"), "TIMEOUT"
    return c, len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), [l[:200] for l in o.splitlines() if re.search(r"FAIL|Error", l)][:4]
for f in fs:
    c, n, l = run(W, f, os.environ["HS_ENG"]); print("RESULT", f, c, n, flush=True)
    if c: print("  new", *l, sep="\n   "); print("  BASE", *(run(B, f, os.environ["HS_BASE_ENG"]) if os.path.exists(f"{B}/tests/{f}") else ["no such file"]), flush=True)
print("RESULT END", k, len(fs))
