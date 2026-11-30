# Build and upload the UNO Q sketches (issue #110). Each target runs
# arduino.py, which holds the one table of FQBNs and pinned versions, and
# prints its one JSON verdict; arduino-cli's own output goes to stderr.
#
#   make deps                          update both indexes, install the pinned
#                                      core and libraries, check them
#   make check                         the installed versions against the pins
#   make compile [SKETCH=name]         check, then build into build/<name>
#                                      (both sketches when SKETCH is not set)
#   make upload SKETCH=name SERIAL=s   upload build/<name> to the one port
#                                      whose USB serial number is s (D12)
#   make fqbn SKETCH=name              print the sketch's FQBN
#
# SKETCH is uno_q_wake (Startup mode Immediate) or uno_q_wake_bridge (Wait
# for Linux, D47). ARDUINO_CLI names another arduino-cli. CI runs none of
# these: `make -C tools test` runs `arduino.py --selftest`, against a fake.
# An upload contacts the board, so it is a bench step, run by the operator.

PYTHON ?= python3
HELPER := $(dir $(lastword $(MAKEFILE_LIST)))arduino.py
SKETCH ?=
SERIAL ?=

deps check:
	$(PYTHON) $(HELPER) $@

compile:
	$(PYTHON) $(HELPER) compile $(SKETCH)

upload:
	$(PYTHON) $(HELPER) upload $(SKETCH) --serial "$(SERIAL)"

fqbn:
	$(PYTHON) $(HELPER) fqbn $(SKETCH)

.PHONY: deps check compile upload fqbn
