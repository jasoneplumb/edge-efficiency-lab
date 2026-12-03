How fast the Feather RP2040 can sample as the INA228's conversion times are shortened, 2026-12-03 about 20:44 to
20:52 UTC by the bench host's clock (the traces carry the host's monotonic clock only). Issue #8; the account is in
docs/VALIDATION.md.

The same bench as targets/uno-q/trials/feather-raw-samples-8-2026-12-03T1731Z/: the Feather (USB serial
47543634370b5e1c) under MicroPython v1.29.0, the INA228 at 0x40 with nothing on its shunt or VBUS input, nothing on
D4 to D10, the UNO Q not connected. Each capture through host/capture.py, opened first and the script restarted
through it with Ctrl-C and Ctrl-D (the REPL's two lines head each trace as parse_error records), 20 s between
MARK s and MARK e.

  main-ctN.py           mainline's main.py at c698227 with, at most, three lines changed: PERIOD_US 1000 (so that the
                        loop runs as fast as it can and the achieved period is its own), the three inputs with
                        Pin.PULL_DOWN, and ADC_CONFIG's VBUSCT and VSHCT both set to code N (no averaging, as
                        before). Code 5 is main.py's own, so main-ct5.py differs in two lines.
  ctN.ndjson            the capture of main-ctN.py, N = 5, 4, 3, 2, 1, 0.
  sweep.py, sweep.ndjson
                        the summary of each capture, as run, and its output: samples, rate, period, trigger to
                        conversion end, conversion end to the next trigger, the shunt code's spread.

Afterwards mainline's main.py (SHA-256 7df482e7...) was copied back to the board.
