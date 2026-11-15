# Implementation plan

State as of 2026-11-15 (archive imported, no release). The work is ordered so that nothing is wired before its cited facts are checked, and no energy number is reported before the recorder that produced it has been characterized.

## Done

- **Repository.** Created from the benchseed template, re-identified, with CI and the label-triggered review workflow.
- **Specification.** `SPEC.md` drafted from the UNO Q Power Lab archive, revision 0.1.
- **First reading of the archive.** Its three synthetic tests pass and its Python files parse (`docs/VALIDATION.md`). Two defects and the test gaps are filed as #3, #4 and #5.
- **Import (#1).** The archive is in `targets/uno-q/`, byte for byte, with its README renamed to `PROCEDURE.md`. Its three synthetic tests run in the `ci` job. Nothing in it is fixed yet.
- **Inherited bench (#2).** `app/`, `bridge/` and `boards/` are removed; `tools/` is kept as bench practice and its host tests still run in the `ci` job (D26). The license stays Apache-2.0.

## Next

In order. Each phase ends with a dated entry in `docs/VALIDATION.md`.

1. **Phase 1: host-side correctness.** No hardware. Each change is a diff against the import.
   - Fix the analyzer's handling of parse errors (#3) and the recorder's handling of a lost serial port (#4).
   - Extend the tests to every rule that can invalidate a window (#5).
   - Check the archive's cited facts against their sources (#6).
2. **Phase 2: bring-up.** Each step is measured before the next depends on it.
   - Build the fixture and calibrate the INA228 (#7).
   - Bring up the Pico 2 recorder and measure its timing (#8).
   - Bring up the STM32 wake sketch (#9).
   - Survey the Linux image: sleep states and the wake key (#10).
3. **Phase 3: measurement.**
   - Idle baseline and external wake (#11).
   - Microcontroller wake and STM32 continuity (#12).
   - Endurance runs and negative controls (#13).
4. **Phase 4, deferred: unattended cycling**, once a recovery path has been proven by hand (#14).

## Open decisions

Listed in `SPEC.md`. Where the first experiment sits is settled: `targets/uno-q/`, one directory per device under test (D25). What the inherited ESP32 bench is for is settled too: it is removed, and `tools/` is kept as bench practice (D26).
