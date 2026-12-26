"""one part = one of the scripts"""
import os, sys, runpy
s, *a = sys.argv[1:]; p = os.path.join(os.path.dirname(os.path.abspath(__file__)), s); sys.argv = [p, *a]
runpy.run_path(p, run_name="__main__")
