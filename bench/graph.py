"""Old against new, Blender and Unity: measure in alternating runs, keep every raw number in a CSV, draw one graph per operation.

  python bench/graph.py measure OUT --old-blender ZIP --new-blender ZIP --old-unity PKG --new-unity PKG
                        --new-version V --new-commit C [--sizes 100,1000,...] [--runs 5] [--build-minutes 60]
  python bench/graph.py plot OUT        draws OUT/*.png and OUT/medians.csv from OUT/raw.csv
  python bench/graph.py demo OUT        made-up numbers, marked TEST on every graph

PKG is a .unitypackage, a .tgz or a package folder. OUT must be new or empty: both apps get private folders in it.
Leave out one app's two arguments to measure only the other. Needs matplotlib.
"""
import argparse
import csv
import datetime
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = os.environ.get("ProgramFiles", "")
OLD = {"blender": ("1.0.0-beta.2", "e6a8248"), "unity": ("package of #204", "a1a114d")}
FIELDS = ["time", "app", "side", "version", "commit", "run", "op", "size", "value", "unit", "note", "app_version", "pc"]
OPS = {"record": ("Recording one step", "steps already in the history"),
       "record_verts": ("Recording one sculpt stroke", "vertices in the mesh"),
       "jump": ("Jumping from the last step to the first", "steps in the history"),
       "open": ("Opening a file with its history", "steps in the history"),
       "save": ("Saving a file with its history", "steps in the history"),
       "size": ("Size on disk with the whole history", "steps in the history")}
HUE = {"blender": "#EB6534", "unity": "#2A78D6"}


def pc():
    cpu = platform.processor()
    if os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    return f"{cpu}, {os.cpu_count()} threads, {platform.system()} {platform.release()}"


def call(cmd, log, limit, env=None):
    """Runs one app; on a time-out ends that process and its children only."""
    with open(log, "a", encoding="utf-8") as f:
        p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
        try:
            return p.wait(limit)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            p.wait()
            return "time-out"


