# Host-side tests for the smoke harness. No board, no pyserial — CI runs
# this on ubuntu (ci.yml `ci` job). The captures are verbatim board output
# from the bench runs that validated the harness; if one needs reformatting
# to read well, it needs a note saying so instead.
#
# testdata/s2-bridge-silent-capture.txt is the one exception, and is derived,
# not verbatim: it is s2-via-bridge-capture.txt with the single `bridge:`
# line removed. It exists so the bridge assertion is proven able to FAIL —
# valid target reports with a silent bridge must not pass (D12). A capture
# that can only go green tests nothing.
#
# None of the capture tests reads a board profile: the expected board name is
# passed with --board. The profiles (boards/) were removed in D26, so the last
# test asserts what bench mode does without one — exit 2 and a structured
# `profile-not-found`, not a traceback and not a generic exception name.
#
# check_ids.py checks the repository's D-, REQ- and AC- numbers (D56): its
# self-test plants each fault it looks for, then the real tree must pass.
#
# testcount.py keeps test counts out of docs/VALIDATION.md's entries from its
# issue #109 section on (D57): its self-test plants a count and a load
# failure, then the record must pass. `make testcount` prints the UNO Q
# suite's count for this tree as JSON, when one is wanted.
#
# scan_trials.py fails on a MAC address, an SSH fingerprint or key, a
# /Users/ path, or $UNOQ_SUDO's value in the committed trial records; its
# self-test plants each one first. The firmware helper's self-test checks the
# FQBN table and every refusal of targets/uno-q/firmware/arduino.py against a
# fake arduino-cli (issue #110); nothing here compiles or uploads a sketch.
# mutate.py runs a spec of single mutations in a copy of the tree, for D5's
# "show the new test can fail" (D58). The suite is not mutated here: only its
# self-test runs, which plants a killed, a survived, a hung and a stale
# mutation in a scratch tree and checks the scratch tree is never written.

test:
	python3 smoke.py --selftest
	python3 smoke.py --capture testdata/c3-boot-capture.txt --board esp32c3_devkitm
	python3 smoke.py --capture testdata/h2-boot-capture.txt --board esp32h2_devkitm
	python3 smoke.py --capture testdata/cores3-boot-capture.txt --board m5stack_cores3
	python3 smoke.py --capture testdata/s2-via-bridge-capture.txt --board adafruit_feather_esp32s2_tft --via-bridge
	! python3 smoke.py --capture testdata/s2-bridge-silent-capture.txt --board adafruit_feather_esp32s2_tft --via-bridge
	out=$$(python3 smoke.py --profile no-such-profile); test $$? -eq 2 && echo "$$out" | grep -q '"error": "profile-not-found"'
	python3 check_ids.py --selftest
	python3 check_ids.py
	python3 testcount.py --selftest
	python3 testcount.py --check ../docs/VALIDATION.md
	python3 scan_trials.py --selftest
	python3 scan_trials.py
	python3 ../targets/uno-q/firmware/arduino.py --selftest
	python3 mutate.py --selftest

testcount:
	@python3 testcount.py

.PHONY: test testcount
