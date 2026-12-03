"""Send N serial breaks through the adapter found by USB serial number; one JSON line."""
import json, sys, time
import serial
from serial.tools import list_ports
sn, n = sys.argv[1], int(sys.argv[2])
ports = [p.device for p in list_ports.comports() if p.serial_number == sn and p.vid == 0x0403 and p.pid == 0x6015]
if len(ports) != 1:
    print(json.dumps({"ok": False, "error": "adapter-not-unique", "found": len(ports)})); sys.exit(2)
with serial.Serial(ports[0], 115200, timeout=0) as s:
    for _ in range(n):
        s.send_break(duration=0.5); time.sleep(1.0)
print(json.dumps({"ok": True, "breaks": n, "duration_s": 0.5, "wall_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
