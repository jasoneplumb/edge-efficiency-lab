# adafruit_feather_esp32s2_tft — facts

**Status: `proven`.** Flash path measured 2026-08-10. The console became
observable 2026-08-19 through a C3 UART bridge (see *Console path* below),
and on the same date the profile passed the **full smoke gate on this
bench** — flash and console assertion in one invocation (D11, D15):

```json
{"assertion": "alive", "pass": true, "flashed": true, "bridge_up": true,
 "ticks": [1, 2, 3, 4, 5, 6, 7, 8, 9],
 "console_via_bridge": "esp32c3_devkitm"}
```

Ticks beginning at 1 are the point: the board was written and rebooted
within the gate run, not read while already running. **The gate requires the
bridge** — this profile cannot be gated without a C3 carrying `bridge/`, and
it has no unattended flash path (attended BOOT-hold entry), so it cannot run
unattended loops (D4).

## Toolchain facts (established against the pinned Zephyr, 2026-08-10)

| Fact | Value | How established |
| --- | --- | --- |
| Zephyr board name | `adafruit_feather_esp32s2_tft` | `west boards` under the pinned v4.3.1, then a successful cross-build |
| Cross-build | passes with no S2-specific app config | `west build -b adafruit_feather_esp32s2_tft app` |
| SDK toolchain | Xtensa — `xtensa-espressif_esp32s2_zephyr-elf`, installed separately | `setup.sh -t xtensa-espressif_esp32s2_zephyr-elf` (see CLAUDE.md Toolchain) |
| Console | **`uart1` on the feather connector RX/TX — not USB.** USB-OTG/USB-CDC is unsupported for ESP32-S2 in this Zephyr | the board's own devicetree comment, citing Zephyr issue #29394 |
| Console pins (TFT variant) | **TX = GPIO1, RX = GPIO2**, 115200 8N1 | `adafruit_feather_esp32s2_tft.dts` redefines `uart1_default` inside `&pinctrl`, overriding the family's GPIO39/38; speed from `..._common.dtsi`. The TFT `.dts` wins — read both before wiring |
| Header labels | the GPIO1/GPIO2 pins are the ones silkscreened **TX** / **RX** | `feather_connector_tft.dtsi` gpio-map |

**The consequence, stated plainly:** under the pinned toolchain, a Zephyr
firmware on this board has **no console over its USB cable**, and — measured
below — no USB presence at all. Observing the boot report requires an
external adapter on the RX/TX pins, or a bridge board. A skipped assertion is
reported as skipped, never folded into a pass.

## Family facts (ESP32-S2, native USB) — measured on the bench unit

| Fact | Value | How established |
| --- | --- | --- |
| USB enumeration while firmware runs | **none** — no device on the bus at all, under **either** Zephyr or ESP-IDF | **measured** 2026-08-10 (Zephyr, two scans); re-measured 2026-08-19 with an ESP-IDF app running — port list showed only the bridge |
| ROM downloader over native USB | works — enumerates as product `ESP32-S2`, VID `0x303a` PID `0x0002`, USB-CDC | **measured** — esptool connected, stub ran, read and wrote flash |
| USB serial-number descriptor in download mode | **unusable as unit identity — three different answers.** 2026-08-10: **absent** (`ioreg`). 2026-08-19: the MAC `XX:XX:XX:XX:XX:XX` (pyserial). 2026-08-19, later the same day: **`"0"`** (pyserial, downloader entered by BOOT-hold) | all three **measured**. No longer merely unreconciled: a value that varies across sessions identifies nothing. Unit identity on this family comes from the chip — `esptool read-mac` — and the profile says so via `unit_identity: esptool-mac` (D14). This governed whether the harness would write the board, so it was not cosmetic |
| Re-entering the downloader with a valid app on flash | **works — hold BOOT, tap RESET, release BOOT** (attended) | **measured** 2026-08-19 on this unit, with an ESP-IDF app on flash; the downloader enumerated and esptool read 4 MB. Supersedes the earlier TBD |
| Reset out of download mode | watchdog reset works; `west flash`'s own terminating reset **sufficed** (no follow-up esptool op needed, unlike the C3) | **measured** — board left the downloader after `west flash`, confirmed again 2026-08-19 |
| Firmware execution under Zephyr | **verified** — boot report observed through the bridge | **measured** 2026-08-19; see *Console path* |

## Unit facts (this bench unit, MAC `XX:XX:XX:XX:XX:XX`)

