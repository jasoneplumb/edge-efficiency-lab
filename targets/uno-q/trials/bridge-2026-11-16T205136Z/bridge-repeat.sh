#!/bin/sh
# bridge-trials.sh <outdir>: issue #57. Three s2idle trials with a 60 s RTC alarm as the backstop.
#  A  not armed, UART wakeup as found            -> how long a plain suspend lasts
#  B  armed 20 s over RPC, UART wakeup as found  -> does the burst wake Linux by default
#  C  armed 20 s over RPC, UART wakeup enabled   -> does it wake Linux when the UART is a wake source
OUT=$1; mkdir -p "$OUT"; cd /home/arduino/eel-trials
WK=/sys/devices/platform/soc@0/4ac0000.geniqup/4a88000.serial/4a88000.serial:0/4a88000.serial:0.0/tty/ttyHS1/power/wakeup
ORIG=$(cat $WK)
r(){ python3 rpc.py "$@" >> "$OUT/$T.rpc.ndjson"; }
one(){ T=$1; ARM=$2; WAKE=$3
  echo "$WAKE" > $WK; echo "$T uart_wakeup=$(cat $WK) arm_ms=$ARM" >> "$OUT/log.txt"
  r eel_millis; r eel_fired
  [ "$ARM" != 0 ] && r eel_arm $ARM
  python3 repo/trial.py s2idle --out "$OUT/$T" --alarm-s 60 --observe-s 5 > "$OUT/$T.verdict.json" 2> "$OUT/$T.err"
  r eel_millis; r eel_fired; r eel_loops
  grep -h -E 'PM: suspend (entry|exit)' /dev/null > /dev/null
  cat /sys/kernel/debug/wakeup_sources > "$OUT/$T.wakeup_sources.txt" 2>&1
  sync; sleep 25
}
one B1 20000 "$ORIG"
one C1 20000 enabled
one C2 20000 enabled
one C3 20000 enabled
one B2 20000 "$ORIG"
echo "$ORIG" > $WK; echo "restored uart_wakeup=$(cat $WK)" >> "$OUT/log.txt"
journalctl -k -b --no-pager -o short-monotonic | grep -E 'PM: suspend (entry|exit)|4a88000|ttyHS' | tail -20 > "$OUT/kernel.txt"
echo DONE >> "$OUT/log.txt"; sync
