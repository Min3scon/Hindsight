# ms2_files.py FILE...: each whole test file twice on ours, once on the base (another hash seed each); RESULT lines only
import os, re, subprocess, sys
for f in sys.argv[1:]:
    for who, seed in (("ours", "3"), ("ours", "8"), ("base", "3")):
        t, eng = (os.environ[k] for k in (("HS_W", "HS_ENG") if who == "ours" else ("HS_BASE", "HS_BASE_ENG")))
        env = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true")
        try:
            r = subprocess.run([sys.executable, f"{t}/tests/{f}.py"], cwd=t, env=env, capture_output=True, text=True, errors="replace", timeout=560)
            out, rc = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired as e:
            out, rc = "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else x or "" for x in (e.stdout, e.stderr)), "TIMEOUT"
        open(os.path.join(os.environ["HS_OUT"], f"{f}.{who}{seed}.txt"), "w", encoding="utf-8").write(out[-400000:])
        red = list(dict.fromkeys(x.strip()[:170] for x in out.splitlines() if re.match(r"\s*(FAIL|ERROR)\b", x)))
        err = list(dict.fromkeys(x.strip()[:200] for x in out.splitlines() if re.match(r"\w*(Error|Exception)\b", x)))
        print(f"RESULT {f} {who} seed {seed} rc {rc} red {len(red)}", flush=True)
        for x in (red + err)[:40]:
            print(f"RESULT   {who} {x}", flush=True)
