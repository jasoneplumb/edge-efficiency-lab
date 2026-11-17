#!/bin/sh
# long-run.sh <outdir>: longer s2idle suspends through trial.py, RPC probe on each.
#  L1  10 min, nothing armed          -> does anything wake Linux before the RTC alarm
#  L2  11 min backstop, armed 120 s   -> an STM32 wake inside a longer suspend
#  L3  60 min, nothing armed          -> the same question over an hour
# --clock-tolerance-ms is wide on purpose: the question is how far the two clocks part, not whether they pass.
OUT=$1; mkdir -p "$OUT"; cd /home/arduino/eel-trials/repo
echo "boot_id $(cat /proc/sys/kernel/random/boot_id) start $(date -u +%FT%TZ)" > "$OUT/log.txt"
t(){ N=$1; shift; python3 trial.py s2idle --out "$OUT/$N" --observe-s 5 --probe rpc --clock-tolerance-ms 10000 "$@" > "$OUT/$N.verdict.json" 2> "$OUT/$N.err"; echo "$N rc=$? $(date -u +%FT%TZ) args: $*" >> "$OUT/log.txt"; cat /sys/kernel/debug/wakeup_sources > "$OUT/$N.wakeup_sources.txt" 2>&1; sync; sleep 20; }
t L1-10min        --alarm-s 600
t L2-armed-120s   --alarm-s 660 --arm-ms 120000 --uart-wakeup enabled
t L3-60min        --alarm-s 3600
echo "boot_id $(cat /proc/sys/kernel/random/boot_id) end $(date -u +%FT%TZ)" >> "$OUT/log.txt"; echo DONE >> "$OUT/log.txt"; sync
