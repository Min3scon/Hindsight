"""python tools/ci/spam_table.py DIR: the rows.tsv files of the window scenario "spam" under DIR as one table
(tab x actions, held, broke) and every kind of fault once, with the runs and action numbers it came from."""
import collections
import pathlib
import re
import sys

tabs, faults, died = collections.defaultdict(collections.Counter), collections.defaultdict(list), []
for path in sorted(pathlib.Path(sys.argv[1]).rglob("rows.tsv")):
    run = next((p for p in path.parts if p.startswith("spam-") and p[5:6].isdigit()), path.parent.name)
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        c = line.split("\t")
        if len(c) < 9:
            died.append(f"{run}: action {c[0]}")
            continue
        n, verdict, kind, tab, action, changed, _steps, labels, what = c[:9]
        tabs[tab].update([verdict] + ["changed"] * bool(changed))
        if verdict in ("BAD", "gone"):
            for w in what.split("; "):
                sign = re.sub(r"=.*|\d+", "", w)
                faults[f"{sign} [{changed.split(' ')[0]}]"].append(f"{run}#{n} {action}/{kind}/{tab} {labels[:60]}"[:230])
print("tab\tactions\tchanged\theld\tbroke")
for tab, t in sorted(tabs.items()):
    broke = t["BAD"] + t["gone"]
    print(f"{tab}\t{t['ok'] + broke}\t{t['changed']}\t{t['ok']}\t{broke}")
print("\nDIED OR CUT OFF:", *died or ["none"], sep="\n  ")
for sign, where in sorted(faults.items(), key=lambda x: -len(x[1])):
    print(f"\n{len(where)} x {sign}", *where[:3], sep="\n    ")
