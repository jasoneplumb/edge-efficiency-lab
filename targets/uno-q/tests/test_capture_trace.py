"""What host/capture.py writes to the trace, against a fake serial port (issue #5).

REQ-005: every record received is written with a host timestamp, a line that
is not a JSON object becomes a parse_error record, and an existing trace is
never overwritten. No board and no pyserial: a stand-in `serial` module is
installed before capture.py is loaded. How a capture ends, and what the
recorder does when the port fails, is test_capture.py's (issue #4): here every
capture ends by the operator's stdin closing, and `run_capture` checks the
`capture_end` record that says so and hands back the records before it.

What is written once the capture has been told to end is here too (issue #23):
an operator's ending is drained, for at most `DRAIN_S`, and a last line with no
newline is a parse_error. A capture that ends because the port or the host
recorder failed is not drained: nothing more is read. The part of a line it
had already received is written all the same (issue #36).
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
    """Hands the reader the given chunks, then reads as an idle port. Never fails, unless given `read_fails`.

    With `read_fails`, an exception, the read after the last chunk raises it, and the operator is never
    told the port's data has been handled: the failure is what ends the capture, not a closed stdin.
    """

    def __init__(self, chunks, read_fails=None):
        self.chunks = list(chunks)
        self.read_fails = read_fails
        self.opened_with = None
        self.closed = False
        self.drained = threading.Event()

    def __call__(self, *args, **kwargs):  # stands in for serial.Serial(...)
        self.opened_with = (args, kwargs)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        self.closed = True

    def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        # The reader only asks again once it has handled the previous chunk.
        if self.read_fails:
            raise self.read_fails
        self.drained.set()
        time.sleep(.001)
        return b''

    def write(self, data):
        return len(data)

    def flush(self):
        pass


class StreamingPort(FakePort):
    """A recorder that is never quiet, as the Pico 2 firmware's 100 Hz samples are meant not to be.

    Every read ends part-way through a sample: read n hands over the rest of
    sample n-1 and the first CUT bytes of sample n. The operator acts after
    the third read. Writes raise `write_fails` if given one.
    """
    CUT = 10

    def __init__(self, write_fails=None):
        super().__init__([])
        self.reads = 0
        self.write_fails = write_fails

    @staticmethod
    def sample(n):
        return record(type='sample', t_us=n, seq=n)

    def read(self, size):
        self.reads += 1
        if self.reads == 3:
            self.drained.set()
        time.sleep(.001)
        rest = self.sample(self.reads - 1)[self.CUT:] if self.reads > 1 else b''
        return rest + self.sample(self.reads)[:self.CUT]

    def write(self, data):
        if self.write_fails:
            raise self.write_fails
        return len(data)


class FailsInTheDrain(FakePort):
    """Hands over the chunks, then the first part of a line, a byte a read, and fails FAILS_AFTER_S after stdin closed.

    The wait is so that the operator's ending is recorded before the port fails. A read in the drain
    is never empty, so with a long DRAIN_S the failure is what ends it.
    """
    FAILS_AFTER_S = .2

    def __init__(self, chunks):
        super().__init__(chunks)
        self.closed_at = None

    def read(self, size):
        if self.chunks or self.closed_at is None:
            return super().read(size)
        if time.monotonic() - self.closed_at >= self.FAILS_AFTER_S:
            raise SerialException('fake: device disconnected')
        time.sleep(.001)
        return b'x'


class Operator:
    """Stands in for stdin: once the port's data has been handled, says `say` if given, then closes.

    capture.py reads commands from `sys.stdin.buffer.raw`, so this is its own `buffer` and `raw`.
    """

    def __init__(self, port, say=b''):
        self.port = port
        self.lines = [say] if say else []
        self.buffer = self.raw = self

    def readline(self):
        if not self.port.drained.wait(10):
            raise AssertionError('the reader never drained the fake port')
        if self.lines:
            return self.lines.pop(0)
        self.port.closed_at = time.monotonic()
        return b''


def record(**fields):
    return (json.dumps(fields) + '\n').encode()


NOT_HELD = {'held': False, 'by': None, 'detail': 'a stand-in: none taken'}


class Slept:
    """Stands in for hostsleep.Watch (#146): slept() reports plan[n] after the n-th read of the port, 1-based, and
    None otherwise. A made-up sleep: no clock is moved and the host running the tests does not sleep."""

    def __init__(self, plan):
        self.plan, self.reads, self.resets = dict(plan), 0, 0

    def __call__(self):  # capture.py builds its Watch with no argument
        return self

    def slept(self):
        self.reads += 1
        return self.plan.get(self.reads)

    def reset(self):
        self.resets += 1


class CaptureCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = pathlib.Path(tmp.name) / 'trace.ndjson'
        # capture.main() installs its own SIGINT handler; give the test runner its own back.
        self.addCleanup(signal.signal, signal.SIGINT, signal.getsignal(signal.SIGINT))

    def run_capture(self, chunks, port=None, say=b'', reason='stdin_closed', status=0, held=None, watch=None):
        """Run capture.main() over the chunks. Returns (trace records, records echoed to the operator).

        Both are returned without the final `capture_end` record, which is checked here. No caffeinate is run:
        hostsleep's hold() and release() are stand-ins, hold() answering `held` (none held by default), and
        its Watch is `watch`, by default one that never reports a sleep (#146). `self.stderr` keeps what the
        operator was told.
        """
        port = port or FakePort(chunks)
        held = held or NOT_HELD
        # A port whose read fails never releases the stand-in operator; let that thread go when the test is over.
        self.addCleanup(port.drained.set)
        echoed, self.stderr = io.StringIO(), io.StringIO()
        self.keeper = object()
        with mock.patch.object(fake_serial, 'Serial', port, create=True), \
                mock.patch.object(sys, 'argv', ['capture.py', '--port', 'fake', '--out', str(self.out)]), \
                mock.patch.object(sys, 'stdin', Operator(port, say)), \
                mock.patch.object(capture.hostsleep, 'hold', return_value=(self.keeper, held)) as self.hold, \
                mock.patch.object(capture.hostsleep, 'release') as self.release, \
                mock.patch.object(capture.hostsleep, 'Watch', watch or Slept({})), \
                contextlib.redirect_stdout(echoed), contextlib.redirect_stderr(self.stderr):
            main_status = capture.main()
        self.assertEqual(port.chunks, [])
        trace = [json.loads(line) for line in self.out.read_text().splitlines()]
        echoed = [json.loads(line) for line in echoed.getvalue().splitlines()]
        end = trace.pop()
        self.assertEqual((end['type'], end['reason'], main_status), ('capture_end', reason, status))
        self.assertEqual(end['detail'] is None, status == 0)
        self.assertEqual(end['sleep_assertion'], held)
        self.assertEqual(echoed.pop(), end)
        self.hold.assert_called_once_with()
        self.release.assert_called_once_with(self.keeper)
        return trace, echoed

    def assert_whole_samples_then(self, trace, last):
        """Samples 1, 2, 3... with none missing, then `last`: 'cut' for the sample the ending cut, or nothing."""
        samples = trace[:-1] if last == 'cut' else trace
        self.assertEqual([(r['type'], r.get('seq')) for r in samples],
                         [('sample', n) for n in range(1, len(samples) + 1)])
        if last == 'cut':
            cut = StreamingPort.sample(len(samples) + 1)[:StreamingPort.CUT]
            self.assertEqual((trace[-1]['type'], trace[-1].get('raw'), trace[-1].get('cut')),
                             ('parse_error', cut.decode(), True))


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

    def test_a_deeply_nested_line(self):
        # json.loads raises RecursionError, not ValueError, on Python 3.9 and 3.11 (issue #42).
        line = b'[' * 2000
        self.assert_parse_error(line, line.decode())
        self.assert_parse_error(b'{"a":' * 2000, (b'{"a":' * 2000).decode())

    def test_bytes_that_are_not_utf8(self):
        self.assert_parse_error(b'{"type": "sample", "v": \xff\xfe}', '{"type": "sample", "v": ��}')

    def test_a_parse_error_does_not_lose_its_neighbours(self):
        trace, _ = self.run_capture([record(type='sample', t_us=1, seq=0), b'garbage\n',
                                     record(type='sample', t_us=3, seq=2)])
        self.assertEqual([r['type'] for r in trace], ['sample', 'parse_error', 'sample'])

    def test_a_last_line_with_no_newline_is_a_parse_error(self):
        # Issue #23. It was dropped: the trace gave no sign that the recorder had been part-way through a record.
        trace, echoed = self.run_capture([record(type='mark', name='a', t_us=5), b'{"type": "mark", "na'])
        self.assertEqual([r['type'] for r in trace], ['mark', 'parse_error'])
        self.assertEqual(trace[1]['raw'], '{"type": "mark", "na')
        self.assertIsInstance(trace[1]['host_monotonic_ns'], int)
        self.assertNotIn('t_us', trace[1])
        self.assertEqual(echoed[-1], trace[1])

    def test_only_the_line_the_ending_cut_is_marked_cut(self):
        # Issue #39: the analyzer excuses the cut line and no other parse_error, so the record has to say which it is.
        trace, _ = self.run_capture([b'garbage\n', b'{"type": "mark", "na\n', b'{"type": "mark", "na'])
        self.assertEqual([(r['type'], r.get('cut')) for r in trace],
                         [('parse_error', None), ('parse_error', None), ('parse_error', True)])
        self.assertNotIn('cut', trace[0])

    def test_a_last_line_that_is_complete_but_for_its_newline_is_still_a_parse_error(self):
        # The host cannot tell a record that lacks only its newline from the first part of a longer one.
        whole = record(type='mark', name='a', t_us=5).rstrip(b'\n')
        trace, _ = self.run_capture([whole])
        self.assertEqual([(r['type'], r.get('raw')) for r in trace], [('parse_error', whole.decode())])

    def test_trailing_whitespace_with_no_newline_is_not_a_record(self):
        trace, _ = self.run_capture([record(type='mark', name='a', t_us=5) + b' \r'])
        self.assertEqual([r['type'] for r in trace], ['mark'])


class Ending(CaptureCase):
    """What is read once the capture has been told to end (issue #23)."""

    def test_a_quiet_port_ends_the_drain_without_waiting_for_the_bound(self):
        began = time.monotonic()
        with mock.patch.object(capture, 'DRAIN_S', 5.0):
            trace, _ = self.run_capture([record(type='mark', name='a', t_us=5)])
        self.assertLess(time.monotonic() - began, 2.5)
        self.assertEqual([r['type'] for r in trace], ['mark'])

    def test_the_drain_of_a_port_that_is_never_quiet_is_bounded(self):
        port = StreamingPort()
        began = time.monotonic()
        with mock.patch.object(capture, 'DRAIN_S', .05):
            trace, _ = self.run_capture([], port=port)
        took = time.monotonic() - began
        # Unbounded, the reader would outlive main()'s join, a second longer than the bound, and write no cut line.
        self.assertLess(took, 1.5)
        self.assert_whole_samples_then(trace, 'cut')
        # It read on after the operator closed stdin, which was during the third read.
        self.assertGreater(len(trace), 3)

    def test_a_lost_recorder_is_not_drained(self):
        # REQ-016: it ends at once. With DRAIN_S this long, a drain would show as a second of samples.
        port = StreamingPort(write_fails=SerialException('fake: write failed'))
        began = time.monotonic()
        with mock.patch.object(capture, 'DRAIN_S', 1.0):
            trace, _ = self.run_capture([], port=port, say=b'MARK a\n', reason='recorder_lost', status=1)
        self.assertLess(time.monotonic() - began, .9)
        # Issue #36: the first bytes of the sample the host was part-way through are kept. They were dropped.
        self.assert_whole_samples_then(trace, 'cut')


class LostMidLine(CaptureCase):
    """Issue #36: the bytes received after the last newline are written when the port or the host recorder fails.

    They are the last thing the recorder said. Nothing more is read to get them, so the ending is not delayed.
    """
    PART = b'{"type": "mark", "na'

    def assert_part_is_kept(self, read_fails, reason):
        port = FakePort([record(type='mark', name='a', t_us=5), self.PART], read_fails=read_fails)
        began = time.monotonic()
        with mock.patch.object(capture, 'DRAIN_S', 5.0):
            trace, echoed = self.run_capture([], port=port, reason=reason, status=1)
        self.assertLess(time.monotonic() - began, .9)
        self.assertEqual([r['type'] for r in trace], ['mark', 'parse_error'])
        self.assertEqual(trace[1]['raw'], self.PART.decode())
        # Marked as the operator's cut line is (issue #39). The analyzer excuses the mark only before an operator's ending.
        self.assertIs(trace[1]['cut'], True)
        self.assertIsInstance(trace[1]['host_monotonic_ns'], int)
        self.assertNotIn('t_us', trace[1])
        # The operator is shown it, before the capture_end that run_capture has taken off.
        self.assertEqual(echoed[-1], trace[1])

    def test_a_read_that_fails_mid_line_keeps_the_part_received(self):
        self.assert_part_is_kept(SerialException('fake: device disconnected'), 'recorder_lost')

    def test_a_read_that_fails_with_another_exception_keeps_it_too(self):
        # What pyserial raises when a Pico is unplugged is not established; anything else is an internal_error.
        self.assert_part_is_kept(RuntimeError('fake: reader bug'), 'internal_error')

    def test_a_command_thread_that_dies_keeps_the_part_received(self):
        port = StreamingPort(write_fails=RuntimeError('fake: writer bug'))
        began = time.monotonic()
        with mock.patch.object(capture, 'DRAIN_S', 1.0):
            trace, _ = self.run_capture([], port=port, say=b'MARK a\n', reason='internal_error', status=1)
        self.assertLess(time.monotonic() - began, .9)
        self.assert_whole_samples_then(trace, 'cut')

    def test_a_port_lost_between_lines_adds_no_record(self):
        for tail in (b'', b' \r'):
            port = FakePort([record(type='mark', name='a', t_us=5) + tail],
                            read_fails=SerialException('fake: device disconnected'))
            trace, _ = self.run_capture([], port=port, reason='recorder_lost', status=1)
            self.assertEqual([r['type'] for r in trace], ['mark'])
            self.out.unlink()

    def test_a_line_that_is_complete_but_for_its_newline_is_still_a_parse_error(self):
        whole = record(type='mark', name='a', t_us=5).rstrip(b'\n')
        port = FakePort([whole], read_fails=SerialException('fake: device disconnected'))
        trace, _ = self.run_capture([], port=port, reason='recorder_lost', status=1)
        self.assertEqual([(r['type'], r.get('raw')) for r in trace], [('parse_error', whole.decode())])

    def test_a_port_that_fails_during_an_operators_drain_keeps_the_part_received(self):
        # The operator's ending came first, so it is the reason recorded; the bytes the drain had read are kept.
        port = FailsInTheDrain([record(type='mark', name='a', t_us=5)])
        with mock.patch.object(capture, 'DRAIN_S', 5.0):
            trace, _ = self.run_capture([], port=port)
        self.assertEqual([r['type'] for r in trace], ['mark', 'parse_error'])
        self.assertEqual(set(trace[1]['raw']), {'x'})


class Refused(CaptureCase):
    """A capture that cannot begin: one JSON object on stdout, exit status 2, no trace written (issue #24)."""

    def refused(self, port, out=None):
        """Run capture.main() to its refusal. Returns the one JSON object it printed; a refusal that raises fails here.

        A capture that cannot begin takes no sleep assertion (#146): a hold() here fails the test.
        """
        printed = io.StringIO()
        with mock.patch.object(fake_serial, 'Serial', port, create=True), \
                mock.patch.object(sys, 'argv', ['capture.py', '--port', 'fake', '--out', str(out or self.out)]), \
                mock.patch.object(sys, 'stdin', io.StringIO('')), \
                mock.patch.object(capture.hostsleep, 'hold', side_effect=AssertionError('held for a refusal')), \
                contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
            status = capture.main()
        self.assertEqual(status, 2)
        return json.loads(printed.getvalue())  # exactly one object: no record and no capture_end

    def test_an_existing_trace_is_not_overwritten(self):
        self.out.write_text('{"type": "mark", "name": "earlier run", "t_us": 1}\n')
        before = self.out.read_bytes()
        port = FakePort([record(type='mark', name='a', t_us=5)])
        why = self.refused(port)
        self.assertEqual((why['error'], why['out']), ('trace-exists', str(self.out)))
        self.assertIn('FileExistsError', why['detail'])
        self.assertEqual(self.out.read_bytes(), before)
        # Refused before anything was taken from the port, and the port is not left open.
        self.assertEqual(len(port.chunks), 1)
        self.assertTrue(port.closed)

    def test_an_empty_existing_file_is_not_overwritten_either(self):
        self.out.touch()
        self.assertEqual(self.refused(FakePort([]))['error'], 'trace-exists')
        self.assertEqual(self.out.read_bytes(), b'')

    def test_a_trace_that_cannot_be_created_is_refused(self):
        out = self.out.parent / 'no such directory' / 'trace.ndjson'
        port = FakePort([record(type='mark', name='a', t_us=5)])
        why = self.refused(port, out)
        self.assertEqual((why['error'], why['out']), ('trace-unwritable', str(out)))
        self.assertIn('FileNotFoundError', why['detail'])
        self.assertFalse(out.parent.exists())
        self.assertEqual(len(port.chunks), 1)
        self.assertTrue(port.closed)

    def test_a_port_that_cannot_be_opened_is_refused_and_no_trace_is_created(self):
        def unavailable(*args, **kwargs):
            raise SerialException('fake: could not open port')
        why = self.refused(unavailable)
        self.assertEqual(why, dict(error='port-unavailable', port='fake',
                                   detail='SerialException: fake: could not open port'))
        self.assertFalse(self.out.exists())

    def test_a_port_that_fails_to_open_for_another_reason_is_not_called_unavailable(self):
        # Only what the serial module calls a serial failure is a refusal by this name.
        def broken(*args, **kwargs):
            raise RuntimeError('fake: a bug')
        with self.assertRaises(RuntimeError):
            self.refused(broken)
        self.assertFalse(self.out.exists())


class HostSleep(CaptureCase):
    """The bench host's sleep (#146), against a stand-in Watch and stand-in hold() and release(): no caffeinate is
    run, no clock is moved, and the host running the tests does not sleep."""

    HELD = {'held': True, 'by': '/usr/bin/caffeinate -i -w 4242', 'detail': None}

    def test_a_sleep_during_a_read_is_written_before_what_that_read_returned(self):
        watch = Slept({2: 600.12345})
        chunks = [record(type='sample', t_us=n, seq=n) for n in (1, 2, 3)]
        trace, echoed = self.run_capture(chunks, watch=watch)
        self.assertEqual([(r['type'], r.get('seq')) for r in trace],
                         [('sample', 1), ('host_slept', None), ('sample', 2), ('sample', 3)])
        slept = trace[1]
        self.assertEqual(slept['parted_s'], 600.123)
        self.assertIn('host_monotonic_ns', slept)
        self.assertNotIn('t_us', slept, 'the host has no time on the recorder clock to give it')
        self.assertEqual(echoed, [slept], 'the operator is told; samples are not echoed')
        self.assertEqual(watch.resets, watch.reads, 'each read is judged on its own')

    def test_a_wall_clock_set_back_is_written_too(self):
        trace, _ = self.run_capture([record(type='mark', name='a', t_us=1)], watch=Slept({1: -3600.0}))
        self.assertEqual([(r['type'], r.get('parted_s')) for r in trace], [('host_slept', -3600.0), ('mark', None)])

    def test_capture_end_says_the_assertion_was_held_and_the_operator_is_not_warned(self):
        self.run_capture([record(type='mark', name='a', t_us=1)], held=self.HELD)  # run_capture checks capture_end
        self.assertNotIn('No sleep assertion', self.stderr.getvalue())

    def test_one_not_held_is_a_warning_and_the_capture_goes_on(self):
        trace, _ = self.run_capture([record(type='mark', name='a', t_us=1)])
        self.assertEqual([r['type'] for r in trace], ['mark'])
        self.assertIn('No sleep assertion is held (a stand-in: none taken)', self.stderr.getvalue())

    def test_the_watch_parts_on_either_side_of_its_bound(self):
        hostsleep = capture.hostsleep
        clocks = {'now': 100.0, 'wall': 5000.0}
        watch = hostsleep.Watch(lambda: clocks['now'], lambda: clocks['wall'])
        for wall_ahead, slept in ((hostsleep.HOST_SLEPT_S - 0.5, None), (hostsleep.HOST_SLEPT_S + 0.5, True),
                                  (-(hostsleep.HOST_SLEPT_S + 0.5), True)):
            watch.reset()
            clocks['now'] += 1.0
            clocks['wall'] += 1.0 + wall_ahead
            got = watch.slept()
            if slept:
                self.assertAlmostEqual(got, wall_ahead, places=9)
            else:
                self.assertIsNone(got, wall_ahead)


if __name__ == '__main__':
    unittest.main()
