#!/bin/bash
# WORKDIR and CLIPS stand for local folders: replace them before running
# quality and decoding of the files the timing run wrote
P=WORKDIR; X=$P/target/release/vid_blocks_proto.exe; O=WORKDIR/out; C=CLIPS/real4k.mkv
v() { echo "== $2"; $X verify $1 --out $O/$2.h264; }
{
for p in 0 2 10 50 100; do v synth@$p@73 s$p; done
v synth@100@73 pan; v clip@$O/orbit.mkv@1 orb0; v clip@$O/orbit.mkv@1 orbmv; v clip@$C@17 r17; v clip@$C@6 r6; v clip@$C@1 r1
} > $P/check.log 2>&1
echo DONE >> $P/check.log
