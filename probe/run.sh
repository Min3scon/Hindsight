# run.sh BLENDER: each script on each commit; lines with @@ go to the log
B="$1"; NEW=239294a
tree() {
  git worktree add -q "../w-$1" "$1"
  cp probe/*.py "../w-$1/tests/"
  for f in oracle test_bl_shared_jump; do git show "$NEW:tests/$f.py" > "../w-$1/tests/$f.py"; done
}
one() {  # commit name script args
  c=$1; n=$2; s=$3; shift 3
  (cd "../w-$c" && HINDSIGHT_VERIFY=1 timeout 900 "$B" -b --factory-startup --python "tests/$s" -- "$@" > "$GITHUB_WORKSPACE/ci-out/$n-$c.log" 2>&1 || true)
  echo "@@@@ $n $c"; grep -ah "^@@" "ci-out/$n-$c.log" | cut -c1-600 | head -60
}
tree f1bdc09; tree 4296b5a; tree $NEW
for c in f1bdc09 4296b5a $NEW; do one $c nofake nofake.py & done; wait
for c in f1bdc09 4296b5a $NEW; do one $c t386 t386.py & done; wait
one $NEW drop-shapekeys tr_drop.py shapekeys &
one $NEW drop-emptynan tr_drop.py emptynan &
one $NEW owner owner.py &
wait
one $NEW drop-shared50 tr_drop.py shared50
