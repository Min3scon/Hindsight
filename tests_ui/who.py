"""Throwaway (#578): the text constants of the functions in a native crash stack (Blender's binary has no symbols)."""
import re, subprocess, sys
exe, v = sys.argv[1], sys.argv[2]
A = {"4.2": "f78500 f75b01 f79316 f7d0ca f63406 f635f2 f46aee 9f39db f8e063 f8e197 f975ba f86d68",
     "5.3": "15e9c70 15e6c51 15eafc9 15ef9ec 15c1d71 15c1fe8 1599070 bfaed9 1ce660f 1ce67a1 1cee0da 1ce1108"}[v]
A = [int(x, 16) for x in A.split()]
fn = {}
p = subprocess.Popen(["readelf", "--debug-dump=frames-interp", exe], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
for l in p.stdout:
    if m := re.search(r"pc=([0-9a-f]+)\.\.([0-9a-f]+)", l):
        a, b = int(m[1], 16), int(m[2], 16)
        for x in A:
            if a < x <= b:
                fn[x] = (a, b)
secs = []
for m in re.finditer(r"(\.rodata\S*)\s+PROGBITS\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)", subprocess.run(["readelf", "-SW", exe], capture_output=True, text=True).stdout):
    secs.append((int(m[2], 16), int(m[3], 16), int(m[4], 16)))
f = open(exe, "rb")
def text(ad):
    for s, off, n in secs:
        if s <= ad < s + n:
            f.seek(off + ad - s); t = f.read(90).split(b"\0")[0]
            return t.decode() if len(t) > 4 and all(31 < c < 127 for c in t) else None
for x in A:
    if x not in fn:
        print("FN", hex(x), "?"); continue
    a, b = fn[x]
    d = subprocess.run(["objdump", "-d", "--no-show-raw-insn", f"--start-address={a}", f"--stop-address={b}", exe], capture_output=True, text=True).stdout
    out = []
    for m in re.finditer(r"# (?:0x)?([0-9a-f]+)|\$0x([0-9a-f]{6,8})", d):
        t = text(int(m[1] or m[2], 16))
        if t and t not in out: out.append(t)
    print("FN", hex(x), b - a, "bytes", out[:7])
