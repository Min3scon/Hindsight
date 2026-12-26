"""ld_go.py new|user : k832o_crash 40 times and the new test 10 times, on one tree."""
import os, subprocess, sys
sha = {"new": "768e40d06a922e6d2fcdbf1461e9993e79e034c7", "user": "92fe2f295706099fe37bd8d53226122cd02b91cb"}[sys.argv[1]]
for _ in range(2): subprocess.run([sys.executable, "k832o_crash.py", "ours", sha, "all", "20"])
subprocess.run([sys.executable, "ld_lab.py", sha, "10"])
