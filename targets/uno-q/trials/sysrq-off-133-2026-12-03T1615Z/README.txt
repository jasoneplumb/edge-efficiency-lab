Magic SysRq turned off on the board, 2026-12-03 16:15 to 16:17 UTC by the bench host's clock (issue #133, D65). The
account is in docs/VALIDATION.md.

Unit 2707241677, image 20251127-441, USB power, the BugHopper DP040T7C on JCTL, no sensor; the console already
under D64 (getty at 115200, kernel.printk 3 4 1 7). Commands on the board ran as root through
`bench.py sudo --via adb`, the password from the bench host's Keychain (D63).

  91-eel-sysrq-off.conf /etc/sysctl.d/91-eel-sysrq-off.conf, byte for byte: kernel.sysrq = 0. Its number puts it
                        after Debian's /usr/lib/sysctl.d/50-default.conf, which sets 0x01b6 (438). It names its undo.
  install.json          writing it, `sysctl -p` on it, then /proc/sys/kernel/sysrq 0, printk 3 4 1 7, the boot id
                        (7bdd5153...) and the file's SHA-256, equal to this copy's, at 16:15:15 UTC.
  boot-before.json      the boot id, 7bdd5153..., read over adb just before the break.
  breakkey.py, break-b.json
                        one 0.5 s break through the adapter, then `b` 1.0 s after the break began; the console sent
                        back only `b`, the getty's echo of it at the login prompt. No SysRq line.
  boot-after.json       26 s later over adb: the same boot id, 7bdd5153..., uptime 40117.51 s. The board did not
                        reboot.
  console-prompt-after.ndjson
                        after Ctrl-U at the prompt (the getty answered with a backspace, space, backspace: the `b`
                        erased; not in a trace), a carriage return brought `uno-q login: `.
  after-reboot.ndjson, after-reboot.stdout.json
                        after `systemctl reboot`, concmd.py logged in and read kernel.sysrq 0, printk 3 4 1 7 and
                        the new boot id bc5beb1c...; the command's exit status 1 is its last part,
                        `ps ... | grep vt220`, which found no getty because concmd.py's own login had replaced it.
  getty-after-reboot.txt
                        over adb after that login ended: the console getty back on `115200 - vt220`, the same boot
                        id.
  boots.json            journalctl --list-boots: 7bdd5153... ended 16:16:23 UTC, bc5beb1c... began 16:16:25.

A search of every file here for the login password found none.
