# esp32c3_devkitm — flash and console recipe

Unattended flash: **yes** — esptool resets the running board into download
mode over the same USB connection, no button press.

**This bench's C3 currently carries `app`** (FACTS.md), so its own gate runs.
Flashing `bridge/` onto it to reach the S2's console turns that gate red until
`app` returns: reading the S2 and gating the C3 are mutually exclusive on a
one-C3 bench (D15).

The ROM prints `SHA-256 comparison failed:` and `Attempting to boot anyway...`
before every Zephyr image on this bench, `app` and `bridge/` alike. It is not a
failed flash: esptool never appends the digest the ROM goes looking for, and
says so in the build log. Nothing to fix in firmware — see FACTS.md.

## Resolve the board first — never by device name

Device names renumber as devices enumerate; on 2026-08-19 a C3 and an S2
swapped names mid-session and an esptool op reached the wrong board (D12).
The C3's on-die USB-Serial-JTAG is `303a:1001`:

```bash
python -c "
from serial.tools import list_ports
for p in list_ports.comports():
    if (p.vid, p.pid) == (0x303a, 0x1001):
        print(p.device, p.serial_number)
"
```

`tools/smoke.py` does this itself from `profile.json`'s `flash_port` /
`console_port`; the commands below use `$C3` for the resolved device.

## Build

```bash
export PATH="$HOME/zephyrproject/.venv/bin:$PATH"
export ZEPHYR_BASE=$HOME/zephyrproject/zephyr
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=$HOME/zephyr-sdk-0.17.4

west build -p always -b esp32c3_devkitm app -d /tmp/bs-app
```

## Back up before any session that overwrites

Not only before the first flash of a new unit — the S2 was found in exactly
that gap, carrying firmware no backup covered (D13). Backups are a **dated
series** per unit; the filename carries identity **and** date, because
identity alone cannot say *when*:

```bash
esptool --port "$C3" --baud 460800 --after no-reset \
  read-flash 0 0x400000 \
  ~/benchseed-flash-backup/XX-XX-XX-XX-XX-XX-<what>-<yyyy-mm-dd>.bin
shasum -a 256 ~/benchseed-flash-backup/<file>.bin
```

Then confirm it captured firmware rather than a blank read by counting
non-`0xFF` bytes. An all-`0xFF` file proves a pre-state; it does not restore
one. Store backups outside the repo.

On this family the USB serial-number descriptor **is** the MAC, so the
profile derives unit identity from it (`unit_identity: usb-serial`). That is
a C3 fact, not a universal one — the S2 needs `esptool-mac` (D14).
`tools/smoke.py --flash` enforces the gate, satisfied by any dated
`<unit>*.bin`.

## Flash

```bash
west flash -d /tmp/bs-app --esp-device "$C3"
python -m esptool --port "$C3" --after watchdog-reset flash-id
```

Two commands on purpose (benchloop's hil.yml pattern): west's esp32 runner
ends with a hard reset, which is a no-op on a JTAG-only board (no RTS→EN
wire) and would leave the unit parked in the ROM downloader. The follow-up
esptool op is benign; its `--after watchdog-reset` is what actually reboots
the board into the app. `tools/smoke.py --flash` runs both from
`profile.json`.

## Console

Opening the port reboots the board (see FACTS.md), so open first, then read.
Never let pyserial assert DTR/RTS:

```python
s = serial.Serial()
s.port, s.baudrate, s.timeout = port, 115200, 1
s.dtr = False; s.rts = False   # BEFORE open()
s.open()
```

Expect one line per second:

```text
benchseed: {"report":"alive","board":"esp32c3_devkitm","tick":0}
```

Running `bridge/` instead, this board announces itself once and then
forwards a target's bytes verbatim:

```text
bridge: {"report":"bridge-up","board":"esp32c3_devkitm","input":"uart0"}
```
