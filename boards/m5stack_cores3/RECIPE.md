# m5stack_cores3 — flash and console recipe

Both halves measured on 2026-08-22 against the unit whose USB serial descriptor
is `XX:XX:XX:XX:XX:XX`. Unattended flash: **yes** (D4).

## Install the toolchain first

The SDK is modular and the S3 needs its own — the C3's RISC-V toolchain and the
S2's Xtensa toolchain both fail to cover this part. A missing one surfaces as a
CMake error that reads like a broken SDK:

```bash
~/zephyr-sdk-0.17.4/setup.sh -t xtensa-espressif_esp32s3_zephyr-elf
```

Installed on this bench 2026-08-20, for `esp32s3_devkitm`. The CoreS3 needs
nothing further.

## Build — the board target is qualified

The S3 is dual-core, so use the qualified target:

```bash
export PATH="$HOME/zephyrproject/.venv/bin:$PATH"
export ZEPHYR_BASE=$HOME/zephyrproject/zephyr
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=$HOME/zephyr-sdk-0.17.4

west build -p always -b m5stack_cores3/esp32s3/procpu app -d /tmp/bs-app-cores3
```

`CONFIG_BOARD` resolves to the bare `"m5stack_cores3"`, so the boot report
carries that name and `profile.json`'s `board` field matches it unchanged. The
qualifier is a build concern and nothing else.

## Board overlay and Kconfig — none, deliberately

**This board needs no overlay to reach a console.** Upstream already sets
`zephyr,console = &usb_serial` and enables the node, so `app` builds and talks
with no files in `app/boards/` for this board. Nothing is committed there on
purpose; an empty overlay would be a file that does nothing and implies
something.

If this board ever *does* need one, name it for the **target**, not the board:

```text
app/boards/m5stack_cores3_esp32s3_procpu.overlay
app/boards/m5stack_cores3_esp32s3_procpu.conf
```

A file named `app/boards/m5stack_cores3.overlay` is picked up by nothing and
reports no error (D18).

## Resolve the board — never by device name

This unit shares `303a:1001` with the **ESP32-H2** on this bench, because the
descriptor names the on-die USB-Serial-JTAG peripheral rather than the part
(D19). Both were attached simultaneously while this profile was measured, and
VID/PID alone cannot separate them. `profile.json` therefore pins the serial:

```json
{"vid": "303a", "pid": "1001", "serial": "XX:XX:XX:XX:XX:XX"}
```

Device names renumber as devices enumerate (D12) — the CoreS3 moved between
`/dev/cu.usbmodem14401` and neighbouring names across re-enumerations during
this session. Never pin one.

## Back up before writing

The gate refuses to write a unit with no backup on file (D13) and names a
command that satisfies it. The factory image for this unit is on file as:

```text
~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX-factory-2026-08-22.bin
```

16,777,216 bytes, `sha256 a5b7dd7c351f2f3ec304f92f069ede9d0f4bd909c4446823dc2c1fa0eea41c28`.
That is the full 16 MB, read before this board was first written, so the
M5Stack factory firmware is restorable. Note the size: the gate's suggested
command reads `0x400000` (4 MB), which is right for a 4 MB part and short for
this one. Read the whole flash:

```bash
esptool --port <port> read-flash 0 0x1000000 \
  ~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX-<what>-<yyyy-mm-dd>.bin
```

Restore with `write-flash 0 <file>`.

## Flash — one command

```bash
west flash -d /tmp/bs-app-cores3 --esp-device <port>
```

That is the whole sequence. **No `--after watchdog-reset` step is needed**, and
`profile.json` carries none.

The C3 and the H2 both need that second command because west's esp32 runner
ends in a hard reset that is a no-op on a JTAG-only board with no physical
RTS→EN wire. On the CoreS3 the hard reset **works**: `esptool` reports `Hard
resetting via RTS pin` and the board comes up in the new image. Measured by
attaching without touching DTR/RTS immediately after a flash and reading
`tick:1` — a boot that nothing else could have caused.

`esptool` also enters download mode by itself on a board running application
firmware, with no button press. Unattended flash on this board is real.

## Console

```python
s = serial.Serial()
s.port, s.baudrate, s.timeout = port, 115200, 1
s.dtr = False; s.rts = False   # BEFORE open() — this RESETS this board
s.open()
```

**Clearing DTR/RTS reboots this board.** That inverts the C3's rule and matches
the H2's. The profile keeps the clearing anyway, because a gate should observe
a boot rather than mere liveness (D20), and the reset is how it gets one:

```text
rst:0x15 (USB_UART_CHIP_RESET),boot:0x28 (SPI_FAST_FLASH_BOOT)
*** Booting Zephyr OS build v4.3.1 ***
benchseed: {"report":"alive","board":"m5stack_cores3","tick":0}
```

To watch a board that is already running — which is what proves a post-flash
boot — construct the port and open it **without touching DTR/RTS**. It attaches
mid-stream, emits no ROM banner, and does not park the board in the ROM
downloader.

Do not carry either behaviour to another family. Three families on this bench
now give three different answers, and two of them share a USB descriptor.
