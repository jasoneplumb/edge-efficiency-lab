# esp32c3_devkitm — facts

Measured, not assumed. Family facts transfer to any ESP32-C3 with the on-die
USB-Serial-JTAG; unit facts belong to benchloop's bench board and must be
re-measured per unit.

## Family facts (ESP32-C3, USB-Serial-JTAG)

| Fact | Value | How established |
| --- | --- | --- |
| USB interface | on-die USB-Serial-JTAG, VID `0x303A` PID `0x1001` | `ioreg -p IOUSB`, benchloop bench |
| Unattended reset into download mode | works — no button press | `esptool flash-id` reached and reset the board, benchloop bench |
| Reset out of download mode | requires `esptool --after watchdog-reset`; `hard-reset` is a no-op | no physical RTS→EN wire on a JTAG-only board, benchloop bench |
| DTR/RTS on open | select **download mode**, not flow control — clear both before `open()` | benchloop bench; symptom is a console that boots once then goes quiet |
| Opening the console | **reboots the MCU** on every host connect | ESP-ROM banner on every connect with no reset issued, benchloop bench |
| Console device | `usb_serial` in devicetree, chosen in `app/boards/esp32c3_devkitm.overlay` | stock dts chooses `uart0`; see overlay header |
| ROM image-integrity check | **fails on every Zephyr image flashed here, and the ROM boots anyway.** `SHA-256 comparison failed:` with a real `Calculated:` digest against an `Expected:` field that is near-zero, then `Attempting to boot anyway...` | **measured** 2026-08-20 on two flashed images — `bridge/` and `app` — each with a different calculated digest and the same empty expected field |
| Why it fails | **esptool never appends the digest.** `SHA256 digest is not appended` in the build log of every target here | **measured** 2026-08-20, esptool 5.3.1 via Zephyr's image step; see below |

**Cause: the digest is never written.** esptool 5.3.1, run by Zephyr's
image-generation step, says so itself at build time — the line is in the build
log of every target this repo has, `app` for both boards and `bridge/`:

```text
Image has only RAM segments visible. ROM segments are hidden and
SHA256 digest is not appended.
```

So the ROM verifies a digest slot that was never populated, reads whatever
happens to be there — zeros with one stray word — and compares it against the
digest it computed. The mismatch is arithmetic on an empty field, not a
corrupted image. That the failure appears on every image, while the calculated
digest differs per image, is the same fact seen from the board's end.

It is **not** a fault in any image: both boards boot and both gates pass. It is
recorded so a descendant meeting `SHA-256 comparison failed` on a working board
does not lose an afternoon deciding whether the board is broken — and so nobody
tries to fix it in firmware, where the cause does not live. It is not wired into
the gate (D17): the gate asserts liveness, and this warning is not something a
red build would tell anyone to act on.

**Not established:** whether the digest can be made to appear — an esptool
invocation flag, a Zephyr Kconfig, or neither. Nothing on this bench needs it,
so nothing has ruled on it.

## Unit facts (benchloop bench board — re-measure on a new unit)

| Fact | Value | How established |
| --- | --- | --- |
| Serial device | **not stable — do not key on the name.** Seen as `/dev/cu.usbmodem14301` and, once an S2 was attached, `/dev/cu.usbmodem14401` | **measured** 2026-08-19: the two boards swapped names mid-session and an esptool op reached the wrong board. Resolve by VID/PID + serial (`303a:1001`, below) — D12 |
| USB serial number | `XX:XX:XX:XX:XX:XX` | `ioreg -p IOUSB`; also reported by pyserial as the descriptor serial |
| Chip | ESP32-C3 (QFN32) revision v0.4, single core 160MHz | `esptool flash-id` |
| Flash size | 4 MB embedded (XMC), 40 MHz crystal | `esptool flash-id` |
| Flash backup (first contact) | `~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX.bin`, SHA-256 `30ca114301c6de2c2d303007db9e2b7a172632c5cdb42a69f45ea3d9360be5cd` | `shasum -a 256`, verified 2026-08-19 — the hash was previously unrecorded here, unlike the S2 profile (D13) |
| Flash backup (bridge image) | `~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX-bridge-2026-08-20.bin`, SHA-256 `6462fb183d7e3630c9b904c77d9203e214f9f6c1069064c619b8deec83bea8d6` | `esptool read-flash`, 2026-08-20, taken **before** overwriting with `app` (D13); 910,833 non-`0x00`/`0xFF` bytes, so it captured firmware rather than a blank read |
| Firmware on this unit | **`app`** — flashed 2026-08-20, replacing the `bridge/` image that had been on it since 2026-08-19 | `tools/smoke.py --flash` passed: 7 reports, ticks 0–6 |

**This unit currently carries `app`, and its own gate is green.** It was a
bench instrument — the S2's UART bridge — from 2026-08-19 until 2026-08-20,
when `app` was reflashed and the gate passed against it.

The bench still has one C3, so reading the S2's console and gating the C3
remain mutually exclusive (D15): putting `bridge/` back turns this gate red
again, until a USB-TTL adapter or a second C3 arrives. Restoring the bridge
does not need a rebuild — the image it carried is on file as a dated backup
(above) and can be written back byte-for-byte, though `west build -p always -b
esp32c3_devkitm bridge -d /tmp/bs-bridge` reproduces it from source just as
well.

Peripheral facts (I²C pins, display geometry) are project territory:
benchloop's measured values live in its overlay and RFC 0004, referenced from
there rather than restated here.
