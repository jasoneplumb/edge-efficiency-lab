#!/bin/sh
# One deep attempt with a single write syscall from the shell, to compare with suspend.py's two "suspend entry" lines.
O=/home/arduino/eel-trials/deep-once-$(date -u +%Y%m%dT%H%M%SZ).txt
{ echo "mem_sleep: $(cat /sys/power/mem_sleep)"; echo "before success=$(cat /sys/power/suspend_stats/success) fail=$(cat /sys/power/suspend_stats/fail)"
  echo 0 > /sys/class/rtc/rtc0/wakealarm; echo +30 > /sys/class/rtc/rtc0/wakealarm
  dmesg | grep -c 'PM: suspend entry' | sed 's/^/entries before: /'
  /bin/echo mem > /sys/power/state; echo "write rc=$?"
  echo "after success=$(cat /sys/power/suspend_stats/success) fail=$(cat /sys/power/suspend_stats/fail) errno=$(cat /sys/power/suspend_stats/last_failed_errno) step=$(cat /sys/power/suspend_stats/last_failed_step) dev=$(cat /sys/power/suspend_stats/last_failed_dev)"
  dmesg | grep -c 'PM: suspend entry' | sed 's/^/entries after: /'
  echo 0 > /sys/class/rtc/rtc0/wakealarm
  dmesg | grep -E 'PM: |psci|Disabling non-boot|Enabling non-boot|CPU[0-9]+ killed|failed' | tail -14
  echo "udc: $(cat /sys/class/udc/*/state)"; } > "$O" 2>&1; sync
