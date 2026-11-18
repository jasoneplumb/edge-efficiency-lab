#!/usr/bin/env python3
"""Record the UNO Q's serial console through the BugHopper, one JSON line per console line (issue #77).

    python3 console.py --serial DP040T7C --out runs/console.ndjson
    BUGHOPPER_SERIAL=DP040T7C python3 console.py --out c.ndjson --duration-s 900 --send-cr-at 2 --no-stdin

The port is found by the adapter's USB serial number (--serial or
BUGHOPPER_SERIAL) among the host's serial ports, VID 0403 PID 6015, never by a device
path, and no other port is opened. It is opened as the scratch recorder
opened it: 115200 baud, raw, CLOCAL and CREAD set, HUPCL cleared, and no
modem-control line changed by this script. Unlike it, the settings take
effect at once without flushing, so bytes already received are kept.

The trace (--out, which must not exist) is NDJSON:

    start        the adapter's serial, the device it resolved to, the baud rate
    line         `text`, one console line with its CR LF removed, stamped with the
                 host's monotonic clock at the read that completed it; `partial`
                 when no newline came (the port was quiet for FRAGMENT_S, the line
                 passed MAX_LINE bytes, or the capture ended); `hex` holds the
                 bytes as received when they are not UTF-8
    sent         `text` and `via` (`stdin` or `schedule`): what this script sent,
                 followed by a carriage return
    capture_end  `reason` and `detail`, and counts; the last line on every ending

Every record carries `host_monotonic_ns`. What it sends is from --send-cr-at
(a carriage return at each offset, in seconds from the start) and, unless
--no-stdin, each line typed on stdin; the line `quit` ends the capture instead.
**Everything sent is written to the trace as typed: never type a password here.**

`capture_end`'s reason is `quit`, `stdin_closed`, `interrupted` (SIGINT),
`terminated` (SIGTERM) or `duration` (exit 0), after reading on until the port
is quiet for DRAIN_QUIET_S or for DRAIN_S; or `port_lost` (a read or write
failed or the port closed) or `internal_error` (exit 1), with nothing more
read. On every ending, bytes received after the last newline are written as a
`partial` line first. It is printed on stdout as the one JSON result; the
console's text goes to stderr unless --quiet.

pyserial is needed only to list the host's ports; it is imported then, so this
file loads and is tested without it. A capture that cannot begin is refused
with one `error` object on stdout, exit 2, and no trace (issue #24).
"""
import argparse
import json
import math
import os
import select
import signal
import sys
import termios
import time
import tty

VID, PID = 0x0403, 0x6015   # FTDI, FT-X series: the bench's BugHopper enumerates as 0403:6015
SERIAL_ENV = 'BUGHOPPER_SERIAL'
BAUD = 115200
FRAGMENT_S = 0.5      # quiet this long after bytes with no newline: they are written as a partial line. A candidate
MAX_LINE = 4096       # bytes with no newline beyond this are written as a partial line
POLL_S = 0.2
DRAIN_S = 1.0         # the longest an operator's ending reads on; a candidate, as capture.py's
DRAIN_QUIET_S = 0.2   # a wait this long with nothing from the port ends the drain
OPERATOR = ('quit', 'stdin_closed', 'interrupted', 'terminated', 'duration')


class Refusal(Exception):
    """Nothing was opened that is still open, and no trace was written."""

    def __init__(self, error, **why):
        super().__init__(error)
        self.why = {'error': error, **why}


class PortLost(Exception):
    """A read or write on the console's port failed, or the port closed."""


def ns(seconds):
    return int(round(seconds * 1e9))


def described(e):
    return '%s: %s' % (type(e).__name__, e)


class Bench:
    """Everything the recorder touches outside its trace, so tests can stand in a fake. pyserial is imported here."""

    def ports(self):
        try:
            from serial.tools import list_ports
        except ImportError as e:
            raise Refusal('pyserial-unavailable', detail=described(e))
        return [{'device': p.device, 'serial_number': p.serial_number, 'vid': p.vid, 'pid': p.pid}
                for p in list_ports.comports()]

    def open(self, device):
        fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            tty.setraw(fd, termios.TCSANOW)  # not tty's default TCSAFLUSH, which discards what has arrived
            a = termios.tcgetattr(fd)
            a[4] = a[5] = termios.B115200
            a[2] |= termios.CLOCAL | termios.CREAD
            a[2] &= ~termios.HUPCL
            termios.tcsetattr(fd, termios.TCSANOW, a)
        except BaseException:
            os.close(fd)
            raise
        return fd

    def close(self, fd):
        os.close(fd)

    def wait(self, fds, timeout):
        return select.select(fds, [], [], max(timeout, 0))[0]

    def read(self, fd):
        """Bytes, or b'' when there was nothing after all. Raises PortLost on an error or an end of file."""
        try:
            data = os.read(fd, 4096)
        except BlockingIOError:
            return b''
        except OSError as e:
            raise PortLost(described(e))
        if not data:
            raise PortLost('end of file')
        return data

    def write(self, fd, data):
        end = time.monotonic() + 1.0
        while data:
            try:
                data = data[os.write(fd, data):]
            except BlockingIOError:  # the port's output buffer is full: wait for room, for a second at most
                if time.monotonic() >= end:
                    raise PortLost('write did not complete in 1 s')
                select.select([], [fd], [], 0.1)
            except OSError as e:
                raise PortLost(described(e))

    def read_stdin(self, fd):
        return os.read(fd, 4096)

    def now_ns(self):
        return time.monotonic_ns()

    def wall(self):
        return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())

    def say(self, text):
        sys.stderr.write(text + '\n')
        sys.stderr.flush()


