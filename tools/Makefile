# Host-side tests for the smoke harness. No board, no pyserial — CI runs
# this on ubuntu (ci.yml `tools` job). The captures are verbatim board output
# from the bench runs that validated the harness; if one needs reformatting
# to read well, it needs a note saying so instead.
#
# testdata/s2-bridge-silent-capture.txt is the one exception, and is derived,
# not verbatim: it is s2-via-bridge-capture.txt with the single `bridge:`
# line removed. It exists so the bridge assertion is proven able to FAIL —
# valid target reports with a silent bridge must not pass (D12). A capture
# that can only go green tests nothing.

test:
	python3 smoke.py --selftest
	python3 smoke.py --capture testdata/c3-boot-capture.txt --board esp32c3_devkitm
	python3 smoke.py --capture testdata/h2-boot-capture.txt --board esp32h2_devkitm
	python3 smoke.py --capture testdata/cores3-boot-capture.txt --board m5stack_cores3
	python3 smoke.py --capture testdata/s2-via-bridge-capture.txt --board adafruit_feather_esp32s2_tft --via-bridge
	! python3 smoke.py --capture testdata/s2-bridge-silent-capture.txt --board adafruit_feather_esp32s2_tft --via-bridge

.PHONY: test
