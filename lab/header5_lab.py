"""faults | prev k/n | suite k/n | big: RESULT lines, the last one END. On this PC: header5_lab.py faults (HS_W, HS_ENG set)"""
import os, shutil, subprocess, sys, time
E = os.environ; N = E["HS_W"]; ENG = E["HS_ENG"]; what = sys.argv[1]; HERE = os.path.dirname(os.path.abspath(__file__))


def run(tree, args, limit=1500, **more):
    t = time.time()
    try:
        r = subprocess.run([sys.executable, *args], cwd=tree, env=dict(E, HS_W=tree, HINDSIGHT_VERIFY="1", PYTHONPATH=tree + os.pathsep + ENG, **more),
                           capture_output=True, text=True, errors="replace", timeout=limit)
        rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as x:
        rc, o = "TIMEOUT", (x.stdout or b"").decode(errors="replace")
    return rc, "%d s" % (time.time() - t), list(dict.fromkeys(l.strip()[:200] for l in o.splitlines() if l.strip().startswith(("RESULT", "FAIL", "PASS", "Assertion", "RuntimeError"))))


if what in ("prev", "suite"):
    sys.exit(subprocess.run([sys.executable, HERE + "/typed3_suite.py", sys.argv[2]], env=dict(E, **({"HS_PREVIEWS": "1"} if what == "prev" else {}))).returncode)
if what == "rel":
    sys.exit(subprocess.run([sys.executable, HERE + "/header3_lab.py", "rel"]).returncode)
if what == "big":
    rc, t, ls = run(N, ["tests/test_bl_big_step.py"], 900); print("RESULT big rc", rc, t, [l for l in ls if not l.startswith("RESULT")], flush=True)
if what == "faults":
    S, P, R, B = "hindsight/core/step.py", "hindsight/core/persist.py", "hindsight/bl/runtime.py", "hindsight/bl/persistence.py"
    T = N + "-fault"; shutil.rmtree(T, True); shutil.copytree(N, T, ignore=shutil.ignore_patterns(".git", "dev", "native", "target"))
    names = ",".join(("a_step_that_fails_once_is_whole_the_next_time", "a_step_that_fails_once_and_waits_for_its_bytes_is_whole_too",
                      "a_step_that_never_can_be_encoded_is_tried_at_growing_distances", "a_name_with_half_a_character_or_too_long_is_saved",
                      "a_length_is_checked_before_it_is_used", "the_reason_is_in_the_log_and_the_check_of_the_tests_is_not_hidden"))
    for name, f, a, b in (
            ("none", S, "", ""),
            ("F1 .blend: a wall is not tried again", P, "and not (e.step is not None and is_wall(p.bytes[p.offs[k]:p.offs[k] + 11]))", ""),
            ("F1 record: never tried again", B, '                _J["walls"][header["no"]] = payload_fn.step', "                pass"),
            ("F1 record: replay leaves it out", P, "    if whole:\n        records", "    if False:\n        records"),
            ("F1 record: a waiting one is forgotten (red up to 5.0 only)", B, '        bytes_of.step = getattr(fn, "step", None)', "        pass"),
            ("tried at every record", B, "if not later or later & (later - 1):", "if False:"),
            ("F2 sizes", S, 'if any(type(n) is not int or n < 0 for n in doc["sizes"]) or at + sum(doc["sizes"]) != len(r[13]):', "if False:"),
            ("F3 names", S, 'if name != (step.label or ""):', "if False:"),
            ("F5 .blend", P, "except (MemoryError, AssertionError):", "except MemoryError:"),
            ("F5 record", R, "        except AssertionError:      # a check of the tests\n            raise\n        except Exception as e:      # its name", "        except Exception as e:      # its name")):
        s = open(N + "/" + f, encoding="utf8").read(); assert not a or s.count(a) == 1, (name, s.count(a))
        open(T + "/" + f, "w", encoding="utf8").write(s.replace(a, b) if a else s)
        rc, t, ls = run(T, ["tests/test_bl_big_step.py"], 400, HEADER1_T=names); red = [l for l in ls if l.startswith(("FAIL", "Assertion", "RuntimeError"))]
        print("RESULT fault", name, "|", "RED" if red else "green", "rc", rc, t, red[:3], flush=True)
        open(T + "/" + f, "w", encoding="utf8").write(s)
    shutil.rmtree(T, True)
print("RESULT END", flush=True)
