import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Throwaway: files made by beta 2, the landing line and this build in 4.2, 4.5 and 5.3, opened by this build, and back."""
import io, shutil, subprocess, tarfile, tempfile
from concurrent.futures import ThreadPoolExecutor
import bpy
import tests.harness as H

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CASE = os.path.join(ROOT, "tests", "zz_case.py")
CODE = {"beta2": "v1.0.0-beta.2", "land": "74503b0c", "new": "HEAD", "before": "8bdfd662"}
VERS = ["4.2", "4.5", "5.3"]
OUT = os.path.join(ROOT, "ci-out")
W = tempfile.mkdtemp(prefix="zz_")
os.makedirs(OUT, exist_ok=True)


def sh(*cmd, timeout=900):
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, cwd=ROOT)
    return r.returncode, r.stdout + r.stderr


def row(n, r):
    print(f"ROW {n} => {r}", flush=True)
    with open(os.path.join(OUT, "rows.txt"), "a", encoding="utf-8") as fh:
        fh.write(f"ROW {n} => {r}\n")


def code(k):
    to = os.path.join(W, k)
    if not os.path.isdir(to):
        tar = subprocess.run(["git", "-C", ROOT, "archive", CODE[k], "hindsight", "tests"], capture_output=True, check=True)
        with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as t:
            t.extractall(to)
    return to


def test_new_tests_red_on_the_code_before():
    to = code("before")
    shutil.copy(os.path.join(ROOT, "tests", "test_bl_old_records.py"), os.path.join(to, "tests"))
    shutil.rmtree(os.path.join(to, "tests", "fixtures", "old_records"), ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "tests", "fixtures", "old_records"), os.path.join(to, "tests", "fixtures", "old_records"))
    rc, out = sh(bpy.app.binary_path, "-b", "--factory-startup", "--python", os.path.join(to, "tests", "test_bl_old_records.py"))
    with open(os.path.join(OUT, "before.log"), "w", encoding="utf-8") as fh:
        fh.write(out)
    for x in out.splitlines():
        if x.lstrip().startswith(("PASS", "FAIL")) or "Error" in x:
            row("BEFORE", x[:300])


def test_matrix():
    if bpy.app.version < (5, 3, 0):
        return
    exe = {}
    for v in VERS:
        rc, out = sh("python3", "tools/ci/install_blender.py", v, "--dest", os.path.join(W, "b" + v), "--cache", os.path.join(W, "dl"))
        exe[v] = next(os.path.join(d, "blender") for d, _s, f in os.walk(os.path.join(W, "b" + v)) if "blender" in f)
        rc, out = sh("python3", "tools/ci/install_deps.py", "--blender-exe", exe[v])
        assert rc == 0, out[-800:]
    for k in CODE:
        code(k)

    def run(name, v, k, what, path):
        try:
            rc, out = sh(exe[v], "-b", "--factory-startup", "--python", CASE, "--", code(k), what, path, timeout=400)
        except subprocess.TimeoutExpired:
            row(name, "TIMEOUT")
            return
        got = [x for x in out.splitlines() if x.startswith("CASE ")]
        errs = sorted({x.strip()[:160] for x in out.splitlines() if "Traceback" in x or "Error:" in x})
        row(name, (got[-1][5:] if got else f"no result (exit {rc}): " + " / ".join(out.splitlines()[-4:])[-400:])
            + (f" ERRORS {errs[:3]}" if errs else ""))

    def chain(job):
        k, v = job
        made = os.path.join(W, f"{k}_{v}", "scene.blend")
        os.makedirs(os.path.dirname(made))
        run(f"MADE {k} {v}", v, k, "make", made)

        def copy(tag):
            to = os.path.join(os.path.dirname(made) + "_" + tag, "scene.blend")
            shutil.copytree(os.path.dirname(made), os.path.dirname(to))     # beta 2 keeps its history in a folder beside it
            return to
        for v2 in VERS:
            if v == "5.3" and v2 == "4.2":
                continue
            p = copy("in" + v2)
            run(f"{k} {v} in {v2}", v2, "new", "open", p)
            if v2 != v and not (v2 == "5.3" and v == "4.2"):
                run(f"{k} {v} in {v2}, back in {v}", v, "new", "open", p)
        if k == "new":
            for older in ("beta2", "land"):
                p = copy("by" + older)
                run(f"new {v} opened and saved by {older}", v, older, "old", p)
                run(f"new {v} after {older} saved it", v, "new", "open", p)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(chain, [(k, v) for k in ("beta2", "land", "new") for v in VERS]))


H.run(test_new_tests_red_on_the_code_before)
H.run(test_matrix)
H.finish()
