#!/bin/bash
# WORKDIR and CLIPS stand for local folders: replace them before running
# one slot: build, and if the build fails give me a few minutes to fix it, then the quick correctness checks
P=WORKDIR; cd $P/proto
for try in 1 2 3 4 5 6; do
  stamp=$(stat -c %Y src/*.rs | sort | tail -1)
  if cargo build --release > $P/build.log 2>&1; then echo "BUILD OK" >> $P/build.log; break; fi
  echo "BUILD FAILED try $try" >> $P/build.log
  for i in $(seq 48); do sleep 5; [ "$(stat -c %Y src/*.rs | sort | tail -1)" != "$stamp" ] && sleep 3 && break; done
  [ "$(stat -c %Y src/*.rs | sort | tail -1)" = "$stamp" ] && exit 1
done
X=$P/target/release/vid_blocks_proto.exe
for t in "synth@10@6" "synth@100@6" "synth@100@6 --mv pan" "synth@100@5 --mv search" "synth@0@5"; do
  set -- $t; s=$1; shift
  timeout 100 $X bench $s "$@" --threads 1,12 --runs 1 --out WORKDIR/out/q.h264
  timeout 100 $X verify $s --out WORKDIR/out/q.h264
done > $P/quick.log 2>&1
echo DONE >> $P/quick.log
