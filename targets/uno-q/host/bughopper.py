#!/usr/bin/env python3
"""Drive the BugHopper's control outputs on the UNO Q's JCTL by named action, ending in one JSON result (issue #77).

    python3 bughopper.py --serial DP040T7C status
    BUGHOPPER_SERIAL=DP040T7C python3 bughopper.py vol-down-pulse --ms 200
    python3 bughopper.py --serial DP040T7C power-cycle

The BugHopper is an FT230X USB-to-UART on JCTL. Its four CBUS pins, in I/O
mode in its EEPROM, each turn on a MOSFET that pulls one of the board's lines
LOW: an output driven high asserts the line, an output driven low releases
it. They are driven by FTDI vendor requests (bit mode 0x20, CBUS bit-bang:
high nibble direction, low nibble level) while the serial driver stays
attached, so the console can be recorded at the same time (host/console.py).

    CBUS0  FORCED_USB_BOOT_N             forced-boot hold | release
    CBUS1  PM_RESIN_N, expected          UNVERIFIED: raw-pulse --cbus 1 --unverified only
    CBUS2  VBUS_POWER_SWITCH_DISABLE_N   power-cycle (1.5 s)
    CBUS3  VOLUME_DOWN_N                 vol-down-pulse --ms N (50 to 500, default 200)

What each named line does to the board was seen once or a few times on one
unit on 2026-11-17/18 (docs/VALIDATION.md); this tool shows only what it
drove and what the adapter read back, never what the board did.

Safe by construction:
  - The adapter is found by its USB serial number (--serial or
    BUGHOPPER_SERIAL), VID 0403 PID 6015, never by a device path; no other
    device is sent anything.
  - Every action ends with all four outputs released, except `forced-boot
    hold` and `power-cycle --into-flashing-mode`, which end with CBUS0 held.
  - Nothing is driven unless the EEPROM shows all four CBUS pins in I/O mode,
    because every write sets all four.
  - An action that would drive the board while CBUS0 is held is refused,
    except a release, so a held forced boot is never released or carried into
    a power cycle by accident.
  - A pin byte of 0xFF is read as an adapter whose pins have not been set as
    outputs since it enumerated, not as four outputs held (issue #95): it is
    what the bench's adapter read before its first drive, and no action of
    this tool drives all four high. `status` then reports `bitbang` false and
    `held` null, and the forced-boot check does not refuse.
  - Ctrl-C, SIGTERM or a USB error during a pulse still releases the outputs.

FLASHING MODE: while CBUS0 is held, any reset or power cycle boots the board
into Qualcomm's flashing mode (it enumerates as QUSB_BULK), not into Linux.
`power-cycle` refuses while CBUS0 is held; `power-cycle --into-flashing-mode`
holds CBUS0 across the power cycle on purpose and leaves it held. Run
`forced-boot release` and then `power-cycle` to boot Linux again. This tool
flashes nothing.

pyusb (and a libusb it can load) is needed only to reach the adapter; it is
imported when an action runs, so this file loads and is tested without it.
Exit status 0 when the action did what was asked and read back as driven, 1
when it did not, 2 with one `error` object when it was refused before
anything was written (issue #24).
"""
import argparse
import json
import os
import signal
import sys
import time

VID, PID = 0x0403, 0x6015   # FTDI, FT-X series; the bench's adapter enumerates as 0403:6015 `Bughopper`
SERIAL_ENV = 'BUGHOPPER_SERIAL'
TIMEOUT_MS = 1000           # per control transfer, as the scratch tools used
OUT, IN = 0x40, 0xC0        # vendor request, host to device and device to host
SET_BITMODE, READ_PINS, READ_EEPROM = 0x0B, 0x0C, 0x90
CBUS_BITBANG = 0x20
INTERFACE = 1               # wIndex of the bit-mode and pin requests
EEPROM_CBUS = 0x1A          # byte address of CBUS0's function; CBUS1 to CBUS3 follow
IOMODE = 0x08
FUNCTIONS = {0: 'TRISTATE', 1: 'RXLED', 2: 'TXLED', 3: 'TXRXLED', 4: 'PWREN', 5: 'SLEEP', 6: 'DRIVE_0', 7: 'DRIVE_1',
             8: 'IOMODE', 9: 'TXDEN', 10: 'CLK24', 11: 'CLK12', 12: 'CLK6', 13: 'BCD_CHARGER', 14: 'BCD_CHARGER#',
             15: 'I2C_TXE', 16: 'I2C_RXF', 17: 'VBUS_SENSE', 18: 'BITBANG_WR', 19: 'BITBANG_RD', 20: 'TIMESTAMP',
             21: 'KEEP_AWAKE#'}
