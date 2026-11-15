# esp32h2_devkitm — facts

Measured, not assumed. Family facts transfer to any ESP32-H2 reached over the
on-die USB-Serial-JTAG; unit facts belong to this bench's board and must be
re-measured per unit.

**The board on this bench is a Waveshare ESP32-H2-Zero, built against Zephyr's
`esp32h2_devkitm`.** Zephyr v4.3.1 ships no Waveshare H2 board and the SoC is
the same part. Everything recorded here was measured through the USB-C
connector, which on this board goes straight to the chip's USB-Serial-JTAG —
a SoC path, not a board-routed one, which is why the substitution holds for
the console. It does **not** hold for pin assignments or the partition layout:
those are DevKitM values that nothing on this bench has ruled on.

## Family facts (ESP32-H2, USB-Serial-JTAG)

| Fact | Value | How established |
| --- | --- | --- |
| USB interface | on-die USB-Serial-JTAG, VID `0x303A` PID `0x1001` — **the same descriptor the C3 presents** | `ioreg -p IOUSB` and pyserial, 2026-08-21 |
| Chip | single-core RISC-V @96MHz, 32MHz crystal | `esptool chip-id` |
| Radios | BT 5 (LE) and IEEE 802.15.4. **No Wi-Fi** | `esptool chip-id` feature list |
| Board target | **bare** `esp32h2_devkitm` — single-core, no qualifier | `board.yml` declares one SoC with no cpuclusters; `west build -b esp32h2_devkitm` succeeds |
| Board-file naming | `app/boards/esp32h2_devkitm.overlay` / `.conf` — the bare form, and it fires | **measured**: build reports `Found devicetree overlay: …/esp32h2_devkitm.overlay` and `Merged configuration …/esp32h2_devkitm.conf`. The S3's D18 trap does not apply to this part |
| Toolchain | `riscv64-zephyr-elf` — **shared with the C3**, no new SDK install | cross-build passed on a bench whose only RISC-V toolchain was the C3's |
| Stock console | `zephyr,console = &uart0` → GPIO24 TX / GPIO23 RX; `usb_serial` `status = "disabled"` | board dts and pinctrl dtsi |
| Console device | `usb_serial`, chosen in `app/boards/esp32h2_devkitm.overlay` | without it the firmware boots and prints into unconnected pins — the C3's situation exactly |
| `CONFIG_SERIAL_ESP32_USB` | **exists and applies to this family**, `default y` once the DT node is enabled | `drivers/serial/Kconfig.esp32`; the symbol depends on `DT_HAS_ESPRESSIF_ESP32_USB_SERIAL_ENABLED`, which the overlay satisfies |
| Unattended reset into download mode | works from a **running app** — no button press | **measured** 2026-08-21: `tools/smoke.py --flash` re-flashed a board that was executing `app`, and passed |
| Reset out of download mode | `esptool --after watchdog-reset` | same two-command flash sequence the C3 uses |
| DTR/RTS on open | **clearing them before `open()` resets the board. Leaving pyserial's defaults asserted does not, and does not park the board in the ROM downloader either.** | **measured** 2026-08-21, 2 trials each way — see below |
| Boot path | `ESP Simple boot` — no second-stage bootloader; SPI 64MHz DIO | boot capture |
| ROM image-integrity check | fails and boots anyway, same as the C3: `SHA-256 comparison failed:` with a real `Calculated:` digest against a near-zero `Expected:` field, then `Attempting to boot anyway...` | boot capture, 2026-08-21; the build log carries the cause — `SHA256 digest is not appended` |

### The DTR/RTS behaviour is not the C3's

This is the fact most likely to be assumed wrong, so it was measured rather
than inherited. Four trials, alternating, on a board running `app`:

