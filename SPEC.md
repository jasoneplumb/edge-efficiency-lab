# SPEC: Edge Efficiency Lab (draft)
Draft of 2026-11-15, derived from the UNO Q Power Lab archive, revision 0.1 (2026-11-14). Nothing here is implemented in this repository until the archive is imported (issue #1), and nothing has been verified on hardware. Requirements describe what the lab must do; `docs/VALIDATION.md` records what has been shown.

## Objective
Measure the whole-board DC input energy of an edge device, and establish with an instrument independent of that device whether its low-power states are entered, held and left correctly. First target: the Arduino UNO Q (Qualcomm QRB2210 running Linux, STM32U585 microcontroller). First question: does the STM32 keep executing while the QRB2210 is suspended, and can it wake Linux through a GPIO?

## Functional requirements
REQ-001 Measure the device's input voltage and current on the high side of its supply, with a recorder that takes neither power nor clock from the device.
REQ-002 Stamp every sample, observed GPIO edge and operator mark with one clock, the recorder's.
REQ-003 Emit the record stream as NDJSON, one record per line, of the types listed under Contracts.
REQ-004 Give each sample a sequence number, the raw register codes, a saturation flag, and cumulative counts of missed samples and acquisition errors.
REQ-005 The host recorder writes every record it receives, adds a host monotonic timestamp, turns an unparseable line into a `parse_error` record, and refuses to overwrite an existing trace.
REQ-006 The analyzer integrates energy over a window bounded by two named marks. Each mark must occur exactly once in the trace; otherwise the analysis is refused.
REQ-007 The analyzer integrates only between consecutive valid samples, by the trapezoidal rule, and reports the energy it covered. It never estimates energy across missing samples.
REQ-008 A window's energy is valid only if at least 98% of its duration is covered, no sequence gap falls inside it, no sample in it is saturated, and no error record lies in it.
REQ-009 The analyzer reports, for the window: duration, coverage, sample count, mean and median power, minimum voltage, maximum sampled current, heartbeat edge count and longest gap, boot-marker rising edges, wake rising edges, and the time from a single wake edge to the window's end.
REQ-010 The wake pulse can be driven by the recorder or by the device's own microcontroller, selected in hardware. The two outputs are never connected to each other.
REQ-011 The microcontroller firmware provides a periodic heartbeat, a marker that is high only for the first second after start, and a one-shot wake pulse a fixed delay after it is armed. It depends on nothing running on the Linux side.
REQ-012 The target script enters the requested suspend state only if the running image offers it, and otherwise stops with an error. It never substitutes another state.
REQ-013 The target script reports, before and after the suspend: boot ID, boot-time and monotonic clocks, suspend statistics, and the selected state; and from them the suspended duration and whether the boot ID is unchanged.
REQ-014 Every recorded run names the board revision, RAM variant, image, kernel, boot firmware and Arduino core version it ran on.
REQ-015 The device under test is not modified: no PCB changes and no PMIC register writes.

## Contracts
Records: `start` (configuration and input levels), `sample`, `event` (name, level), `mark` (name), `acq_error`, `command_error`, and the host's `parse_error`. All but `parse_error` carry `t_us`, microseconds on the recorder's clock.
Commands, one per line: `MARK <label>`; `ARM_PICO <ms>` with 1000 to 120000 ms, which schedules one wake pulse from the recorder; `ARM_MCU`, which arms the microcontroller's own timer. An arm command is refused while another is pending.
Sample values: volts, amperes and watts, where current is (shunt voltage minus offset) divided by shunt resistance, times gain, and power is the load-side voltage times that current. Offset and gain come from calibration and are reported in the `start` record.
Target script: one JSON object before and one after the suspend, on stdout.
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
- Where the first experiment sits in the tree, at the root or under a per-target directory (#1).
- What the ESP32 bench inherited from the template is for (#2).
- The license. `LICENSE` is Apache-2.0 and `NOTICE` names benchseed, both inherited and not yet decided for this repository.
- Whether the energy integral uses each sample's emit time or its conversion start time (#8).
- The accuracy the lab claims, set by calibration (#7).
- Whether the recorder stays MicroPython with polling or moves to C with a hardware timer.
