import glob, re
for f in sorted(glob.glob("logs/test-*.log")):
    s = open(f, errors="replace").read()
    bad = re.findall(r"^FILE (\S+) \[", s, re.M); ok = re.findall(r"^FILE (\S+) ok", s, re.M)
    print("OUTCOMES", f[10:-4], "| files ok", len(ok), "red", len(bad), "|",
          " ; ".join(l.strip()[:230] for l in s.splitlines() if re.match(r"\s*(\[?(FAIL|PASS|ok)|\w*(Error|Exception)\b|\d+ (passed|failed))", l))[:1500])
