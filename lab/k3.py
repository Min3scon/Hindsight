"""k.py I N | base : planted faults of part I of N in the tree HS_W, file after file until one notices."""
import os, subprocess, sys, time
W, OUT = os.environ["HS_W"], os.environ.get("HS_OUT", ".")
R, C, J, P = (f"hindsight/bl/{x}.py" for x in ("runtime", "datarec", "joinsep", "persistence"))
DMG, F5 = "crash_damaged", "format5"
FILES = [DMG, F5, "dyntopo", "join", "crash_waits", "crash_objects", "t1_added", "edit_cap", "dupsep", "recorder", "paused_work", "t1_scenes", "t1_outside", "t1_real_undo", "recovery", "crash_attacks"]
KEEP = "    if h.held() or h.stuck is not None and h.future_count():       # stuck"
F = {
 "P1 an edit in Edit Mode read over (not recorded)": (C, '(ob.mode != "EDIT" or uid not in _MESH_OF)', "True", "edit_cap"),
 "P2 a change of mesh taken in Edit Mode (step nobody made)": (C, 'live = read is None and ob.mode != "EDIT"', "live = read is None", DMG),
 "P3 a paused object's edit read over (not recorded)": (C, 'if ob.mode == "EDIT" and not rt.is_paused(uid):', 'if ob.mode == "EDIT":', "paused_work"),
 "P4 not read in Edit Mode (not recorded)": (C, "not rt.is_paused(uid):\n                    rt.refresh_state_any_mode(ob)", "not rt.is_paused(uid):\n                    pass", DMG),
 "P5 brought back: looked at in any mode (recorded twice)": (C, 'and _MESH_OF.get(uid) == ptr and ob.mode == "OBJECT":', "and _MESH_OF.get(uid) == ptr:", DMG),
 "P6 brought back: noted for the wrong object": (C, "who records it\n            _MESH_DIRTY.add(uid)", "who records it\n            _MESH_DIRTY.add(next((u for _n, u, _o in us if u != uid), \"\"))", DMG),
 "P7 first sight: its mesh change dropped (not recorded)": (C, "            if mesh_step is None:\n                continue", "            continue", DMG),
 "P8 recorded though recording is off, datarec": (C, "        if h is not None and not h.enabled:\n            continue\n        if h is not None:\n            rt.keep_ahead(h)", "        if h is not None:\n            rt.keep_ahead(h)", DMG),
 "P9 recorded though recording is off, commit": (R, "    if h is not None and not h.enabled:\n        return None", "    if False:\n        return None", "recorder"),
 "P10 a join cuts the steps ahead": (J, "            runtime.keep_ahead(h)", "            pass", DMG),
 "P11 the note at opening says the old thing": (P, """HELD_TEXT = ". What you change on '{obj}' is recorded after {them}\"""", """HELD_TEXT = ". Until then '{obj}' isn't recorded, as recording would cut {them}\"""", F5),
 "P12 strokes there not recorded (can_record)": (R, "        return True\n    if uid in _REG.disabled:\n        return False\n    h = _REG.history_for(uid)\n    return h is None or h.enabled\n", "        return True\n    if uid in _REG.disabled:\n        return False\n    h = _REG.history_for(uid)\n    return h is None or (h.enabled and not h.held())\n", F5),
 "P13 linked duplicate: the stroke is not said": (R, "                if stroked:\n                    tell(", "                if stroked:\n                    str(", DMG),
 "P14 a join after a crash cuts the steps that can't be shown": (R, KEEP, "    if h.held():       # stuck", DMG),
 "P15 a wall for every change after going back (step nobody made)": (R, KEEP, "    if h.future_count():       # stuck", DMG),
 "P16 it goes on waiting behind the wall": (R, "        h.waits, h.stuck = False, None", "        pass", DMG),
 "P17 the message names no reason": (R, "why=_refused(h, len(h.entries))", "why=_refused(h, h.cursor)", DMG),
 "P18 after a crash the object isn't left as saved": (R, "(not h.held() or h.cursor == saved.get(h))", "not h.held()", DMG),
 "P19 after a crash shown steps are taken back": (R, "(not h.held() or h.cursor == saved.get(h))", "True", DMG),
 "P20 a wall though another object was changed": (R, "            if not touched():\n                return 0\n            keep_ahead(h) ", "            keep_ahead(h) ", DMG),
 "P21 found damaged on the way: the steps are cut": (R, "            keep_ahead(h)               # one on the way", "            pass               # one on the way", DMG),
 "P22 a scene: a step for a change nobody made": (C, "force=is_scene_state(u) and idmap.find(u) is None)", "force=True)", "crash_waits"),
 "P23 Edit Mode baseline read over (cure of 2f56a59f out)": (C, 'if uid in kept or (ob.mode == "EDIT" and', 'if uid in kept or (False and', DMG),
 "P24 a join after a crash: the untrue words": (R, "if h.held()\n             else WAITING_WALL_TEXT", "if True\n             else WAITING_WALL_TEXT", DMG),
}


def run(f, tag):
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, os.path.join(W, "tests", f"test_bl_{f}.py")], cwd=W, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=400)
        code, out = p.returncode, p.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        code, out = "TIME", (e.stdout or b"").decode("utf-8", "replace")
    with open(os.path.join(OUT, f"{tag}-{f}.txt"), "w", encoding="utf8") as fh:
        fh.write(out[-20000:])
    bad = [x[:110] for x in out.splitlines() if x.startswith("FAIL ")]
    return code or bad, bad, round(time.time() - t0)


if __name__ == "__main__":
    if sys.argv[1] == "base":
        i, n = int(sys.argv[2]), int(sys.argv[3])
        for f in FILES[i::n]:
            print("RESULT BASE", f, *run(f, "base"), flush=True)
        raise SystemExit
    print('RESULT CLEAN', DMG, *run(DMG, 'clean'), F5, *run(F5, 'clean'), flush=True)
    i, n = int(sys.argv[1]), int(sys.argv[2])
    for key in list(F)[i::n]:
        path, old, new, first = F[key]
        path = os.path.join(W, path)
        raw = open(path, "rb").read()
        src = raw.decode("utf8").replace("\r\n", "\n")
        if src.count(old) != 1:
            print("RESULT", key, "| NOT PLANTED", src.count(old), flush=True)
            continue
        if sys.argv[-1] == "check":
            compile(src.replace(old, new), path, "exec")
            continue
        open(path, "wb").write(src.replace(old, new).encode("utf8"))
        try:
            few = key.split()[0] in "P2 P3 P5 P11 P18 P19".split()
            for f in dict.fromkeys([first, DMG] + ([] if few else FILES)):
                code, bad, secs = run(f, key.split()[0])
                if code:
                    print("RESULT", key, "| NOTICED", f, code if not bad else "", secs, bad, flush=True)
                    break
            else:
                print("RESULT", key, "| NOBODY", flush=True)
        finally:
            open(path, "wb").write(raw)
