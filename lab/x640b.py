"""x11.py cost | compat | plant K N"""
import os, pickle, shutil, statistics, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here); out = os.environ["HS_OUT"]
def env(who):
    if who == "new": return dict(os.environ)
    return dict(os.environ, HS_IS_BASE="1", HS_W=os.environ["HS_BASE"], PYTHONPATH=os.pathsep.join((os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])))
def run(who, *a, limit=900):
    p = subprocess.run([sys.executable, os.path.abspath(__file__), who, *a], env=env(who), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit)
    o = p.stdout.decode("utf-8", "replace"); r = [l for l in o.splitlines() if l.startswith("R ")]
    if not r: print("NOTHING", who, a, p.returncode, o[-700:])
    for l in r: print(l, flush=True)
    return r
what = sys.argv[1]
if what == "cost":
    for k in range(3):
        for who, *a in (("base",), ("new",), ("new", "from")): run(who, "strokes", *a)
elif what == "compat":
    shapes = {"line": ["sA save sA sA"], "branch": ["sA sA sA save 1 sA sA"], "again": ["sA sA sA save 1 sA", "win sA 1 sA"], "two": ["global sA sB sA sB save 2 sA sB", "win sA"]}
    for tag, ses in shapes.items():
        for w in ("new", "base"):
            run(w, "write", tag, *ses)
            for r in ("new", "base"): run(r, "read", tag, w)
elif what == "plant":
    W = os.environ["HS_W"]; J = "hindsight/core/journal.py"; P, R, C, D = "hindsight/bl/persistence.py", "hindsight/bl/runtime.py", "hindsight/core/persist.py", "hindsight/bl/datarec.py"
    F = [("none", P, "", ""),
     ("held played past what can be read", R, "end = min(to[h], h.reach()[1]) if h.held() else to[h]", "end = to[h]"),
     ("held shown past where it stood", R, "end = min(to[h], h.reach()[1]) if h.held() else to[h]", "end = h.reach()[1] if h.held() else to[h]"),
     ("shown steps counted as not shown", R, "for e in h.entries[h.cursor:] if e.seq in seqs} - gone", "for e in h.entries if e.seq in seqs} - gone"),
     ("held left as saved though shown", R, "h.future_count() and (not h.held() or h.cursor == saved[h]):", "h.future_count():"),
     ("stuck not written", R, '        _journal("META", {"hist": h.uid, "stuck": True})', "        pass"),
     ("changed since opened is played over", R, "if h.stood is None or any(e.seq >= first for e in h.entries):", "if h.stood is None:"),
     ("place not shifted by dropped steps", C, 'live[uid] = int(header.get("cursor", 0)) + skew.get(uid, 0)', 'live[uid] = int(header.get("cursor", 0))'),
     ("any type for last", C, "lambda v: v is None or type(v) is str and v.isdecimal() and len(v) == 6", "lambda v: True"),
     ("wrong type not told", C, "missing, known = missing + 1, True", "pass"),
     ("number cut short ends the record", J, "if raw != _LAST[:_HEAD.size] or hbytes[:9] + hbytes[15:] != b'{\"last\":\"\"}':", "if True:"),
     ("second full disk not said", P, '    runtime.UNWRITTEN["fails"] = False\n', ""),
     ("no number after a recovery", P, "                    j.room_for_last()\n                    kept = True", "                    kept = True"),
     ("waits always True", P, "h.waits = next(iter(entries[at:]), True)", "h.waits = True"),
     ("waits None when only cut", P, "next(iter(entries[at:]), True)", "next(iter(entries[at:]), None)"),
     ("waits the branch's last", P, "next(iter(entries[at:]), True)", "next(iter(entries[::-1]), True)"),
     ("a jump ends waiting on a branch", R, "if h.branch is None and (first", "if (first"),
     ("failed write not said", R, 'UNWRITTEN["fails"], UNWRITTEN["why"] = True, str(e) or type(e).__name__', "pass"),
     ("nothing goes on after a gap", C, "gaps.add(uid)", "pass"),
     ("a script's end clears the places", C, '            if not left.get("script"):\n                stood.clear()\n            return\n', '            stood.clear()\n            return\n'),
     ('the place at the crash not used', R, '        return next((i for i, e in enumerate(h.entries, 1) if e.seq == h.stood), end)', '        return len(h.entries)'),
     ('before the first step not a place', R, '        if not h.stood:\n            return 0\n', ''),
     ('the way to a branch is a place', C, 'if "branch" in header or "stuck" in header:', 'if False:'),
     ("takeover at any save", C, 'if header.get("from") != [owner, getattr(reg, "save_id", None)]:', 'if (header.get("from") or [0])[0] != owner:'),
     ("from not written", P, 'header["from"] = _J["from"]', "pass"),
     ("a script's change leaves the branch", R, "        if x.branch is not None:\n            branch_in_memory(x)", "        pass"),
     ("Delete later not alone", R, '"keep": at, "alone": True}', '"keep": at}'),
     ("had not counted", C, 'max(0, header.get("had", 0) - number)', "0"),
     ("left out still counted as back", P, "back -= _take_branches(reg, steps)", "_take_branches(reg, steps)"),
     ("mark not written with a branch", P, '        header["members"] = persist.NEWER\n', "        pass\n"),
     ("mark not written after a loss", P, 'j.append("META", {"s": header["s"], "hist": next(iter(lost)), "members": persist.NEWER})', "pass"),
     ("a closed session's branch stays", C, "        offered.clear()\n        offered.update(its)\n", ""),
     ("a left out number not counted", C, "holes += 1", "holes += 0"),
     ("those that stood elsewhere are played too", R, "        failed = set(apart)\n", "        failed = set()\n")]
    k, n = int(sys.argv[2]), int(sys.argv[3])
    for name, f, a, b in F[k::n]:
        f = os.path.join(W, f); raw = open(f, "rb").read(); s = raw.replace(b"\r\n", b"\n").decode()
        if a and s.count(a) != 1: print("R NO PLACE |", name, "|", s.count(a), flush=True); continue
        if a: open(f, "wb").write(s.replace(a, b).encode())
        ps = {}
        for t in ("bl_crash_branch", "bl_crash_left", "bl_crash_lost_record", "core_journal", "core_journal_faults", "bl_two_blenders", "bl_recovery", "bl_crash_damaged"):
            log = f"{out}/{name.replace(' ', '_')}-{t}.txt"; ps[t] = (subprocess.Popen([sys.executable, f"{W}/tests/test_{t}.py"], cwd=W, stdout=open(log, "wb"), stderr=subprocess.STDOUT), log)
        red = []
        for t, (p, log) in ps.items():
            try: rc = p.wait(500)
            except subprocess.TimeoutExpired: p.kill(); rc = "TIME"
            if rc: red.append((t, rc, [l[5:75] for l in open(log, encoding="utf-8", errors="replace").read().splitlines() if l.startswith("FAIL ")][:4]))
        open(f, "wb").write(raw); print("R", "NOTICED" if red else "nobody", "|", name, "|", red, flush=True)
