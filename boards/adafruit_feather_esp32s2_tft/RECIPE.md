# adafruit_feather_esp32s2_tft — flash and console recipe

**Status: `proven` (2026-08-19).** Flash path measured 2026-08-10; console
reachable through a C3 bridge, and the full smoke gate — flash plus console
assertion in one invocation — passed on this bench:

```bash
python3 tools/smoke.py --profile adafruit_feather_esp32s2_tft \
  --flash --build-dir /tmp/bs-app-s2
```

**The gate requires the bridge wired and a C3 carrying `bridge/`.** Entering
the downloader is attended (BOOT-hold), so this profile cannot run
unattended loops (D4).

## Resolve the board first — never by device name

Device names renumber as boards enumerate; on 2026-08-19 the C3 and S2
swapped names mid-session and an esptool op went to the wrong board. Resolve
by USB descriptor:

```bash
python -c "
from serial.tools import list_ports
for p in list_ports.comports():
    if p.vid == 0x303a:
        print(f'{p.device}  {p.vid:04x}:{p.pid:04x}  {p.serial_number}  {p.product}')
"
```

| Board | VID:PID | Serial |
| --- | --- | --- |
| S2 in ROM downloader | `303a:0002` | `XX:XX:XX:XX:XX:XX` (this unit) |
| C3 bridge | `303a:1001` | `XX:XX:XX:XX:XX:XX` (this unit) |

## Build (real)

```bash
export PATH="$HOME/zephyrproject/.venv/bin:$PATH"
export ZEPHYR_BASE=$HOME/zephyrproject/zephyr
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=$HOME/zephyr-sdk-0.17.4

west build -p always -b adafruit_feather_esp32s2_tft app -d /tmp/bs-app-s2
```

Needs the Xtensa toolchain in the SDK (`setup.sh -t
xtensa-espressif_esp32s2_zephyr-elf`).

## Enter the downloader (measured 2026-08-19)

With the flash empty or invalid, the ROM is already in the downloader at
first contact. **With a valid app on flash: hold BOOT, tap RESET, release
BOOT.** Measured on this unit with an ESP-IDF app present — the downloader
enumerated and esptool read all 4 MB. Attended only; there is no unattended
path into the downloader on this family, which is why this profile cannot
run unattended loops (D4).

## Back up before the first write of any session that overwrites

Not just the first flash of a new unit. This unit was found on 2026-08-19
carrying unrelated ESP-IDF firmware that no backup covered — the 2026-08-10
backup recorded an erased flash and would not have restored it. **Key the
file on the MAC *and* the date**; identity alone does not say *when*:

```bash
esptool --port <resolved-by-descriptor> --baud 460800 --after no-reset \
  read-flash 0 0x400000 \
  ~/benchseed-flash-backup/<mac-with-dashes>-<what>-<yyyy-mm-dd>.bin
shasum -a 256 ~/benchseed-flash-backup/<file>.bin
```

Then confirm it captured firmware rather than a blank read — count the
non-`0xFF` bytes. All-`0xFF` proves a pre-state; it does not restore one.

## Flash (measured)

```bash
west flash -d /tmp/bs-app-s2 --esp-device <resolved-by-descriptor>
```

One command, not the C3's two: `west flash`'s terminating watchdog reset
takes the board out of the downloader by itself, measured on this unit twice.
After it, **the board has no USB presence at all** — the port does not come
back, which is correct behaviour, not a failure. That holds under ESP-IDF
firmware too, not only Zephyr (measured 2026-08-19).

## Console (through the C3 bridge)

Wire it listen-only, and **join no power pin** — each board runs from its own
USB cable:

| Wire | From | To |
| --- | --- | --- |
| console TX | S2 header **TX** (GPIO1) | C3 **GPIO20** (uart0 RX) |
| ground | S2 **GND** | C3 **GND** |

Flash `bridge/` to the C3 once (it becomes a bench instrument, and stops
being the C3 gate's app board until `app` is reflashed):

```bash
west build -p always -b esp32c3_devkitm bridge -d /tmp/bs-bridge
west flash -d /tmp/bs-bridge --esp-device <c3-resolved-by-descriptor>
python -m esptool --port <c3> --after watchdog-reset flash-id
```

Then read the **C3's** port, with C3 serial discipline (clear DTR/RTS before
`open()` — opening reboots it, which is why every capture starts with a fresh
`bridge-up` line):

```text
bridge: {"report":"bridge-up","board":"esp32c3_devkitm","input":"uart0"}
benchseed: {"report":"alive","board":"adafruit_feather_esp32s2_tft","tick":11}
```

`bridge-up` present with no `benchseed:` lines localizes the fault to the
target or the wire; `bridge-up` absent localizes it to the bridge.

## Ruled out

The **Jeff Probe** (Black Magic Probe firmware) does not work as a UART
adapter here — see FACTS.md for the tests. A plain USB-TTL adapter
(CP2102/CH340/FTDI) on the RX/TX pins remains the simplest path and would
free the C3; none has been on this bench yet.
