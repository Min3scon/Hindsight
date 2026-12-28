"""md3_main.py win KIND | suite K N PREVIEWS"""
import os, runpy, sys
here = os.path.dirname(os.path.abspath(__file__))
f = "/sf16_suite.py" if sys.argv[1] == "suite" else "/md3_lab.py"
if sys.argv[1] == "suite":
    del sys.argv[1]
runpy.run_path(here + f, run_name="__main__")
