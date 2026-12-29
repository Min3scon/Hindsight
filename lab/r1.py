"""r1.py ...: the parts of one lab run, by name: see mb2.py and mp.py. The lab runs ONE script: this one starts the other"""
import os, runpy, sys
sys.argv = [os.path.join(os.path.dirname(os.path.abspath(__file__)), sys.argv[1] + ".py"), *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name="__main__")
