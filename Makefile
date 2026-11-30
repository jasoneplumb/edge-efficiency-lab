# The repository's quality gate (issue #108). The `ci` job in
# .github/workflows/ci.yml runs `make gate` and nothing else, under each
# Python of its matrix, so this target is the CI gate by construction: when
# `make gate` exits 0 here, each CI run differs only in its Python and its OS.
#
# `make test-pythons` runs the UNO Q suite under each Python of the fixed
# table in tools/test_pythons.py, one JSON line per interpreter, each run
# bounded by faulthandler rather than GNU timeout. Not a CI step: CI's matrix
# is its counterpart there. PYTHONS="/path/a /path/b" replaces the table and
# TIMEOUT_S the per-interpreter limit in seconds.
#
# `make testcount` prints the UNO Q suite's test count, total and per file,
# for this tree (issue #109). docs/VALIDATION.md records "PASS on <commit>",
# not a count, and `make gate` checks that it does (D57).
#
# Every recipe calls `python3` from PATH, as CI does (setup-python puts the
# matrix version there). Recipes stop at the first command that fails, so
# `make gate`'s exit status is the gate's verdict; nothing is piped, filtered
# or echoed over it.

PYTHONS ?=
TIMEOUT_S ?= 600

gate:
	npx --yes markdownlint-cli2
	$(MAKE) -C tools test
	python3 -m unittest discover -s targets/uno-q/tests
	python3 tools/test_pythons.py --selftest

testcount:
	@$(MAKE) --no-print-directory -C tools testcount

test-pythons:
	python3 tools/test_pythons.py --timeout-s $(TIMEOUT_S) $(addprefix --python ,$(PYTHONS))

.PHONY: gate test-pythons testcount
