# go.py SCRIPT ARGS... : one lab run may hold parts of different scripts; a word NAME=VALUE before the script goes into the environment
import os, subprocess, sys
a = sys.argv[1:]
while "=" in a[0]:
    k, v = a.pop(0).split("=", 1); os.environ[k] = v
sys.exit(subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), a[0] + ".py"), *a[1:]]).returncode)
