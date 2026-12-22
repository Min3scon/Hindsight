import os, sys; sys.path.insert(0, os.getcwd())
import traceback, tests.test_bl_shared_jump as T
try: T.test_an_open_edit_is_kept_before_the_jump_is_planned(); print("@@ t386 ok")
except Exception: print("@@ t386 FAIL", traceback.format_exc()[-300:].replace("\n", " | "))
