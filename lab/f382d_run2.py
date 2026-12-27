"""suite I 8 [P] | pkg : only on 5.3 and 4.2 ; six : every version"""
import os, runpy, sys
import bpy
HERE = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1] == "six": sys.argv[0] = HERE + "/f382d_lab.py"
elif bpy.app.version[:2] in ((5, 3), (4, 2)): sys.argv[0] = HERE + "/f382b_lab.py"
else: print("RESULT not on this version", flush=True); os._exit(0)
runpy.run_path(sys.argv[0], run_name="__main__")
