# Implementation plan

State as of 2026-11-15 (inception, no release). The work is ordered so that nothing is wired before its cited facts are checked, and no energy number is reported before the recorder that produced it has been characterized.

## Done

- **Repository.** Created from the benchseed template, re-identified, with CI and the label-triggered review workflow.
- **Specification.** `SPEC.md` drafted from the UNO Q Power Lab archive, revision 0.1.
- **First reading of the archive.** Its three synthetic tests pass and its Python files parse (`docs/VALIDATION.md`). Two defects and the test gaps are filed as #3, #4 and #5.

## Next

In order. Each phase ends with a dated entry in `docs/VALIDATION.md`.

1. **Phase 1: import and host-side correctness.** No hardware.
   - Import the archive verbatim (#1).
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

Listed in `SPEC.md`. The two that shape the tree are where the first experiment sits (#1) and what the inherited ESP32 bench is for (#2); both should be settled before the import lands.
