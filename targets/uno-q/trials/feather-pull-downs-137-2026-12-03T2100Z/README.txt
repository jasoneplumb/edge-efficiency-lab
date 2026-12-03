main.py with its inputs pulled down by itself (D68, issue #137) on the Feather RP2040, nothing wired, 2026-12-03
about 21:00 to 21:02 UTC by the bench host's clock (the trace carries the host's monotonic clock only). The account
is in docs/VALIDATION.md.

The same bench as targets/uno-q/trials/feather-raw-samples-8-2026-12-03T1731Z/: the Feather (USB serial
47543634370b5e1c) under MicroPython v1.29.0, the INA228 at 0x40 with nothing on its shunt or VBUS input, nothing on
D4 to D10, the UNO Q not connected. main.py from branch feature/137-pull-downs (SHA-256 fb77dc4f..., read back on
the board), unmodified, copied with mpremote 1.29.0 and left on the board. Capture through host/capture.py, opened
first and the script restarted through it with Ctrl-C and Ctrl-D (the REPL's two lines head the trace as
parse_error records), 60 s between MARK s and MARK e.

  sensor.ndjson         the capture: no input event; one acq_error, `conversion timeout`, at 2.86 s (#141).
  timing.py             the earlier trial's script, unchanged; timing-sensor.json is its output.
