# benchseed

> A proven bench, distilled to a starting point.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Zephyr](https://img.shields.io/badge/RTOS-Zephyr-blue.svg)](https://zephyrproject.org)
[![Targets](https://img.shields.io/badge/target-ESP32--C3%20%7C%20ESP32--S2%20%7C%20ESP32--S3%20%7C%20ESP32--H2-grey.svg)](boards)
[![Template](https://img.shields.io/badge/GitHub-template-green.svg)](https://github.com/new?template_owner=jasoneplumb&template_name=benchseed)

Private GitHub **template** repository for ESP32 projects on this bench.
Descended from [benchloop](https://github.com/jasoneplumb/benchloop), which
proved an agentic hardware loop and was archived with its evidence; benchseed
carries forward what that bench taught — toolchain pins, per-board serial
discipline, flash recipes, structured-failure output — without the
demonstration apparatus that proved it.

## The claim

A new ESP32 project goes from `gh repo create --template` to agent-authored
firmware running on the board **in one sitting**, because every fact the bench
already ruled on is recorded in a board profile instead of being re-derived.

This claim needs no committed evidence: it is verified intrinsically by the
first follow-on project. Either the sitting suffices or it does not.

## Quickstart

```bash
gh repo create <name> --template jasoneplumb/benchseed --private --clone
cd <name>

export PATH="$HOME/zephyrproject/.venv/bin:$PATH"
export ZEPHYR_BASE=$HOME/zephyrproject/zephyr
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=$HOME/zephyr-sdk-0.17.4

west build -p always -b esp32c3_devkitm app -d /tmp/<name>-app
```

Then flash per the board's recipe in `boards/<profile>/RECIPE.md`.

## Board profiles

| Profile | Status | Unattended flash |
| --- | --- | --- |
| `esp32c3_devkitm` | proven — bench-validated by `tools/smoke.py` | yes — esptool via on-die USB-Serial-JTAG |
| `adafruit_feather_esp32s2_tft` | proven — console read through a C3 running `bridge/`; the board itself has no USB presence at all under the pinned Zephyr, so its console is `uart1` and never the USB cable | via ROM downloader; entry is automatic only while flash is empty/invalid (BOOT-hold otherwise, attended) |
| `esp32h2_devkitm` | proven — bench-validated by `tools/smoke.py`. Board on the bench is a Waveshare ESP32-H2-Zero; console over on-die USB-Serial-JTAG. **Shares the C3's `303a:1001` descriptor**, so both profiles pin a serial (D19), and its DTR/RTS behaviour inverts the C3's (D20) | yes — esptool resets a running app into download mode, no button press |
| `esp32s3_devkitm` | unproven — host half only (D10): toolchain and cross-build measured, no board has been on the bench | not established |
| `m5stack_cores3` | proven — bench-validated by `tools/smoke.py` (D23). Board on the bench is an M5Stack CoreS3. The only profile here needing **no console overlay**, because upstream already chooses and enables `usb_serial`. Its DTR/RTS behaviour inverts the C3's and matches the H2's (D20), and it shares the same `303a:1001` descriptor, so it pins a serial (D19) | yes — esptool enters download mode on a running app with no button press, and west's hard reset actually works, so the flash is **one command** |

A profile is `boards/<profile>/FACTS.md` (measured, not assumed) plus
`RECIPE.md` (how to flash and reach the console). The devicetree overlay and
board-specific Kconfig live in `app/boards/`, where Zephyr applies them
automatically. Whether flash is unattended is a **recorded property** of each
profile, not a requirement of the template.

## `bridge/` — reading a board the host cannot reach

A board with no console the host can see is read through another board, not
marked unobservable. `bridge/` is bench instrument firmware, not application
firmware: built for the C3, it forwards every byte arriving on `uart0` out the
USB-Serial-JTAG console verbatim — interpreting nothing, so a capture taken
through it stays a verbatim capture of the target — and announces itself once
at boot with a `"bridge: "` line. That line is what localizes a fault: present
with no target output means the target or the wire; absent means the bridge.

This is how the S2 profile earns `proven`. The cost is that a C3 carrying
`bridge/` is not an app board while it does so — its own gate stays red until
`app` is reflashed, and a bench with one C3 can read the target or gate the
C3, not both.

## What this is not

- Not benchloop. No RFCs, no evidence directories, no coverage protocol, no
  self-hosted runner. Decisions land in [docs/DECISIONS.md](docs/DECISIONS.md).
- Not a claim about hardware behaviour. The template firmware proves boot and
  console reachability, nothing more.
- Not board-agnostic. The bench (Intel Mac x86_64) pins the toolchain, and
  every profile is measured on this bench.
