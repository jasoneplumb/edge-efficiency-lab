"""Read a MicroPython board's identity over its raw REPL, port found by USB serial number; one JSON line."""
import json, sys, time
import serial
from serial.tools import list_ports
sn = sys.argv[1]
code = sys.argv[2].encode()
ports = [p.device for p in list_ports.comports() if p.serial_number == sn]
if len(ports) != 1:
    print(json.dumps({"ok": False, "error": "port-not-unique", "found": len(ports)})); sys.exit(2)
with serial.Serial(ports[0], 115200, timeout=2) as s:
    s.write(b"\r\x03\x03"); time.sleep(0.3); s.reset_input_buffer()
    s.write(b"\x01"); time.sleep(0.3); s.read(s.in_waiting or 1)      # raw REPL
    s.write(code + b"\x04")
    out = b""; t = time.time()
    while time.time() - t < 10 and not out.endswith(b"\x04>"):
        out += s.read(s.in_waiting or 1)
    s.write(b"\x02")                                                  # back to the friendly REPL
ok, rest = out[:2], out[2:]
stdout, _, err = rest.partition(b"\x04")
print(json.dumps({"ok": ok == b"OK" and not err.strip(b"\x04>"), "device": ports[0], "stdout": stdout.decode(errors="replace"), "stderr": err.rstrip(b"\x04>").decode(errors="replace")}))