class Blender:
    def __init__(self, a, side, package):
        self.exe, self.dir = a.blender, os.path.join(a.out, f"blender-{side}")
        self.log = self.dir + ".log"
        os.makedirs(self.dir + "/files")
        self.env = dict(os.environ, BLENDER_USER_RESOURCES=self.dir, PYTHONIOENCODING="utf-8")
        self.app = subprocess.run([self.exe, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
        code = call([self.exe, "--command", "extension", "install-file", "--repo", "user_default", "--enable",
                     os.path.abspath(package)], self.log, 300, self.env)
        if code:
            sys.exit(f"installing {package} failed ({code}), see {self.log}")

    def go(self, *args, limit):
        at = os.path.getsize(self.log)
        code = call([self.exe, "--background", "--python-exit-code", "1", "--python", os.path.join(HERE, "graph_blender.py"),
                     "--", *map(str, args)], self.log, limit, self.env)
        with open(self.log, encoding="utf-8", errors="replace") as f:
            f.seek(at)
            text = f.read()
        rows = [json.loads(x[3:]) for x in text.splitlines() if x.startswith("HS {")]
        return rows, None if "HS-DONE" in text else f"failed ({code}), see {self.log}"

    def build(self, sizes, seconds):
        return self.go("build", self.dir + "/files", seconds, *sizes, limit=seconds + 900)

    def has(self, size):
        return os.path.exists(f"{self.dir}/files/{size}.blend")

    def run(self, size):
        return self.go("run", f"{self.dir}/files/{size}.blend", limit=1800)

    def extra(self, sizes):
        return self.go("verts", *sizes, limit=1800)


class Unity:
    KEEP = (".hindsight", "Assets")      # everything a history can live in

    def __init__(self, a, side, package):
        self.exe, self.dir = a.unity, os.path.join(a.out, f"unity-{side}")
        self.log, self.p = self.dir + ".log", self.dir + "/project"
        self.app = "Unity " + os.path.basename(os.path.dirname(os.path.dirname(self.exe)))
        os.makedirs(self.p + "/Assets")
        os.makedirs(self.p + "/Packages")
        package, deps = os.path.abspath(package), {"com.unity.modules.jsonserialize": "1.0.0", "com.unity.modules.imgui": "1.0.0"}
        extra = ["-importPackage", package] if package.endswith(".unitypackage") else []
        if not extra:
            deps = {"com.hindsight": "file:" + package.replace("\\", "/")}
        with open(self.p + "/Packages/manifest.json", "w") as f:
            json.dump({"dependencies": deps}, f)
        if extra:
            self.unity("-quit", *extra, limit=1200)
        os.makedirs(self.p + "/Assets/Editor")
        shutil.copy(os.path.join(HERE, "graph_unity.cs"), self.p + "/Assets/Editor/HsGraph.cs")
        code = self.unity("-quit", limit=1200)
        if code:
            sys.exit(f"setting up {package} failed ({code}), see {self.log}")
        self.empty = self.bytes()

    def unity(self, *args, limit):
        return call([self.exe, "-batchmode", "-nographics", "-projectPath", os.path.abspath(self.p), "-logFile", "-", *args],
                    self.log, limit)

    def bytes(self):
        return sum(os.path.getsize(os.path.join(d, f)) for k in self.KEEP for d, _, fs in os.walk(f"{self.p}/{k}") for f in fs)

    def go(self, mode, size, seconds, limit):
        out = os.path.abspath(self.dir + "/out.txt")
        open(out, "w").close()
        code = self.unity("-executeMethod", "HsGraph.Main", "-hsMode", mode, "-hsSize", str(size), "-hsSeconds", str(int(seconds)),
                          "-hsOut", out, limit=limit)
        with open(out, encoding="utf-8") as f:
            return [json.loads(x) for x in f], f"failed ({code}), see {self.log}" if code else None

    def build(self, sizes, seconds):
        rows, stop = [], time.time() + seconds
        for size in sorted(sizes):
            left = max(1, stop - time.time())
            got, bad = self.go("build", size, left, left + 900)
            rows += got
            if bad or got:
                return rows, bad
            for k in self.KEEP:
                if os.path.isdir(f"{self.p}/{k}"):
                    shutil.copytree(f"{self.p}/{k}", f"{self.dir}/{size}/{k}")
            rows.append({"op": "size", "size": size, "value": (self.bytes() - self.empty) / 1e6, "unit": "MB", "note": ""})
        return rows, None

    def has(self, size):
        return os.path.isdir(f"{self.dir}/{size}")

    def run(self, size):
        for k in self.KEEP:
            shutil.rmtree(f"{self.p}/{k}", ignore_errors=True)
            if os.path.isdir(f"{self.dir}/{size}/{k}"):
                shutil.copytree(f"{self.dir}/{size}/{k}", f"{self.p}/{k}")
        return self.go("run", size, 0, 1800)

    def extra(self, sizes):
        return [], None


def measure(a):
    os.makedirs(a.out, exist_ok=True)
    if os.listdir(a.out):
        sys.exit(f"{a.out} is not empty")
    sizes = [int(x) for x in a.sizes.split(",")]
    packages = {"blender": (a.old_blender, a.new_blender), "unity": (a.old_unity, a.new_unity)}
    machine, bad = pc(), []
    with open(a.out + "/raw.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()

        def keep(side, app, r, result):
            rows, error = result
            if error:
                bad.append(f"{app} {side} run {r}: {error}")
                print(bad[-1], flush=True)
            version, commit = OLD[app] if side == "old" else (a.new_version, a.new_commit)
            for x in rows:
                w.writerow({**x, "time": datetime.datetime.now().isoformat(timespec="seconds"), "app": app, "side": side, "run": r,
                            "version": version, "commit": commit, "app_version": sides[app][side].app, "pc": machine})
            f.flush()

        sides = {}
        for app, kind in (("blender", Blender), ("unity", Unity)):
            if not all(packages[app]):
                continue
            sides[app] = {s: kind(a, s, p) for s, p in zip(("old", "new"), packages[app])}
            for s, x in sides[app].items():
                print(time.strftime("%H:%M:%S"), "building", app, s, flush=True)
                keep(s, app, 0, x.build(sizes, a.build_minutes * 60))
        for r in range(1, a.runs + 1):
            for app, both in sides.items():
                order = ("old", "new") if r % 2 else ("new", "old")     # neither side always goes first
                for s in order:
                    keep(s, app, r, both[s].extra(sizes))
                for size in sizes:
                    for s in order:
                        if both[s].has(size):
                            keep(s, app, r, both[s].run(size))
            print(time.strftime("%H:%M:%S"), f"run {r} of {a.runs} done", flush=True)
    plot(a)
    if bad:
        sys.exit("NOT COMPLETE:\n" + "\n".join(bad))


def medians(rows):
    """{(op, app, side): {size: (median of each run's median, number of runs)}}"""
    runs = {}
    for x in rows:
        if x["op"] != "stop":
            runs.setdefault((x["op"], x["app"], x["side"]), {}).setdefault(int(x["size"]), {}).setdefault(x["run"], []).append(float(x["value"]))
    return {k: {n: (statistics.median(map(statistics.median, r.values())), len(r)) for n, r in sorted(v.items())} for k, v in runs.items()}


def plot(a):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    with open(a.out + "/raw.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    med = medians(rows)
    test = any("TEST" in x["version"] for x in rows)
    info = {(x["app"], x["side"]): x for x in rows}
    name = {k: f"{k[0].title()} {'V2' if k[1] == 'new' else 'old'}" for k in info}
    with open(a.out + "/medians.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["op", "app", "side", "version", "size", "median", "unit", "runs"])
        w.writerows([op, app, s, info[app, s]["version"], n, f"{m:.4g}", "MB" if op == "size" else "ms", k]
                    for (op, app, s), v in med.items() for n, (m, k) in v.items())
    for op, (title, bottom) in OPS.items():
        lines = [(app, s) for app in HUE for s in ("new", "old") if med.get((op, app, s))]
        if not lines:
            continue
        fig, ax = plt.subplots(figsize=(16, 9), dpi=125, facecolor="white")
        fig.subplots_adjust(left=.1, right=.94, top=.8, bottom=.24)
        for app, s in lines:
            v = med[op, app, s]
            ax.plot(list(v), [m for m, _ in v.values()], ls="-" if s == "new" else (0, (3, 1.6)), color=HUE[app], lw=4, marker="o", ms=15,
                    mfc=HUE[app] if s == "new" else "white", mec=HUE[app], mew=3, label=name[app, s], zorder=3, clip_on=False)
        every = [m for k in lines for m, _ in med[(op, *k)].values()]
        ax.set_xscale("log")
        log = max(every) > 30 * max(min(every), 1e-9)      # else the fast lines lie flat on the bottom
        if log:
            ax.set_yscale("log")
            ax.yaxis.set_major_locator(matplotlib.ticker.LogLocator(subs=(1, 2, 5)))
        else:
            ax.set_ylim(0)
        ticks = sorted({n for k in lines for n in med[(op, *k)]})
        ax.set_xticks(ticks, [f"{n:,}" for n in ticks])
        ax.minorticks_off()
        ax.yaxis.set_major_formatter(lambda y, _: f"{y:,.4g}")
        ax.grid(axis="x", color="#E8E6DC", lw=1.6)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set(linewidth=2.5, color="#141413")
        ax.tick_params(length=0, labelsize=16, pad=10)
        ax.set_ylabel(("Size (MB" if op == "size" else "Time (ms") + (", log scale)" if log else ")"), fontsize=20, labelpad=14)
        ax.set_xlabel(f"{bottom[0].upper()}{bottom[1:]} (log scale)", fontsize=20, labelpad=14)
        fig.text(.52, .925, title, ha="center", fontsize=36, fontweight="semibold", color="#141413")
        fig.text(.52, .865, "Hindsight old against V2 · lower is better", ha="center", fontsize=21, family=["Georgia", "DejaVu Serif"], color="#4A4945")
        ax.legend(loc="center left" if len(lines) < 3 else "best", fontsize=16, frameon=True, facecolor="#FAF9F5", edgecolor="#E8E6DC",
                  borderpad=.9, labelspacing=.7, handlelength=2.6)
        small = ["  ·  ".join(f"{name[k]}: {info[k]['version']} ({info[k]['commit'][:7]}), {info[k]['app_version']}" for k in lines),
                 f"Median of {min(k for x in lines for _, k in med[(op, *x)].values())} or more runs, old and new in turn, on {rows[0]['pc']}."]
        ends = {(x["app"], x["side"]): x["note"] for x in rows if x["op"] == "stop"}
        if op != "record_verts":
            small += [f"The {name[k]} line ends early: {ends[k]}." for k in lines if k in ends]
        slower = [f"{app.title()} at {n:,}" for app in HUE for n, (m, _) in med.get((op, app, "old"), {}).items()
                  if m < med.get((op, app, "new"), {}).get(n, (0,))[0]]
        if slower:
            small.append(f"The old version is {'smaller' if op == 'size' else 'faster'} here: {', '.join(slower)}.")
        fig.text(.03, .02, "\n".join(small), fontsize=11, color="#6B6A64", va="bottom", linespacing=1.5)
        if test:
            fig.text(.52, .52, "TEST: made-up numbers", ha="center", va="center", fontsize=70, color="#141413", alpha=.13, rotation=18)
        fig.savefig(f"{a.out}/{op}.png")
        plt.close(fig)
        print(f"{a.out}/{op}.png")


def demo(a):
    os.makedirs(a.out, exist_ok=True)
    rnd = random.Random(1)
    with open(a.out + "/raw.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for app, side, base, power in (("blender", "old", 9, .22), ("blender", "new", 2, .08), ("unity", "old", 6, .3), ("unity", "new", 7, .1)):
            row = {"time": "TEST", "app": app, "side": side, "version": "TEST", "commit": "TEST", "app_version": "TEST", "pc": "TEST"}
            for size in (100, 1000, 10_000, 100_000, 1_000_000):
                if (app, side) == ("blender", "old") and size > 10_000:
                    w.writerow({**row, "op": "stop", "size": size, "value": 10_000, "unit": "steps", "run": 0, "note": "keeps at most 10,000 steps"})
                    break
                for op in OPS:
                    if op == "record_verts" and app == "unity":
                        continue
                    for run in range(1, 6):
                        w.writerow({**row, "op": op, "size": size, "run": run, "unit": "MB" if op == "size" else "ms",
                                    "value": base * (size / 100) ** (power * (1 if op.startswith("record") else 2.4)) * rnd.uniform(.95, 1.05)})
    plot(a)


def selftest():
    row = dict(op="open", app="unity", side="old", size="100")
    m = medians([{**row, "run": r, "value": v} for r, v in (("1", 1), ("1", 9), ("1", 2), ("2", 4))] + [{**row, "op": "stop"}])
    assert m == {("open", "unity", "old"): {100: (3, 2)}}, m


if __name__ == "__main__":
    selftest()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("measure", "plot", "demo"))
    p.add_argument("out", type=os.path.abspath)
    for x in ("--old-blender", "--new-blender", "--old-unity", "--new-unity"):
        p.add_argument(x)
    p.add_argument("--new-version", default="V2")
    p.add_argument("--new-commit", default="unknown")
    p.add_argument("--sizes", default="100,1000,10000,100000,1000000")
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--build-minutes", type=float, default=60, help="most time for growing one side's history")
    p.add_argument("--blender", default=os.path.join(PROGRAMS, "Blender Foundation", "Blender 5.1", "blender.exe"))
    p.add_argument("--unity", default=os.path.join(PROGRAMS, "Unity", "Hub", "Editor", "6000.0.56f1", "Editor", "Unity.exe"))
    a = p.parse_args()
    {"measure": measure, "plot": plot, "demo": demo}[a.mode](a)