FORCED_BOOT, UNVERIFIED, POWER, VOL_DOWN = 0, 1, 2, 3
LINES = {FORCED_BOOT: 'forced_boot', UNVERIFIED: 'cbus1_unverified', POWER: 'power_switch_disable',
         VOL_DOWN: 'vol_down'}
POWER_CYCLE_MS = 1500       # the pulse that power-cycled the board, measured; not an option
VOL_DOWN_MS = (50, 500)     # 200 ms was measured (one key press, no reset); 500 is a bound, not a measured safe length
VOL_DOWN_DEFAULT_MS = 200
RAW_MS = (1, 15000)         # the longest pulse tried on any output was 12 s, on CBUS1
SETTLE_S = 0.2              # released this long before a pulse, as the scratch tool did
UNDRIVEN = 0xFF             # the pin byte the bench adapter read before its first drive, seen once (#95)


class Refusal(Exception):
    """Nothing was written to the adapter. `why` is what main() prints: `error` names the rule."""

    def __init__(self, error, **why):
        super().__init__(error)
        self.why = {'error': error, **why}


class AdapterError(Exception):
    """A control transfer failed or came back short."""


class Interrupted(Exception):
    """Ctrl-C or SIGTERM during an action."""


class Bench:
    """Everything this tool touches outside itself, so tests can stand in a fake. pyusb is imported here only."""

    def find(self, serial):
        """The adapters with this USB serial, and how many FT-X devices' serials could not be read."""
        try:
            import usb.core
        except ImportError as e:
            raise Refusal('pyusb-unavailable', detail='%s: %s' % (type(e).__name__, e))
        try:
            devices = list(usb.core.find(find_all=True, idVendor=VID, idProduct=PID))
        except Exception as e:  # pyusb's NoBackendError when no libusb can be loaded, or the bus cannot be listed
            raise Refusal('usb-unavailable', detail='%s: %s' % (type(e).__name__, e))
        found, unreadable = [], []
        for d in devices:
            try:
                number = d.serial_number
            except Exception as e:  # a device this user may not open has no readable string descriptors
                unreadable.append('%s: %s' % (type(e).__name__, e))
                continue
            if number == serial:
                found.append(PyusbAdapter(d))
        return found, unreadable

    def now(self):
        return time.monotonic()

    def sleep(self, seconds):
        time.sleep(seconds)


class PyusbAdapter:
    """One FT230X, by control transfer. Every failure is an AdapterError."""

    def __init__(self, device):
        self.device = device

    def out(self, request, value, index):
        try:
            self.device.ctrl_transfer(OUT, request, value, index, None, timeout=TIMEOUT_MS)
        except Exception as e:
            raise AdapterError('%s: %s' % (type(e).__name__, e))

    def inp(self, request, value, index, length):
        try:
            data = bytes(self.device.ctrl_transfer(IN, request, value, index, length, timeout=TIMEOUT_MS))
        except Exception as e:
            raise AdapterError('%s: %s' % (type(e).__name__, e))
        if len(data) != length:
            raise AdapterError('short read: %d of %d bytes' % (len(data), length))
        return data


def drive(adapter, asserted):
    """All four CBUS pins as outputs; the ones in `asserted` high, which pulls their lines low."""
    adapter.out(SET_BITMODE, (CBUS_BITBANG << 8) | 0xF0 | (asserted & 0x0F), INTERFACE)


def pins(adapter):
    return adapter.inp(READ_PINS, 0, INTERFACE, 1)[0]


