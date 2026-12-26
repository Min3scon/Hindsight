import subprocess, sys, os
d = os.path.dirname(os.path.abspath(__file__))
import bpy
a = sys.argv[1]
if a != "i" and bpy.app.version >= (4, 3): sys.exit(print("RESULT only 4.2"))
sys.exit(subprocess.run([sys.executable, os.path.join(d, "h862b_i.py" if a == "i" else "h862b_p.py")] + (["prof"] if a == "prof" else []), env=dict(os.environ, H862_N="3")).returncode)
