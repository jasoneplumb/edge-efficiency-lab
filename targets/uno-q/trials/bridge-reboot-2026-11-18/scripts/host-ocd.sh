#!/bin/sh
# ocd NAME: run scripts/NAME.tcl on the board through its own OpenOCD, as root, with $UNOQ_SUDO on stdin
printf '%s\n' "$UNOQ_SUDO" | adb -s 2707241677 shell "read -r PW; printf '%s\n' \"\$PW\" | sudo -S -p '' sh /home/arduino/eel-trials/scratch-78/ocd.sh /home/arduino/eel-trials/scratch-78/$1.tcl 2>&1 | grep -E '^(DEMCR|DWT|PCSR|RCC|Error)' | uniq -c"
