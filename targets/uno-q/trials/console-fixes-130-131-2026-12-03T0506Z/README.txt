Two recorded changes to the board's console, 2026-12-03 05:02 to 05:29 UTC (the changes and first checks to 05:08, the
break check repeated at 05:22, kernel.sysrq and the boot list read at 05:28:55) by the bench host's clock (issues #130
and #131), and the checks after them. The account is in docs/VALIDATION.md.

Unit 2707241677, image 20251127-441, USB power, the BugHopper DP040T7C on JCTL, no sensor. Host tools from
mainline at 002578f under the pinned venv. Every command on the board ran as root through
`bench.py sudo --via adb`, the password from the bench host's Keychain (D63).

The changes, installed as these two files (here byte for byte; SHA-256 compared on the board after writing):

  eel-115200.conf       /etc/systemd/system/serial-getty@ttyMSM0.service.d/eel-115200.conf (#130): the serial
                        getty's agetty line with `--keep-baud 115200,57600,38400,9600` replaced by `115200`.
  90-eel-console-quiet.conf
                        /etc/sysctl.d/90-eel-console-quiet.conf (#131): kernel.printk = 3 4 1 7 (was 7 4 1 7),
                        so kernel messages at err and below stay off the console. q6asm-dai logs its
                        `DEBUG: q6asm_dai_prepare` lines at err, hdmi-audio-codec's at info (dmesg -x).

Each file holds its own undo. A reflash removes both.

Checks, in order:

  breaks.json           sendbreak.py: three 0.5 s breaks through the adapter, then `stty -F /dev/ttyMSM0 speed`
                        read 115200 (that reading was not saved; the repeat below keeps one).
  console-after-breaks.ndjson
                        console.py, a carriage return at 1 s: the kernel's SysRq help line, because a break arms
                        Magic SysRq on this console (#133). No login prompt in this capture.
  console-prompt.ndjson console.py, a carriage return: `uno-q login: ` at 115200.
  uname.ndjson, uname.stdout.json
                        concmd.py 'uname -a; cat /proc/sys/kernel/printk', the log level as the board now sets it:
                        completed, exit status 0, printk 3 4 1 7, no kernel message line in the trace.
  uname-after-reboot.ndjson, uname-after-reboot.stdout.json
                        after `systemctl reboot` (boot 4b6905fd... ended 05:07:07 UTC and 7bdd5153... began 05:07:08, by the board's
                        journal in sysrq-and-boots.json): the getty ran
                        `agetty ... 115200 - vt220`, the tty read 115200, and concmd.py completed with exit status
                        0, printk 3 4 1 7 and the new boot id.
  breaks-2.json, speed-after-breaks-2.json, console-prompt-after-breaks-2.ndjson
                        05:22 UTC, the check repeated so that its reading is kept: three breaks; 7 s later
                        `stty -F /dev/ttyMSM0 speed` as root read 115200; then console.py, a carriage return at 1 s,
                        more than 5 s after the last break (past the SysRq window): `uno-q login: `.
  sysrq-and-boots.json  05:28:55 UTC, as root: /proc/sys/kernel/sysrq (438), the line of
                        /usr/lib/sysctl.d/50-default.conf that sets it, journalctl --list-boots (the last three) and
                        the current boot id.
  sendbreak.py          the script that sent the breaks, as run.

A search of every file here for the login password found none.
