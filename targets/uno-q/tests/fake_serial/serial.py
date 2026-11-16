"""A stand-in for pyserial, for test_capture.py only. It is not pyserial.

It gives host/capture.py the three names it uses (`Serial`,
`SerialException`, and `Serial` as a context manager with `read`, `write`,
`flush` and `close`) and fails on request. What the real package raises when a
Pico's USB connection drops is not established by this file.

FAKE_SERIAL_MODE selects the behaviour:

  ok         one `start` record, then silence. `MARK <label>` is answered
             with a `mark` record, as the recorder firmware does.
  drop       one `start` record, then every read raises SerialException.
  crash      one `start` record, then every read raises RuntimeError: the
             reader thread dying for a reason that is not a serial one.
  writefail  as `ok`, but every write raises SerialException.
  absent     the port cannot be opened: `Serial(...)` raises SerialException.
  partial    as `ok`, but the `mark` is followed by the first part of a
             sample with no newline, and nothing more: the line an
             operator's ending cuts (issue #39).
"""
import json
import os
import threading
import time


class SerialException(OSError):
    pass


class Serial:
    def __init__(self, port, baudrate, timeout=None):
        self.mode = os.environ['FAKE_SERIAL_MODE']
        if self.mode == 'absent':
            raise SerialException('fake: could not open port %s' % port)
        self.timeout = timeout
        self.lock = threading.Lock()
        self.pending = [self._line(type='start', t_us=0)]
        self.reads = 0

    @staticmethod
    def _line(**record):
        return (json.dumps(record) + '\n').encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def read(self, size):
        with self.lock:
            self.reads += 1
            if self.pending:
                return self.pending.pop(0)
            failing = self.reads > 1
        if failing and self.mode == 'drop':
            raise SerialException('fake: device disconnected')
        if failing and self.mode == 'crash':
            raise RuntimeError('fake: reader bug')
        time.sleep(self.timeout or 0)
        return b''

    def write(self, data):
        if self.mode == 'writefail':
            raise SerialException('fake: write failed')
        words = data.decode().split()
        if words[:1] == ['MARK'] and len(words) == 2:
            with self.lock:
                self.pending.append(self._line(type='mark', name=words[1], t_us=1))
                if self.mode == 'partial':
                    self.pending.append(b'{"type": "sam')
        return len(data)

    def flush(self):
        pass
