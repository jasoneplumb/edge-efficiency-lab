# Validation report: 2026-11-15

Inception. This records what was checked when the repository was created, how, and what was not.

- Power, voltage, current or energy measurement: **NOT PERFORMED**. No fixture has been built.
- Suspend, wake or microcontroller continuity on a UNO Q: **NOT PERFORMED**. No board has been tested.
- The UNO Q Power Lab archive, revision 0.1 (2026-11-14), states of itself that no physical tests were performed in creating it and that its code is a first-pass implementation. It is not in this repository yet (issue #1).

## The archive, read outside the repository

`uno-q-power-lab.zip`, 10 files, SHA-256 `e246a32bec5be157dbd0904a567fdcca042b219fcf9a79a41c41abcc8a6d27ae`, unpacked to a scratch directory. Python 3.15.2 on macOS.

- `tests/test_analysis.py`: **PASS**, 3 tests. They are synthetic and cover a constant load, one dropped sample, and wake and boot edge counts.
- `host/analyze.py`, `host/capture.py`, `target/suspend.py` and `firmware/pico2/main.py` parse as Python: **PASS**. For the MicroPython file this checks syntax only; it imports `machine` and cannot run on a host.
- `host/capture.py` and `target/suspend.py`: **NOT RUN**. One needs a serial port, the other a Linux target and root.
- `firmware/uno_q_wake/uno_q_wake.ino`: **NOT COMPILED**. No Arduino core for the UNO Q was used.
- `firmware/pico2/main.py`: **NOT RUN** on a Pico 2.
- Register constants: the README's `ADC_CONFIG = 0x3B40` and the firmware's `(3 << 12) | (5 << 9) | (5 << 6)` are the same number. Neither has been checked against the INA228 datasheet (issue #6).
- Defect, reproduced: one `parse_error` record anywhere in a trace makes `valid_energy` false for every window. 301 clean synthetic samples plus one such record, window 1 s to 2 s, gave `valid_energy = False`, `error_records = 1` (issue #3).
- Defect, found by reading and **not reproduced**: after a serial failure the recorder stops writing but keeps waiting for operator input (issue #4).
- Not checked: the wiring CSV against the SVG and the README, and every fact the README cites about the UNO Q, the INA228, the Linux device tree and the Arduino tooling (issue #6).

## This repository

- `npx markdownlint-cli2` and `make -C tools test`: **PASS** locally before the inception commit. The second runs the smoke harness inherited from benchseed against recorded ESP32 captures. It says nothing about this lab's measurements.
- No type-checker is configured. The repository holds Python, C and shell with no static type check in CI.
- Not covered: any firmware build, in CI or locally, for this repository.

## Reproduce

From the project root: `npx markdownlint-cli2` and `make -C tools test`. The archive checks above were run against the unpacked archive and cannot be reproduced from this repository until issue #1 lands.
