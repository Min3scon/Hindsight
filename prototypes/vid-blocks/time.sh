#!/bin/bash
# WORKDIR and CLIPS stand for local folders: replace them before running
# timing only, whole PC to itself. usage: time.sh QP
P=WORKDIR; X=$P/target/release/vid_blocks_proto.exe; O=WORKDIR/out; Q=${1:-22}
C=CLIPS/real4k.mkv
{
for p in 0 2 10 50 100; do $X bench synth@$p@73 --qp $Q --threads 1,2,4,6,12 --runs 7 --out $O/s$p.h264; done
$X bench synth@100@73 --mv pan --qp $Q --threads 2,4,12 --runs 7 --out $O/pan.h264
$X bench clip@$O/orbit.mkv@1 --qp $Q --threads 2,4,12 --runs 7 --out $O/orb0.h264
$X bench clip@$O/orbit.mkv@1 --mv $O/orbit.mv --qp $Q --threads 2,4,12 --runs 7 --out $O/orbmv.h264
$X bench clip@$C@17 --qp $Q --threads 2,4,12 --runs 7 --out $O/r17.h264
$X bench clip@$C@6 --qp $Q --threads 2,4,12 --runs 5 --out $O/r6.h264
$X bench clip@$C@1 --qp $Q --threads 2,4,12 --runs 5 --out $O/r1.h264
$X bench synth@10@73 --qp $Q --threads 2,4,12 --runs 5 --lockstep
$X bench synth@100@73 --qp $Q --threads 2,4,12 --runs 5 --lockstep
} > $P/time.log 2>&1
echo DONE >> $P/time.log
