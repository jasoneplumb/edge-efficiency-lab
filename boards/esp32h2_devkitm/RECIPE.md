# esp32h2_devkitm — flash and console recipe

Unattended flash: **yes** — esptool resets a running board into download mode
over the same USB connection, no button press. Measured on this bench
2026-08-21 by re-flashing a board that was executing `app`.

The bench board is a **Waveshare ESP32-H2-Zero** built against Zephyr's
`esp32h2_devkitm`; the console path is the SoC's own USB-Serial-JTAG, so the
substitution holds for everything below. It does not hold for pin assignments
(FACTS.md).

The ROM prints `SHA-256 comparison failed:` and `Attempting to boot anyway...`
before the image, exactly as it does on the C3. It is not a failed flash —
esptool never appends the digest and says so in the build log. See
`boards/esp32c3_devkitm/FACTS.md`.

## Resolve the board first — never by device name

**This part shares the C3's descriptor**, `303a:1001`. VID/PID alone cannot
tell the two apart, so both profiles pin the serial number (D19). On this
family the descriptor serial is the MAC:

```bash
python -c "
from serial.tools import list_ports
for p in list_ports.comports():
    if (p.vid, p.pid) == (0x303a, 0x1001):
        print(p.device, p.serial_number, p.product)
"
```

`tools/smoke.py` does this itself from `profile.json`'s `flash_port` /
`console_port`; the commands below use `$H2` for the resolved device. With
both boards attached and no serial pinned, `bench.find_port` refuses with a
`port-resolution` error rather than guessing — that refusal is the design
working, not a bug.

## Toolchain — nothing to install if the C3 already builds

The H2 is RISC-V and uses `riscv64-zephyr-elf`, the same toolchain the C3
needs. Unlike the S2 and S3, this board costs no additional SDK install.

## Build — the board target is bare

Single-core, so no qualifier and no D18 naming trap. `app/boards/` files carry
the board's own name and are picked up:

```bash
export PATH="$HOME/zephyrproject/.venv/bin:$PATH"
export ZEPHYR_BASE=$HOME/zephyrproject/zephyr
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=$HOME/zephyr-sdk-0.17.4

west build -p always -b esp32h2_devkitm app -d /tmp/bs-app-h2
```

Confirm the overlay actually landed — this is the failure the S3 profile exists
to warn about, and it is cheap to check on any board:

```text
-- Found devicetree overlay: .../app/boards/esp32h2_devkitm.overlay
Merged configuration '.../app/boards/esp32h2_devkitm.conf'
```

Without the overlay the build still succeeds and the console goes to `uart0`
on GPIO24/23 — unconnected pins on this board.

## Back up before any session that overwrites

Backups are a **dated series** per unit; the filename carries identity **and**
date (D13):

```bash
esptool --port "$H2" --baud 460800 --after no-reset \
  read-flash 0 0x400000 \
  ~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX-<what>-<yyyy-mm-dd>.bin
shasum -a 256 ~/benchseed-flash-backup/<file>.bin
```

Then confirm it captured firmware rather than a blank read — count bytes that
are neither `0x00` nor `0xFF`, and check for the `0xe9` ESP image magic at
offset 0. The factory backup taken 2026-08-21 was 23.6% non-trivial.

`--after no-reset` leaves the board parked in the bootloader. That is fine; the
flash step below recovers it, and so does `esptool --after watchdog-reset
flash-id`.

## Flash

```bash
west flash -d /tmp/bs-app-h2 --esp-device "$H2"
python -m esptool --port "$H2" --after watchdog-reset flash-id
```

Two commands, for the same reason as the C3: west's esp32 runner ends with a
hard reset that does nothing useful on a JTAG-only board, and the follow-up
esptool op's `--after watchdog-reset` is what actually reboots into the app.
`tools/smoke.py --flash` runs both from `profile.json`.

## Console — and the DTR/RTS choice is not the C3's

Measured on this family (FACTS.md): **clearing DTR/RTS before `open()` resets
the board; leaving pyserial's defaults asserted does not, and does not strand
the board in the ROM downloader either.** Both behaviours are useful, and they
are different tools:

```python
# Reset into a fresh boot — what the gate does, so it observes tick 0.
s = serial.Serial()
s.port, s.baudrate, s.timeout = port, 115200, 1
s.dtr = False; s.rts = False   # BEFORE open() — this is what resets it
s.open()
```

```python
# Attach to a running board without disturbing it. Ticks continue mid-stream.
s = serial.Serial(port, 115200, timeout=1)
```

The profile uses the first (D20). Do not carry either behaviour to another
Espressif family on the assumption that one part behaves like another — the
C3, the S2 and this board each answered differently.

Expect one line per second:

```text
benchseed: {"report":"alive","board":"esp32h2_devkitm","tick":0}
```

## Gate

```bash
python3 tools/smoke.py --profile esp32h2_devkitm --flash --build-dir /tmp/bs-app-h2
```

The profile is `proven` (D21), so the gate runs without `--attempt`. It got
there the way every profile must: `--attempt` gathered verdicts against real
hardware, and a human edited `status` in `profile.json` on the strength of
them. Promotion is never something the tool does to itself (D11).
