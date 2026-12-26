"""gpc12_why.py: the one red test and what it says"""
import os, sys
sys.path[:0] = [os.environ["HS_W"], os.environ["HS_ENG"]]
import hindsight, tests.test_bl_convert_kinds as t
print("RESULT", hindsight.__file__)
for f in (t.test_converted_there_and_back, t.test_a_converted_object_keeps_its_place_under_its_parent):
    try: t.H.fresh(); f(); print("RESULT", f.__name__, "green", flush=True)
    except BaseException as e:
        tb = e.__traceback__
        while tb.tb_next: tb = tb.tb_next
        print("RESULT", f.__name__, tb.tb_lineno, type(e).__name__, str(e)[:420], flush=True)
print("RESULT ENDED"); sys.stdout.flush(); os._exit(0)