| Fact | Value | How established |
| --- | --- | --- |
| Chip | ESP32-S2FNR2, revision v0.0, single core 240MHz | `esptool flash-id` |
| Flash | 4 MB **embedded**, quad, 3.3V | `esptool flash-id` |
| PSRAM | 2 MB embedded | `esptool flash-id` |
| Crystal | 40 MHz | `esptool flash-id` |
| Downloader serial device | **not stable — do not key on the name.** Seen as `/dev/cu.usbmodem01` (2026-08-10) and `/dev/cu.usbmodem14301` (2026-08-19); the name renumbers as devices enumerate | **measured** — on 2026-08-19 the C3 and S2 swapped names mid-session, which sent an esptool op to the wrong board. Resolve by VID/PID/serial instead (D12) |
| Display controller (ST7789 expected) | **permanently unmeasurable on this unit** — the panel is faulty (see *Display* below), so no stack can confirm what controller is behind it. The `cue_tft: ST7789 up` line was a foreign firmware rendering into the same dead panel | **measured** 2026-08-19 |
| TFT panel | **faulty** — backlight lights, no image under Zephyr, upstream's sample, or CircuitPython 10.2.1 | **measured** 2026-08-19; see *Display* below |

## Flash contents and backups

| When | Contents | Backup |
| --- | --- | --- |
| 2026-08-10, first contact | **fully erased — 4 MB of 0xFF**; no factory firmware, **no TinyUF2** (the 1200-baud-touch path does not exist on this unit) | `XX-XX-XX-XX-XX-XX.bin`, SHA-256 `cd3517473707d59c3d915b52a3e16213cadce80d9ffb2b4371958fb7acb51a08`; non-0xFF count = 0 |
| 2026-08-19, before reflash | an **ESP-IDF v5.5.4** application built 2026-08-13, app tag `cue_tft`, driving an ST7789 — not benchseed firmware | `XX-XX-XX-XX-XX-XX-cue-tft-2026-08-19.bin`, SHA-256 `f2e61793c38da148f13809c3e786d5ed44055f3092ce4643105ea6c1f2e5e70c`; 264,678 non-0xFF bytes (6.31%) |

Both live outside the repo under `~/benchseed-flash-backup/`. The unit had
been reflashed with unrelated firmware between the two dates, so **the
recipe's one-backup-per-unit naming is insufficient** — identity alone does
not say *when*. The 2026-08-19 file carries a date suffix for that reason
(D12).

Restoring the ESP-IDF firmware, if wanted:

```bash
esptool --port <resolved-by-descriptor> write-flash 0x0 \
  ~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX-cue-tft-2026-08-19.bin
```

## Console path (measured 2026-08-19)

The console is read through an **ESP32-C3 running `bridge/`** — a bench
instrument, not application firmware, that forwards every byte arriving on
its `uart0` out its USB-Serial-JTAG console verbatim.

| Wire | From | To |
| --- | --- | --- |
| console TX | S2 header **TX** (GPIO1) | C3 **GPIO20** (uart0 RX) |
| ground | S2 **GND** | C3 **GND** |

Listen-only: the S2's RX is left unconnected, and **no power pin is joined** —
each board takes power from its own USB cable. 115200 8N1 on both ends.

Captured verbatim through this path, with both boards identified by USB
descriptor:

```text
bridge: {"report":"bridge-up","board":"esp32c3_devkitm","input":"uart0"}
benchseed: {"report":"alive","board":"adafruit_feather_esp32s2_tft","tick":11}
benchseed: {"report":"alive","board":"adafruit_feather_esp32s2_tft","tick":12}
```

The `bridge-up` line is the localization signal: its presence with target
silence means a dead target or a bad wire, its absence means a dead bridge.
Because the S2 has **no USB presence of its own**, any `benchseed:` line
arriving on the bridge's port can only have travelled the wire — which is
what makes this capture proof of execution rather than of enumeration.

## Display — this unit's panel is faulty (measured 2026-08-19)

**The TFT does not display anything, under any firmware tried, including
Adafruit's own.** The backlight lights; the panel never shows an image. The
fault is in the hardware of this unit, not in Zephyr's board support.

The evidence, in the order it was gathered:

| Step | Result |
| --- | --- |
| Board ships the panel node | `st7789v_tft` is `status = "disabled"` in `adafruit_feather_esp32s2_tft.dts` — nothing drives it unless an app enables it |
| The board doc's own TFT test | **fails to compile**: `samples/drivers/display` (and the lvgl sample the doc names) die with `__device_dts_ord_26 undeclared`, because the sample never enables the disabled node. A real upstream defect, unrelated to this unit's fault |
| Enable the node, paint RGB bands from our firmware | `ready:true`, `write_rc:0`, `blank_rc:0` — **dark** |
| Power the rail before driver init (GPIO21 hog) | **dark** |
| Upstream's `samples/drivers/display`, unmodified | **dark** |
| Chip select as `cs-gpios` GPIO7 instead of pinctrl `SPIM2_CSEL` | **dark** |
| **CircuitPython 10.2.1** (vendor stack): `board.DISPLAY` = 240x135, brightness set, `displayio` reports `painted: ok` | **dark** |

The last row is the one that settles it. Adafruit's own stack, on Adafruit's
own board, handling `TFT_I2C_POWER` and backlight itself, renders without
error into a panel that shows nothing.

