"""Serial-open discipline for ESP32 bench units, as a library.

Kept in edge-efficiency-lab as bench practice (docs/DECISIONS.md D26). The
per-family record this cites, boards/<profile>/FACTS.md, was removed with the
board profiles and remains in benchseed at c57e56c.

Every rule here was learned on benchloop's bench and is recorded per family
in boards/<profile>/FACTS.md. The one that bites silently: pyserial asserts
DTR at open(), which on USB-Serial-JTAG selects the ROM downloader — the
symptom is a console that boots once and then goes permanently quiet.

Ports are resolved by **USB descriptor, never by device name** (D12). Names
renumber as devices enumerate: on 2026-08-19 a C3 and an S2 swapped names
mid-session and an esptool op reached the wrong board. A glob over
/dev/cu.usbmodem* also stops resolving the moment a bridge board is
attached, which is now the normal bench arrangement.

Imported only by bench-side code paths; host-side tests (selftest, capture
parsing) must not need pyserial, so keep this module free of anything they
would have to import.
"""

import re
import subprocess
import time

import serial
from serial.tools import list_ports

_MAC_RE = re.compile(r"MAC:\s*((?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})")


class BenchError(Exception):
    """Carries a structured payload; callers emit it as JSON, never prose."""

    def __init__(self, payload):
        super().__init__(payload.get("error", "bench error"))
        self.payload = payload


def _describe(p):
    """A port's identity, as the profile spells it."""
    return {
        "device": p.device,
        "vid": "%04x" % p.vid if p.vid is not None else None,
        "pid": "%04x" % p.pid if p.pid is not None else None,
        "serial": p.serial_number,
        "product": p.product,
    }


def matching_ports(spec):
    """Every attached port matching a profile's descriptor spec.

    `spec` carries hex `vid` and `pid` strings, and an optional `serial` when
    two units of the same family are on the bench at once. VID/PID is a
    family fact; the serial number is a unit fact, so it stays optional —
    a profile that pins one only works with that one board.
    """
    vid = int(spec["vid"], 16)
    pid = int(spec["pid"], 16)
    want_sn = spec.get("serial")
    out = []
    for p in list_ports.comports():
        if p.vid != vid or p.pid != pid:
            continue
        if want_sn and (p.serial_number or "").lower() != want_sn.lower():
            continue
        out.append(p)
    return sorted(out, key=lambda p: p.device)


def find_port(spec, role="port"):
    """Resolve a descriptor spec to exactly one device."""
    matches = matching_ports(spec)
    if len(matches) == 1:
        return matches[0].device
    raise BenchError({
        "error": "port-resolution",
        "role": role,
        "spec": spec,
        "matches": [_describe(p) for p in matches],
        "attached": [_describe(p) for p in list_ports.comports() if p.vid],
        "detail": "expected exactly one device matching the profile's descriptor; "
                  "attach the board (an ESP32-S2 shows no USB device at all while "
                  "firmware runs — enter the ROM downloader first), or pin a serial "
                  "number in the profile to disambiguate two units of one family",
    })


def wait_for_port(spec, timeout_s=15.0, role="port"):
    """Poll until the descriptor spec resolves to exactly one device.

    A reset re-enumerates the USB device (measured: the node disappears and
    reappears), so any open that follows a flash must wait for the port to
    come back rather than racing it.
    """
    deadline = time.monotonic() + timeout_s
    while True:
        matches = matching_ports(spec)
        if len(matches) == 1:
            return matches[0].device
        if time.monotonic() >= deadline:
            raise BenchError({
                "error": "port-wait-timeout",
                "role": role,
                "spec": spec,
                "matches": [_describe(p) for p in matches],
                "waited_s": timeout_s,
            })
        time.sleep(0.2)


def unit_serial_number(port):
    """USB serial number of the unit behind a port, for backup naming."""
    for p in list_ports.comports():
        if p.device == port and p.serial_number:
            return p.serial_number
    raise BenchError({
        "error": "no-usb-serial-number",
        "port": port,
        "detail": "cannot identify the unit; the flash-backup gate needs a stable identity",
    })


def esptool_mac(port):
    """Unit identity read from the chip rather than the bus.

    `--after no-reset` matters: this runs immediately before a flash, and
    resetting here would drop the board out of the ROM downloader that the
    operator just put it in by hand.
    """
    cmd = ["esptool", "--port", port, "--after", "no-reset", "read-mac"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise BenchError({
            "error": "esptool-mac-failed",
            "port": port,
            "cmd": cmd,
            "returncode": proc.returncode,
            "stderr_tail": proc.stderr.splitlines()[-5:],
        })
    found = _MAC_RE.search(proc.stdout)
    if not found:
        raise BenchError({
            "error": "esptool-mac-unparsed",
            "port": port,
            "stdout_tail": proc.stdout.splitlines()[-5:],
            "detail": "esptool ran but printed no MAC in the expected form",
        })
    return found.group(1)


def unit_identity(port, source="usb-serial"):
    """How this profile's family derives a stable unit identity.

    Not every family can use the USB descriptor. On the C3 the descriptor
    *is* the MAC. On the ESP32-S2 the download-mode serial-number descriptor
    has been observed absent, as the MAC, and as "0" across three sessions —
    so it identifies nothing, and identity must come from the chip (D14).
    """
    if source == "usb-serial":
        return unit_serial_number(port)
    if source == "esptool-mac":
        return esptool_mac(port)
    raise BenchError({
        "error": "unknown-unit-identity-source",
        "port": port,
        "source": source,
        "detail": "profile's unit_identity must be 'usb-serial' or 'esptool-mac'",
    })


def open_port(port, baud=115200, timeout=1.0, clear_dtr_rts=True):
    """Construct the port, clear DTR/RTS, then open — in that order."""
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, baud, timeout
    if clear_dtr_rts:
        s.dtr = False
        s.rts = False
    s.open()
    return s


def read_lines(port_handle, seconds):
    """Read whatever arrives for `seconds`, returned as decoded lines.

    Opening the port reboots the board (FACTS.md), so the caller has already
    triggered a fresh boot by the time this runs; the capture includes the
    ROM and Zephyr banners, kept verbatim. When the console is read through a
    bridge, it is the *bridge* that reboots on open — the target keeps
    running, so its report is caught mid-stream rather than from tick 0.
    """
    deadline = time.monotonic() + seconds
    lines = []
    while time.monotonic() < deadline:
        raw = port_handle.readline()
        if raw:
            lines.append(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
    return lines