else:
    sys.argv[1:] = [what, "none"] + sys.argv[2:]
    import s640b as S
    from s640b import P, R, bpy, H
    cmd, a = sys.argv[3], sys.argv[4:]
    if cmd == "strokes":
        R.setup(); H.make_mesh(1500, name="A"); path = os.path.join(out, "cost.blend"); known = {}
        ob = next(o for o in bpy.data.objects if o.type == "MESH"); H.enter(ob, "SCULPT"); R.stroke(ob, 1, known); bpy.ops.wm.save_as_mainfile(filepath=path)
        ob = next(o for o in bpy.data.objects if o.type == "MESH"); H.enter(ob, "SCULPT")
        if a: P._J["from"] = ["0123456789ab", "0123456789abcdef0123456789abcdef"]
        jp = P.current_journal().path; P.drain_journal_writer(); b0, t = os.path.getsize(jp), time.perf_counter()
        for i in range(1000): known.clear(); R.stroke(ob, i + 2, known)
        P.drain_journal_writer(); t = time.perf_counter() - t
        n = sum(r[0] == "STEP" for r in S.journal.headers(jp)); print("R cost", os.path.dirname(H.__file__)[-30:], what, *a, round(t, 2), "s", round((os.path.getsize(jp) - b0) / 1000, 1), "bytes a step", n, "steps")
    else:
        keep = os.path.join(out, "c_" + a[0])
        if cmd == "write":
            path = S.crashes(*a); shutil.rmtree(keep, True); os.makedirs(keep)
            for f, n in ((path, "blend"), (path + ".state", "state"), (P.journal_path(path, False), "rec")): shutil.copyfile(f, os.path.join(keep, n))
            open(os.path.join(keep, "path"), "w").write(path); print("R wrote", what, a[0])
        else:
            path = open(os.path.join(keep, "path")).read(); os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(os.path.join(keep, "blend"), path); jp = P.journal_path(path, False); os.makedirs(os.path.dirname(jp), exist_ok=True); shutil.copyfile(os.path.join(keep, "rec"), jp)
            was, known, _s, more = pickle.load(open(os.path.join(keep, "state"), "rb")); R.setup(); S.opened(path); v, text = S.judge(path, known, was, more)
            print("R compat", a[0], "written by", a[1], "opened by", what, "|", v, "|", text.split(" extra")[0][:150])
