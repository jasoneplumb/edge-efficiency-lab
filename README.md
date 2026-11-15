# Edge Efficiency Lab
Whole-board DC energy and wake behavior of edge devices, measured by an instrument that is separate from the device under test. The first target is the Arduino UNO Q.

## Status
Inception, 2026-11-15. Nothing has been measured, and no hardware has been built.

The first experiment asks whether the UNO Q's STM32U585 keeps running while its Qualcomm QRB2210 is in deep suspend, whether the STM32 can wake Linux through a GPIO, and what the board draws in each state. It exists as an archive, UNO Q Power Lab revision 0.1 (2026-11-14), which is not in this repository yet ([#1](https://github.com/jasoneplumb/edge-efficiency-lab/issues/1)). [SPEC.md](SPEC.md) states what the lab must do, [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) orders the work, and [docs/VALIDATION.md](docs/VALIDATION.md) records what has been checked and what has not.

The repository was created from the [benchseed](https://github.com/jasoneplumb/benchseed) template and still carries its ESP32 and Zephyr bench: firmware in `app/` and `bridge/`, five board profiles in `boards/`, and the smoke harness in `tools/`. The first experiment uses none of it. What it is for here is undecided ([#2](https://github.com/jasoneplumb/edge-efficiency-lab/issues/2)); until then it is kept as received.

## Run
```sh
npx markdownlint-cli2   # documentation lint
make -C tools test      # inherited smoke harness: self-test, then recorded board captures
```

Both run in CI on every pull request and need no hardware. There is nothing else to run until the archive is imported.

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
- The analyzer reports the energy it covered and never fills in missing samples. A window with a gap, a saturated sample or an error record is a failed measurement, not an approximate one.
- A suspend that returns at once is a failure, not a sleep baseline. A requested state that the image does not offer is reported, never replaced by another.
- This is input power at the 5 V pin. Regulators and peripherals are included, and no internal rail is isolated.
- A negative result is a result.

## Limitations
The measurement is 100 Hz polling, so it supports energy over seconds, not sub-millisecond transients or true peak current. Trials are started by an operator; unattended cycling waits on a proven recovery path ([#14](https://github.com/jasoneplumb/edge-efficiency-lab/issues/14)). The UNO Q is not modified, and no PMIC register is written.

## Documents
- [SPEC.md](SPEC.md): requirements, contracts, invariants and acceptance criteria.
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md): what is done, what is next, and the open decisions.
- [docs/VALIDATION.md](docs/VALIDATION.md): dated record of what was checked, how, and what was not.
- [docs/DECISIONS.md](docs/DECISIONS.md): append-only decisions, D1 to D23 inherited from benchseed.
- [CHANGELOG.md](CHANGELOG.md).
