main.py with the conversion timeout's register fields (issue #141, PR #145) on the Feather RP2040, the INA228 at
no load, meant as an overnight run: 2026-12-04 from about 04:36 UTC by the bench host's clock (the trace carries the
host's monotonic clock only). The account is in docs/VALIDATION.md.

The same bench as targets/uno-q/trials/feather-pull-downs-137-2026-12-03T2100Z/: the Feather (USB serial
47543634370b5e1c) under MicroPython v1.29.0, the INA228 at 0x40 with nothing on its shunt or VBUS input. The UNO Q
and the BugHopper were on the bench host's USB; the trace holds no input event. main.py from branch
fix/141-conversion-timeout-diag at 832adac, identical to mainline's at 59448bc (SHA-256 f2bfcd39..., read back on
the board with mpremote 1.29.0 on 2026-12-04 after the run). Capture through host/capture.py, opened first and the
script restarted through it (the REPL's lines head the trace as parse_error records), MARK s at 3.76 s and no
MARK e.

The bench host slept (issue #146). It was a MacBook on battery, and capture.py holds no sleep assertion. pmset -g
log shows idle sleep at 20:43:57 local, 7.9 min in, then only maintenance wakes (20:48, 21:40, 22:00, 22:43,
00:44, 02:11, 04:11). While the host did not read, the recorder's print() stalled its loop, which then counted the
slots it lost as missed. The board's clock ran 7.60 h; the host's monotonic clock, stopped while macOS sleeps,
about 553 s. The trace ends at 04:12 local with no capture_end record; why the capture ended is not known.

  sensor.ndjson   the capture. Before the sleep, 473 s: 47327 slots, 47316 samples, 11 acq_error `conversion
                  timeout` with the #141 fields, no slot missed. After it, 7004 samples across the host's wakes,
                  no acq_error, and 2655123 slots missed by the last sample.
