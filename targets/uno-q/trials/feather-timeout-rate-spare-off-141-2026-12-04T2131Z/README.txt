The first of two long runs for the conversion timeout rate (issue #141, recorded under #156): 2026-12-04, 13:31:29 to
14:26:23 local (21:31 to 22:26 UTC), by the creation and last-write times of the trace on the bench host. The
account is in docs/VALIDATION.md.

The Feather RP2040 under MicroPython v1.29.0, the INA228 at 0x40 with no load, through host/capture.py. By the
directory's name the spare INA228 module was off the bus; the trace does not record it. main.py was not read back
from the board for this run; its acq_error records carry the fields of #145. capture_end has the sleep_assertion
field of #149 (held), and the host's power log has no Sleep or Wake line within the run.

MARK s at 3.76 s, MARK e at 3288.08 s, ended by the operator's quit.

The full trace is not committed. It stays on the bench host: sensor.ndjson, 64785338 bytes, SHA-256
71d933897f1e16d88d0ed1ccf7c526864efcce35f11aa785b5e4cc63b99eda59.

  excerpt.ndjson   verbatim lines of the trace: every record that is not a sample, the first 8 and last 20 records,
                   and two samples either side of every acq_error. Not a trace to analyze.
  counts.json      counts, periods, the timeouts' fields and rate, over the whole trace (reduce.py)
  stalls.json      the spacing of the slow slots over the whole trace (stalls.py)
  continuity.json  host/analyze.py's verdict without its energy, power, voltage and current fields (continuity.py)
  pmset.txt        the line of the host's `pmset -g log` for this capture's caffeinate, selected by its PID
  reduce.py, stalls.py, continuity.py
                   what made the files above, for this run and the one in
                   ../feather-timeout-rate-spare-on-141-2026-12-04T2227Z/:
                     python3 reduce.py TRACE OUTDIR
                     python3 stalls.py TRACE > stalls.json
                     python3 continuity.py ../../host/analyze.py TRACE > continuity.json

These are timing and error records of the recorder at no load. They are not a power figure.
