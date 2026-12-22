"""Runs the monkey (tests_ui/scenarios/s_monkey.py) with a range of seeds and shrinks what fails.

  python tools/ci/monkey.py --blender 5.2 --seeds 1-8 [--actions 200] [--minutes 35] [--ban scope,movie]
  python tools/ci/monkey.py --blender 5.2 --replay '[["save", 5], ["undo", 7]]'
  python tools/ci/monkey.py --blender 5.2 --seeds 1 --long 35      one long run that watches for growth
  python tools/ci/monkey.py --self-test

--minutes is for everything together: seeds that don't fit are listed as not run. Results: ci-out/monkey/.
"""
import argparse
import json
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "ci-out" / "monkey"
WEIGHTS = {"object": 10, "edit": 8, "stroke": 10, "undo": 8, "jump": 8, "steps": 5, "add": 4, "delete": 3,
           "bring_back": 3, "modifier": 4, "mode": 5, "select": 4, "settings": 3, "scope": 2, "pause": 3,
           "delete_past": 1, "movie": 1, "save": 2, "reopen": 2}


def sequence(seed, n, ban=()):
    rng = random.Random(seed)
    names = [a for a in WEIGHTS if a not in ban]
    return [[a, rng.randrange(10 ** 6)] for a in rng.choices(names, [WEIGHTS[a] for a in names], k=n)]


def shrink(items, fails, deadline):
    """The shortest list found (ddmin) for which fails(list) is still true; items must fail."""
    n = 2
    while len(items) >= 2 and time.time() < deadline:
        size = max(1, len(items) // n)
        for i in range(0, len(items), size):
            rest = items[:i] + items[i + size:]
            if time.time() < deadline and rest and fails(rest):
                items, n = rest, max(n - 1, 2)
                break
        else:
            if size == 1:
                break
            n = min(len(items), n * 2)
    return items


def trial(blender, actions, tag, minutes=0, first=False):
    """(what failed or None, detail, actions done)."""
    work = OUT / tag
    work.mkdir(parents=True, exist_ok=True)
    (work / "actions.json").write_text(json.dumps(actions))
    limit = int(minutes * 60 + 240 if minutes else 120 + 8 * len(actions))
    cmd = [sys.executable, str(ROOT / "tests_ui" / "hs_ui.py"), "run", "monkey", "--blender", blender,
           "--geometry", "0,0,1600,900", "--timeout", str(limit), "--out-tag", tag,
           "--arg", f"actions={work / 'actions.json'}", "--arg", f"out={work}", "--arg", f"minutes={minutes}"]
    subprocess.run(cmd + (["--fresh"] if first else ["--no-install"]), stdout=subprocess.DEVNULL, cwd=ROOT)
    ui = ROOT / ".tmp" / "ui" / "monkey" / tag
    res = json.loads((ui / "result.json").read_text()) if (ui / "result.json").is_file() else {}
    log = (ui / "console.log").read_text(errors="replace") if (ui / "console.log").is_file() else ""
    (work / "console.log").write_text(log[-60000:])
    (work / "result.json").write_text(json.dumps(res, indent=1))
    for name in re.findall(r"Writing: (\S+\.crash\.txt)", log):      # Blender crashed: keep its backtrace
        if Path(name).is_file():
            shutil.copy(name, work)
    done = [int(x) for x in re.findall(r"\] action (\d+) ", log)]
    last = max(done, default=0) or res.get("notes", {}).get("last", 0)
    bad = [c for c in res.get("checks", []) if not c["ok"]]
    if bad:
        return bad[0]["name"], bad[0].get("detail"), last
    if res.get("error"):
        return "the driver stopped: " + res["error"].strip().splitlines()[-1][:150], res["error"][-1200:], last
    if not res.get("checks"):
        return f"no result (exit {res.get('exit_code')})", log[-1200:], last
    return None, res.get("notes", {}).get("samples"), last


def growth(samples):
    """What kept growing between the second and the last quarter of a long run."""
    q = len(samples) // 4
    if q < 1:
        return ["too few samples"]
    mid = {k: sorted(s[k] for s in samples[q:2 * q])[q // 2] for k in samples[0]}
    end = {k: sorted(s[k] for s in samples[-q:])[q // 2] for k in samples[0]}
    room = {"files": 5, "threads": 4, "handlers": 0, "timers": 2, "mb": mid.get("mb", 0) * 0.25}
    return [f"{k}: {mid[k]} -> {end[k]}" for k in room if k in end and end[k] > mid[k] + room[k]]


def self_test():
    assert sequence(3, 50) == sequence(3, 50) and sequence(3, 50) != sequence(4, 50)
    assert not {a for a, _ in sequence(1, 500, ("undo",))} & {"undo"}
    assert shrink(list(range(40)), lambda x: 7 in x and 31 in x, time.time() + 9) == [7, 31]
    s = {"mb": 100, "files": 9, "threads": 3, "handlers": 8, "timers": 1, "steps": 1}
    assert growth([s] * 8) == [] and growth([dict(s, files=9 + 4 * i) for i in range(8)]) == ["files: 21 -> 37"]
    print("ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blender")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--actions", type=int, default=200)
    ap.add_argument("--minutes", type=float, default=35)
    ap.add_argument("--ban", default="")
    ap.add_argument("--replay", default="")
    ap.add_argument("--long", type=float, default=0)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    lo, _, hi = a.seeds.partition("-")
    seeds = range(int(lo), int(hi or lo) + 1)
    ban = tuple(x for x in a.ban.split(",") if x)
    unknown = set(ban) - set(WEIGHTS)
    if unknown:
        raise SystemExit(f"unknown actions in --ban: {sorted(unknown)}")
    end, failed, first = time.time() + a.minutes * 60, 0, True
    shutil.rmtree(OUT, ignore_errors=True)
    for seed in seeds:
        tag = f"{a.blender}-seed{seed}"
        if time.time() > end:
            print(f"NOT RUN {tag}: out of time", flush=True)
            failed += 1
            continue
        actions = json.loads(a.replay) if a.replay else sequence(seed, 100000 if a.long else a.actions, ban)
        t = time.time()
        what, detail, last = trial(a.blender, actions, tag, a.long, first)
        first = False
        if what is None:
            grew = growth(detail or []) if a.long else []
            print(f"{'GREW ' + str(grew) if grew else 'PASS'} {tag}: {last} actions, {time.time() - t:.0f} s", flush=True)
            for s in (detail or [])[::max(1, len(detail or []) // 12)]:
                print("   ", s)
            failed += bool(grew)
            continue
        failed += 1
        print(f"FAIL {tag} at action {last}: {what}\n    {str(detail)[:900]}", flush=True)
        if a.replay:
            continue
        # a seed's shrinking gets a fair share of the time that is left
        deadline = min(end, time.time() + max(300, (end - time.time()) / max(1, seeds[-1] - seed + 1)))
        found = {}

        def fails(x):
            w, det, _ = trial(a.blender, x, tag + "-shrink")
            if w == what:
                found["detail"] = det
            return w == what
        short = actions[:max(last, 1)]
        for n in (20, 60):                  # most failures need only what came just before
            if len(short) > n and time.time() < deadline and fails(short[-n:]):
                short = short[-n:]
                break
        short = shrink(short, fails, deadline)
        print(f"SHORT {tag} [{what}] {len(short)} actions{'' if found else ' (never failed again)'}: "
              f"{json.dumps(short)}\n    {str(found.get('detail'))[:900]}", flush=True)
        log = OUT / f"{tag}-shrink"
        (log / "short.json").write_text(json.dumps(short)) if log.is_dir() else None
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
