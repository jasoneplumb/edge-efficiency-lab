A bench session, 2026-11-20 23:37 to 2026-11-21 02:17 UTC by the bench host's clock (issue #97). Issues #72, #81,
#83, #95 and #27; the account is in docs/VALIDATION.md.

Unit 2707241677, image 20251127-441, USB power, no power sensor, no Pico 2, nothing on the headers but a BugHopper
on JCTL (USB serial DP040T7C). firmware/uno_q_wake_bridge built Wait for Linux on the STM32, no upload during the
session. The board's copies of targets/uno-q/target/*.py were compared with mainline by SHA-256 before the first
run and were equal; that comparison was read from a terminal and no file here holds it. host/cycle.py ran over
SSH (--control ssh) from the bench host, with pyusb 1.3.1 and pyserial 3.5 in a virtual environment and Homebrew's
libusb. The cycle.py that ran predates PR #96 (merged 2026-11-20 23:45 UTC): its summaries carry the old `ac_003`
sentence, which said the question was open. The board had been up since boot 6a43e277-... (about 4 h 9 min at
the first trial's start, uptime 14938.81 s) and was rebooted twice for the last two runs.

What is here. Paths on the bench host are shortened to $R (the full directory, on the bench host at
~/edge-efficiency-lab-trials/2707241677/bench-2026-11-20T2337Z/) in each summary.json; nothing else is changed.
Each cycle.py run's directory keeps its summary.json, cycles.ndjson and, per trial, trial.ndjson and suspend.json.
Left on the bench host: each run's *.stdout.json (the same JSON as its summary.json, compared as parsed JSON), the
*.stderr.txt files (empty, or the one line "unoq-ssh: using the remembered address 10.0.0.211 ..."), and the empty
suspend.err files. No file copied here held a network name, a hardware address or a key fingerprint.

In order:

  status-0-before-bitmode.json, release-1.json, status-2-after-release.json
                        bughopper.py status, release, status, before any bit mode had been set since the adapter
                        enumerated. The board was running (#95).
  concmd-uname.stdout.json
                        host/concmd.py asked to run `uname -a` on the console; refused before any port was opened
                        (#83).
  arm-without-suspend.ndjson
                        eel_state, eel_arm 20000, and eel_state 26 s later, with Linux awake and no suspend, with
                        /sys/power/suspend_stats/success and fail beside each read (#72 item 2a). eel_state's result
                        is [layout, variant, millis, loop passes, wake pulses started, arm state]; t_mono is the
                        board's monotonic clock in seconds.
  cycle-81-provoked/    cycle.py, one trial, with --trial-py naming a file not on the board (#81).
  batchA-mcuwake-x10/   cycle.py, 10 trials, -- --probe rpc --arm-ms 20000 --uart-wakeup enabled, --alarm-s 60 (#72
                        item 3).
                        Then 1800 s with no command to the board (run.log).
  batchB-mcuwake-x10/   The same 10 again.
  control-uart-enabled-unarmed-120/
                        cycle.py, one trial, --alarm-s 120, -- --probe rpc --uart-wakeup enabled --expect-no-wake
                        (#72 item 2b).
  voldown-hosttimed-x3/ cycle.py --vol-down-at-s 20 (200 ms pulses), 3 trials, --alarm-s 60, no trial options (#83).
  hour-default-tolerance/
                        cycle.py, one trial, --alarm-s 3600, -- --probe rpc, no clock tolerance option (#72 item 1).
  hour-children-sampler.log
                        A loop on the bench host that printed the time and cycle.py's child processes about every
                        20 s during the hour run. Its gaps are the host asleep.
  run.log               The start and end of each of the five runs above from batchA on, by the bench host's clock.
  usb-aborted-suspend-1/, usb-aborted-suspend-2/ and their .dmesg.txt
                        Each on a fresh boot (the board rebooted first, so that USB read `configured`): cycle.py, one
                        trial, --alarm-s 30, a host-timed 500 ms VOL_DOWN pulse at 1.0 s and 0.6 s after the start
                        command, meant to land before the suspend completed (#72 item 6, #27). Each .dmesg.txt holds
                        lines of the board's `dmesg` selected by a filter that is not recorded (the boot's lines are
                        not all there), then the three suspend_stats files, read after the trial.
  host-sleep.txt        The bench host's own sleep and wake lines from `pmset -g log` for the session.
  host-file-times.txt   The modification times of the session's files on the bench host.

Read from a terminal and not in any file here: the SHA-256 comparison above; that /sys/power/pm_test does not
exist on this kernel; and the board's state after the session (rebooted, left on USB with the controller reading
`configured`, filesystems read-write, ttyHS1's wakeup `disabled`, the Bridge sketch answering eel_state 53 s after
the boot with no upload).
