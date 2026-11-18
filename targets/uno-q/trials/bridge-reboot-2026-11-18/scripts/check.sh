#!/bin/sh
# check.sh [ADDR]: the sudo password on stdin. The state of the MCU and the router, in one record:
# Linux uptime and boot, two eel_state calls 2 s apart, the router's start and the `invalid packet` lines it logged
# this boot (the sketch's Bridge.begin() text arriving), then the probe block: located, or read twice at ADDR.
read -r PW
s() { printf '%s\n' "$PW" | sudo -S -p '' "$@"; }
P=/home/arduino/eel-trials/repo
echo "uptime $(cat /proc/uptime) boot_id $(cat /proc/sys/kernel/random/boot_id) utc $(date -u +%H:%M:%S)"
python3 $P/bridge_rpc.py eel_state; sleep 2; python3 $P/bridge_rpc.py eel_state
s journalctl -b --no-pager -o short-monotonic -u arduino-router | grep -E 'Started arduino-router|Opened serial' | head -4
echo "invalid_packet_lines_this_boot $(s journalctl -b --no-pager -u arduino-router | grep -c 'invalid packet')"
s journalctl -b --no-pager -o short-monotonic -u arduino-router | grep 'invalid packet' | sed -n '1p;$p'
if [ -n "$1" ]; then s python3 $P/mcuprobe.py read "$1"; sleep 2; s python3 $P/mcuprobe.py read "$1"
else s python3 $P/mcuprobe.py locate; fi
echo "uptime_end $(cat /proc/uptime)"
