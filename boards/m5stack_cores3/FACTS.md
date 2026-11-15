# m5stack_cores3 — facts

Measured, not assumed. Unlike `esp32s3_devkitm`, this profile has **both
halves**: the host facts were established against the pinned tree and the bench
facts against a board on the bench on 2026-08-22.

The unit is an M5Stack CoreS3 (full CoreS3, not the SE). Everything below is
unit-specific where a serial appears (D21).

## Unit

| Field | Value |
| --- | --- |
| USB descriptor | `303a:1001`, `USB JTAG/serial debug unit`, Espressif |
| USB serial descriptor | `XX:XX:XX:XX:XX:XX` — the MAC |
| Chip | ESP32-S3 (QFN56) **revision v0.2** |
| Features | Wi-Fi, BT 5 (LE), Dual Core + LP Core, 240 MHz |
| Crystal | 40 MHz |
| USB mode | USB-Serial/JTAG (on-die) |
| Flash | 16 MB, manufacturer `0x46`, device `0x4018` |
| Flash eFuse / strapping | quad (4 data lines) / 3.3 V |

**The USB serial descriptor is the MAC, and it is stable.** `esptool` reported
`MAC: XX:XX:XX:XX:XX:XX` and the USB descriptor carries the same value; the
profile therefore uses `unit_identity: usb-serial` rather than the S2's
`esptool-mac` derivation (D14).

**The descriptor does not identify the board.** The ESP32-H2 on this bench
presents the same `303a:1001`, because the descriptor names the on-die
USB-Serial-JTAG peripheral and not the part (D19). Both were attached at once
during this profile's measurement and were separable only by serial. The
profile pins one.

## Host facts (pinned tree, measured 2026-08-22)

| Fact | Value | How established |
| --- | --- | --- |
| Board exists in Zephyr v4.3.1 | yes — `boards/m5stack/m5stack_cores3`, alongside eight other M5Stack boards | pinned tree |
| SoC / variants | `board.yml`: soc `esp32s3`, variant `se` under cpucluster `procpu` | `board.yml` |
| Toolchain | `xtensa-espressif_esp32s3_zephyr-elf` — the S3's own, already installed for `esp32s3_devkitm` | SDK 0.17.4 |
| Build target used | `m5stack_cores3/esp32s3/procpu` | `west build` |
| `CONFIG_BOARD` | `"m5stack_cores3"` — the bare name, as the boot report confirms | boot report |
| Cross-build of `app` | passes — FLASH 136,140 B of 16,776,960 B (0.81%), iram 11.42%, dram 13.58% | `west build -p always` |
| **Stock console** | **`zephyr,console = &usb_serial` and `&usb_serial { status = "okay"; }` — both upstream** | `m5stack_cores3_procpu_common.dtsi` |
| ROM SHA-256 warning | emitted, same as every other target here | build log |

**No console overlay is required, and none is committed.** This is the first
board on this bench where that is true. The C3, the H2 and the S2 all need
`app/boards/<board>.overlay` to reach a usable console; the CoreS3 chooses
`usb_serial` and enables it in the upstream devicetree, so `app` builds and
talks with no board files at all. `app/boards/` therefore contains nothing for
this board **on purpose** — an empty overlay would be a file that does nothing
and implies something.

D18 still applies to anything this board *does* eventually need. The target is
qualified, so a future overlay must be named
`app/boards/m5stack_cores3_esp32s3_procpu.overlay`; the bare name would be
picked up by nothing and report no error.

## Bench facts (board attached, measured 2026-08-22)

| Fact | Value | How established |
| --- | --- | --- |
| **Unattended flash** | **yes** | `esptool` connected, uploaded its stub and flashed with **no button press**; the board was running application firmware at the time |
| **Post-flash reset** | **works** — `Hard resetting via RTS pin` reboots this part into the new image | after `west flash`, a non-resetting attach read `tick:1` |
| **`--after watchdog-reset`** | **not required** | see above — the flash sequence is one command |
| Console | `usb_serial` on the unit's own port, 115200 | read directly |
| Boot | `*** Booting Zephyr OS build v4.3.1 ***`, then `benchseed:` lines with strictly increasing ticks and `"board":"m5stack_cores3"` | read directly |
| Bootloader | `W: soc_init: Unicore bootloader` | boot log |
| Boot flash config | SPI 80 MHz, DIO, 16 MB, `spi_flash: detected chip: generic` | boot log |
| libc heap | 346 kB | boot log |
| ROM SHA-256 at boot | `SHA-256 comparison failed … Attempting to boot anyway` | boot log |

