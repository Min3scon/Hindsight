"""Throwaway: every session of s_dyn_visits.py on this branch's add-on and on the one before it; the last lines list all."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ver, jobs = sys.argv[1], sys.argv[2:]
ROOT = Path(__file__).resolve().parents[2]
UI = [sys.executable, "tests_ui/hs_ui.py"]
ZIPS = {"new": ROOT / ".tmp/new.zip", "old": ROOT / ".tmp/old.zip"}
subprocess.run([*UI, "build-ref", "776c88bb", str(ZIPS["new"])], cwd=ROOT, check=True)
subprocess.run([*UI, "build-ref", "be5d276e", str(ZIPS["old"])], cwd=ROOT, check=True)
lines = []
for job in jobs:
    which, scen, *args = job.split(":")
    tag = job.replace(":", "_").replace("=", "-")
    out = ROOT / ".tmp/ui" / scen / tag
    cmd = ["xvfb-run", "-a", "-s", "-screen 0 1600x900x24 +extension GLX", *UI, "run", scen, "--blender", ver, "--zip",
           str(ZIPS[which]), "--geometry", "0,0,1600,900", "--timeout", "900", "--out-tag", tag]
    if "case=kill2" not in args:
        cmd.append("--fresh")
    for a in args:
        if "=" in a:
            cmd += ["--arg", a]
    shutil.rmtree(out, ignore_errors=True)
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=960)
        (ROOT / ".tmp" / (tag + ".txt")).write_text(r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        lines.append(f"{ver} {job}: TIMEOUT")
        continue
    res = out / "result.json"
    if res.is_file():
        j = json.loads(res.read_text())
        ck = j["checks"]
        bad = [f"{c['name']}: {c['detail'][:6000]}" for c in ck if not c["ok"]]
        lines.append(f"{ver} {job}: {'OK' if j['ok'] else 'BAD'} {sum(c['ok'] for c in ck)}/{len(ck)} exit {j.get('exit_code')}"
                     + (f" ERROR {str(j['error'])[-500:]}" if j.get("error") else "") + "".join("\n    x " + b for b in bad))
        if "ctrlz" in job or "dyntopo_first" in job or "undo" in job:
            lines[-1] += "\n    notes " + json.dumps(j.get("notes"))
    else:
        lines.append(f"{ver} {job}: NO RESULT exit {r.returncode} {(r.stdout + r.stderr)[-300:]}")
    print(lines[-1], flush=True)
print("==== ALL OUTCOMES")
print("\n".join(lines))
