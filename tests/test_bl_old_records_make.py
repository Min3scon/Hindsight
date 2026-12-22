import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""THROWAWAY (probe branch): makes the beta 2 file with this Blender, into ci-out, then opens it with this build."""
import glob, io, shutil, subprocess, tarfile, tempfile, zipfile
import bpy
import tests.harness as H
import tests.test_bl_old_records as T
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "ci-out"); os.makedirs(OUT, exist_ok=True)
NAME = "beta2_bpy%d%d.blend" % bpy.app.version[:2]
def test_make():
    code = tempfile.mkdtemp()
    data = subprocess.run(["git", "-C", ROOT, "archive", "v1.0.0-beta.2", "hindsight", "tests"], capture_output=True, check=True).stdout
    tarfile.open(fileobj=io.BytesIO(data)).extractall(code)
    for w in glob.glob(code + "/hindsight/wheels/*manylinux*x86_64.whl"):
        zipfile.ZipFile(w).extractall(code)
    r = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python", T.FILES + "/make_old_record_files.py", "--", code, os.path.join(OUT, NAME)], capture_output=True, text=True)
    print((r.stdout + r.stderr)[-2500:])
    shutil.copy(os.path.join(OUT, NAME), T.FILES)
H.run(test_make)
H.run(T.make(NAME))
H.finish()
