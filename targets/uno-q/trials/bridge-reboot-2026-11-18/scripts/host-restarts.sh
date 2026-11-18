#!/bin/bash
# restarts KIND N LOG: N consecutive restarts of the board, KIND reboot (systemctl reboot) or power (BugHopper CBUS2).
# Per restart: clear the STM32's reset flags; restart; when adb is back, poll eel_state once a second until it
# answers or 90 s pass; then the reset flags and two probe reads 2 s apart. $UNOQ_SUDO holds the sudo password.
R=$(cd "$(dirname "$0")" && pwd); KIND=$1; N=$2; LOG=$3; ADDR=${ADDR:-0x2001a4ec}
V=~/edge-efficiency-lab-trials/2707241677/.venv-78; REPO=$REPO
for i in $(seq 1 "$N"); do
  echo "##### $KIND $i of $N"
  "$R/rec" "$LOG" "$R/ocd rstf-clear"
  t0=$(date +%s)
  if [ "$KIND" = reboot ]; then
    "$R/rec" "$LOG" "printf '%s\n' \"\$UNOQ_SUDO\" | adb -s 2707241677 shell 'read -r PW; cat /proc/sys/kernel/random/boot_id; printf \"%s\n\" \"\$PW\" | sudo -S -p \"\" systemctl reboot'"
  else
    "$R/rec" "$LOG" "BUGHOPPER_SERIAL=DP040T7C $V/bin/python $REPO/targets/uno-q/host/bughopper.py power-cycle | python3 -c 'import json,sys; d=json.load(sys.stdin); print({k: d[k] for k in (\"ok\", \"asserted_ms\", \"released\", \"failure\")})'"
  fi
  sleep 8
  back=''; for j in $(seq 1 60); do adb devices | grep -q '^2707241677[[:space:]]*device' && { back=$(( $(date +%s) - t0 )); break; }; sleep 2; done
  echo "adb back after ${back:-NEVER} s (host clock, from the restart command)" | tee -a "$R/$LOG.log"
  [ -n "$back" ] || { echo "STOP: board did not return"; exit 1; }
  "$R/rec" "$LOG" "adb -s 2707241677 shell 'for k in \$(seq 1 90); do r=\$(python3 /home/arduino/eel-trials/repo/bridge_rpc.py eel_state); case \"\$r\" in *\"\\\"ok\\\": true\"*) echo \"first ok at uptime \$(cut -d\" \" -f1 /proc/uptime) after \$k polls\"; echo \"\$r\"; exit 0;; esac; sleep 1; done; echo \"no answer in 90 polls, uptime \$(cut -d\" \" -f1 /proc/uptime)\"; echo \"\$r\"; exit 1'"
  "$R/rec" "$LOG" "$R/ocd rstf"
  "$R/rec" "$LOG" "$R/check $ADDR"
done