def resolve(bench, serial):
    ports = bench.ports()
    matched = [p for p in ports if p.get('serial_number') == serial and (p.get('vid'), p.get('pid')) == (VID, PID)]
    if not matched:
        raise Refusal('adapter-not-found', serial=serial, ports_listed=len(ports))
    if len(matched) > 1:
        raise Refusal('adapter-ambiguous', serial=serial, devices=[p['device'] for p in matched])
    return matched[0]['device']


class Recorder:
    def __init__(self, bench, a, fd, trace, device):
        self.bench, self.a, self.fd, self.trace = bench, a, fd, trace
        self.why, self.buf, self.last_data_ns = [], b'', None
        self.device = device
        self.counts = {'lines': 0, 'partial_lines': 0, 'sent': 0, 'bytes_received': 0}

    def start(self):
        a = self.a
        self.write({'type': 'start', 'adapter_serial': a.serial, 'device': self.device, 'baud': BAUD,
                    'wall_utc': self.bench.wall(), 'duration_s': a.duration_s, 'sends_at_s': sorted(a.send_cr_at),
                    'stdin': not a.no_stdin})

    def write(self, record, at_ns=None):
        record['host_monotonic_ns'] = self.bench.now_ns() if at_ns is None else at_ns
        self.trace.write(json.dumps(record) + '\n')
        return record

    def line(self, raw, at_ns, partial=False):
        try:
            record = {'type': 'line', 'text': raw.decode('utf-8')}
        except UnicodeDecodeError:
            record = {'type': 'line', 'text': raw.decode('utf-8', errors='replace'), 'hex': raw.hex()}
        if partial:
            record['partial'] = True
            self.counts['partial_lines'] += 1
        self.counts['lines'] += 1
        self.write(record, at_ns)
        if not self.a.quiet:
            self.bench.say(record['text'])

    def received(self, data, at_ns):
        self.counts['bytes_received'] += len(data)
        self.buf += data
        self.last_data_ns = at_ns
        while b'\n' in self.buf:
            raw, self.buf = self.buf.split(b'\n', 1)
            self.line(raw[:-1] if raw.endswith(b'\r') else raw, at_ns)
        while len(self.buf) > MAX_LINE:
            raw, self.buf = self.buf[:MAX_LINE], self.buf[MAX_LINE:]
            self.line(raw, at_ns, partial=True)

    def flush(self):
        """Bytes with no newline, as one partial line: kept, never dropped."""
        if self.buf:
            raw, self.buf = self.buf, b''
            self.line(raw, self.bench.now_ns(), partial=True)

    def send(self, text, via):
        at = self.bench.now_ns()
        self.bench.write(self.fd, text + b'\r')
        self.counts['sent'] += 1
        self.write({'type': 'sent', 'text': text.decode('utf-8', errors='replace'), 'via': via}, at)

    def read_port(self):
        data = self.bench.read(self.fd)
        if data:
            self.received(data, self.bench.now_ns())

    def loop(self):
        a, bench = self.a, self.bench
        t0 = bench.now_ns()
        sends = [t0 + ns(s) for s in sorted(a.send_cr_at)]  # every deadline in integer nanoseconds of one clock
        until = None if a.duration_s is None else t0 + ns(a.duration_s)
        stdin, typed = (None if a.no_stdin else a.stdin_fd), b''
        while not self.why:
            now = bench.now_ns()
            if until is not None and now >= until:
                self.why.append(('duration', None))
                break
            while sends and now >= sends[0]:
                sends.pop(0)
                self.send(b'', 'schedule')
            if self.buf and now - self.last_data_ns >= ns(FRAGMENT_S):
                self.flush()
            due = [now + ns(POLL_S)] + sends[:1] + ([until] if until is not None else []) \
                + ([self.last_data_ns + ns(FRAGMENT_S)] if self.buf else [])
            ready = bench.wait([self.fd] + ([stdin] if stdin is not None else []), max(min(due) - now, 0) / 1e9)
            if self.fd in ready:
                self.read_port()
            if stdin is not None and stdin in ready and not self.why:
                chunk = bench.read_stdin(stdin)
                if not chunk:
                    self.why.append(('stdin_closed', None))
                    break
                typed += chunk
                while b'\n' in typed and not self.why:
                    text, typed = typed.split(b'\n', 1)
                    text = text.rstrip(b'\r')
                    if text.strip() == b'quit':
                        self.why.append(('quit', None))
                    else:
                        self.send(text, 'stdin')

    def drain(self):
        """After an operator's ending: read until the port is quiet for one wait, or for DRAIN_S."""
        end = self.bench.now_ns() + ns(DRAIN_S)
        while True:
            left = end - self.bench.now_ns()
            if left <= 0 or self.fd not in self.bench.wait([self.fd], min(ns(DRAIN_QUIET_S), left) / 1e9):
                return
            self.read_port()


