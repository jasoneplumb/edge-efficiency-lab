# Validation report: 2026-11-15

Inception, and the import of the first experiment the same day (issue #1). This records what was checked, how, and what was not.

- Power, voltage, current or energy measurement: **NOT PERFORMED**. No fixture has been built.
- Suspend, wake or microcontroller continuity on a UNO Q: **NOT PERFORMED**. No board has been tested.
- The UNO Q Power Lab archive, revision 0.1 (2026-11-14), states of itself: "No physical tests were performed in creating this package. The code is a first-pass implementation". It also states that the STM32 firmware build and upload and the Pico firmware's execution have not been tested on hardware, and that it includes no power or wake measurements. Importing it changes none of that.

## The import, `targets/uno-q/`

`uno-q-power-lab.zip`, 10 files, 42438 bytes unpacked. Python 3.15.2 on macOS.

- Archive SHA-256 before unpacking: `e246a32bec5be157dbd0904a567fdcca042b219fcf9a79a41c41abcc8a6d27ae`, **MATCHES** the value in issue #1.
- Byte identity: the SHA-256 of each of the 10 blobs in the import commit equals that of the corresponding archive file: **PASS**. `targets/uno-q/PROCEDURE.md` is compared with the archive's `README.md`; the other nine keep their paths. All ten are mode 100644, as in the archive.
- The archive was unpacked to a new scratch directory outside the repository and every file was read before anything in it was run. Python ran against it with `-I`.
- `npx markdownlint-cli2` with `targets/uno-q/PROCEDURE.md` in scope: **PASS**, 18 files, 0 issues. No exclusion was added to `.markdownlint-cli2.jsonc`.

## The imported code, re-run from the repository tree

- `python3 targets/uno-q/tests/test_analysis.py`: **PASS**, 3 tests (`test_energy`, `test_gap`, `test_events`). They are synthetic and cover a constant load, one dropped sample, and wake and boot edge counts. They need no board and no pyserial.
- `host/analyze.py`, `host/capture.py`, `target/suspend.py` and `firmware/pico2/main.py` parse as Python (`ast.parse`): **PASS**, 4 of 4. For the MicroPython file this checks syntax only; it imports `machine` and cannot run on a host.
- `host/capture.py` and `target/suspend.py`: **NOT RUN**. One needs a serial port, the other a Linux target and root.
- `firmware/uno_q_wake/uno_q_wake.ino`: **NOT COMPILED**. No Arduino core for the UNO Q was used.
- `firmware/pico2/main.py`: **NOT RUN** on a Pico 2.
- Register constants: the procedure's `ADC_CONFIG = 0x3B40` and the firmware's `(3 << 12) | (5 << 9) | (5 << 6)` are the same number. Neither has been checked against the INA228 datasheet (issue #6).
- Defect, reproduced again from the tree: one `parse_error` record anywhere in a trace makes `valid_energy` false for every window. 301 clean synthetic samples, window 1 s to 2 s, gave `valid_energy = True`, `error_records = 0`; the same samples plus one such record gave `valid_energy = False`, `error_records = 1` (issue #3). Not fixed here.
- Defect, found by reading and **not reproduced**: after a serial failure the recorder stops writing but keeps waiting for operator input (issue #4). Not fixed here.
- Not checked: the wiring CSV against the SVG and the procedure, and every fact the procedure cites about the UNO Q, the INA228, the Linux device tree and the Arduino tooling (issue #6). The SVG and CSV are imported as received.
- Not checked: that the procedure's external links resolve.

## This repository

- `npx markdownlint-cli2` and `make -C tools test`: **PASS** locally before the inception commit, and again with the import in the tree. The second runs the smoke harness inherited from benchseed against recorded ESP32 captures. It says nothing about this lab's measurements.
- The `ci` job now also runs `python3 targets/uno-q/tests/test_analysis.py`. Its result on a hosted runner is the pull request's check, not something recorded here.
- No type-checker is configured. The repository holds Python, C and shell with no static type check in CI.
- Not covered: any firmware build, in CI or locally, for this repository.

## Removing the inherited ESP32 bench (issue #2)

`app/`, `bridge/` and `boards/` removed, 27 files; `tools/` kept (D26). Python 3 on macOS.

- `make -C tools test` before the removal: **PASS**. After it, with no other change: **PASS**, the same six checks. The host tests read no board profile; each capture's expected board name is passed with `--board`.
- `python3 tools/smoke.py` (bench mode, default profile) after the removal and before any edit: exit 2 with `{"error": "FileNotFoundError", ...}`. After the edit to `load_profile`: exit 2 with `{"error": "profile-not-found", ...}`. `make -C tools test` now asserts that refusal as a seventh check: **PASS**.
- No existing check in `tools/Makefile` was changed or removed, and no file under `tools/testdata/` was touched.
- `npx markdownlint-cli2`: **PASS**, 8 files, 0 issues. `python3 targets/uno-q/tests/test_analysis.py`: **PASS**, 3 tests.
- References to the removed paths were searched for in the workflows, `.gitignore`, `.markdownlint-cli2.jsonc`, the review prompt and the documents. Those that remain are in `docs/DECISIONS.md` D1 to D25 (history, kept verbatim), in the docstrings and messages of `tools/smoke.py` and `tools/bench.py` (the harness as received, with a note at the top of each), and where this change names what it removed.
- **NOT PERFORMED**: bench mode against a board. It has no profile to load here, and no ESP32 board was attached.
- `c57e56c` resolves in `jasoneplumb/benchseed` to commit `c57e56c43fced584715f080984946edacf70586d` (GitHub API, 2026-11-15). It is the commit D24 records this repository as created from. Not checked: that its tree holds every removed file byte for byte.

From the project root:

```sh
npx markdownlint-cli2
make -C tools test
python3 targets/uno-q/tests/test_analysis.py
python3 -c 'import ast,sys; [ast.parse(open(p, encoding="utf-8").read(), p) for p in sys.argv[1:]]' \
  targets/uno-q/host/analyze.py targets/uno-q/host/capture.py \
  targets/uno-q/target/suspend.py targets/uno-q/firmware/pico2/main.py
```

The byte-identity check needs the archive: compare `shasum -a 256` of each unpacked file with `git cat-file blob <import-commit>:targets/uno-q/<path> | shasum -a 256`.
