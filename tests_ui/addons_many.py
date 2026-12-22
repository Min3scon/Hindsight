"""Real add-ons beside Hindsight, one Blender process per add-on and order (first, second, alone).

    python tests_ui/addons_many.py run --exe BLENDER --shard 0/6 --out DIR    # GitHub's machines only
    python tests_ui/addons_many.py table DIR [DIR ...]                        # held / broke, as Markdown
The list is addons_many.json (extensions.blender.org, installed by Blender's own command line) plus every add-on
the Blender ships. "alone" is the same run without Hindsight: what fails there too isn't ours.
"""
import argparse
import json
import random
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import hs_ui

HERE = Path(__file__).resolve().parent
NOT_ADDONS = {"bl_pkg", "ui_translate"}         # Blender's extension system itself, and a translators' tool


def bundled(exe):
    r = subprocess.run([exe, "-b", "--factory-startup", "--python-expr",
                        "import bpy; print('CORE', bpy.utils.system_resource('SCRIPTS', path='addons_core'))"],
                       capture_output=True, text=True, timeout=240)
    core = Path(next(x[5:] for x in r.stdout.splitlines() if x.startswith("CORE ")))
    return sorted(p.name for p in core.iterdir() if (p / "__init__.py").is_file() and p.name not in NOT_ADDONS)


def tracebacks(text):
    got = []
    for block in re.findall(r"Traceback \(most recent call last\):\n((?:[ \t].*\n)*)(.*)", text):
        who = "ours" if "/user_default/hindsight/" in block[0] else "harness" if "tests_ui" in block[0] else "theirs"
        got.append((who, block[1][:160], block[0].strip().splitlines()[-2:] if block[0].strip() else []))
    return [list(x) for x in {json.dumps(g): g for g in got}.values()][:6]


def case(exe, name, ids, core, order, zip_path, out, want):
    tag = f"{name}-{order}"
    hs_ui.wipe_profile(tag)
    env, mods, log = hs_ui.sandbox_env(tag), [], ""

    def call(*args):
        try:
            r = subprocess.run([exe, *args], capture_output=True, text=True, env=env, timeout=240, errors="replace")
            return r.returncode, (r.stdout + r.stderr)[-600:]
        except subprocess.TimeoutExpired:
            return 1, "timeout"

    if order == "second":                       # Hindsight is there first, the add-on comes second
        hs_ui.cli_install(tag, exe, zip_path)
    for i in ids:
        if i in core:
            rc, log = call("-b", "--python-exit-code", "1", "--python-expr", "import bpy, addon_utils; "
                           f"assert addon_utils.enable({i!r}, default_set=True); bpy.ops.wm.save_userpref()")
        else:
            rc, log = call("--online-mode", "--command", "extension", "install", "--sync", "--enable", i)
            if rc and "not found in remote" in log:     # the list of add-ons sometimes comes back empty: once more
                time.sleep(20)
                rc, log = call("--online-mode", "--command", "extension", "install", "--sync", "--enable", i)
        if rc == 0:
            mods.append(i if i in core else "bl_ext.blender_org." + i)
        elif len(ids) == 1:
            return {"name": name, "order": order, "not_installed": log}
    if order == "first":
        hs_ui.cli_install(tag, exe, zip_path)
    res, folder = hs_ui.run_one(tag, Path(exe), "addons_many", {"addons": ",".join(mods), "want": str(want),
                                "alone": "1" if order == "alone" else "0"}, zip_path, 420 if len(ids) == 1 else 1500,
                                False, (0, 0, 1200, 800))
    text = (folder / "console.log").read_text(encoding="utf-8", errors="replace")
    many = folder / "many.json"
    row = {"name": name, "order": order, "mods": len(mods), "exit": res["exit_code"], "seconds": res["seconds"],
           "error": (res.get("error") or "")[-300:], "tracebacks": tracebacks(text),
           **(json.loads(many.read_text()) if many.is_file() else {"stage": "never started"})}
    if row["stage"] != "done":
        row["tail"] = text[-1500:]
        for c in Path("/tmp").glob("*.crash.txt"):
            row["crash"] = c.read_text(errors="replace")[-2500:]
    shutil.copy(folder / "console.log", out / f"{tag}.log")
    shutil.rmtree(hs_ui.profile_dir(tag), ignore_errors=True)
    return row


