#!/bin/sh
# mcuwake-loop.sh <outdir> <n>: n consecutive STM32-initiated wakes on one boot, through trial.py; stops at the first failure.
OUT=$1; N=$2; mkdir -p "$OUT"; cd /home/arduino/eel-trials/repo
echo "boot_id $(cat /proc/sys/kernel/random/boot_id) start $(date -u +%FT%TZ)" > "$OUT/log.txt"
i=1; while [ $i -le $N ]; do
  T=$(printf 'cycle%03d' $i)
  python3 trial.py s2idle --out "$OUT/$T" --alarm-s 60 --observe-s 2 --probe rpc --arm-ms 20000 --uart-wakeup enabled > "$OUT/$T.verdict.json" 2> "$OUT/$T.err"; RC=$?
  echo "$T rc=$RC" >> "$OUT/log.txt"; sync
  [ $RC -ne 0 ] && { echo "STOPPED at $T" >> "$OUT/log.txt"; break; }
  sleep 5; i=$((i+1))
done
echo "boot_id $(cat /proc/sys/kernel/random/boot_id) end $(date -u +%FT%TZ)" >> "$OUT/log.txt"; echo DONE >> "$OUT/log.txt"; sync
