"""The frozen benchmark for Unity's 4K time-lapse export (30 fps): one command, one table.

  python tools/unity_video_bench.py --work DIR                      everything, then the table
  python tools/unity_video_bench.py --work DIR prepare time         only those steps
  python tools/unity_video_bench.py --work DIR time --frames 300    only that length
  python tools/unity_video_bench.py --selftest

Steps: prepare (a copy of the test project, and a real recorded history per length), time (the shipped export, cold and
warm), analyse (an untimed export with a lossless master: repeats, changed blocks, SSIM), floors (each stage alone),
table. Every result is a JSON line in DIR/results.jsonl. Run time and floors with nothing else running on the PC.
Needs Unity 6000.0.56f1, a graphics card and ffmpeg with libx264 on PATH.
"""
import argparse, json, os, pathlib, re, shutil, statistics, subprocess, sys, time

REPO = pathlib.Path(__file__).resolve().parent.parent
UNITY = os.environ.get("UNITY_EXE") or os.path.join(os.environ.get("ProgramFiles", ""), "Unity", "Hub", "Editor", "6000.0.56f1", "Editor", "Unity.exe")
PROJECTS = {"builtin": ".TestProject", "urp": ".TestProjectURP", "hdrp": ".TestProjectHDRP"}
CAMERAS, ENCODERS = ("still", "moving"), ("ffmpeg", "media")
RUNS = {300: 5, 900: 4, 5400: 2}           # the first run in an editor is the cold one
MASTER_EVERY = {300: 1, 900: 1, 5400: 9}   # a lossless 3 min master at 4K does not fit on the disk
STAGES = ("Open", "Wait", "Progress", "Replay", "Plan", "Draw", "ReadBack", "Compare", "Encode", "Drain", "Close", "Other")


def cells(args):
    for frames in args.frames:
        for camera in args.camera:
            yield frames, camera


def unity(args, method, **env):
    project, log = args.work / args.pipeline, args.work / f"{args.pipeline}-{method}-{time.strftime('%H%M%S')}.log"
    cmd = [UNITY, "-projectPath", str(project), "-logFile", str(log), "-executeMethod",
           "Hindsight.Editor.Tests.TimelapseExportBench." + method] + ([] if args.window else ["-batchmode"])
    values = {"HSVB_" + k: str(v) for k, v in env.items()}
    print("unity", method, args.pipeline, env, flush=True)
    code = subprocess.call(cmd, env={**os.environ, **values, "HSVB_OUT": str(args.work), "HSVB_PIPELINE": args.pipeline})
    if code:
        text = log.read_text("utf-8", "replace") if log.exists() else ""
        sys.exit(f"{method} failed ({code}), log {log}\n" + "\n".join(re.findall(r".*(?:HSVB failed|error CS|Aborting batchmode).*", text)[:10]))


def prepare(args):
    project = args.work / args.pipeline
    if not project.exists():
        for name in ("Assets", "Packages", "ProjectSettings"):
            source = REPO / "unity" / PROJECTS[args.pipeline] / name
            if source.exists():
                shutil.copytree(source, project / name)
        (project / "Assets").mkdir(exist_ok=True)
        manifest = project / "Packages" / "manifest.json"
        manifest.write_text(manifest.read_text("utf-8").replace("file:../..", f"file:{(REPO / 'unity').as_posix()}"), "utf-8")
        (project / "Packages" / "packages-lock.json").unlink(missing_ok=True)
    for frames in args.frames:
        if not (project / "Assets" / "HSBench" / f"bench{frames}.ready").exists():
            unity(args, "Build", FRAMES=frames)
            (project / "Assets" / "HSBench" / f"bench{frames}.ready").touch()


def timed(args):
    for frames, camera in cells(args):
        for encoder in args.encoder:
            unity(args, "Export", FRAMES=frames, CAMERA=camera, ENCODER=encoder, RUNS=args.runs or RUNS.get(frames, 2))


def ffmpeg(*arguments):
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *map(str, arguments)], capture_output=True, text=True, errors="replace")
    if done.returncode:
        sys.exit("ffmpeg failed: " + done.stderr[-800:])
    return done.stderr


def analyse(args):
    for frames, camera in cells(args):
        every = MASTER_EVERY.get(frames, 1)
        name = f"{args.pipeline}-{frames}-{camera}"
        master = args.work / f"{name}-master.mp4"
        unity(args, "Export", FRAMES=frames, CAMERA=camera, ENCODER="media", ANALYSE=1, EVERY=every)
        for encoder in ENCODERS:
            video = args.work / f"{name}-{encoder}-0.mp4"
            if not video.exists():
                continue
            log = ffmpeg("-nostats", "-i", video, "-i", master, "-lavfi",
                         f"[0:v]select='not(mod(n,{every}))',setpts=N/30/TB[a];[1:v]setpts=N/30/TB[b];[a][b]ssim", "-f", "null", "-")
            compared = int(re.findall(r"frame=\s*(\d+)", ffmpeg("-i", master, "-map", "0:v", "-c", "copy", "-f", "null", "-"))[-1])
            save(args, kind="ssim", name=f"{name}-{encoder}", ssim=float(re.search(r"All:([0-9.]+)", log).group(1)), frames_compared=compared)
        if every == 1 and frames == 300:   # the shipped x264 settings on the same frames, without Unity and the pipe
            shipped = "-c:v libx264 -preset slow -crf 26 -maxrate 4000k -bufsize 8000k -g 500 -pix_fmt yuv420p".split()
            for label, codec in (("decode only", ["-f", "null", "-"]), ("x264 as shipped", [*shipped, "-f", "null", "-"])):
                start = time.perf_counter()
                ffmpeg("-nostats", "-i", master, *codec)
                save(args, kind="floor", stage=f"ffmpeg alone, {camera} master: {label}", ms=round((time.perf_counter() - start) * 1000 / compared, 3), samples=1, pipeline=args.pipeline)
        if not args.keep:
            master.unlink()