The SHA-256 line is the same benign condition documented in
`boards/esp32c3_devkitm/FACTS.md`; it is the build's unappended digest, not a
corrupt image. The image's own hash verified on write (`Hash of data verified`).

## Serial discipline — inverts the C3, matches the H2

Measured 2026-08-22 by alternating two opens on the same running board:

| Open | Result |
| --- | --- |
| `dtr = False; rts = False` **before** `open()` | ROM banner, `rst:0x15 (USB_UART_CHIP_RESET)`, ticks restart at **0** — **the board reboots** |
| pyserial defaults, lines untouched | no ROM banner, ticks continue at **9** — attaches to a running board mid-stream |

This is the H2's behaviour, not the C3's: clearing is what resets, and leaving
the lines asserted does **not** park the board in the ROM downloader. The reset
cause string differs from the H2's (`USB_UART_CHIP_RESET` here,
`USB_UART_HPSYS` there), so the two are not the same mechanism reported
identically.

**The profile keeps `clear_dtr_rts_before_open: true` anyway**, for D20's
reason: a gate should observe a boot, not merely liveness. The non-resetting
attach is the right tool for watching a board that is already running, and it
is what established the post-flash fact above — but it is not what the gate
should do.

Do not carry this to another family. Three families on this bench now have
three different answers, and two of them share a USB descriptor.

## Divergences from the other profiles, stated plainly

1. **No console overlay.** Every other profile here needs one. This one does
   not, because upstream already chose and enabled `usb_serial`.
2. **One-command flash.** The C3 and the H2 both follow `west flash` with a
   benign `esptool --after watchdog-reset` op, because west's runner ends in a
   hard reset that is a no-op on a JTAG-only board. On the CoreS3 that hard
   reset **works**, so the second command would be ceremony.
3. **DTR/RTS inverts the C3.** See above.

The first two make this the least ceremonious board on the bench. That is a
measured property of this board, not a simplification anyone chose.

## Not established — needs more than this profile measured

Nothing below has been ruled on, and none of it should be inferred from the
facts above:

- **The bare board target.** Only `m5stack_cores3/esp32s3/procpu` was built.
  Whether a bare `-b m5stack_cores3` is refused was measured on
  `esp32s3_devkitm`, not here; it is a candidate, not a fact for this board.
- **`appcpu`.** The bootloader announces itself as unicore and the gate asserts
  nothing about a second core. Untouched.
- **The `se` variant.** `board.yml` carries it; no SE has been on this bench.
- **PSRAM.** The CoreS3 has 8 MB. This build does not enable it and nothing was
  measured about it.
- **The BMI270 IMU.** Present on the board, **absent from the devicetree**.
  Nothing here has ruled on reaching it, and the board's INT1/INT2 are reported
  no-connect by the schematic — which this bench has not verified itself.
- **Everything else in the board devicetree** — LCD, FT6336 touch, AXP2101
  PMIC and fuel gauge, BM8563 RTC, AW88298 amp, AW9523B expander, SD — is
  enabled upstream and was not exercised. Per D17 the gate asserts liveness;
  other peripherals are facts to record when measured, not assertions.
- **Long-run stability.** The longest observation here is a few seconds.
- **Why this board left the bus.** Between two gate runs on 2026-08-22 the unit
  vanished from USB entirely — no port, nothing in pyserial's view — while the
  H2 on the same hub was untouched, and returned minutes later running `app`.
  The cause is unestablished. What *is* established is the asymmetry: this board
  has an AXP2101 PMIC and a power button and can cut its own rails with the
  cable still in, so **a present cable does not imply a present device here**,
  unlike the C3 and the H2 (D23).

## Status: `proven` (2026-08-22)

Promoted on four green bench runs, all 7 reports with ticks 0–6 (D23):
`--attempt --flash` against a board executing `app`, twice, which is what
establishes unattended flash rather than assuming it; `--attempt` with no flash,
proving the console alone; and one run with **no** `--attempt` after the status
edit, confirming the gate accepts the profile on its own terms.

`proven` means the gate's assertion holds — the board boots, reports, and ticks.
It has never meant more than that (D17), and the "not established" list above is
the larger part of this board.

`tools/testdata/cores3-boot-capture.txt` is the verbatim capture from the
console-only run, and `make -C tools test` parses it host-side.
