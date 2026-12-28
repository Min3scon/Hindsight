# u3_lab.py play,play : u3_dr.py's plays with the real Blender on GitHub (Linux: no locked engine there, so not eng)
import importlib.metadata as M, os, subprocess, sys
E, HERE, P, home = os.environ, os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"], os.path.expanduser("~")
v = M.version("bpy"); v = v if v.startswith("5.1.") else ".".join(v.split(".")[:2])
sh = lambda c: subprocess.run(["bash", "-c", c], cwd=P, capture_output=True, text=True, errors="replace")
E["GITHUB_OUTPUT"] = home + "/gh.txt"
r = sh(f"python tools/ci/install_blender.py {v} --dest ~/blender --cache ~/blender-dl --github-output")
exe = [l[4:].strip() for l in open(home + "/gh.txt") if l.startswith("exe=")] if os.path.exists(home + "/gh.txt") else []
if not exe: sys.exit("RESULT BROKEN no Blender " + (r.stdout + r.stderr)[-600:])
E.pop("PYTHONPATH", None)
E.pop("GITHUB_OUTPUT", None)
print(sh(f'python tools/ci/install_deps.py --blender-exe "{exe[0]}"').returncode, flush=True)
for k, c in {"beta2": "e6a8248079c736a24017e444e4302c1b051ae57d", "base": "bd63d2a904b12e1a22dbe6c9263dc3b62904e39d", "cure": "HEAD"}.items():
    z = f"{HERE}/{k}.zip"
    r = sh(("" if c == "HEAD" else f"git fetch -q --depth 1 origin {c} && ") + f"python tests_ui/hs_ui.py build-ref {c} {z}")
    print("RESULT zip", k, c, os.path.exists(z), "" if os.path.exists(z) else (r.stdout + r.stderr)[-400:], flush=True)
for f in ("u3_in.py", "u3_dr.py", "uatk_in.py", "upd4_inb.py", "upd2_inb.py"):
    t = open(f"{HERE}/{f}", encoding="utf-8").read()
    t = t.replace("LABDIR", HERE).replace("LABEXE", exe[0])
    t = t.replace('remade(Z["base14"]', '0 and remade(Z["base14"]').replace("{D}/{v}-{play}.log", E["HS_OUT"] + "/{v}-{play}.log")
    open(f"{HERE}/{f}", "w", encoding="utf-8").write(t)
subprocess.run([sys.executable, HERE + "/u3_dr.py", v, sys.argv[1]], stderr=subprocess.STDOUT)
print("RESULT END", flush=True)
