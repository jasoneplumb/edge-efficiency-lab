# Changelog

All notable changes to this project are recorded here.

## [Unreleased]

Inception, 2026-11-15. The repository is created from the benchseed template and re-identified as the Edge Efficiency Lab (created as `edge-power-lab` and renamed the same day). No release has been made, and nothing has been measured.

### Added
- `targets/uno-q/`: the UNO Q Power Lab archive, revision 0.1 (2026-11-14), imported verbatim, 10 files. The archive's `README.md` is `targets/uno-q/PROCEDURE.md`; nothing else is renamed and nothing is edited (#1)
- The analyzer's three synthetic tests run in the `ci` job
- `docs/VALIDATION.md`: the archive's cited facts checked against their sources, each quoted with its revision, hash and the date read, and the wiring CSV compared with the SVG and the procedure row by row. Nothing under `targets/uno-q/` is changed (#6)
- Issues #18 and #19, found by that check: two DMM checks to make before wiring, and a connection missing from the wiring list
- Tests for every rule that makes the analyzer refuse a window, for the marker lookup, for `capture.py`'s `parse_error` records and its refusal to overwrite a trace, and for `target/suspend.py` against a fake `/sys/power` and a fake clock: 78 tests in three new files under `targets/uno-q/tests/`, none needing a board or pyserial (#5)
- Issue #24, found while writing them: the analyzer's and the recorder's refusals are tracebacks, not structured verdicts
- `docs/DECISIONS.md` D25: one directory per device under test, under `targets/`
- `SPEC.md`: draft requirements, contracts, invariants and acceptance criteria, derived from the UNO Q Power Lab archive, revision 0.1
- `docs/IMPLEMENTATION_PLAN.md` and `docs/VALIDATION.md`
- `tools/smoke.py` refuses a missing board profile with a structured `profile-not-found`, and `make -C tools test` asserts it
- `docs/DECISIONS.md` D26: the inherited ESP32 bench is removed and `tools/` is kept as bench practice
- Issues #1 to #14: importing the archive, two defects and the test gaps found reading it, checking its cited facts, hardware bring-up, and the three measurement phases