def functions(adapter):
    """CBUS0 to CBUS3's functions as the EEPROM gives them: words 0x0D and 0x0E hold bytes 0x1A to 0x1D."""
    data = adapter.inp(READ_EEPROM, 0, EEPROM_CBUS // 2, 2) + adapter.inp(READ_EEPROM, 0, EEPROM_CBUS // 2 + 1, 2)
    return [FUNCTIONS.get(b, '0x%02x' % b) for b in data[:4]]


def levels(value):
    """The low nibble of a pin read, by line. True is an output high: the line pulled low."""
    return {LINES[i]: bool(value >> i & 1) for i in range(4)}


def bitbang(value):
    """Whether a pin read reads as the outputs set. 0xFF does not: the pins as inputs, pulled up, by the reading of
    #95, which the byte alone cannot tell from all four driven high. This tool never drives all four high."""
    return value != UNDRIVEN


def bits(*cbus):
    return sum(1 << i for i in cbus)


def held(mask):
    return [LINES[i] for i in range(4) if mask >> i & 1]


def plan(a):
    """The action as steps: ('drive', mask) and ('sleep', seconds). The last drive is the state the action ends in."""
    if a.action == 'release' or (a.action == 'forced-boot' and a.state == 'release'):
        return [('drive', 0)], None
    if a.action == 'forced-boot':
        return [('drive', bits(FORCED_BOOT))], None
    if a.action == 'power-cycle':
        base = bits(FORCED_BOOT) if a.into_flashing_mode else 0
        return [('drive', base), ('sleep', SETTLE_S), ('drive', base | bits(POWER)),
                ('sleep', POWER_CYCLE_MS / 1000), ('drive', base)], (POWER, POWER_CYCLE_MS)
    cbus = VOL_DOWN if a.action == 'vol-down-pulse' else a.cbus
    return [('drive', 0), ('sleep', SETTLE_S), ('drive', bits(cbus)), ('sleep', a.ms / 1000), ('drive', 0)], (cbus, a.ms)


def act(bench, adapter, steps, pulse, final):
    """Run the steps. However they end, the outputs are left in `final` if a transfer can still put them there."""
    out = {'asserted_ms': None, 'failure': None, 'detail': None, 'released': None}
    asserted_at = None

    def stop(signum, _frame):
        raise Interrupted(signal.Signals(signum).name)

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        for kind, value in steps[:-1]:
            if kind == 'drive':
                drive(adapter, value)
                if pulse and value >> pulse[0] & 1:
                    asserted_at = bench.now()
            else:
                bench.sleep(value)
    except (Interrupted, KeyboardInterrupt) as e:
        out['failure'], out['detail'] = 'interrupted', str(e) or 'SIGINT'
    except AdapterError as e:
        out['failure'], out['detail'] = 'usb-error', str(e)
    finally:
        # The final drive is made once, here, on every path: a second signal cannot stop it.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            drive(adapter, final)
            out['released'] = True
            if asserted_at is not None:
                out['asserted_ms'] = round((bench.now() - asserted_at) * 1000, 1)
        except AdapterError as e:
            out['released'] = False
            if out['failure'] is None:
                out['failure'], out['detail'] = 'usb-error', str(e)
            else:
                out['detail'] += '; then the final drive failed: %s' % e
        finally:
            signal.signal(signal.SIGINT, sigint)
            signal.signal(signal.SIGTERM, previous)
    return out


def run(a, bench):
    found, unreadable = bench.find(a.serial)
    if not found:
        raise Refusal('adapter-not-found', serial=a.serial, unreadable=unreadable)
    if len(found) > 1:
        raise Refusal('adapter-ambiguous', serial=a.serial, count=len(found))
    adapter = found[0]
    result = {'tool': 'bughopper', 'action': a.action if a.action != 'forced-boot' else 'forced-boot ' + a.state,
              'serial': a.serial}
    try:
        cbus = functions(adapter)
        before = pins(adapter)
    except AdapterError as e:
        raise Refusal('adapter-unreadable', serial=a.serial, detail=str(e))
    driven = bitbang(before)
    result.update(eeprom_cbus=cbus, io_mode=cbus == ['IOMODE'] * 4, pins_before=before, bitbang=driven,
                  levels_before=levels(before) if driven else None)
    if a.action == 'status':
        return dict(result, ok=True, failure=None, detail=None, pins_after=before,
                    levels_after=result['levels_before'], held=held(before) if driven else None, asserted_ms=None,
                    released=None, flashing_mode=None)
    if not result['io_mode']:
        raise Refusal('cbus-not-io-mode', serial=a.serial, eeprom_cbus=cbus)
    steps, pulse = plan(a)
    final = steps[-1][1]
    flashing = a.action == 'power-cycle' and a.into_flashing_mode
    # With CBUS0 held, only what concerns CBUS0 runs: a release, a hold, or a power cycle that means to keep it.
    if driven and before & bits(FORCED_BOOT) and a.action not in ('release', 'forced-boot') and not flashing:
        raise Refusal('forced-boot-held', serial=a.serial, pins_before=before,
                      detail='CBUS0 is held: a reset now boots into flashing mode. Run `forced-boot release` first, '
                             'or `power-cycle --into-flashing-mode` to mean it')
    done = act(bench, adapter, steps, pulse, final)
    try:
        after = pins(adapter)
    except AdapterError as e:
        after = None
        if done['failure'] is None:
            done['failure'], done['detail'] = 'usb-error', 'reading back: %s' % e
    if done['failure'] is None and after & 0x0F != final:
        done['failure'], done['detail'] = 'readback-mismatch', 'drove 0x%x, read back 0x%x' % (final, after & 0x0F)
    result.update(done, ok=done['failure'] is None, pins_after=after,
                  levels_after=None if after is None else levels(after),
                  held=held(final), flashing_mode=flashing)
    if pulse:
        result['pulse'] = {'cbus': pulse[0], 'line': LINES[pulse[0]], 'requested_ms': pulse[1]}
    return result


def bounded(low, high):
    def ms(text):
        value = int(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError('%s ms is outside %d to %d' % (text, low, high))
        return value
    return ms


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--serial', default=os.environ.get(SERIAL_ENV),
                   help='the adapter\'s USB serial number, never a device path (default: $%s)' % SERIAL_ENV)
    sub = p.add_subparsers(dest='action', metavar='ACTION')
    sub.required = True
    sub.add_parser('status', help='read the EEPROM\'s CBUS functions and the pins; write nothing')
    sub.add_parser('release', help='release all four outputs, CBUS0 included')
    fb = sub.add_parser('forced-boot', help='hold or release CBUS0, FORCED_USB_BOOT_N. Held, any reset or power '
                                            'cycle boots into flashing mode, not Linux')
    fb.add_argument('state', choices=['hold', 'release'])
    pc = sub.add_parser('power-cycle', help='pulse CBUS2, VBUS_POWER_SWITCH_DISABLE_N, for %d ms' % POWER_CYCLE_MS)
    pc.add_argument('--into-flashing-mode', action='store_true',
                    help='hold CBUS0 across the power cycle and leave it held: the board boots into flashing mode')
    vd = sub.add_parser('vol-down-pulse', help='pulse CBUS3, VOLUME_DOWN_N')
    vd.add_argument('--ms', type=bounded(*VOL_DOWN_MS), default=VOL_DOWN_DEFAULT_MS,
                    help='%d to %d (default %d, the length measured)' % (VOL_DOWN_MS + (VOL_DOWN_DEFAULT_MS,)))
    raw = sub.add_parser('raw-pulse', help='pulse one CBUS output by index, for a line this tool does not name')
    raw.add_argument('--cbus', type=int, choices=range(4), required=True)
    raw.add_argument('--ms', type=bounded(*RAW_MS), required=True, help='%d to %d' % RAW_MS)
    raw.add_argument('--unverified', action='store_true', required=True,
                     help='required: what the line does to the board has not been established')
    a = p.parse_args(argv)
    if not a.serial or '/' in a.serial or a.serial != ''.join(a.serial.split()):
        p.error('--serial (or $%s) is the adapter\'s USB serial number, not a device path' % SERIAL_ENV)
    return a


def main(argv=None, bench=None):
    a = parse(argv)
    bench = bench or Bench()
    try:
        result = run(a, bench)
    except Refusal as r:
        print(json.dumps(r.why), flush=True)
        return 2
    except Exception as e:  # a defect is still one JSON object; act() has already left the outputs as it could
        print(json.dumps({'error': 'internal-error', 'detail': '%s: %s' % (type(e).__name__, e)}), flush=True)
        return 2
    print(json.dumps(result), flush=True)
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
