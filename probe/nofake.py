"""orders of up to 3 (and eLefBe) with L as in the checker's case (no fake user); then with one"""
import os, sys; sys.path.insert(0, os.getcwd())
import bpy
import tests.test_bl_shared_jump as T
old = T.do
def do(op, i):
    old(op, i)
    if op == "L": bpy.data.objects["E"].data.use_fake_user = False
T.do = do
for s in T.scripts(3) + ["eLeB", "LefB", "eLefBe"]:
    try: b, st = T.wrong_jumps(s)
    except Exception as x: b, st = repr(x)[:160], []
    print("@@", s, "WRONG" if b else "ok", str(b)[:160] if b else "", "STEPS " + str(st[:1])[:120] if st else "", flush=True)
