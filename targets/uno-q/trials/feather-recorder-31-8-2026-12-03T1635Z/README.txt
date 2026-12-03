The recorder, firmware/pico2/main.py, run for the first time on a board: an Adafruit Feather RP2040 under
MicroPython v1.29.0, with no sensor and then with an INA228, 2026-12-03 about 16:35 to 16:40 UTC by the bench
host's clock (the traces carry the host's monotonic clock only). Issues #31 and #8; the account is in
docs/VALIDATION.md.

The Feather (USB serial 47543634370b5e1c, identity read under #125) with both INA228 modules on its STEMMA QT
connector, the sensor at 0x40 with nothing on its shunt or its VBUS input: no load, no supply. Nothing on D4 to D10:
the outputs drive nothing and the three inputs float (main.py expects external 100 kOhm pull-downs, not fitted).
The UNO Q was not connected. Files went to the board with mpremote 1.29.0; host/capture.py ran under the pinned venv
with the port found by USB serial number. Each capture was opened first and the script then restarted through it
with Ctrl-C and Ctrl-D (a soft reset keeps USB up), so that the start record is captured: the REPL's two lines
before it are the parse_error records at the head of each trace.

  main-nosensor.py      main.py with one line changed, SENSOR = False (diff: line 9 only).
  nosensor.ndjson       its capture, about 16 s: start, MARK nosensor_start, ARM_PICO 2000 (external_assert 1 and 0
                        2.007 s later, 200.6 ms apart), ARM_MCU, an unknown command and ARM_PICO 500 (each a
                        command_error), MARK nosensor_end, quit. 5690 input events from the floating pins.
  sensor.ndjson         main.py unchanged (SHA-256 on the board equal to mainline's), 60 s between MARK sensor_start
                        and MARK sensor_end.
  main-pulldown.py      main.py with one line changed: the three inputs with Pin.PULL_DOWN (diff: line 38 only).
  sensor-pulldown.ndjson
                        its capture, 60 s between MARK pulldown_start and MARK pulldown_end: no input events.
  timing.py             the summary of a trace's sample timing, as run; timing-sensor.json and
                        timing-sensor-pulldown.json are its output for the two sensor captures.
  emit-cost.py, emit-cost.txt
                        run on the Feather with `mpremote run`: 300 json.dumps of a sample-shaped record, 300 printed
                        to the host, and 300 calls of time.ticks_us; the SUMMARY line is kept.

Afterwards main.py (mainline's, SHA-256 640cdf95...) was copied back to the board.
