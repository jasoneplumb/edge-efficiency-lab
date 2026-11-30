# Edge Efficiency Lab
Whole-board DC energy and wake behavior of edge devices, measured by an instrument that is separate from the device under test. The first target is the Arduino UNO Q.

## Status
Imported, fixture not yet built. No power figure has been measured. On a bare, USB-powered UNO Q (2026-11-16): s2idle suspends and resumes on an RTC alarm, 100 times of 100; the STM32 keeps running through it, by its own clock read through the debug port; the STM32 can wake Linux over the Bridge UART with no wiring, once that UART is enabled as a wake source; a pulse on VOL_DOWN from a BugHopper wakes it too; and deep suspend cannot be entered on any of the seven images tried. See [docs/VALIDATION.md](docs/VALIDATION.md).

The first experiment asks whether the UNO Q's STM32U585 keeps running while its Qualcomm QRB2210 is in deep suspend, whether the STM32 can wake Linux through a GPIO, and what the board draws in each state. It is in [`targets/uno-q/`](targets/uno-q/), imported verbatim from the archive UNO Q Power Lab revision 0.1 (2026-11-14) ([#1](https://github.com/jasoneplumb/edge-efficiency-lab/issues/1)). The archive states that no physical test was performed in creating it and that its code is a first-pass implementation. [targets/uno-q/PROCEDURE.md](targets/uno-q/PROCEDURE.md) is its build and test procedure: parts, wiring, firmware, calibration and the three measurement phases. [SPEC.md](SPEC.md) states what the lab must do, [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) orders the work, and [docs/VALIDATION.md](docs/VALIDATION.md) records what has been checked and what has not.

The repository was created from the [benchseed](https://github.com/jasoneplumb/benchseed) template. The template's ESP32 and Zephyr bench (firmware in `app/` and `bridge/`, five board profiles in `boards/`) is removed ([#2](https://github.com/jasoneplumb/edge-efficiency-lab/issues/2), D26) and remains in benchseed at `c57e56c`. Its smoke harness in `tools/` is kept as bench practice: it gates none of this lab's devices, and it is the pattern the lab's own tooling follows. Ports are resolved by USB descriptor and never by device name, a run ends in one machine-readable JSON verdict, and a gate proves it can fail before a pass is trusted. The license is Apache-2.0; [NOTICE](NOTICE) states what derives from benchseed.

## Run
```sh
make gate           # everything CI runs, and exactly that; it must exit 0
make test-pythons   # the UNO Q tests under each installed Python of a fixed table
```

`make gate` runs the documentation lint (`npx markdownlint-cli2`), the inherited smoke harness (`make -C tools test`: self-test, recorded ESP32 captures, and the D/REQ/AC number check), the UNO Q scripts against synthetic records and fakes (`python3 -m unittest discover -s targets/uno-q/tests`) and the self-test of `tools/test_pythons.py`. CI runs `make gate` on every pull request under Python 3.9, 3.13 and the latest release. None of it needs hardware or pyserial. Everything else in `targets/uno-q/` needs the fixture, which has not been built; [targets/uno-q/PROCEDURE.md](targets/uno-q/PROCEDURE.md) is how to build and run it. Its relative paths resolve from `targets/uno-q/`.

Each device under test has one directory under `targets/`. A second device gets a sibling of `targets/uno-q/`.

## The first experiment
A regulated 5 V supply feeds the UNO Q through a 10 mΩ shunt. An INA228 on that shunt is read at 100 Hz by a Raspberry Pi Pico 2, which is powered from the host, not from the UNO Q. The Pico also watches three of the STM32's pins (a heartbeat, a boot marker and the wake output) and stamps every sample, edge and operator mark with its own clock. The host records that stream as one JSON record per line and integrates energy between two named marks.

The wake pulse reaches Linux through the UNO Q's VOL_DOWN input on the JCTL connector, pulled low by a transistor. A selector chooses who drives that transistor: the Pico, which tests Linux wake on its own, or the STM32, which tests whether the microcontroller kept running through the suspend. Comparing the two separates a Linux wake failure from a stopped microcontroller.

| Phase | Question | Issue |
| --- | --- | --- |
| 1 | What does the board draw idle and suspended, and does an external pulse wake it? | [#11](https://github.com/jasoneplumb/edge-efficiency-lab/issues/11) |
| 2 | Does the STM32 keep running through the suspend, and can it wake Linux itself? | [#12](https://github.com/jasoneplumb/edge-efficiency-lab/issues/12) |
| 3 | How often does it work, over 10 and then 100 cycles, and what do the controls show? | [#13](https://github.com/jasoneplumb/edge-efficiency-lab/issues/13) |

## What a result means here
- A number is measured on this bench or it is labelled a candidate. Datasheet values, upstream device trees and the archive's own defaults are candidates.
- The analyzer reports the energy it covered and never fills in missing samples. A window with a gap, a saturated sample or an error record, or one that runs up to the point where a capture was lost or cut short, is a failed measurement, not an approximate one.
- A suspend that returns at once is a failure, not a sleep baseline. A requested state that the image does not offer is reported, never replaced by another.
- This is input power at the 5 V pin. Regulators and peripherals are included, and no internal rail is isolated.
- A negative result is a result.

## Limitations
The measurement is 100 Hz polling, so it supports energy over seconds, not sub-millisecond transients or true peak current. Trials are started by an operator; unattended cycling waits on a proven recovery path ([#14](https://github.com/jasoneplumb/edge-efficiency-lab/issues/14)). The UNO Q is not modified, and no PMIC register is written.

## Documents
- [SPEC.md](SPEC.md): requirements, contracts, invariants and acceptance criteria.
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md): what is done, what is next, and the open decisions.
- [targets/uno-q/PROCEDURE.md](targets/uno-q/PROCEDURE.md): the UNO Q experiment's build and test procedure, imported verbatim.
- [docs/VALIDATION.md](docs/VALIDATION.md): dated record of what was checked, how, and what was not.
- [docs/DECISIONS.md](docs/DECISIONS.md): append-only decisions. D1 to D23 are inherited from benchseed and kept verbatim; some describe files removed in D26. D24 onward are this repository's.
- [CHANGELOG.md](CHANGELOG.md).
