# Implementation plan

State as of 2026-11-15 (archive imported, no release). The work is ordered so that nothing is wired before its cited facts are checked, and no energy number is reported before the recorder that produced it has been characterized.

## Done

- **Repository.** Created from the benchseed template, re-identified, with CI and the label-triggered review workflow.
- **Specification.** `SPEC.md` drafted from the UNO Q Power Lab archive, revision 0.1.
- **First reading of the archive.** Its three synthetic tests pass and its Python files parse (`docs/VALIDATION.md`). Two defects and the test gaps are filed as #3, #4 and #5.
- **Import (#1).** The archive is in `targets/uno-q/`, byte for byte, with its README renamed to `PROCEDURE.md`. Its three synthetic tests run in the `ci` job. Nothing in it is fixed yet.
- **Inherited bench (#2).** `app/`, `bridge/` and `boards/` are removed; `tools/` is kept as bench practice and its host tests still run in the `ci` job (D26). The license stays Apache-2.0.
- **Cited facts (#6).** Each source the procedure cites was fetched and read on 2026-11-15, and the wiring CSV was compared with the SVG and the procedure row by row (`docs/VALIDATION.md`). The INA228 register facts, the pin map, the JCTL voltage limits, the upstream device tree and the tooling names are as the procedure says. Three things are not settled by reading. The two schematic sets in Arduino's PDF put the 5 V header pin on different nets, and the wake line has a drawn link to the PMIC reset input (both #18). The physical JCTL pin for VOL_DOWN is still a candidate, schematic pin 3; identifying it on the board is the operator's DMM step, gated in #7 and not covered by #18. The CSV lacks a row for the bus-sense connection (#19).
- **Tests for the rules that refuse (#5).** Every rule that makes the analyzer withhold `valid_energy`, the marker lookup, the recorder's `parse_error` and overwrite refusal, and the target script's state selection and suspended-time arithmetic each have a test that was shown to fail when the rule is broken (`docs/VALIDATION.md`). All of it runs on synthetic records and fakes, in the `ci` job. The refusals themselves were tracebacks then; see #24 below.
- **Parse errors (#3).** The analyzer places a `parse_error` between the timed records written before and after it and counts it only in windows that span overlaps. One corrupt line no longer invalidates every window in a trace. Synthetic tests only (`docs/VALIDATION.md`).
- **Lost recorder (#4).** The host recorder ends the capture at once, with exit status 1, when its serial port fails or either of its threads dies, and ends every trace with a `capture_end` record naming the reason (D27). Tested against a fake serial module in CI and pyserial on a pseudo-terminal by hand; it has not met a Pico (`docs/VALIDATION.md`).
- **Capture ending (#22).** The analyzer's verdict states how the capture ended, and a window that reaches the last timed record of a capture that was lost or cut short is not valid; one that ends before it is judged as before (REQ-018, D29). Synthetic records, and the `capture_end` records `host/capture.py` writes against the fake serial module (`docs/VALIDATION.md`).
- **Snapshot and restore script (#15, the tooling half).** `targets/uno-q/target/snapshot.py` writes the Linux-side configuration as one JSON file and restores the `mem_sleep` selection and the wakeup attributes from it (`SPEC.md` REQ-019, D30). Tested against a fake `/sys` in the `ci` job, and run once on the board on 2026-11-16: a snapshot with nothing missing, and a restore of two deliberately changed settings (`docs/VALIDATION.md`). Its refusals have run against the fake only.
- **Undrained port (#23).** When the operator ends a capture, the host recorder reads on until the port is quiet for one read, or for one second, and writes a last line that has no newline as a `parse_error` (D31). A lost recorder is still not drained. Tested against fakes in CI and pyserial on a pseudo-terminal by hand; the one-second bound is a candidate, and none of it has met a Pico (`docs/VALIDATION.md`).
- **Cut line (#39).** The recorder marks the `parse_error` it writes for a line an operator's ending cut, and the analyzer does not count that record against any window and reports that the trace has one (REQ-018, D32). A window that ends on the trace's last timed record was refused for it. A `parse_error` that is not marked still counts. Synthetic records and the fake serial module only (`docs/VALIDATION.md`).
- **Lost recorder's cut line (#36).** When the port or the host recorder fails, the bytes received after the last newline are written as a `parse_error` before `capture_end`, as an operator's ending already wrote them, and nothing more is read to get them (REQ-021, D33). Tested against fakes in CI and pyserial on a pseudo-terminal by hand; no Pico has been unplugged (`docs/VALIDATION.md`).
- **Structured refusals (#24).** The analyzer, the host recorder and the target script refuse with one JSON object naming the rule, on stdout, with exit status 2, and none of the refusals is a traceback (REQ-022, D34). The analyzer also refuses a trace it cannot read and a line that is not a JSON object, a cut last line included. A suspend the kernel refuses is reported in the same form. Fakes and synthetic records in CI, and pyserial on a pseudo-terminal by hand; `suspend.py` as changed has not run on the board (`docs/VALIDATION.md`).
- **Deeply nested line (#42).** On Python 3.9 and 3.11 a line nested too deeply for `json.loads` raised `RecursionError` and ended the capture `internal_error`; it is now a `parse_error` on every version (REQ-005, D35, `docs/VALIDATION.md`).
- **Trials with no power sensor, the code half (#31).** The recorder has a no-sensor mode chosen by a constant, in which it emits no `sample` and says so in `start`; a sensor that does not answer in the normal mode is still an error. The analyzer reports a window with no samples for continuity and wake alone, with no energy figure, and every verdict says whether its record of edges is whole (REQ-023, REQ-024, AC-006, D36). The recorder's source is tested under CPython against stand-ins, not under MicroPython and not on a Pico 2; the analyzer on synthetic records (`docs/VALIDATION.md`). The bench half of #31 is open: no Pico 2 or parts are on the bench.
- **Host orchestrator for trial cycles (#14, one part).** `targets/uno-q/host/cycle.py` runs a bounded number of trials through `target/trial.py` over adb, stops at the first that does not pass or does not finish inside its time limit, and ends with one JSON summary (REQ-025, D37). Tested against a fake command runner and a fake clock in the `ci` job; **it has not run against the board or a real adb** (`docs/VALIDATION.md`). It cannot recover a board that does not return.

## Next

In order. Each phase ends with a dated entry in `docs/VALIDATION.md`.

1. **Phase 1: host-side correctness.** No hardware. Each change is a diff against the import. Nothing is open in it.
2. **Phase 2: bring-up.** Each step is measured before the next depends on it.
   - With a DMM, before anything is connected: identify the physical JCTL pin for VOL_DOWN in mating orientation (a gate in #7).
   - With a DMM on the unpowered board: which net the 5 V header pin is on, and that VOL_DOWN is not tied to the PMIC reset input (#18).
   - Add the bus-sense row to the wiring list (#19).
   - Build the fixture and calibrate the INA228 (#7).
   - Bring up the Pico 2 recorder and measure its timing (#8).
   - Finish the backup (#15), before any further change to the board: the snapshot with `target/snapshot.py` and one restore of the runtime settings are done (2026-11-16). Still open: show that the saved STM32 flash image can be written back; confirm the procedure for reflashing the stock Linux image for this board revision.
   - Bring up the STM32 wake sketch (#9): compiled for `arduino:zephyr:unoq:wait_linux_boot=no` and uploaded (2026-11-16); its outputs have not been observed (no recorder or DMM attached), see docs/VALIDATION.md.
   - Survey the Linux image: sleep states and the wake key (#10).
     Measured 2026-11-16 without the fixture: s2idle resumes on an RTC alarm, deep cannot be entered on this image (#28), and the USB port is lost on every attempt (#27). Trials run through `target/trial.py` (#29). The `evtest` pulse check is still open.
   - No INA228 is on the bench: the sensor-dependent work is collected in #30, and wake and continuity trials without it are #31. The recorder's no-sensor mode and the analyzer's continuity verdict are written (above). Still open in #31, and waiting on a Pico 2, two NMOS, the selector and resistors: the low-current half of the wiring, the VOL_DOWN checks before Q1 touches JCTL (#18, #7), the sketch bring-up (#9), the `evtest` key check (#10), and Phase 1 and Phase 2 judged on their non-energy conditions (AC-006). The recorder's first run on a Pico 2 is part of that, in either mode.
3. **Phase 3: measurement.**
   - Idle baseline and external wake (#11).
   - Microcontroller wake and STM32 continuity (#12).
   - Endurance runs and negative controls (#13).
4. **Phase 4, deferred: unattended cycling**, once a recovery path has been proven by hand (#14). Written so far: the host orchestrator, with its cycle bound, per-trial time limit and stop at the first failure (above). Still open in #14: its first run on the board, with an operator present; a recovery control the host can actuate, proven on a deliberately hung board; the health assertions after each resume beyond `trial.py`'s Linux-side checks (heartbeat, Wi-Fi, Arduino Bridge); and a control path that needs no password.

## Open decisions

Listed in `SPEC.md`. Where the first experiment sits is settled: `targets/uno-q/`, one directory per device under test (D25). What the inherited ESP32 bench is for is settled too: it is removed, and `tools/` is kept as bench practice (D26).
