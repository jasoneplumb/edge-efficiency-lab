"""Send one serial break and then one key through the adapter found by USB serial number, and record what the
console sends back for a few seconds; one JSON line (issue #133). Used to show that a break no longer arms SysRq."""
import json, sys, time
import serial
from serial.tools import list_ports
sn, key, listen_s = sys.argv[1], sys.argv[2].encode(), float(sys.argv[3])
ports = [p.device for p in list_ports.comports() if p.serial_number == sn and p.vid == 0x0403 and p.pid == 0x6015]
if len(ports) != 1:
    print(json.dumps({"ok": False, "error": "adapter-not-unique", "found": len(ports)})); sys.exit(2)
with serial.Serial(ports[0], 115200, timeout=0.1) as s:
    s.reset_input_buffer()
    t0 = time.time()
    s.send_break(duration=0.5); time.sleep(0.5); s.write(key); s.flush()
    got = b""
    while time.time() - t0 < listen_s:
        got += s.read(256)
print(json.dumps({"ok": True, "wall_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "break_s": 0.5,
                  "key": key.decode(), "key_after_break_s": 1.0, "listen_s": listen_s,
                  "received": got.decode("utf-8", "replace")}))
