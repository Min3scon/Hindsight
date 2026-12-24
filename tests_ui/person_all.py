"""python tests_ui/person_all.py PART PARTS VERSION NAME=ZIP...: every scene of s_person on every build, one line each"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
part, parts, version = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
only = sys.argv[4].split(",") if sys.argv[4] != "all" else None
names = re.findall(r'"(\w+)": "', (ROOT / "tests_ui/scenarios/s_person.py").read_text(encoding="utf-8").split("\n}\n")[0])
jobs = {"tip": [(s, g) for s in names for g in ("0" if s[-1] == "n" else "1") if not only or s in only]}
jobs["base"] = [(s, g) for s, g in jobs["tip"] ]
end = []
for build in sys.argv[5:]:
    tag, z = build.split("=")
    fresh = ["--fresh"]
    for s, g in jobs[tag][part::parts]:
        cmd = [sys.executable, "tests_ui/hs_ui.py", "run", "person", "--blender", version, "--zip", z, "--profile", tag,
               "--out-tag", f"{tag}-{s}-{g}", "--geometry", "0,0,1600,900", "--timeout", "900", *fresh,
               "--arg", f"scene={s}", "--arg", f"g={g}", "--arg", f"why={int(bool(only) and len(only) < 11)}"]
        subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        fresh = ["--no-install"]
        f = ROOT / ".tmp/ui/person" / f"{tag}-{s}-{g}" / "result.json"
        r = json.loads(f.read_text()) if f.is_file() else {"error": "no result", "ok": False}
        p = r.get("notes", {}).get("play", {})
        word = "ERROR" if r.get("error") or not p else "OK" if r["ok"] else "BAD"
        print(f"PLAY {version} {tag} {s} g{g} {word} steps={p.get('steps')} bad={p.get('bad')} notes={p.get('notes')} "
              f"{str(r.get('error') or '')[-300:]!r} {r.get('seconds')}s", flush=True)
        log = f.parent / "console.log"
        errs = [x[:200] for x in log.read_text(errors="replace").splitlines() if re.search(r"Traceback|Error|EXCEPTION|[Ss]egmentation|crash", x)] if log.is_file() else []
        print("ERRS", version, tag, s, g, len(errs), errs[:6], flush=True)
        if p.get("trace") and (word != "OK" or only and len(only) < 11):
            print("TRACE", version, tag, s, g, " | ".join(x for i, x in enumerate(p["trace"]) if x != (p["trace"][i - 1] if i else "")), flush=True)
        end.append(f"{tag}/{s}/g{g}={word}")
print("ALL", version, " ".join(end))
