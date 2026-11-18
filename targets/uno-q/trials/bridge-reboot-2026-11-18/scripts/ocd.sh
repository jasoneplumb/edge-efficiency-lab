#!/bin/sh
# ocd.sh SCRIPT.tcl: the board's own OpenOCD, as target/mcuprobe.py runs it, on one Tcl file
exec /opt/openocd/bin/openocd -d1 -s /opt/openocd/share/openocd/scripts -s /opt/openocd -f /opt/openocd/openocd_gpiod.cfg -f "$1"
