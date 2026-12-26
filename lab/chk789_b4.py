import os, re, subprocess, sys
W = os.environ["HS_W"]; A = W + "/hindsight/bl/"; n = int(sys.argv[1])
F = [None,
 ("adapters/extparts.py", "e is not None and e[1] == own:", "e is not None:"),
 ("adapters/extparts.py", "        _MAT_OWNER_OF[d.session_uid] = idmap.uid_of(idb)\n", ""),
 ("adapters/idprops.py", '(ob.type == "MESH" and datarec._MESH_OWNER.get(p) or material_owner_map().get(p))', "material_owner_map().get(p)"),
 ("adapters/materials.py", "key=lambda t: t[:2])", "key=lambda t: t[:2], reverse=True)"),
 ("adapters/settings.py", "                    _EXT_CACHE.pop(s, None)\n", "                    pass\n"),
 ("datarec.py", "        mine.update((k, theirs[k])", "        dict((k, theirs[k])"),
 ("datarec.py", "        adapters._EXT_CACHE.pop(idb.session_uid, None)      # read again", "        pass      # read again"),
 ("datarec.py", "for ou in (uid, adapters._MAT_OWNER_OF.get(orig.session_uid)):", "for ou in (uid,):"),
 ("adapters/objects.py", "                and _recorded_loose() is not None):", "                ):"),
 ("datarec.py", " if adapters.owned_path(*k))", ")")]
if n:
    f, a, b = F[n]; s = open(A + f, encoding="utf-8").read(); assert s.count(a) == 1, (n, s.count(a))
    open(A + f, "w", encoding="utf-8").write(s.replace(a, b))
env = dict(os.environ, HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath("u")); os.makedirs("u", exist_ok=True)
for t in ("no_silent_loss", "quick_two", "ramps", "paused_work", "adapters_package"):
    r = subprocess.run([sys.executable, f"{W}/tests/test_bl_{t}.py"], cwd=W, env=env, capture_output=True, text=True, errors="replace")
    red = sorted(set(re.findall(r"^\s*FAIL:?\s+(test_\w+)", r.stdout + r.stderr, re.M)))
    print("RESULT fault", n, t, "exit", r.returncode, red[:5], flush=True)
