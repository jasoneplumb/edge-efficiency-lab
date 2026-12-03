host/concmd.py's first run on the board, 2026-12-03 04:55 to 04:58 UTC by the bench host's clock (issue #83, the
first item). The account is in docs/VALIDATION.md.

Unit 2707241677, image 20251127-441, USB power (adb up), no power sensor, nothing on the headers but a BugHopper on
JCTL (USB serial DP040T7C), plugged into the bench host's USB just before the first run. Host tools from mainline
at ce79341, run under the pinned venv `bench.py venv` builds (pyserial 3.5, pyusb 1.3.1). The login password was
the one D63 set, loaded from the bench host's Keychain into an environment variable; a search of every file here
for it found none.

In order:

  uname.ndjson, uname.stdout.json
                        concmd.py 'uname -a': timed_out, phase prompt. One carriage return sent; one byte came back,
                        withheld as a partial line.
  console-probe.ndjson  console.py, 8 s, a carriage return at 1 s and 4 s: one byte 0xF8 about 0.5 s after each.
                        Over adb, `stty -F /dev/ttyMSM0 speed` then read 57600; the getty runs
                        `agetty --keep-baud 115200,57600,38400,9600` (#130).
  uname-2.ndjson, uname-2.stdout.json
                        concmd.py again after `systemctl restart serial-getty@ttyMSM0.service` as root:
                        timed_out, phase prompt, as before.
  console-probe-2.ndjson
                        console.py, carriage returns at 1 s and 3 s: 0xF8 after each. The tty read 57600: --keep-baud
                        had kept it across the restart.
  console-restart-listen.ndjson
                        console.py with nothing sent, the getty restarted 2 s in: 318 bytes that do not decode,
                        its banner and prompt at 57600 read at 115200.
  console-probe-3.ndjson
                        after `stty -F /dev/ttyMSM0 115200` and a restart of the getty, as root: a carriage return
                        brought `uno-q login: `.
  uname-3.ndjson, uname-3.stdout.json
                        concmd.py: logged in, and the shell prompt was followed on its line by kernel messages
                        (hdmi-audio-codec, q6asm-dai), so the prompt was never a whole line; timed_out, phase login;
                        the tool typed `exit` and the login prompt came back (logged_out true) (#131).
  uname-4.ndjson, uname-4.stdout.json
                        concmd.py with the console log level lowered as root for the run (`dmesg -n 1`;
                        /proc/sys/kernel/printk read 7 4 1 7 before, 1 4 1 7 during, 7 4 1 7 after it was set back):
                        completed, exit status 0, output
                        "Linux uno-q 6.16.7-g0dd6551ae96b #1 SMP PREEMPT Tue Sep 23 12:46:06 UTC 2025 aarch64 GNU/Linux",
                        logged in and logged out by the tool, exit status 0.

The concmd.py traces are as the tool created them, readable by their owner alone. Nothing here was edited.
