"""lb7_lab.py price | anything lb6_lab.py takes"""
import os, runpy, sys
H = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1] == "price":
    sys.argv = [H + "/lb7_price.py"]
    runpy.run_path(H + "/lb7_price.py", run_name="__main__")
else:
    runpy.run_path(H + "/lb6_lab.py", run_name="__main__")
