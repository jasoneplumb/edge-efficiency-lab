# edge-efficiency-lab — Project Instructions

Public repository (D63): whole-board DC energy and wake behaviour of edge devices,
measured by an instrument separate from the device under test. First target:
the Arduino UNO Q. `SPEC.md` states the requirements, `docs/IMPLEMENTATION_PLAN.md`
orders the work, and `docs/VALIDATION.md` is the dated record of what was
checked and what was not. Update all three in the change that affects them.

**No power figure has been measured, and nothing has been measured with the
fixture.** The first experiment is in `targets/uno-q/`, imported verbatim from
the UNO Q Power Lab archive, revision 0.1 (issue #1, D25). The archive states
that no physical test was performed in creating it. What has been measured
is a bare, USB-powered UNO Q with no fixture: s2idle resumes on an RTC alarm,
100 times of 100 on fresh boots; the STM32's own clock keeps counting through
an s2idle suspend, read through the debug port (not the pins); deep cannot be
entered on its image (#28); and the USB port is lost on every attempt (#27),
while SSH over Wi-Fi comes back. With a Bridge-dependent scratch sketch and
the router UART's wakeup attribute enabled, the STM32 woke Linux from s2idle
with no wiring, 4 times of 4 (#57), and then through the supported sketch
and `trial.py` options 100 times of 100 on one boot. Since 2026-11-18 the
board runs image `20251127-441`, not the shipped `442` (which the flasher no
longer offers); deep is refused on every image tried (#74); and with a
BugHopper on JCTL the host can read the console, power-cycle the board,
enter flashing mode and pulse VOL_DOWN, which wakes Linux from s2idle (#77). A Linux
reboot and a power cycle both reset the STM32, and the Bridge sketch is now built
"Wait for Linux" so that it registers with the router after either: no upload
after a reboot is needed (#78). On 2026-11-20 the operator decided that
a VOL_DOWN pulse timed by the host counts toward AC-003, whose energy window
is still required, and that the Bridge router's UART is a supported wake path
(D52, D53). On 2026-11-20/21, through `host/cycle.py` over SSH, a pulse
it timed woke Linux 3 times of 3, with no energy window, so AC-003 is not
met (#83); 20 STM32 wakes in two batches showed no short first trial (#72);
an hour passed the default clock tolerance; a trial whose unit ended with no
verdict was reported at once (#81); even a 0.17 s suspend lost the USB port
(#27); and the bench host's sleep went unseen by `cycle.py`'s clock (#100).
`cycle.py` now holds `caffeinate -i` itself on macOS and ends a trial the host
slept through as `host_slept`; that has run against fakes only. Since #146 `capture.py`
holds the same assertion through the shared `host/hostsleep.py`, and writes a `host_slept`
record and goes on when the host slept anyway; tested against fakes only. On
2026-12-04 two long captures from the Feather held that assertion (#156): the second ended
when the bench host's battery ran out, with no `host_slept` record (#158). On 2026-12-02, with a DMM on the unpowered board, the 5 V header pin was on `5V_SYS` behind the USB VBUS diode, not on VBUS, and VOL_DOWN had no link to the PMIC's reset input (#18). The recorder's
firmware is now written for the bench's Pico W (RP2040, `RPI_PICO_W`
MicroPython) as well as a Pico 2 (#118), with the INA228's wide shunt range,
±163.84 mV, 312.5 nV per LSB, and `SHUNT_OHM` 0.015 nominal from the module's
`R015` marking, not measured (#119, D59). On 2026-12-03 the recorder ran for the
first time, on an Adafruit Feather RP2040 under MicroPython v1.29.0 (#125), with no
sensor and with an INA228 at no load: it did not hold its 10 ms period, about 59 %
of samples in 60 s at a median of 16.7 ms, because turning one float into text
takes about 2.2 ms on the board (#8, #31). Since D66 it sends raw codes and the
analyzer computes the values; with its inputs pulled down it then kept 6001 samples
of 6001 in 60 s, median period 10.0 ms (#8). Since #155 (D71) `main.py` looks at the
conversion-ready flag once more past its deadline and collects its garbage every 100
slots; that has run against stand-ins only, not on the Feather. It has not run on a Pico W or a Pico 2, or
measured a load. On 2026-12-10 one s2idle suspend on `441` was read with the sleep counters (#153): the RPM's `vmin` and `vlow` counts were 0 before and after, each CPU entered `cpu-sleep-0` once, and the live device tree's `psci` node has no cluster power domain; one trial, the cause not separated. The records are in `targets/uno-q/trials/` and the
account in `docs/VALIDATION.md`. Never write a power, timing or wake figure into this repository without the
trace that produced it, and label datasheet, upstream and default values as
candidates.

**One directory per device under test**, under `targets/`; a second device is
a sibling of `targets/uno-q/`. `targets/uno-q/PROCEDURE.md` is the archive's
README, renamed and otherwise as received: it is the build and test
procedure, and its relative paths resolve from `targets/uno-q/`. Change an
imported file only under an issue that says why, so the change reads as a
diff against what was received.

**Created from the [benchseed](https://github.com/jasoneplumb/benchseed)
template, and not a template itself.** Its ESP32 and Zephyr bench is removed
(issue #2, D26): `app/`, `bridge/` and `boards/` are gone and remain in
benchseed at `c57e56c`. `tools/` is kept as bench practice, described below.
`docs/DECISIONS.md` D1 to D24 are kept verbatim as history, and some of them
describe files that are no longer here. Two things inherited from benchseed
must not be renamed (the precedent is D22 in `h201`'s own decisions file, not
D22 here): the `"benchseed: "` console prefix, which is the wire protocol the
verbatim captures in `tools/testdata/` contain, and
`~/benchseed-flash-backup/`, a real bench directory shared across projects.

## Quality Gate

**`make gate` must exit 0** before a push. It is the `ci` job: the job runs
`make gate` and nothing else, under Python 3.9, 3.13 (the board's Debian 13)
and the latest release (issue #108). Do not retype its commands, pipe it
through `tail` or append `&& echo OK`; its exit status is the verdict.

```bash
make gate
# npx --yes markdownlint-cli2
# make -C tools test      — smoke-harness self-test + verbatim-capture parse + tools/check_ids.py + tools/testcount.py + tools/scan_trials.py + firmware/arduino.py --selftest + tools/mutate.py --selftest
# python3 -m unittest discover -s targets/uno-q/tests   — every test_*.py for the UNO Q host and target scripts
# python3 tools/test_pythons.py --selftest              — the multi-Python driver below can fail
```

**`make test-pythons`** runs the UNO Q suite under each Python of the fixed
table in `tools/test_pythons.py` (`/usr/bin/python3` 3.9.6,
`/usr/local/bin/python3.11` to `3.15`), one JSON line per interpreter, a
missing one `missing` and not a failure. Each run is bounded by
`faulthandler.dump_traceback_later` (600 s, `TIMEOUT_S=`), which prints the
hung stack: macOS has no GNU `timeout`. `PYTHONS="/a /b"` replaces the table.
Use it instead of a hand-written loop over interpreters.

**Record a test run as PASS on a named commit, not as a count** (D57).
From its issue #109 section on, `docs/VALIDATION.md` states no number of
tests, and `make -C tools test` fails on one: a total goes stale with each
rebase that brings a sibling's tests in. A count of new or changed tests
may still be written. `make testcount` prints the tree's total and per-file
counts as one JSON line, when one is wanted.

**Show a new test can fail with `tools/mutate.py`** (D5, D58), not a
script in `/tmp` and never by editing the working tree and restoring it.
Write the mutations as a JSON list of `{file, old, new, label}` and run
`python3 tools/mutate.py --spec muts.json [-k PATTERN]` (or `--cmd CMD` for
a command other than the UNO Q suite). It refuses a spec whose `old` does
not occur exactly once, and a suite that fails unmutated, before running
anything; it mutates a copy of the tree, one mutation at a time, prints one
JSON line per mutation and a summary whose `record` sentence goes into
`docs/VALIDATION.md` with what each survivor means.

**New D-, REQ- and AC- numbers** come from `python3 tools/check_ids.py --next
D` (or `REQ`, `AC`), which reads mainline and every open PR's head; do not
take the next number by reading the file. `CHANGELOG.md`, `docs/VALIDATION.md`,
`docs/IMPLEMENTATION_PLAN.md` and `docs/DECISIONS.md` merge with
`merge=union` (`.gitattributes`, D56), so a rebase that keeps two entries does
not conflict. After one, run `make -C tools test` and `npx markdownlint-cli2`:
a sibling that took the same number shows as a `duplicate`, renumbered by
hand with every citation of it, and the blank line the union drops between
two appended blocks shows as a lint error.

None of the gate's commands needs a board, pyserial or pyusb. The unittest discover runs every
`test_*.py` in that directory: the analyzer on synthetic records (and, in `test_raw_values.py`, its conversion of a sample's raw codes with the `start` record's constants, D66), the
recorder's trace writing against a fake serial port, `target/suspend.py`
against a fake `/sys/power` and a fake clock, `target/trial.py` against a
fake `/sys` and a stand-in for `suspend.py` (its refusal carried into the verdict included, issue #28, which has not run on a board; and, in `test_trial_mcu.py`, its microcontroller and UART options against fake probes, a fake arm and a fake `/proc`, the arm's count of wake notifications included (issue #98); in `test_clock_tolerance.py`, its clock tolerance against made-up readings and the records committed from two runs on the board, issue #66, a change that has not itself run on a board; in `test_rpc_wait.py`, its wait for a Bridge sketch that has not registered yet, issue #78; in `test_trial_mcu.py` and `test_clock_tolerance.py`, its `awake` mode with a stand-in for `arduino-reset.sh` between the two readings, issue #99, which has not run on a board; in `test_sleepstats.py`, `target/sleepstats.py` and its readings around a suspend against a fake `/sys` with made-up counts and a stand-in for `modprobe`, issue #153, which has run on the board once, on 2026-12-10, without `--load-qcom-stats`), `target/mcuprobe.py` against a fake OpenOCD, `target/bridge_rpc.py` against a fake router on a Unix socket (none of the three has run on a board; issues #55, #57), and `target/snapshot.py` against
a fake `/sys`, `/proc` and `/etc` (on the board it has run once; its refusals have not), `host/cycle.py` against a fake command runner and a fake clock (`test_cycle.py`, issue #14, its adb path, which has since run on the board, issue #79's reading of a board still on adb for the trial's record included (issue #78); `test_cycle_ssh.py`, issue #61, its SSH path and its pass-through of `trial.py` options, which have run against fakes and a stand-in script only; `test_cycle_voldown.py`, issue #83, its host-timed VOL_DOWN wake against both fakes and a stand-in for the results `bughopper.py` prints, which has not met the BugHopper or the board; `test_cycle_hostsleep.py`, issue #100, a host sleep made up by moving the fakes' wall clock ahead of their monotonic one, and the sleep assertion with `subprocess.Popen` replaced; no test may run `adb`, `ssh`, `bughopper.py` or `caffeinate`), `host/unoq-ssh.sh` under `/bin/sh` with a `PATH` that holds only links to four tools and two stand-in programs the test writes and names `adb` and `ssh`, so the real ones cannot be found (`test_unoq_ssh.py`, issue #67; the script as changed has not met a board, a real `adb` or a real `ssh`), the source of `firmware/pico2/main.py` in both its modes under CPython, against stand-ins for `machine`, MicroPython's tick clock, `select` and stdin (`test_recorder_modes.py`, issue #31, its late read and its collection included, with a stand-in `gc`, issue #155), `host/bughopper.py` against a fake FT230X at the level of the USB control transfer, whose EEPROM is the one recorded from the bench's adapter, and a stand-in `usb.core` (`test_bughopper.py`), and `host/console.py` against a fake port, stdin and clock, a stand-in `serial.tools.list_ports` and a pseudo-terminal (`test_console.py`; issue #77 for both, neither of which has met the BugHopper or the board), and `host/concmd.py` against a fake board on a fake port and a fake clock that answers as a getty and a shell would, with a check that the login password reaches nothing the tool writes and tests that show that check failing (`test_concmd.py`, issue #83; on the board it has completed one command, `uname -a`, through the BugHopper on 2026-12-03, after two faults of the bench were worked around by hand, #130 and #131; no test may open a USB device or a serial port of an adapter, and none uses a board's password), and `host/bench.py`'s steps (`test_bench.py`, issue #115): its board steps through a stand-in transport that runs their shell text under `/bin/sh` with stand-in `sudo`, `pgrep`, `sha256sum` and `python3` first on `PATH` and a temporary directory for `/sys` and the tools directory, `deploy` from a git repository made for the test, `rec` under `/bin/sh`, and `venv` against a fake host; no test may run `adb`, `ssh`, `sudo` or `pip`; on the board, `preflight`, `postflight` and `deploy` ran over SSH on 2026-12-10 (#153), and `sudo`, `rec`, `venv` and the adb path have not. `host/capture.py` itself needs
pyserial (`targets/uno-q/host/requirements.txt`) and a recorder; CI runs it
only against stand-in `serial` modules: the one `test_capture_trace.py`
installs, and `tests/fake_serial/`, which fails on request (issue #4). Neither
runs `caffeinate`: `test_capture_trace.py` stands in for `host/hostsleep.py`'s
hold, release and watch, and `test_capture.py` runs capture.py with a `PATH`
where none is found (issue #146).

**CI builds no firmware and touches no board.** A green run means the
markdown is clean, the harness's host tests pass and the UNO Q scripts pass
their tests against synthetic records and fakes — nothing more. A fake serial
port and a fake `/sys/power` show what the scripts do with what they are
given, not what a Pico W, a Pico 2 or the UNO Q's kernel gives them. The UNO Q sketches
under `targets/uno-q/firmware/` (the independent one and its Bridge variant)
are not compiled or run by anything here. The
recorder (`firmware/pico2/main.py`, for a Feather RP2040, a Pico W or a Pico 2)
is not run by CI; on the bench it has run on a Feather RP2040 only (#8, #31). CI executes
its source under CPython against stand-ins, which shows which records its
logic emits and nothing about the board, its timing or a real I2C bus. Never
describe that as the recorder having run (docs/VALIDATION.md).

## `tools/` is bench practice

`tools/smoke.py`, `tools/bench.py`, `tools/Makefile` and `tools/testdata/`
are benchseed's smoke harness and its recorded ESP32 captures. They gate none
of this lab's devices. They are kept because they are a working example of
three rules the lab's own tooling follows (D26):

- **Ports are resolved by USB descriptor, never by device name** (D12).
  Device names renumber as devices enumerate.
- **One machine-readable JSON verdict** on stdout, and a structured refusal
  rather than a traceback or prose.
- **A gate proves it can fail before a pass is trusted** (D5):
  `smoke.py --selftest` feeds the comparator wrong evidence, and
  `testdata/s2-bridge-silent-capture.txt` is a capture that must not pass.

`make -C tools test` runs the self-test and asserts the captures. It reads no
board profile: each capture's expected board name is passed with `--board`.
The captures are verbatim board output, except the one derived capture the
Makefile names; do not reformat them. Bench mode (`smoke.py` with no
`--selftest` or `--capture`) reads `boards/<profile>/profile.json`, which this
repository no longer has, and refuses with `profile-not-found`. That refusal
is asserted by the last line of the Makefile's test.

Serial behaviour is per device family and is measured, never carried over.
The ESP32 rules benchseed recorded (D12, D14, D19, D20) are history here, not
instructions for the UNO Q or the Pico 2.

## The inherited constraint

Failures must be structured, never prose a human interprets. The template
firmware emits one JSON line per second with a stable `"benchseed: "` prefix;
`tools/smoke.py` parses it, emits exactly one JSON verdict, and proves its
own comparator can fail before trusting a pass. Keep that property in every
descendant: a `printk` a human reads is a hint, not a result.

## Decision loop

qsitu and intent run in this repo from inception, **untracked**: `.qsitu/`,
`.intent/`, `intent.config.yaml`, and `docs/cases/` are gitignored. The
committed record of conclusions is `docs/DECISIONS.md` — append-only, one
entry per decision. When the loop concludes something, write it there in the
same change.

## Git & Review Workflow

- Default branch: `mainline`. Branch prefixes: `feature/`, `fix/`,
  `refactor/`, `docs/`, `test/`. Conventional commits:
  `<type>(<scope>): <description>`.
- **GitHub repo: Public (D63). Not a template.**
- Create a GitHub issue before starting work, and check for duplicates first.
  Issue titles carry a conventional-commit prefix: `feat(uno-q): ...`,
  `fix(uno-q): ...`.
- Add the `review-requested` label to PRs as a separate step after creation
  to trigger Claude review.
