"""faults.py check | N..: plants each fault in HS_W, runs the tests, prints RESULT lines, takes it back. Fault 0: control."""
import os, subprocess, sys
W = os.environ["HS_W"]
J, P, B, I = (os.path.join(W, "hindsight", *x) for x in (("core", "journal.py"), ("core", "persist.py"), ("bl", "persistence.py"), ("bl", "idmap.py")))
F = [("control", J, "", ""),
 ("no tie by constraint", B, 'rows = [*getattr(o, "modifiers", ()), *getattr(o, "constraints", ()),', 'rows = [*getattr(o, "modifiers", ()),'),
 ("no tie by modifier", B, 'rows = [*getattr(o, "modifiers", ()), *', 'rows = [*'),
 ("no tie by driver", B, '*(t for f in getattr(getattr(o, "animation_data", None), "drivers", ()) for v in f.driver.variables for t in v.targets)]', ']'),
 ("no tie by a collection's objects", B, '{*getattr(o, "all_objects", ()), getattr(o, "parent", None)}', '{getattr(o, "parent", None)}'),
 ("op written of another", B, "if v}, op=payload_fn.op)", "if v}, op=payload_fn.op + 1)"),
 ("hurt: an operation that is over still ties", P, ' if n[:3] != "op " or n == f"op {op}"]', "]"),
 ("hurt: half of the operation stays", P, "            if u != uid and u in names:\n                half(u, op)", "            pass"),
 ("find's guard", I, "        except ReferenceError:\n            pass                    # removed since", "        except ZeroDivisionError:\n            pass                    # removed since"),
 ("replay's index", P, "for u in (m, *by.get(m, ())) if u in ties", "for u in (m,) if u in ties"),
 ("what an ended pointer pointed at", B, "            more = _ended(v, once)", "            more = set()"),
 ("the parent of a deleted one", B, '            ups.add(v.get("parent"))', "            pass"),
 ("operation of the scene ties nothing", B, '    if once["whole"]:\n        out.add(f"op {op}")', "    if False:\n        pass")]
T = ["test_core_journal_faults", "test_core_journal", "test_core_framing_crc", "test_bl_damaged_record", "test_bl_journal_writer"]
NEW = ("second_object_is_named", "is_tied_to_now", "changed_the_scene")
check = sys.argv[1] == "check"
for n in range(len(F)) if check else map(int, sys.argv[1:]):
    name, path, old, new = F[n]
    with open(path, encoding="utf-8", newline="") as fh: was = fh.read()
    text = was.replace("\r\n", "\n")
    assert not old or text.count(old) == 1, (n, name, text.count(old))
    if check: continue
    with open(path, "w", encoding="utf-8", newline="") as fh: fh.write(text.replace(old, new) if old else was)
    olds, news = [], []
    for t in T:
        try:
            r = subprocess.run([sys.executable, f"tests/{t}.py"], cwd=W, capture_output=True, text=True, errors="replace", timeout=420)
            out, code = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired:
            out, code = "FAIL timeout", 9
        bad = [x.strip()[:90] for x in out.splitlines() if "FAIL" in x]
        if code and not bad: bad = [f"exit {code}: " + ([x for x in out.splitlines() if "Error" in x] or ["?"])[-1][:90]]
        for x in bad: (news if any(k in x for k in NEW) else olds).append(f"{t[5:]}: {x}")
    print(f"RESULT {n} {name} | old tests {len(olds)} {olds[:1]} | new tests {len(news)} {news[:2]}", flush=True)
    with open(path, "w", encoding="utf-8", newline="") as fh: fh.write(was)
print("checked" if check else "END")
