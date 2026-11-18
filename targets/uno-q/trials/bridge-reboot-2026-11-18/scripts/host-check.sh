#!/bin/sh
# check [ADDR]: run scripts/check.sh on the board over adb, with $UNOQ_SUDO on its stdin
printf '%s\n' "$UNOQ_SUDO" | adb -s 2707241677 shell "sh /home/arduino/eel-trials/scratch-78/check.sh $*"
