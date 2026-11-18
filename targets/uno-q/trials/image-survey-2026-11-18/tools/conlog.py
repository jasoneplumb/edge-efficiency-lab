#!/usr/bin/env python3
"""conlog.py PORT OUT DURATION_S [SEND_AT_S ...]: record a serial console at 115200, raw, with host monotonic time per line.
Sends one carriage return at each SEND_AT_S offset. Scratch tool for issue #77."""
import os, select, sys, termios, time, tty, json
port, out, dur = sys.argv[1], sys.argv[2], float(sys.argv[3]); sends = sorted(float(x) for x in sys.argv[4:])
fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK); tty.setraw(fd)
a = termios.tcgetattr(fd); a[4] = a[5] = termios.B115200; a[2] |= termios.CLOCAL | termios.CREAD; a[2] &= ~termios.HUPCL
termios.tcsetattr(fd, termios.TCSANOW, a)
t0 = time.monotonic(); buf = b''
with open(out, 'w', buffering=1) as f:
    f.write(json.dumps({'type': 'start', 'port': port, 'wall_utc': time.strftime('%FT%TZ', time.gmtime()), 'sends_at_s': sends}) + '\n')
    while time.monotonic() - t0 < dur:
        now = time.monotonic() - t0
        if sends and now >= sends[0]:
            os.write(fd, b'\r'); f.write(json.dumps({'type': 'sent_cr', 't_s': round(now, 3)}) + '\n'); sends.pop(0)
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try: buf += os.read(fd, 4096)
            except BlockingIOError: continue
            while b'\n' in buf:
                line, buf = buf.split(b'\n', 1)
                f.write(json.dumps({'type': 'line', 't_s': round(time.monotonic() - t0, 3), 'text': line.decode(errors='replace').rstrip('\r')}) + '\n')
    if buf: f.write(json.dumps({'type': 'line', 't_s': round(time.monotonic() - t0, 3), 'text': buf.decode(errors='replace'), 'partial': True}) + '\n')
    f.write(json.dumps({'type': 'capture_end', 'reason': 'duration', 't_s': round(time.monotonic() - t0, 3)}) + '\n')
os.close(fd)
