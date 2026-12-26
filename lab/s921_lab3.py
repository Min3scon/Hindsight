"""s921_lab.py VERSION: installs the real Blender on the lab machine and runs s921_price.py in its window under Xvfb"""
import os, subprocess, sys
W, O, ver = os.environ["HS_W"], os.environ["HS_OUT"], sys.argv[1]; H = os.path.expanduser("~"); here = os.path.dirname(os.path.abspath(__file__))
subprocess.run("sudo apt-get install -y -q xvfb xauth libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libice6 libgl1 libegl1 libgl1-mesa-dri".split(), check=True, stdout=subprocess.DEVNULL)
t = subprocess.run([sys.executable, W + "/tools/ci/install_blender.py", ver, "--dest", H + "/blender", "--cache", H + "/blender-dl"], check=True, stdout=subprocess.PIPE, text=True).stdout
exe = [l[4:] for l in t.splitlines() if l.startswith("exe=")][0]
subprocess.run([sys.executable, W + "/tools/ci/install_deps.py", "--blender-exe", exe], check=True)
os.makedirs(H + "/box", exist_ok=True)
e = dict(os.environ, FX_OUT=O + "/price.txt", BLENDER_USER_RESOURCES=H + "/box", LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe", MESA_GL_VERSION_OVERRIDE="4.5", MESA_GLSL_VERSION_OVERRIDE="450"); e.pop("PYTHONPATH")
p = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1000x600x24 +extension GLX", exe, "--factory-startup", "--window-geometry", "0", "0", "1000", "600", "--python-exit-code", "1", "--python", here + "/s921_price3.py"], env=e, timeout=1200)
print("EXIT", p.returncode)
