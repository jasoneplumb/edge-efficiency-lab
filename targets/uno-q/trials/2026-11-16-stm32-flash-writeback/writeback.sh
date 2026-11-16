#!/bin/sh
# usage: writeback.sh <image> <log>   -- same sequence as /opt/openocd/bin/arduino-flash.sh, plus verify and a re-read
IMG=$1; LOG=$2; cd /opt/openocd
date -u +%FT%TZ > "$LOG"
bin/openocd -d2 -s /opt/openocd -f openocd_gpiod.cfg -c "reset_config srst_only srst_push_pull; init; reset; halt; flash info 0; flash write_image erase $IMG 0x08000000 bin; verify_image $IMG 0x08000000 bin; reset; shutdown" >> "$LOG" 2>&1
echo "openocd-write rc=$?" >> "$LOG"
bin/openocd -d1 -s /opt/openocd/share/openocd/scripts -s /opt/openocd -f openocd_gpiod.cfg -c "init; halt; dump_image /home/arduino/eel-backup/readback.bin 0x08000000 0x200000; resume; shutdown" >> "$LOG" 2>&1
echo "readback sha256 $(sha256sum /home/arduino/eel-backup/readback.bin | cut -c1-64)" >> "$LOG"
echo "image    sha256 $(sha256sum $IMG | cut -c1-64)" >> "$LOG"
date -u +%FT%TZ >> "$LOG"; echo DONE >> "$LOG"
