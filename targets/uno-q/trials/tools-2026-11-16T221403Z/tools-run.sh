#!/bin/sh
# tools-run.sh <outdir>: the merged trial.py options on the board (issue #57 steps 2 and 3).
OUT=$1; mkdir -p "$OUT"; cd /home/arduino/eel-trials/repo
t(){ N=$1; shift; python3 trial.py s2idle --out "$OUT/$N" --alarm-s 60 --observe-s 5 "$@" > "$OUT/$N.verdict.json" 2> "$OUT/$N.err"; echo "$N rc=$? args: $*" >> "$OUT/log.txt"; sync; sleep 20; }
t C1-wake-both-probes   --probe rpc --probe debug --arm-ms 20000 --uart-wakeup enabled
t B1-control            --probe rpc --arm-ms 20000 --uart-wakeup disabled --expect-no-wake
t C2-wake-rpc           --probe rpc --arm-ms 20000 --uart-wakeup enabled
t D1-must-fail-control  --probe rpc --arm-ms 20000 --uart-wakeup enabled --expect-no-wake
echo DONE >> "$OUT/log.txt"; sync
