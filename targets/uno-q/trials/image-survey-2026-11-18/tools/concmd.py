#!/usr/bin/env python3
"""concmd.py PORT USER PASSWORD_ENV COMMAND: log in on a serial console if needed, run one command, print its output. Scratch tool (#77)."""
import os, select, sys, termios, time, tty
port, user, pwenv, cmd = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]; pw = os.environ[pwenv]
fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK); tty.setraw(fd)
a = termios.tcgetattr(fd); a[4] = a[5] = termios.B115200; a[2] |= termios.CLOCAL | termios.CREAD; a[2] &= ~termios.HUPCL
termios.tcsetattr(fd, termios.TCSANOW, a)
def rd(t, until=None):
    out = b''; end = time.time() + t
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try: out += os.read(fd, 4096)
            except BlockingIOError: pass
            if until and any(u in out for u in until): break
    return out
def wr(s): os.write(fd, s.encode() + b'\r')
wr(''); o = rd(3, [b'login:', b'$ ', b'# '])
if b'login:' in o:
    wr(user); rd(5, [b'assword:']); wr(pw); o = rd(8, [b'$ ', b'# ', b'incorrect'])
    if b'incorrect' in o: print('LOGIN FAILED'); sys.exit(1)
mark = 'EELDONE%d' % int(time.time())
wr(cmd + '; echo ' + mark[:4] + '""' + mark[4:])
o = rd(float(os.environ.get('CONCMD_TIMEOUT', '30')), [mark.encode()])
text = o.decode(errors='replace').replace('\r', '')
print(text.split('\n', 1)[1].rsplit(mark, 1)[0] if '\n' in text else text)
os.close(fd)
