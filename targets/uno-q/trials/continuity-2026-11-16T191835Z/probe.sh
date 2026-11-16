#!/bin/sh
# probe.sh find            -> scan SRAM through the debug port (no halt) for the probe block, print its address
# probe.sh read <addr>     -> one line: boottime_ns millis loops ~millis-check
OC="/opt/openocd/bin/openocd -d1 -s /opt/openocd/share/openocd/scripts -s /opt/openocd -f /opt/openocd/openocd_gpiod.cfg"
case "$1" in
find)
  rm -f /tmp/eel-ram.bin
  $OC -c "init; targets stm32u5.ap0; dump_image /tmp/eel-ram.bin 0x20000000 0xC0000; shutdown" >/dev/null 2>&1
  python3 - <<'PY'
b=open('/tmp/eel-ram.bin','rb').read(); m=bytes.fromhex('e50d1cee0100ed5e'); i=b.find(m); hits=[]
while i!=-1: hits.append(i); i=b.find(m,i+1)
print(' '.join(hex(0x20000000+h) for h in hits) or 'not-found')
PY
  ;;
read)
  A=$2
  $OC -c "init; set a $A; set v [list [mrw \$a] [mrw [expr {\$a+4}]] [mrw [expr {\$a+8}]] [mrw [expr {\$a+12}]] [mrw [expr {\$a+16}]]]; echo \"PROBE \$v\"; shutdown" 2>&1 | grep PROBE | python3 -c "
import sys,time
v=[int(x,0) for x in sys.stdin.read().split()[1:]]
ok = v[0]==0xEE1C0DE5 and v[1]==0x5EED0001
print(time.clock_gettime_ns(time.CLOCK_BOOTTIME), v[2], v[3], 'magic_ok' if ok else 'MAGIC_BAD', 'consistent' if (v[2]^v[4])==0xFFFFFFFF else 'torn')"
  ;;
esac
