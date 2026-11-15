"""What host/capture.py writes to the trace, against a fake serial port (issue #5).

REQ-005: every record received is written with a host timestamp, a line that
is not a JSON object becomes a parse_error record, and an existing trace is
never overwritten. No board and no pyserial: a stand-in `serial` module is
installed before capture.py is loaded. How a capture ends, and what the
recorder does when the port fails, is test_capture.py's (issue #4): here every
capture ends by the operator's stdin closing, and `run_capture` checks the
`capture_end` record that says so and hands back the records before it.
"""
import contextlib
import importlib.util
import io
import json
import pathlib
import signal
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

CAPTURE = pathlib.Path(__file__).resolve().parents[1] / 'host' / 'capture.py'


class SerialException(Exception):
    pass


fake_serial = types.ModuleType('serial')
fake_serial.SerialException = SerialException


def load_capture():
    """Load capture.py with the stand-in bound as its `serial`, whether or not pyserial is installed."""
    spec = importlib.util.spec_from_file_location('capture_under_test', CAPTURE)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {'serial': fake_serial}):
        spec.loader.exec_module(module)
    return module


capture = load_capture()


class FakePort:
    """Hands the reader the given chunks, then reads as an idle port. Never fails."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.opened_with = None
        self.drained = threading.Event()

    def __call__(self, *args, **kwargs):  # stands in for serial.Serial(...)
        self.opened_with = (args, kwargs)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        # The reader only asks again once it has handled the previous chunk.
        self.drained.set()
        time.sleep(.001)
        return b''

    def write(self, data):
        return len(data)

    def flush(self):
        pass


class Operator:
    """Stands in for stdin: says nothing, and closes once the port's data has been handled.

    capture.py reads commands from `sys.stdin.buffer.raw`, so this is its own `buffer` and `raw`.
    """

    def __init__(self, port):
        self.port = port
        self.buffer = self.raw = self

    def readline(self):
        if not self.port.drained.wait(10):
            raise AssertionError('the reader never drained the fake port')
        return b''


def record(**fields):
    return (json.dumps(fields) + '\n').encode()


class CaptureCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = pathlib.Path(tmp.name) / 'trace.ndjson'
        # capture.main() installs its own SIGINT handler; give the test runner its own back.
        self.addCleanup(signal.signal, signal.SIGINT, signal.getsignal(signal.SIGINT))

    def run_capture(self, chunks):
        """Run capture.main() over the chunks. Returns (trace records, records echoed to the operator).

        Both are returned without the final `capture_end` record, which is checked here.
        """
        port = FakePort(chunks)
        echoed = io.StringIO()
        with mock.patch.object(fake_serial, 'Serial', port, create=True), \
                mock.patch.object(sys, 'argv', ['capture.py', '--port', 'fake', '--out', str(self.out)]), \
                mock.patch.object(sys, 'stdin', Operator(port)), \
                contextlib.redirect_stdout(echoed), contextlib.redirect_stderr(io.StringIO()):
            status = capture.main()
        self.assertEqual(port.chunks, [])
        trace = [json.loads(line) for line in self.out.read_text().splitlines()]
        echoed = [json.loads(line) for line in echoed.getvalue().splitlines()]
        end = trace.pop()
        self.assertEqual((end['type'], end['reason'], end['detail'], status), ('capture_end', 'stdin_closed', None, 0))
        self.assertEqual(echoed.pop(), end)
        return trace, echoed


class TraceRecords(CaptureCase):
    def test_every_record_is_written_with_a_host_timestamp(self):
        sent = [dict(type='start', t_us=1), dict(type='sample', t_us=2, seq=0, v=5.0, i=.1, p=.5),
                dict(type='event', name='heartbeat', level=1, t_us=3),
                dict(type='event', name='wake', level=1, t_us=4), dict(type='mark', name='a', t_us=5),
                dict(type='acq_error', t_us=6, seq=1, error='x'), dict(type='command_error', t_us=7, error='y')]
        trace, _ = self.run_capture([record(**r) for r in sent])
        stamps = [r.pop('host_monotonic_ns') for r in trace]
        self.assertEqual(trace, sent)
        self.assertTrue(all(isinstance(s, int) for s in stamps))
        self.assertEqual(stamps, sorted(stamps))

    def test_samples_and_heartbeats_are_not_echoed_but_everything_else_is(self):
        sent = [dict(type='sample', t_us=2, seq=0), dict(type='event', name='heartbeat', level=1, t_us=3),
                dict(type='event', name='wake', level=1, t_us=4), dict(type='mark', name='a', t_us=5)]
        trace, echoed = self.run_capture([record(**r) for r in sent])
        self.assertEqual(len(trace), 4)
        self.assertEqual([(r['type'], r.get('name')) for r in echoed], [('event', 'wake'), ('mark', 'a')])

    def test_a_line_split_across_reads_is_one_record(self):
        line = record(type='mark', name='a', t_us=5)
        trace, _ = self.run_capture([line[:7], line[7:20], line[20:] + record(type='mark', name='b', t_us=6)])
        self.assertEqual([(r['type'], r['name']) for r in trace], [('mark', 'a'), ('mark', 'b')])

    def test_blank_lines_and_carriage_returns_are_not_records(self):
        trace, _ = self.run_capture([b'\n\r\n   \n' + record(type='mark', name='a', t_us=5).replace(b'\n', b'\r\n')])
        self.assertEqual([r['type'] for r in trace], ['mark'])


class ParseErrors(CaptureCase):
    def assert_parse_error(self, line, raw):
        good = dict(type='mark', name='after', t_us=9)
        trace, echoed = self.run_capture([line + b'\n' + record(**good)])
        self.assertEqual(len(trace), 2, trace)
        bad = trace[0]
        self.assertEqual(bad['type'], 'parse_error')
        self.assertEqual(bad['raw'], raw)
        self.assertIsInstance(bad['host_monotonic_ns'], int)
        # The host cannot place the line on the recorder's clock, and does not pretend to.
        self.assertNotIn('t_us', bad)
        # The record after the corrupt line is kept, and the operator is shown the error.
        self.assertEqual({k: trace[1][k] for k in good}, good)
        self.assertEqual(echoed[0]['type'], 'parse_error')
        self.out.unlink()

    def test_text_that_is_not_json(self):
        self.assert_parse_error(b'Traceback (most recent call last):', 'Traceback (most recent call last):')

    def test_truncated_record(self):
        self.assert_parse_error(b'{"type": "sample", "t_us": 12', '{"type": "sample", "t_us": 12')

    def test_two_records_run_together(self):
        self.assert_parse_error(b'{"type": "sam{"type": "mark", "name": "a", "t_us": 5}',
                                '{"type": "sam{"type": "mark", "name": "a", "t_us": 5}')

    def test_json_that_is_not_an_object(self):
        for line in (b'5', b'[1, 2]', b'"sample"', b'null'):
            self.assert_parse_error(line, line.decode())

    def test_bytes_that_are_not_utf8(self):
        self.assert_parse_error(b'{"type": "sample", "v": \xff\xfe}', '{"type": "sample", "v": ��}')

    def test_a_parse_error_does_not_lose_its_neighbours(self):
        trace, _ = self.run_capture([record(type='sample', t_us=1, seq=0), b'garbage\n',
                                     record(type='sample', t_us=3, seq=2)])
        self.assertEqual([r['type'] for r in trace], ['sample', 'parse_error', 'sample'])


class ExistingTrace(CaptureCase):
    def test_an_existing_trace_is_not_overwritten(self):
        self.out.write_text('{"type": "mark", "name": "earlier run", "t_us": 1}\n')
        before = self.out.read_bytes()
        port = FakePort([record(type='mark', name='a', t_us=5)])
        with mock.patch.object(fake_serial, 'Serial', port, create=True), \
                mock.patch.object(sys, 'argv', ['capture.py', '--port', 'fake', '--out', str(self.out)]), \
                mock.patch.object(sys, 'stdin', io.StringIO('')), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(FileExistsError):
                capture.main()
        self.assertEqual(self.out.read_bytes(), before)
        # Refused before anything was taken from the port.
        self.assertEqual(len(port.chunks), 1)

    def test_an_empty_existing_file_is_not_overwritten_either(self):
        self.out.touch()
        with mock.patch.object(fake_serial, 'Serial', FakePort([]), create=True), \
                mock.patch.object(sys, 'argv', ['capture.py', '--port', 'fake', '--out', str(self.out)]), \
                mock.patch.object(sys, 'stdin', io.StringIO('')), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(FileExistsError):
                capture.main()
        self.assertEqual(self.out.read_bytes(), b'')


if __name__ == '__main__':
    unittest.main()
