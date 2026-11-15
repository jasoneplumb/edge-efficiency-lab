# Changelog

All notable changes to this project are recorded here.

## [Unreleased]

Inception, 2026-11-15. The repository is created from the benchseed template and re-identified as the Edge Efficiency Lab (created as `edge-power-lab` and renamed the same day). No release has been made, and nothing has been measured.

### Added
- `targets/uno-q/`: the UNO Q Power Lab archive, revision 0.1 (2026-11-14), imported verbatim, 10 files. The archive's `README.md` is `targets/uno-q/PROCEDURE.md`; nothing else is renamed and nothing is edited (#1)
- The analyzer's three synthetic tests run in the `ci` job
- `docs/DECISIONS.md` D25: one directory per device under test, under `targets/`
- `SPEC.md`: draft requirements, contracts, invariants and acceptance criteria, derived from the UNO Q Power Lab archive, revision 0.1
- `docs/IMPLEMENTATION_PLAN.md` and `docs/VALIDATION.md`
- Issues #1 to #14: importing the archive, two defects and the test gaps found reading it, checking its cited facts, hardware bring-up, and the three measurement phases

### Changed
- README and CLAUDE.md describe this repository, not the template it came from
- CI is one `ci` job (markdown lint, the inherited smoke-harness host tests, then the UNO Q analyzer's synthetic tests)
- The review workflow is the label-triggered one from visual-analytics-toolkit, with its concurrency group on the job and a prompt for this repository

### Removed
- The review workflow's dispatch path for reviewing a pinned commit, which served a benchloop protocol this repository does not use