def run(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    core = bundled(a.exe)
    ids = core + [x["id"] for x in json.loads((HERE / "addons_many.json").read_text())]
    k, n = map(int, a.shard.split("/"))
    n //= len(json.loads(a.versions))           # GitHub counts the machines of every Blender together
    a.only = a.only.strip()
    if a.only:
        ids = a.only.split(",")
    jobs = [(i, [i], o, 2) for i in ids[k::n] for o in ("first", "second", "alone")]
    if k == 0 and not a.only:                   # five at once, and all at once (an operator each)
        five = [("five-common", ["looptools", "bool_tool", "extra_mesh_objects", "node_wrangler", "f2"]),
                ("five-random", random.Random(5).sample(ids, 5)), ("all", ids)]
        jobs = [(name, group, o, 1) for name, group in five for o in ("first", "second", "alone")] + jobs
    with open(out / f"rows-{k}.jsonl", "w") as f, ThreadPoolExecutor(2) as pool:
        def one(j):
            try:
                return case(a.exe, j[0], j[1], core, j[2], Path(a.zip), out, j[3])
            except BaseException as e:          # one add-on may not hide the rest
                return {"name": j[0], "order": j[2], "error": repr(e)[:300], "stage": "harness"}
        for row in pool.map(one, jobs):
            f.write(json.dumps(row) + "\n")
            f.flush()
            print(row["name"], row["order"], row.get("stage"), row.get("exit"), len(row.get("ops", ())), flush=True)


def faults(r, alone):
    """What went wrong beside Hindsight and not without it."""
    if r.get("not_installed"):
        return []
    bad, base = [], {o["op"]: o for o in alone.get("ops", ())}
    if r["stage"] != "done" and alone.get("stage") == "done":
        bad.append(f"stopped at '{r['stage']}' (exit {r.get('exit')})")
    for o in r.get("ops", ()):
        b = base.get(o["op"])
        if o.get("steps") != (0 if o.get("file") else 1):
            bad.append(f"{o['op']}: {o.get('steps')} steps")
        bad += [f"{o['op']}: {k} wrong" for k in ("back", "forward") if o.get(k) is False]
        bad += [f"{o['op']}: {k} wrong{'' if b else ' (not run alone)'}" for k in ("undo", "redo")
                if o.get(k) is False and not (b and b.get(k) is False)]
    bad += [k for k in ("control_before", "control_after", "reopen_same", "reopen_steps", "reopen_back",
                        "reopen_forward", "off_control", "addon_works_alone") if r.get(k) is False and alone.get(k) is not False]
    known = {t[1] for t in alone.get("tracebacks", ())}
    return bad + [f"traceback ({t[0]}): {t[1]}" for t in r.get("tracebacks", ()) if t[1] not in known]


def table(a):
    rows = {}
    for d in a.dirs:
        for p in Path(d).rglob("rows-*.jsonl"):
            for line in p.read_text().splitlines():
                r = json.loads(line)
                rows.setdefault((r["name"], p.parent.name), {})[r["order"]] = r
    print("| add-on | Blender | order | operators run | result |\n|---|---|---|---|---|")
    for (name, ver), got in sorted(rows.items()):
        for o in ("first", "second"):
            r = got.get(o, {"stage": "missing"})
            bad = faults(r, got.get("alone", {}))
            ops = ", ".join(f"{x['op']} ({x.get('label')})" for x in r.get("ops", ()))
            verdict = "not installed" if r.get("not_installed") else "BROKE: " + "; ".join(bad) if bad else \
                f"stops without Hindsight too, at '{r['stage']}'" if r["stage"] != "done" else \
                "held" if ops else "held, but no operator changed the mesh"
            print(f"| {name} | {ver} | {o} | {ops or '-'} | {verdict} |")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    r = s.add_parser("run")
    r.add_argument("--exe", required=True)
    r.add_argument("--shard", default="0/1")
    r.add_argument("--only", default="")
    r.add_argument("--versions", default='["one"]')
    r.add_argument("--zip", default=str(hs_ui.DEFAULT_ZIP))
    r.add_argument("--out", required=True)
    s.add_parser("table").add_argument("dirs", nargs="+")
    a = p.parse_args()
    sys.exit(run(a) if a.cmd == "run" else table(a))
