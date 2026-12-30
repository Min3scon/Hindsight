# go.py SCRIPT ARGS... : one lab run may hold parts of different scripts
import os, subprocess, sys
sys.exit(subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), sys.argv[1] + ".py"), *sys.argv[2:]]).returncode)
