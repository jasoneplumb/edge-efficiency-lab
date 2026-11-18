#!/bin/sh
# survey-board.sh <outdir>: what this image is, one s2idle trial, one deep attempt. Run as root via systemd-run.
OUT=$1; mkdir -p "$OUT"; cd /home/arduino/eel-trials/repo
{ cat /etc/buildinfo 2>/dev/null; echo "kernel=$(uname -r)"; echo "version=$(cat /proc/version)"; echo "cmdline=$(cat /proc/cmdline)"
  echo "state=$(cat /sys/power/state)"; echo "mem_sleep=$(cat /sys/power/mem_sleep)"
  echo "cpuidle_driver=$(cat /sys/devices/system/cpu/cpuidle/current_driver 2>&1)"
  for s in /sys/devices/system/cpu/cpu0/cpuidle/state*; do [ -d "$s" ] && echo "cpuidle_state=$(cat $s/name) s2idle_usage=$(cat $s/s2idle/usage 2>/dev/null)"; done
  mountpoint -q /sys/kernel/debug || mount -t debugfs none /sys/kernel/debug; echo "psci=$(cat /sys/kernel/debug/psci 2>&1 | tr '\n' ';')"
  echo "router=$(dpkg-query -W -f='${Version}' arduino-router 2>/dev/null) appcli=$(dpkg-query -W -f='${Version}' arduino-app-cli 2>/dev/null)"
  echo "gpio_keys_wakeup=$(cat /sys/devices/platform/gpio-keys/power/wakeup 2>&1)"
  dmesg | grep -i -E 'psci|cpuidle' | head -12; } > "$OUT/info.txt" 2>&1; sync
python3 trial.py s2idle --out "$OUT/s2idle" --alarm-s 20 --observe-s 2 > "$OUT/s2idle.verdict.json" 2> "$OUT/s2idle.err"; echo "s2idle rc=$?" >> "$OUT/log.txt"; sync
{ echo "mem_sleep: $(cat /sys/power/mem_sleep)"; echo deep > /sys/power/mem_sleep 2>&1; echo "selected: $(cat /sys/power/mem_sleep)"
  echo "before success=$(cat /sys/power/suspend_stats/success) fail=$(cat /sys/power/suspend_stats/fail)"
  echo 0 > /sys/class/rtc/rtc0/wakealarm; echo +20 > /sys/class/rtc/rtc0/wakealarm
  B0=$(python3 -c "import time;print(time.clock_gettime_ns(time.CLOCK_BOOTTIME))"); M0=$(python3 -c "import time;print(time.monotonic_ns())")
  /bin/echo mem > /sys/power/state; echo "write rc=$?"
  B1=$(python3 -c "import time;print(time.clock_gettime_ns(time.CLOCK_BOOTTIME))"); M1=$(python3 -c "import time;print(time.monotonic_ns())")
  echo "boottime_elapsed_ms=$(( (B1-B0)/1000000 )) monotonic_elapsed_ms=$(( (M1-M0)/1000000 ))"
  echo "after success=$(cat /sys/power/suspend_stats/success) fail=$(cat /sys/power/suspend_stats/fail) errno=$(cat /sys/power/suspend_stats/last_failed_errno)"
  echo 0 > /sys/class/rtc/rtc0/wakealarm; } > "$OUT/deep.txt" 2>&1
echo DONE >> "$OUT/log.txt"; sync
