"""inside the real program: runs the script after -- as if python had started it"""
import os, runpy, sys
sys.argv = sys.argv[sys.argv.index("--") + 1:]
sys.executable = os.environ["C862_EXE"]
sys.path.insert(0, os.path.dirname(sys.argv[0]))
try: runpy.run_path(sys.argv[0], run_name="__main__")
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush(); os._exit(1)