- `targets/uno-q/target/trial.py`: one suspend trial recorded to disk, ending in one JSON verdict, with an optional reboot when the USB port is lost (`SPEC.md` REQ-017, `docs/DECISIONS.md` D28), and its tests
- `targets/uno-q/trials/`: the compact records of the first ten suspend trials on a UNO Q, 2026-11-16, run without the fixture. s2idle resumed on an RTC alarm 5 times of 5 with a record; deep was refused 4 times of 4 (#28); the USB device port was lost every time (#27). No power figure
- Issues #27 to #31: the lost USB port, deep suspend refused, the trial wrapper, the work that waits on the INA228, and wake trials without it
- `targets/uno-q/target/snapshot.py`: the UNO Q's Linux-side configuration written as one JSON file, and a restore of the `mem_sleep` selection and the `power/wakeup` attributes from it, refused on another unit or another boot image (`SPEC.md` REQ-019, `docs/DECISIONS.md` D30). 33 tests against a fake `/sys`. It has not run on a board; the bench steps of #15 are open

- `docs/VALIDATION.md`: `target/snapshot.py` run on the board: a snapshot with nothing missing, a dry-run that fails when two settings are changed, and a restore that puts them back (#15)
- `targets/uno-q/firmware/pico2/main.py`: a no-sensor mode, chosen by setting the constant `SENSOR` to false in the file. The recorder then leaves the I2C bus alone, says `"sensor": false` in its `start` record, and emits `event`, `mark` and command records and no `sample`. With `SENSOR` true, as committed, a sensor that does not answer still stops the recorder before any record; the `start` record now says `"sensor": true` (SPEC REQ-023, D36). Its source runs in the `ci` job under CPython against stand-ins for `machine`, the tick clock, `select` and stdin. **It has not run under MicroPython or on a Pico 2** (#31)
- `targets/uno-q/host/analyze.py`: a window with no sample in it gets a verdict with the heartbeat, boot and wake fields, `energy_measured` false, `valid_energy` false and null for every energy, power, voltage and current field; it was refused as `too-few-samples`. Every verdict carries `energy_measured` and `valid_continuity`, which is false when a `parse_error` or a `start` record lies in the window or the capture's ending costs it. A window holding exactly one sample is still refused (SPEC REQ-024, AC-006, D36). Synthetic records only (#31)
- `targets/uno-q/host/cycle.py`: a bounded run of suspend trials driven from the host over adb. It names the board by its adb serial, takes a required `--cycles` and a time limit per trial, starts `target/trial.py` for each cycle, waits for the board to leave adb and return, pulls each record into its own directory under a new output directory, and stops at the first trial that does not pass or does not finish. One JSON line per trial as it happens, one JSON summary on stdout. The sudo password comes from an environment variable named by `--password-env` and goes to `sudo` on stdin only (SPEC REQ-025, D37). 46 tests against a fake command runner and a fake clock. **It has not run against a board or a real adb.** The recovery control for a board that does not return is not part of it and stays open (#14)

- `targets/uno-q/host/unoq-ssh.sh`: open an SSH session on the board, finding its address from `UNOQ_HOST`, adb or the last lookup. SSH over Wi-Fi was still up after an s2idle resume, measured once (#27)

- `docs/VALIDATION.md` and `targets/uno-q/trials/`: the board on 2026-11-16 with no fixture: 10 of 10 and 100 of 100 s2idle trials through `host/cycle.py`; the STM32's own clock, read through the debug port, advancing through five s2idle suspends; deep narrowed to a refusal at the firmware call (#28); and the stock STM32 flash image written back after one failed attempt (#15). No power figure
- Issue #55: make the continuity probe part of the wake sketch and of a trial

- `docs/VALIDATION.md` and `targets/uno-q/trials/bridge-*`: over the Arduino Bridge, with a scratch sketch and no wiring: arming by RPC, the STM32's clock read by RPC across eight s2idle suspends, and the STM32 waking Linux through the router's UART, 4 of 4 with that UART's wakeup attribute enabled and 0 of 3 with it disabled (#57). No power figure

- `targets/uno-q/firmware/uno_q_wake/uno_q_wake.ino`: a probe block of six words in RAM, read through the debug port; the sketch still has no Bridge dependency (an imported file, D25). `targets/uno-q/firmware/uno_q_wake_bridge/`: the Bridge variant, a separate sketch with the same block and two calls, `eel_state` and `eel_arm`, which refuses a second arm while one is counting or firing. Both compiled for `arduino:zephyr:unoq:wait_linux_boot=no`; **neither has run** (SPEC REQ-026, REQ-027, D39, #55, #57)
- `targets/uno-q/target/mcuprobe.py`: finds the probe block by scanning SRAM through the board's OpenOCD, keeps the copy whose clock moves, and reads it with the tick word first and last. `targets/uno-q/target/bridge_rpc.py`: one MessagePack-RPC call to the router's socket, with its own MessagePack subset, naming every failure. `targets/uno-q/target/trial.py`: `--probe debug|rpc`, `--arm-ms` with `--expect-no-wake` and `--wake-margin-s`, `--uart-wakeup` with `--uart-wakeup-path`, each off by default, each adding named checks; a probe, arm or attribute asked for and not had stops the trial before the suspend. No reset counter: a reset is inferred from the clock, and the verdict says so. 69 tests against fakes and 38 mutations; **run against fakes only** (SPEC REQ-028, REQ-029, D39, #55, #57)
- Issue #59, seen while testing: `test_suspend.py` hangs on Python 3.9

- `docs/VALIDATION.md` and `targets/uno-q/trials/`: the probe, arm and UART-wakeup tools run on the board: four trials through `trial.py` including a control that had to fail and did, a second arm refused, and 100 of 100 consecutive STM32-initiated wakes on one boot (#57). No power figure
- Issue #61: filed, not done: make `cycle.py` pass trial options through and run over SSH without a reboot

### Fixed
- `targets/uno-q/host/analyze.py`: a `parse_error` record is placed between the timed records written before and after it and counted only in windows that span overlaps. One corrupt line anywhere in a trace used to make `valid_energy` false for every window (#3)
- `targets/uno-q/host/capture.py`: a lost recorder ends the capture at once with exit status 1, where it used to stop recording and wait for the operator's next line. Every capture now ends with a `capture_end` record naming the reason, so a trace without one is known to be truncated (SPEC REQ-016, D27). The first change to an imported file. Tested against a fake serial module and, by hand, pyserial 3.5 on a pseudo-terminal; not against a Pico (#4)
- `targets/uno-q/tests/test_capture.py` runs in the `ci` job
- The review prompt leaves the records under `targets/*/trials/` out of the diff it reads, as it does `*.ndjson` and `tools/testdata/`, and may still open one record to check a claim in `docs/VALIDATION.md` against it. A review of the change that added those records ended at its turn limit and posted nothing; that the records caused it is likely, not shown. The pathspec is `':!targets/*/trials/*'`: without the trailing `/*` it excludes nothing (#33)
- `targets/uno-q/host/analyze.py`: the verdict states how the capture ended (`capture_end`: the recorder's reason, or null for a trace with no such record), and a window that reaches the last timed record of a capture that was lost or cut short is not valid (`capture_lost_in_window`). It used to report `valid_energy` for such a window without a word. A window that ends before the loss is still judged on its own records (SPEC REQ-018, D29). Synthetic records and the fake serial module only (#22)
- `targets/uno-q/host/capture.py`: when the operator ends a capture, the port is read until it is quiet for one read, or for one second, before `capture_end` is written, and a last line with no newline is written as a `parse_error`. A `mark` sent just before `quit` used to be lost, and a cut last line was dropped without a trace (SPEC REQ-020, D31). Every operator ending of a capture from a streaming recorder now takes about a second longer. Tested against fakes and, by hand, pyserial 3.5 on a pseudo-terminal; not against a Pico (#23)
- Issue #36, seen while fixing it: on a lost recorder the part of a line already received is still dropped
- Issue #39, found in review of it: the cut line's `parse_error` costs a window that ends on the trace's last timed record
- `targets/uno-q/host/capture.py` and `targets/uno-q/host/analyze.py`: the `parse_error` written for a line an operator's ending cut is marked `cut`, and the analyzer does not count it against any window; the verdict says the trace has one (`capture_cut_line`). A window that ended on the trace's last timed record was refused for it, though the operator's ending is meant to cost nothing. A `parse_error` that is not marked, a marked one anywhere but directly before the operator's `capture_end`, and one before any other ending, count as before (SPEC REQ-018 and REQ-020, D32). Synthetic records and the fake serial module only; not against a Pico (#39)
- `targets/uno-q/host/capture.py`: when the recorder is lost or the host recorder fails, the bytes received after the last newline are written as a `parse_error` before `capture_end`. They used to be dropped, so a recorder lost mid-line left the same trace as one lost between lines. Nothing more is read to get them and the ending is not delayed (SPEC REQ-021, D33). Tested against fakes and, by hand, pyserial 3.5 on a pseudo-terminal closed mid-line; not against a Pico (#36)
- Issue #42, seen while fixing it: on Python 3.9 and 3.11 a deeply nested line ends the capture as an `internal_error`
- `targets/uno-q/host/analyze.py`, `host/capture.py` and `target/suspend.py`: a refusal is one JSON object on stdout with an `error` field naming the rule, and exit status 2. The analyzer's and the recorder's were tracebacks with exit status 1, and `suspend.py`'s a sentence on stderr with exit status 1. The analyzer also refuses a trace it cannot read and a line that is not a JSON object, a line cut short included, which used to be tracebacks; the recorder a port that cannot be opened and a trace that cannot be created. A suspend the kernel refuses is `suspend-failed` after the before-record, exit status 1 as before (SPEC REQ-022, D34). Fakes and synthetic records, and pyserial 3.5 on a pseudo-terminal by hand; `suspend.py` as changed has not run on the board (#24)
- `targets/uno-q/target/suspend.py`: the suspend request and the `mem_sleep` selection are each one unbuffered write (`os.open`, `os.write`). They were `Path.write_text`, a buffered write: when the kernel refused the request the write failed at the flush and was made again when the file was closed, so a refused suspend was asked for twice and `suspend_stats/fail` rose by 2. The fake kernel in `tests/test_suspend.py` now counts the writes it receives and can refuse either one. **Run against the fake only**: the changed script has not run on the board (D38, #52)
- Issue #54, seen while fixing it: `target/trial.py` and `target/snapshot.py` write to `/sys` with the same buffered write

### Changed
- README and CLAUDE.md describe this repository, not the template it came from
- CI is one `ci` job (markdown lint, the inherited smoke-harness host tests, then the UNO Q analyzer's synthetic tests)
- The `ci` job runs every `test_*.py` under `targets/uno-q/tests/` by discovery, not `test_analysis.py` alone (#5)
- `targets/uno-q/host/analyze.py`: the marker lookup is the module-level `mark(records, name)`, moved out of `main()` so it can be tested. No behaviour change (#5)
- The review workflow is the label-triggered one from visual-analytics-toolkit, with its concurrency group on the job and a prompt for this repository
- `NOTICE` names edge-efficiency-lab and states that portions derive from benchseed. The license stays Apache-2.0 and `LICENSE` is unchanged (#2)
- `CLAUDE.md` describes `tools/` as bench practice and no longer carries the firmware cross-build, the pinned Zephyr toolchain, board profiles or per-family serial discipline (#2)

### Removed
- `app/` and `bridge/` (Zephyr firmware) and `boards/` (five ESP32 board profiles), inherited from benchseed and used by nothing here. They remain in benchseed at `c57e56c` (#2)
- The review workflow's dispatch path for reviewing a pinned commit, which served a benchloop protocol this repository does not use
