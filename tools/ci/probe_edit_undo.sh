#!/bin/bash
# Probe branch only: each case in its own Blender, on the old build (81e5b0f6) and this branch's.
V="$1"; mkdir -p probe-out .tmp/zips
python tests_ui/hs_ui.py build --out "$PWD/.tmp/zips/new.zip" >/dev/null
[[ "$CASES" != *old:* ]] || python tests_ui/hs_ui.py build-ref 81e5b0f6a67dd904c254e59fd0694f77e8a61470 "$PWD/.tmp/zips/old.zip" >/dev/null || echo "NO ZIP old"
one() { # zip tag args...
  z="$1"; t="$2"; shift 2
  [ -f ".tmp/zips/$z.zip" ] || { echo "NO ZIP $z"; return; }
  xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" timeout 700 python tests_ui/hs_ui.py run edit_undo_crash \
    --blender "$V" --fresh --geometry 0,0,1600,900 --timeout 600 --zip "$PWD/.tmp/zips/$z.zip" --out-tag "$t" "$@" > "probe-out/$t.txt" 2>&1
  cp ".tmp/ui/edit_undo_crash/$t/console.log" "probe-out/$t.console.log" 2>/dev/null
  cp ".tmp/ui/edit_undo_crash/$t/result.json" "probe-out/$t.json" 2>/dev/null
  for c in /tmp/*.crash.txt .tmp/profiles/*/temp/*.crash.txt; do [ -f "$c" ] && mv "$c" "probe-out/$t.crash.txt"; done
  echo "== $t: $(grep -a -E '^(OK|FAIL)' "probe-out/$t.txt" | cut -c1-90)"
  grep -a -A8 -E '^(OK|FAIL)' "probe-out/$t.txt" | sed 1d | cut -c1-260 | head -6
  grep -a -E 'SAID: COUNT|Nothing was moved' "probe-out/$t.console.log" | sort | uniq -c | head -4
}
# CASES: "seed=1;seed=2;seq=sculpt,stroke*1,undo*2;old:seed=3;case=sculpt", this machine's share of them
n=0
IFS=';' read -ra all <<< "$CASES"
for c in "${all[@]}"; do
  n=$((n + 1)); [ $((n % PARTS)) = "$PART" ] || continue
  z=new; case "$c" in old:*) z=old; c="${c#old:}";; esac
  t="$(echo "$n-$c-$z" | tr -c 'a-zA-Z0-9\n' '-' | cut -c1-60)"
  case "$c" in case=*) one $z "$t" --arg "$c";; *) one $z "$t" --arg case=random --arg strokes=1 --arg "$c";; esac
done
true