| Open style | Board reset? | First tick seen | Reset cause line |
| --- | --- | --- | --- |
| `dtr = False; rts = False` before `open()` | **yes**, 2/2 | 0 | `rst:0x15 (USB_UART_HPSYS)` |
| pyserial defaults (DTR/RTS asserted) | **no**, 2/2 | 7, continuing | none — no ROM banner at all |

Two things follow, and both differ from what the C3 profile records:

- **The reset is caused by the clearing, not by the connection.** The C3's
  facts attribute the reboot to opening the port itself. On the H2 an open
  that leaves the lines alone attaches to a running board and reads it
  mid-stream, ticks continuing across the connect.
- **Not clearing them does not strand the board in the downloader.** On the C3
  that is the documented failure — a console that boots once and goes quiet.
  It did not happen here in either trial.

Whether the C3's own fact is mis-attributed in the same way — the reset caused
by the clearing rather than the connect — has **not** been re-measured. The C3
was not on the bench for this work, and nothing here licenses editing its
facts. Recorded as an open question, not as a correction.

The profile keeps `clear_dtr_rts_before_open: true` anyway, deliberately: the
gate exists to prove the board *boots*, and a reset-on-open makes it observe a
boot from tick 0 every run rather than whatever the board happened to be doing
(D20). The asserted-DTR open is the measured way to attach to a running board
without disturbing it, which is a capability the C3 does not appear to have.

## Unit facts (Waveshare ESP32-H2-Zero on this bench — re-measure on a new unit)

| Fact | Value | How established |
| --- | --- | --- |
| USB serial number | `XX:XX:XX:XX:XX:XX` — **is** the MAC, as on the C3 | pyserial descriptor; matches `esptool chip-id` BASE MAC |
| Unit identity source | `usb-serial` — the descriptor is a real identity on this family, unlike the S2 (D14) | descriptor and chip MAC agree |
| Chip revision | v1.2 | `esptool chip-id` |
| Flash | 4 MB, manufacturer `c8` device `4016`; Zephyr's `spi_flash` reports `detected chip: gd` | `esptool flash-id` and boot capture |
| Serial device name | `/dev/cu.usbmodem14401` — **do not key on it** (D12) | it is the name the C3 was also seen under on 2026-08-19 |
| Flash backup (factory) | `~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX-factory-2026-08-21.bin`, SHA-256 `41395640e7193a3c8cc47ef3342e75e68a846e4c0174955bdcb2fbd84e13efe0` | `esptool read-flash`, 2026-08-21, taken **before** the first write (D13); 989,352 non-`0x00`/`0xFF` bytes and an `0xe9` image magic at offset 0, so it captured the shipped firmware rather than a blank read |
| Firmware on this unit | **`app`** — flashed 2026-08-21 over the factory image | `tools/smoke.py --flash --attempt` passed twice: 7 reports (ticks 0–6) and 6 reports (ticks 0–5) |

## It collides with the C3 on the bus

Both parts present `303a:1001`. `bench.find_port` requires exactly one match
and raises a structured `port-resolution` error otherwise, so with both boards
attached the **C3's** proven gate fails — for a reason that has nothing to do
with the C3. Both profiles now pin `serial` (D19). The serials are distinct:
C3 `XX:XX:XX:XX:XX:XX`, H2 `XX:XX:XX:XX:XX:XX`.

This is the collision the S3 profile predicted in the abstract. It arrived from
a different part than expected.

## Not established — needs measurement

- **The Waveshare Zero's pin map.** GPIO assignments, the RGB LED, and the
  partition layout are DevKitM values carried over unverified. Only the console
  path has been ruled on, and only because it is a SoC path.
- **`uart0` on GPIO24/23.** Never wired up — the overlay routes the console
  away from it before it is ever used.
- **BLE and 802.15.4.** Untouched. The gate asserts liveness and nothing else
  (D17).
- **The `lp_ram_seg` / LP core.** The build reserves 4 KB and uses none of it.
- **Whether the C3's reboot-on-open is the same mechanism** as the H2's, as
  above.
