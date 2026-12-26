import runpy, sys, os
here = os.path.dirname(os.path.abspath(__file__)); sys.argv = sys.argv[1:]
sys.argv[0] = os.path.join(here, sys.argv[0]); runpy.run_path(sys.argv[0], run_name="__main__")