def save(args, **row):
    with open(args.work / "results.jsonl", "a", encoding="utf-8") as out:
        out.write(json.dumps(row) + "\n")


def floors(args):
    unity(args, "Floors", FRAMES=min(args.frames))


def spread(values, digits=1):
    values = sorted(values)
    middle = f"{statistics.median(values):.{digits}f}"
    return middle if len(values) == 1 else f"{middle} ({values[0]:.{digits}f} to {values[-1]:.{digits}f})"


def table(rows):
    """The report, from the result lines alone."""
    exports, lines = {}, []
    for row in rows:
        if row["kind"] == "export":
            exports.setdefault(row["name"], []).append(row)
    ssim = {r["name"]: r["ssim"] for r in rows if r["kind"] == "ssim"}
    lines += ["| export | cold s | warm s, median (range) | first frame s | file MB | under 20 MB | SSIM | frames drawn / written | longest block ms |", "|---|---|---|---|---|---|---|---|---|"]
    for name, runs in exports.items():
        cold, warm = [r["total_ms"] / 1000 for r in runs if r["cold"]], [r["total_ms"] / 1000 for r in runs if not r["cold"]]
        megabytes = max(r["bytes"] for r in runs) / 1e6
        lines.append(f"| {name} | {spread(cold)} | {spread(warm) if warm else '-'} | {spread([r['first_frame_ms'] / 1000 for r in runs], 2)} | {megabytes:.2f} | "
                     f"{'yes' if megabytes < 20 else 'NO'} | {ssim.get(name, '-')} | {runs[0]['drawn']} / {runs[0]['written']} | {spread([r['longest_block_ms'] for r in runs], 0)} |")
    lines += ["", "Milliseconds per drawn frame in each stage (median over all runs):", "", "| export | " + " | ".join(STAGES) + " |", "|---" * (len(STAGES) + 1) + "|"]
    for name, runs in exports.items():
        lines.append(f"| {name} | " + " | ".join(f"{statistics.median(r['stages'][s] / r['drawn'] for r in runs):.2f}" for s in STAGES) + " |")
    lines += ["", "| history | exact repeats | 16x16 blocks changed, all frames | and between written frames |", "|---|---|---|---|"]
    for r in rows:
        if r["kind"] == "analysis":
            lines.append(f"| {r['name'].replace('-master', '')} | {r['repeats']} of {r['drawn']} | {r['changed_blocks']:.1%} | {r['changed_blocks_kept']:.1%} |")
    lines += ["", "| stage alone | ms, median | range | frames a second |", "|---|---|---|---|"]
    for r in rows:
        if r["kind"] == "floor":
            lines.append(f"| {r['stage']} | {r['ms']:.3f} | {r.get('min', r['ms']):.3f} to {r.get('max', r['ms']):.3f} | {1000 / r['ms'] if r['ms'] else float('inf'):.0f} |")
    return "\n".join(lines)


def selftest():
    run = dict(kind="export", name="x", cold=True, total_ms=2000, first_frame_ms=500, bytes=21_000_000, drawn=10, written=8, longest_block_ms=5, stages=dict.fromkeys(STAGES, 10))
    text = table([run, {**run, "cold": False, "total_ms": 1000}, {**run, "cold": False, "total_ms": 3000}, dict(kind="ssim", name="x", ssim=0.99),
                  dict(kind="analysis", name="x-master", repeats=2, drawn=10, changed_blocks=0.25, changed_blocks_kept=0.5), dict(kind="floor", stage="s", ms=2.0)])
    assert "| x | 2.0 | 2.0 (1.0 to 3.0) | 0.50 (0.50 to 0.50) | 21.00 | NO | 0.99 | 10 / 8 |" in text, text
    assert "| x | 1.00 |" in text and "| x | 2 of 10 | 25.0% | 50.0% |" in text and "| s | 2.000 | 2.000 to 2.000 | 500 |" in text, text
    print("ok")


if __name__ == "__main__":
    steps = {"prepare": prepare, "time": timed, "analyse": analyse, "floors": floors}
    parser = argparse.ArgumentParser()
    parser.add_argument("steps", nargs="*", help="prepare, time, analyse, floors, table; none: all")
    parser.add_argument("--work", type=pathlib.Path)
    parser.add_argument("--pipeline", choices=PROJECTS, default="builtin")
    parser.add_argument("--frames", type=int, nargs="+", default=[300, 900, 5400])
    parser.add_argument("--camera", nargs="+", choices=CAMERAS, default=CAMERAS)
    parser.add_argument("--encoder", nargs="+", choices=ENCODERS, default=ENCODERS)
    parser.add_argument("--runs", type=int)
    parser.add_argument("--window", action="store_true", help="the real editor window instead of batchmode")
    parser.add_argument("--keep", action="store_true", help="keep the lossless masters")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        sys.exit(selftest())
    if not args.work:
        parser.error("--work DIR is required")
    args.work = args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    for step in args.steps or [*steps, "table"]:
        if step == "table":
            print(table([json.loads(line) for line in open(args.work / "results.jsonl", encoding="utf-8")]))
        else:
            steps[step](args)
