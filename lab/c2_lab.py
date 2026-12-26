"""one whole test file of the product's own tree: c2_lab.py test_bl_x"""
import os, subprocess, sys
W = os.environ["HS_W"]; f = f"{W}/tests/{sys.argv[1]}.py"
if not os.path.exists(f): print("RESULT", sys.argv[1], "NOT IN THIS TREE"); sys.exit(1)
probe = subprocess.run([sys.executable, "-c", "import hindsight; print(hindsight.__file__)"], cwd=W, capture_output=True, text=True)
p = subprocess.run([sys.executable, f], cwd=W, env=dict(os.environ, PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1"), capture_output=True, text=True, errors="replace")
o = p.stdout + p.stderr; L = o.splitlines()
print("RESULT", sys.argv[1], "exit", p.returncode, "passed", sum(l.strip().startswith(("PASS", "ok")) for l in L), "failed", sum(l.strip().startswith("FAIL") for l in L), "product", probe.stdout.strip()[-60:])
print("\n".join(l[:240] for l in L if "FAIL" in l or "Error" in l)[:1500]); sys.stdout.flush(); sys.exit(p.returncode != 0)
