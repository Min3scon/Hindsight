"""c501h_wheels.py (lab, Linux): engine 0.15.0 / API 14 from HS_W with bump.patch, all six wheels by tools/build_native.sh into HS_OUT"""
import glob, os, shutil, subprocess, sys
W, O = os.environ["HS_W"], os.environ["HS_OUT"]
here = os.path.dirname(os.path.abspath(__file__))


def sh(cmd, cwd=W, **e):
    r = subprocess.run(cmd, cwd=cwd, env=dict(os.environ, CARGO_TERM_COLOR="never", **e), capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


print("RESULT patch", *sh(["git", "apply", "--ignore-whitespace", os.path.join(here, "c501h_bump.patch")]))
print("RESULT pip", sh([sys.executable, "-m", "pip", "install", "-q", "maturin==1.16.0", "ziglang==0.17.1", "cargo-zigbuild==0.24.1"])[0])
for t in ("x86_64-pc-windows-gnu", "aarch64-apple-darwin", "x86_64-apple-darwin", "aarch64-unknown-linux-gnu", "aarch64-pc-windows-gnullvm"):
    print("RESULT target", t, sh(["rustup", "target", "add", t])[0])
path = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
c, o = sh(["bash", "tools/build_native.sh", "--out", O], PATH=path, HINDSIGHT_BUILD_DIR="/tmp/c501h", CARGO_TARGET_AARCH64_PC_WINDOWS_GNULLVM_RUSTFLAGS="-C link-arg=-lunwind")
print("RESULT build", c, [x[:300] for x in o.splitlines() if "error" in x.lower() or "gnullvm" in x][-8:])
for f in sorted(glob.glob(O + "/*.whl")):
    print("RESULT wheel", os.path.basename(f), os.path.getsize(f))
sys.stdout.flush()
os._exit(0)
