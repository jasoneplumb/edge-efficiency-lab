# SPEC: Edge Efficiency Lab (draft)
Draft of 2026-11-15, derived from the UNO Q Power Lab archive, revision 0.1 (2026-11-14). The archive is imported verbatim under `targets/uno-q/` (issue #1). It describes its own code as a first-pass implementation, and nothing has been verified on hardware. Requirements describe what the lab must do; `docs/VALIDATION.md` records what has been shown.

## Objective
Measure the whole-board DC input energy of an edge device, and establish with an instrument independent of that device whether its low-power states are entered, held and left correctly. First target: the Arduino UNO Q (Qualcomm QRB2210 running Linux, STM32U585 microcontroller). First question: does the STM32 keep executing while the QRB2210 is suspended, and can it wake Linux through a GPIO?

## Functional requirements
REQ-001 Measure the device's input voltage and current on the high side of its supply, with a recorder that takes neither power nor clock from the device.
REQ-002 Stamp every sample, observed GPIO edge and operator mark with one clock, the recorder's.
REQ-003 Emit the record stream as NDJSON, one record per line, of the types listed under Contracts.
REQ-004 Give each sample a sequence number, the raw register codes, a saturation flag, and cumulative counts of missed samples and acquisition errors.
REQ-005 The host recorder writes every record it receives, adds a host monotonic timestamp, turns an unparseable line into a `parse_error` record, and refuses to overwrite an existing trace.
REQ-016 The host recorder ends every capture with one `capture_end` record that names the reason, as the last line of the trace and on stdout. When the recorder's serial port fails, or the host recorder fails internally, it ends at once without waiting for operator input and exits non-zero. A trace with no `capture_end` record is truncated.
REQ-020 When the operator ends a capture, the host recorder goes on reading the port until a read that began after the ending returns nothing, or for one second, whichever comes first, and only then writes `capture_end`. A capture that ends because the recorder was lost or the host recorder failed is not drained: no further read is made.
REQ-021 On every ending, the bytes the host recorder has received after the last newline are written as one `parse_error` record marked `cut` before `capture_end`, and are not dropped; this delays no ending (REQ-016). Whitespace alone is not a record.
REQ-006 The analyzer integrates energy over a window bounded by two named marks. Each mark must occur exactly once in the trace; otherwise the analysis is refused.
REQ-007 The analyzer integrates only between consecutive valid samples, by the trapezoidal rule, and reports the energy it covered. It never estimates energy across missing samples.
REQ-008 A window's energy is valid only if at least 98% of its duration is covered, no sequence gap falls inside it, no sample in it is saturated, no error record lies in it, and the capture's ending does not cost it (REQ-018). A record with `t_us` lies at that time. A `parse_error` has none: it lies somewhere between the timed records written before and after it in the trace, and counts against every window that span overlaps. The one exception is the line an operator's ending cut (REQ-018).
REQ-018 The analyzer reports how the capture ended: the `reason` of the trace's last record when that record is a `capture_end`, and null when it is not, which is a truncated trace (REQ-016). An ending by the operator (`quit`, `stdin_closed` or `interrupted`) costs no window anything, and neither does the line it cut (REQ-020): a `parse_error` marked `cut` that is the record directly before an operator's `capture_end` is not counted as an error record, and the analyzer reports that the trace has one. A `parse_error` that is not so marked, or lies anywhere else, or precedes any other ending, counts by REQ-008. Any other ending, a truncated trace included, is a loss that lies after the last record with `t_us` in the trace, in file order, as a `parse_error` at the end of the file does (REQ-008). A window's energy is not valid if the window ends at that record's time or later, and the analyzer reports that in a field of its own. A window that ends before it is judged by REQ-008 alone.
REQ-009 The analyzer reports, for the window: duration, coverage, sample count, mean and median power, minimum voltage, maximum sampled current, heartbeat edge count and longest gap, boot-marker rising edges, wake rising edges, the time from a single wake edge to the window's end, and how the capture ended (REQ-018).
REQ-010 The wake pulse can be driven by the recorder or by the device's own microcontroller, selected in hardware. The two outputs are never connected to each other.
REQ-011 The microcontroller firmware provides a periodic heartbeat, a marker that is high only for the first second after start, and a one-shot wake pulse a fixed delay after it is armed. It depends on nothing running on the Linux side.
REQ-012 The target script enters the requested suspend state only if the running image offers it, and otherwise stops with an error (REQ-022). It never substitutes another state.
REQ-013 The target script reports, before and after the suspend: boot ID, boot-time and monotonic clocks, suspend statistics, and the selected state; and from them the suspended duration and whether the boot ID is unchanged.
REQ-014 Every recorded run names the board revision, RAM variant, image, kernel, boot firmware and Arduino core version it ran on.
REQ-015 The device under test is not modified: no PCB changes and no PMIC register writes.
REQ-017 A suspend trial on the target is run by a wrapper that writes each step and the target script's output to persistent storage as it happens, restores the sleep selection it found, and ends with one JSON verdict naming each check: the wrapper itself completed, the sleep selection found is the one selected at the end, the script exited zero, an after-record exists, the boot ID is unchanged, the suspended time is positive, the success counter rose by one, and the failure counter did not rise. The verdict covers the Linux side only and makes no claim about power, the wake pin or the microcontroller.
REQ-019 Before a device under test is first changed, its Linux-side configuration is written to one JSON file by a script that writes nothing to the device and refuses to overwrite a file: the unit's identity, the image, kernel and kernel command line, the offered sleep states and the selected one, every `power/wakeup` attribute, the suspend statistics and the live device tree. Whatever the script could not read is named in the file and in its result, and such a snapshot is reported as incomplete. A restore from that file puts back the sleep selection and the wakeup attributes and reports for each what was recorded, found, written and read afterwards; a setting counts as restored only when it reads back as recorded. A restore is refused, with nothing written, on a unit or a boot image other than the snapshot's. Neither covers the microcontroller, the stored image or user data.
REQ-022 When the analyzer, the host recorder or the target script will not do what was asked, it says so with one JSON object on stdout whose `error` field names the rule, and exits with status 2. A refusal is not a traceback and not prose. A refused analysis reports no window, a refused capture writes no trace and no `capture_end`, and a refused suspend is not asked of the kernel. A suspend the kernel itself refuses is reported in the same form with exit status 1. A wrong command line is the argument parser's: usage on stderr, nothing on stdout.

## Contracts
Records: `start` (configuration and input levels), `sample`, `event` (name, level), `mark` (name), `acq_error`, `command_error`, and the host's `parse_error` and `capture_end`. All but the host's two carry `t_us`, microseconds on the recorder's clock.
`capture_end`: `reason` is `quit`, `stdin_closed` or `interrupted` (the operator ended the capture; exit status 0), or `recorder_lost` (a serial read or write failed) or `internal_error` (anything else; both exit status 1). `detail` is the exception's type and message for the last two and null otherwise.
`parse_error`: `raw` is the line as received. `cut` is true, and present, only on the record written for bytes that had no newline when the capture ended (REQ-021). What it costs a window depends on the ending (REQ-018).
Commands, one per line: `MARK <label>`; `ARM_PICO <ms>` with 1000 to 120000 ms, which schedules one wake pulse from the recorder; `ARM_MCU`, which arms the microcontroller's own timer. An arm command is refused while another is pending.
Sample values: volts, amperes and watts, where current is (shunt voltage minus offset) divided by shunt resistance, times gain, and power is the load-side voltage times that current. Offset and gain come from calibration and are reported in the `start` record.
Target script: one JSON object before and one after the suspend, on stdout, each with `phase`; or a refusal.
Refusals (REQ-022): one JSON object with `error` and what broke the rule. No verdict and no record has an `error` field.
Analyzer, exit status 0 with a verdict, whether or not `valid_energy`, and 2 with a refusal: `mark-missing` and `mark-repeated` (`mark`, `count`; REQ-006), `window-not-positive` (`start_us`, `end_us`), `too-few-samples` (`samples`, fewer than two in the window), `trace-unreadable` (`detail`), `trace-malformed` (`line`, `detail`: a line that is not a JSON object, a line cut short included) and `internal-error` (`detail`: anything else, such as a record without a field the analysis reads).
Host recorder, exit status 2, before any record is read: `port-unavailable` (`port`, `detail`), `trace-exists` and `trace-unwritable` (`out`, `detail`).
Target script, exit status 2, before any record: `not-root`, `mode-not-offered` (`mem_sleep` and `state` as read) and `mode-not-selected` (`mem_sleep` as read back), each with `mode`. After the before-record, exit status 1 and no after-record: `suspend-failed` (`mode`, `detail`), the kernel refusing the write that asks for the suspend.
Snapshot script (`target/snapshot.py`): one JSON object on stdout per run, with `ok`, `refused` and `detail`. Exit status 0 when `ok`; 1 when a snapshot is incomplete (`missing` names what) or a setting does not match; 2 when refused, which means nothing was written. `refused` is `exists` or `unit-unreadable` for a snapshot, and `snapshot-unreadable`, `unit-unreadable`, `unit-differs`, `boot-image-differs` or `not-root` for a restore. The unit is the SoC serial number and the device-tree serial number; the boot image is `/etc/os-release` and `/proc/version`.
Electrical: the UNO Q's JCTL signals are 1.8 V logic and may only be pulled low by an open drain; nothing external drives them high. Observed 3.3 V signals reach the recorder through series resistors.

## Invariants
The recorder is separate from the device under test in power, clock and timing.
A measured value and a candidate value are never presented alike. A datasheet value, an upstream device tree and a default constant are candidates until this bench has measured them.
No measurement is fabricated, and no missing interval is filled in.
A suspend that returns immediately is a failed trial, not a sleep baseline.
The analyzer's verdict is machine-readable JSON, not prose.

## Acceptance criteria
AC-001 The synthetic analysis tests pass in CI with no board attached.
AC-002 For a constant reference load, integrated energy agrees with reference voltage × current × duration within the uncertainty set at calibration.
AC-003 External wake: the same boot ID, a positive suspended duration, exactly one wake pulse, no increase in the failed-suspend count, and a valid energy window.
AC-004 Microcontroller wake: AC-003, plus heartbeat edges throughout the suspended interval and no boot-marker edge.
AC-005 Endurance: the result of 100 consecutive cycles per configuration is reported with its failures. The archive's proposed first goal is under 150 mW suspended board power and 100 of 100 correct resumes; it is a target to measure against, not a vendor figure and not yet a requirement.

## Out of scope
Per-rail power inside the device, sub-millisecond transients and true peak current, unattended cycling, and production reliability claims.

## Open decisions
- Whether `deep` stays in scope. The first target's image offers it and cannot enter it (#28); until that changes, trials on it run in s2idle only, reported as s2idle (REQ-012).
- The control path for trials. adb over USB does not survive a suspend on the first target (#27); the wrapper reboots to recover it, which costs a reboot per trial.
- Whether the energy integral uses each sample's emit time or its conversion start time (#8).
- The accuracy the lab claims, set by calibration (#7).
- Whether the recorder stays MicroPython with polling or moves to C with a hardware timer.
