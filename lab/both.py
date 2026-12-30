"""args: win ours CASE... | t WORD..."""
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.exit(subprocess.run([sys.executable, here + "/" + sys.argv[1] + ".py", *sys.argv[2:]]).returncode)
