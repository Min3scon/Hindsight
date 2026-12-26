"""ld_go.py new|user : k832o_crash 40 times and the new test 10 times, on one tree."""
import os, subprocess, sys
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sha = {"new": "eb92980a8fb0e1fa2ade95887b818e2f9c9e35b1", "user": "92fe2f295706099fe37bd8d53226122cd02b91cb"}[sys.argv[1]]
for _ in range(2): subprocess.run([sys.executable, "k832o_crash.py", "ours", sha, "all", "20"])
subprocess.run([sys.executable, "ld_lab.py", sha, "10"])
