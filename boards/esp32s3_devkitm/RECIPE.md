# esp32s3_devkitm — flash and console recipe

**Host half only.** The build below is measured; everything about flashing and
reading this board is not, because no S3 has been on this bench. Treat the
flash and console sections as places to record answers, not as answers.

Unattended flash: **not established** (D4). Nothing to record until hardware
rules on it.

## Install the toolchain first

The SDK is modular and the S3 needs its own — the S2's Xtensa toolchain does
**not** cover this part. A missing one surfaces as a CMake error that reads
like a broken SDK:

```bash
~/zephyr-sdk-0.17.4/setup.sh -t xtensa-espressif_esp32s3_zephyr-elf
```

Installed on this bench 2026-08-20.

## Build — the board target is qualified

The S3 is dual-core, so it does **not** accept a bare board name. `-b
esp32s3_devkitm` is refused outright, with an error naming the valid targets:

```bash
export PATH="$HOME/zephyrproject/.venv/bin:$PATH"
export ZEPHYR_BASE=$HOME/zephyrproject/zephyr
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=$HOME/zephyr-sdk-0.17.4

west build -p always -b esp32s3_devkitm/esp32s3/procpu app -d /tmp/bs-app-s3
```

`CONFIG_BOARD` still resolves to the bare `"esp32s3_devkitm"`, so the boot
report carries that name and `profile.json`'s `board` field matches it
unchanged. The qualifier is a build concern and nothing else.

## Board overlay and Kconfig — name them for the *target*

Under a qualified target, Zephyr looks for board files named for the target
with `/` replaced by `_`:

```text
app/boards/esp32s3_devkitm_esp32s3_procpu.overlay
app/boards/esp32s3_devkitm_esp32s3_procpu.conf
```

A file named `app/boards/esp32s3_devkitm.overlay` — the pattern the C3 and S2
use — is **picked up by nothing and reports no error** (D18). The build
succeeds and silently ignores it. Measured both ways on 2026-08-20: the bare
name produced a build that found no overlay; the qualified name was reported as
`Found devicetree overlay`.

This is not academic. The stock console here is `uart0` with `usb_serial`
disabled, which is the same situation `app/boards/esp32c3_devkitm.overlay`
exists to fix on the C3. Whichever console the bench eventually rules for, the
overlay that selects it must carry the qualified name.

No overlay is committed yet, deliberately: nothing has established which
console is reachable on this board.

## Resolve the board — never by device name

Device names renumber (D12). The descriptors for this board are **unknown** and
`profile.json` therefore names none. Two candidates are worth checking against
each other when hardware arrives, and neither should be assumed:

- the S3's native USB-Serial-JTAG, which would likely present `303a:1001` —
  **the same descriptor the C3 uses**, so a bench with both attached cannot
  tell them apart on VID/PID alone and will need the serial number pinned
- a USB-to-UART bridge chip on the DevKitM's other port, which would present
  its own vendor's descriptor entirely

Record which appears, whether both appear at once, and which one carries
`uart0`.

## Flash

Not established. When it is, it belongs here and in `profile.json`'s `flash`
sequence, with the same discipline the C3 recipe uses: the profile states
whether unattended flash exists and how, and the gate refuses to write a unit
with no backup on file (D13).

## Console

Not established. Do **not** carry the C3's serial discipline over on the
assumption that one Espressif part behaves like another — this bench has twice
had a working device read as dead by assuming exactly that. What must be
measured, per family:

- whether DTR/RTS must be cleared before `open()`, or asserted
- whether opening the port reboots the board
- whether the board has any USB presence at all while firmware runs

The template firmware emits one line per second with the `"benchseed: "`
prefix, so a reachable console shows:

```text
benchseed: {"report":"alive","board":"esp32s3_devkitm","tick":0}
```

Until that line is read off real hardware, this profile stays `unproven` and
the gate refuses it without `--attempt` (D11).
