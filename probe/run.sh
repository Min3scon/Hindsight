# run.sh BLENDER: each script on each commit; lines with @@ go to the log
B="$1"
tree() {
  git worktree add -q "../w-$1" "$1"
  for f in probe/*.py; do b=$(basename "$f"); [ -e "../w-$1/tests/$b" ] || cp "$f" "../w-$1/tests/"; done
}
one() {  # commit name script args
  c=$1; n=$2; s=$3; shift 3
  (cd "../w-$c" && HINDSIGHT_VERIFY=1 timeout 900 "$B" -b --factory-startup --python "tests/$s" -- "$@" > "$GITHUB_WORKSPACE/ci-out/$n-$c.log" 2>&1 || true)
  echo "@@@@ $n $c"; grep -ah "^@@" "ci-out/$n-$c.log" | cut -c1-1200 | head -150
}
tree be9d052; tree 4296b5a
one 4296b5a leb tr_leb.py &
one 4296b5a drop-shapekeys tr_drop.py shapekeys &
one 4296b5a drop-emptynan tr_drop.py emptynan &
wait
one 4296b5a drop-shared50 tr_drop.py shared50 &
one 4296b5a owner owner.py &
one be9d052 owner owner.py &
wait
