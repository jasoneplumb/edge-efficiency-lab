The second of two long runs for the conversion timeout rate (issue #141, recorded under #156): 2026-12-04 from
14:27:05 local (22:27 UTC), by the creation time of the trace on the bench host. The account is in
docs/VALIDATION.md, and the bench is that of ../feather-timeout-rate-spare-off-141-2026-12-04T2131Z/, whose
scripts made the files here. By the directory's name the spare INA228 module was on the bus; the trace does not
record it.

MARK s at 3.77 s and no MARK e. The last sample is at 15450.98 s of the board's clock, and the trace ends with
capture_end `recorder_lost` ("read failed: [Errno 6] Device not configured"), sleep_assertion held.

The bench host's battery ran out. pmset.txt: 'Low Power Sleep' at 18:44:22 local with Charge:0%, wake at 21:16:42
on the power adapter's attach. The trace's last write is 21:16:38. The idle-sleep assertion was held and does not
hold off this sleep. The trace has NO host_slept record.

The full trace is not committed. It stays on the bench host: sensor.ndjson, 307907318 bytes, SHA-256
6effd91d15b67a99a57dcf8da92cba61c6f188ce9ea6e77f610ee20ed5e6b268.

  excerpt.ndjson   verbatim lines of the trace: every record that is not a sample, the first 8 and last 20 records,
                   and two samples either side of every acq_error. Not a trace to analyze.
  counts.json      counts, periods, the timeouts' fields and rate, over the whole trace
  stalls.json      the spacing of the slow slots over the whole trace
  continuity.json  host/analyze.py's verdict without its energy, power, voltage and current fields. `marks` is
                   its refusal (no mark e); `s_to_last_sample` ends the window at the last sample instead.
  pmset.txt        lines of the host's `pmset -g log`: this capture's caffeinate, selected by its PID, and the
                   Sleep and Wake lines from the start of the run to its end

These are timing and error records of the recorder at no load. They are not a power figure.