Pin assignments were verified against Adafruit's Arduino variant header
(`TFT_CS 7`, `TFT_DC 39`, `TFT_RST 40`, `TFT_BACKLITE 45`,
`TFT_I2C_POWER 21`, SCK 36 / MOSI 35 / MISO 37) and **every one matches**
Zephyr's board definition. The pinout was never the problem.

**Why no firmware could detect this.** The board declares the MIPI-DBI bus
`write-only` — no MISO reaches the panel — so every write returns 0 whether
or not a controller is listening. On this board a display API cannot fail,
which is precisely why `ready:true` must never be recorded as evidence that
a panel works.

**Consequence for the profile:** the ST7789 controller is **unmeasurable on
this unit** and stays a candidate permanently. It cannot be promoted here by
any means, and a descendant should not read the `cue_tft: ST7789 up` line as
confirmation — that firmware was rendering into the same dead panel.

**Method note, recorded because it cost four rounds:** Zephyr was debugged
for four iterations on the unexamined assumption that the hardware worked.
Testing a known-good vendor stack *first* would have cost one flash. When a
peripheral cannot be read back, establish that it works under *any* stack
before attributing failure to the one under test.

The display code was **reverted** rather than kept. A template that ships
`"ready":true` for a panel that displays nothing hands every descendant a
false positive, which is the failure this repo exists to prevent (D16).

## Other peripherals (surveyed 2026-08-19)

Surveyed by the rule the display cost us (D16): a peripheral is worth
reporting on only if it can be **read back**. Everything write-only on this
board returns success whether or not anything is listening.

| Peripheral | Reads back? | Status on this bench |
| --- | --- | --- |
| **Core temperature** (`coretemp`, `espressif,esp32-temp`) | **yes** | **works — measured.** 24.29 °C ambient; rose monotonically to 28.29 °C under a fingertip and fell after. Driver re-reads the hardware on every `sample_fetch` (no caching). **Quantization is 1.00 °C** — steps of exactly 1, with a constant `.29` offset — so ambient drift is invisible. Node is `status = "disabled"` in the SoC dtsi; an overlay enables it. Exists identically on the C3 |
| **PSRAM** (`psram0`, 2 MB embedded) | yes, in principle | **blocked upstream** — see below |
| **TRNG** (`trng0`) | yes | untried; a stuck-output check would be meaningful |
| **User button** (`sw0`) | yes | needs a human press — unusable in unattended loops (D4) |
| **NeoPixel** (`led_strip`, WS2812) | **no** | write-only; would repeat the display's trap |
| **Red LED** (`led0`), **TFT backlight** (`led1`) | **no** | write-only; same |
| **Fuel gauge** | would, over I²C | **not in the devicetree** — the board doc mentions it, no node declares it; also needs a battery |

**PSRAM is blocked by a second board-definition defect.** The board includes
`<espressif/esp32s2/esp32s2_wroom.dtsi>` — a module with **no PSRAM** — so
`psram0` keeps the SoC default `size = <0x0>` and any SPIRAM heap fails to
link (`External SPIRAM overflowed`). The silicon here is **ESP32-S2FNR2**
with 2 MB embedded PSRAM (`esptool flash-id`), which is the `esp32s2_fn4r2`
variant. Overriding `psram0`'s size satisfies the linker, but enabling
`CONFIG_ESP_SPIRAM` then leaves the board **unable to reach its console at
all** — mode, pins and clock come from the variant include, not from the
size. Fixing it means re-declaring the SoC variant, which does not belong in
an app overlay. **Measured 2026-08-19.**

So this board definition carries two independent defects, both found here
and neither caused by this unit: the panel node ships `disabled` with sample
code that cannot compile, and the module variant is misdeclared.

**None of these is wired into the gate**, deliberately. The core temperature
sensor passes the readability test but a 1 °C-resolution die reading on a
bench board would fail essentially never, and when it did it would be
reporting on the room. Every assertion in a template is inherited by every
descendant; this profile asserts liveness, and records the rest as facts.

## Console adapters ruled out

| Candidate | Verdict | Evidence (2026-08-19) |
| --- | --- | --- |
| **Jeff Probe** (Flirc; Black Magic Probe firmware v1.6.2, SAMD, VID `1d50` PID `6018`) | **does not work as a UART adapter on this bench** | Enumerates two CDC nodes: the first answers GDB RSP (`qSupported`, `monitor version`) and is the GDB server; the second is the aux UART by elimination. A TX/RX loopback on its 4-pin serial header never echoed — with DTR asserted and cleared, with `convert_tdio` both `disabled` and `enabled`, and with the jumper wire itself continuity-tested good. Under continuous `0x55` traffic no pin on the serial header rose above 12 mV against a USB-shell ground |

Not established, and not worth re-deriving without new information: whether
the probe's UART works on other hardware, or which of its pins carry it. The
useful fact for this bench is only that it did not carry a byte here.