def record(bench, a, fd, trace, device):
    """The capture, ended by exactly one capture_end, whatever ends it. Returns that record."""
    r = Recorder(bench, a, fd, trace, device)
    previous = {}

    def ending(name):
        return lambda *_: r.why.append((name, None))  # appends only: the loop sees it within POLL_S

    for signum, name in ((signal.SIGINT, 'interrupted'), (signal.SIGTERM, 'terminated')):
        previous[signum] = signal.signal(signum, ending(name))
    try:
        try:
            r.start()
            r.loop()
            r.drain()
        except PortLost as e:
            r.why.insert(0, ('port_lost', str(e)))  # not drained: nothing more is read
        except Exception as e:
            r.why.insert(0, ('internal_error', described(e)))
        try:
            r.flush()
        except Exception as e:
            if r.why[0][0] in OPERATOR:
                r.why.insert(0, ('internal_error', described(e)))
        reason, detail = r.why[0]
        end = {'type': 'capture_end', 'reason': reason, 'detail': detail, **r.counts}
        try:
            r.write(end)
        except Exception as e:  # the trace cannot take it; stdout still gets the one result, and says so
            end.update(reason='internal_error', detail='writing capture_end: ' + described(e))
        return end
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def offset(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError('not a finite, non-negative number of seconds: %r' % text)
    return value


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False,
                                epilog='Everything sent is written to the trace as typed: never type a password here.')
    p.add_argument('--serial', default=os.environ.get(SERIAL_ENV),
                   help='the adapter\'s USB serial number, never a device path (default: $%s)' % SERIAL_ENV)
    p.add_argument('--out', required=True, help='the trace to write; must not exist')
    p.add_argument('--duration-s', type=offset, help='end the capture after this many seconds (default: no limit)')
    p.add_argument('--send-cr-at', type=offset, action='append', default=[], metavar='S',
                   help='send a carriage return S seconds after the start; may be repeated')
    p.add_argument('--no-stdin', action='store_true',
                   help='do not read stdin: for a capture run in the background, which ends by --duration-s or a signal')
    p.add_argument('--quiet', action='store_true', help='do not copy the console\'s text to stderr')
    a = p.parse_args(argv)
    if not a.serial or '/' in a.serial or a.serial != ''.join(a.serial.split()):
        p.error('--serial (or $%s) is the adapter\'s USB serial number, not a device path' % SERIAL_ENV)
    if a.duration_s is not None and any(s >= a.duration_s for s in a.send_cr_at):
        p.error('--send-cr-at must be before --duration-s')
    a.stdin_fd = 0
    return a


def main(argv=None, bench=None):
    a = parse(argv)
    bench = bench or Bench()
    try:
        device = resolve(bench, a.serial)
        try:
            fd = bench.open(device)
        except OSError as e:
            raise Refusal('port-unavailable', device=device, detail=described(e))
        try:
            trace = open(a.out, 'x', buffering=1)
        except OSError as e:
            bench.close(fd)
            raise Refusal('trace-exists' if isinstance(e, FileExistsError) else 'trace-unwritable', out=a.out,
                          detail=described(e))
    except Refusal as r:
        print(json.dumps(r.why), flush=True)
        return 2
    try:
        with trace:
            end = record(bench, a, fd, trace, device)
    finally:
        bench.close(fd)
    print(json.dumps(end), flush=True)
    return 0 if end['reason'] in OPERATOR else 1


if __name__ == '__main__':
    sys.exit(main())
