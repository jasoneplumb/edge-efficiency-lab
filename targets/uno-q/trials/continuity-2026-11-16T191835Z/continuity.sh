#!/bin/sh
# continuity.sh <addr> <n> <alarm_s> <outdir>: n s2idle trials; the probe block is read before and after each.
A=$1; N=$2; AL=$3; OUT=$4; mkdir -p "$OUT"; cd /home/arduino/eel-trials
i=1; while [ $i -le $N ]; do
  D="$OUT/trial-$i"
  B=$(sh probe.sh read $A)
  python3 repo/trial.py s2idle --out "$D" --alarm-s $AL --observe-s 5 > "$OUT/trial-$i.verdict.json" 2> "$OUT/trial-$i.err"
  C=$(sh probe.sh read $A)
  echo "$i before $B after $C" >> "$OUT/probe.txt"; sync
  sleep 10; i=$((i+1))
done
echo DONE >> "$OUT/probe.txt"; sync
