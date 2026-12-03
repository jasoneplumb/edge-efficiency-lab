The recorder after D66 (raw codes, values computed by the host) on the Feather RP2040, 2026-12-03 about 17:31 to
17:40 UTC by the bench host's clock (the traces carry the host's monotonic clock only). Issue #8; the account is in
docs/VALIDATION.md.

The same bench as targets/uno-q/trials/feather-recorder-31-8-2026-12-03T1635Z/: the Feather (USB serial
47543634370b5e1c) under MicroPython v1.29.0, both INA228 modules on its STEMMA QT connector, the one at 0x40 with
nothing on its shunt or VBUS input; nothing on D4 to D10; the UNO Q not connected. main.py from branch
feature/8-raw-samples at its first commit (SHA-256 7df482e7..., read back on the board), copied with mpremote 1.29.0;
captures through host/capture.py, each opened first and the script restarted through it with Ctrl-C and Ctrl-D, so
the REPL's two lines head each trace as parse_error records.

  fmt-cost.py, fmt-cost.txt
                        on the board: 300 json.dumps of a sample-shaped record with v, i and p, the same record
                        formatted by hand, and the hand-formatted one printed; whether both parse to the same record
                        (with saturated false and true). Run with `mpremote run`; the SUMMARY line is kept.
  fmt-cost2.py, fmt-cost2.txt
                        on the board: an integer-only record by hand and by json.dumps, printed; one float's repr,
                        one integer's str, and the float arithmetic of a sample.
  sensor.ndjson         the new main.py, inputs floating, 60 s between MARK raw_start and MARK raw_end. Two
                        acq_error records, `conversion timeout`. The capture's ending cut one sample line.
  main-pulldown.py      the new main.py with one line changed: the three inputs with Pin.PULL_DOWN (diff: one line).
  sensor-pulldown.ndjson
                        its capture, 60 s between the same marks.
  timing.py             the summary of a trace's timing: the earlier trial's script with its bus-voltage line reading
                        raw_b, since samples carry no v (diff: one line). timing-sensor.json and
                        timing-sensor-pulldown.json are its output.
  analyze-sensor-pulldown.json
                        host/analyze.py from the same branch on sensor-pulldown.ndjson, --start raw_start --end
                        raw_end: values computed from the codes. No load was on the sensor; the energy it reports is
                        an integral of noise around zero, not a measurement.

Afterwards the branch's main.py (SHA-256 7df482e7...) was copied back to the board.
