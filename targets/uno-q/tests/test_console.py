"""host/console.py against a fake port, a fake stdin and a fake clock, and once against a pseudo-terminal (issue #77).

No serial port of any adapter is listed or opened here. FakeBench stands in
for the one class through which console.py touches the outside: it lists
made-up ports (the BugHopper's and the other adapter that the bench host also
presents), hands out bytes on the port and on stdin at scripted times on a
clock that moves only when the recorder waits, and takes what is written.
The console lines in it are copied in form from the committed excerpts
(`voldown-wake-2026-11-18T013603Z/console-excerpt.txt`) and are not a
capture. The last class runs the real Bench against a pseudo-terminal this
process opens: that shows the termios settings and the reading and writing
of a tty, and nothing about an FT230X, its driver or the board's console.
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import signal
import sys
import tempfile
import termios
import tty
import types
import unittest
from unittest import mock

TOOL = pathlib.Path(__file__).resolve().parents[1] / 'host' / 'console.py'
spec = importlib.util.spec_from_file_location('console_under_test', TOOL)
console = importlib.util.module_from_spec(spec)
spec.loader.exec_module(console)

SERIAL = 'FAKE0001'
DEVICE = '/dev/cu.usbserial-FAKE0001'
OTHER = {'device': '/dev/cu.usbserial-1420', 'serial_number': '1420', 'vid': 0x067B, 'pid': 0x2303}
OURS = {'device': DEVICE, 'serial_number': SERIAL, 'vid': 0x0403, 'pid': 0x6015}
PORT, STDIN = 7, 0
ENTRY = b'[  203.337794] PM: suspend entry (s2idle)\r\n'
EXIT = b'[  204.389950] PM: suspend exit\r\n'


class FakeBench(console.Bench):
    """`port` and `stdin` are lists of (seconds after the open, bytes or an exception); `signals` of (s, signum)."""

    def __init__(self, port=(), stdin=(), signals=(), ports=(OURS, OTHER), open_fails=None):
        self.t = 5_000_000_000
        self.listed, self.open_fails = list(ports), open_fails
        self.port, self.stdin, self.signals = list(port), list(stdin), list(signals)
        self.opened, self.closed, self.written, self.reads_after_loss, self.said = [], [], [], 0, []
        self.t0, self.lost = None, False

    def at(self, seconds):
        return self.t0 + int(seconds * 1e9)

    def ports(self):
        return self.listed

    def open(self, device):
        self.opened.append(device)
        if self.open_fails:
            raise self.open_fails
        self.t0 = self.t
        return PORT

    def close(self, fd):
        self.closed.append(fd)

    def wait(self, fds, timeout):
        assert timeout >= 0
        heads = []
        if self.port:
            heads.append(self.at(self.port[0][0]))
        if STDIN in fds and self.stdin:
            heads.append(self.at(self.stdin[0][0]))
        if self.signals:
            heads.append(self.at(self.signals[0][0]))
        limit = self.t + max(1, round(timeout * 1e9))  # a wait always passes time, as a real one does
        nxt = min(heads) if heads else None
        if nxt is None or nxt > limit:
            self.t = limit
            return []
        self.t = max(self.t, nxt)
        while self.signals and self.at(self.signals[0][0]) <= self.t:
            os.kill(os.getpid(), self.signals.pop(0)[1])
        ready = []
        if self.port and self.at(self.port[0][0]) <= self.t:
            ready.append(PORT)
        if STDIN in fds and self.stdin and self.at(self.stdin[0][0]) <= self.t:
            ready.append(STDIN)
        return [fd for fd in fds if fd in ready]

    def read(self, fd):
        assert fd == PORT
        if self.lost:
            self.reads_after_loss += 1
        _, data = self.port.pop(0)
        if isinstance(data, Exception):
            self.lost = True
            raise data
        return data

    def read_stdin(self, fd):
        assert fd == STDIN
        return self.stdin.pop(0)[1]

    def write(self, fd, data):
        assert fd == PORT
        self.written.append((round((self.t - self.t0) / 1e9, 6), data))

    def now_ns(self):
        return self.t

    def wall(self):
        return '2026-11-17T00:00:00Z'

    def say(self, text):
        self.said.append(text)


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out = os.path.join(self.dir.name, 'console.ndjson')

    def run_console(self, bench, *extra, serial=SERIAL):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = console.main(['--serial', serial, '--out', self.out] + list(extra), bench)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, 'exactly one JSON object on stdout')
        return status, json.loads(lines[0])

    def trace(self):
        with open(self.out) as f:
            return [json.loads(line) for line in f]

    def of(self, records, kind):
        return [r for r in records if r['type'] == kind]

    def ends_with_capture_end(self, records, result):
        self.assertEqual(records[-1], result)
        self.assertEqual(sum(r['type'] == 'capture_end' for r in records), 1)
        self.assertEqual(records[0]['type'], 'start')
        self.assertTrue(all('host_monotonic_ns' in r for r in records))


class LineTest(ConsoleTest):
    def test_each_console_line_is_one_record_stamped_at_the_read_that_completed_it(self):
        bench = FakeBench(port=[(0.5, ENTRY[:20]), (0.6, ENTRY[20:] + EXIT[:5]), (0.9, EXIT[5:])])
        status, end = self.run_console(bench, '--duration-s', '3', '--no-stdin')
        records = self.trace()
        lines = self.of(records, 'line')
        self.assertEqual([r['text'] for r in lines], [ENTRY[:-2].decode(), EXIT[:-2].decode()])
        self.assertEqual([r['host_monotonic_ns'] for r in lines], [bench.at(0.6), bench.at(0.9)])
        self.assertFalse(any('partial' in r for r in lines))
        self.assertEqual((status, end['reason'], end['lines'], end['bytes_received']),
                         (0, 'duration', 2, len(ENTRY + EXIT)))
        self.ends_with_capture_end(records, end)

    def test_the_start_record_names_the_adapter_and_the_device_it_resolved_to(self):
        bench = FakeBench()
        self.run_console(bench, '--duration-s', '1', '--no-stdin', '--send-cr-at', '0.5')
        start = self.trace()[0]
        self.assertEqual((start['adapter_serial'], start['device'], start['baud'], start['sends_at_s'], start['stdin']),
                         (SERIAL, DEVICE, 115200, [0.5], False))

    def test_empty_lines_and_bare_newlines_are_kept(self):
        bench = FakeBench(port=[(0.1, b'\r\n\nuno-q login: x\r\n')])
        self.run_console(bench, '--duration-s', '1', '--no-stdin')
        self.assertEqual([r['text'] for r in self.of(self.trace(), 'line')], ['', '', 'uno-q login: x'])

    def test_bytes_that_are_not_utf8_are_kept_in_hex(self):
        bench = FakeBench(port=[(0.1, b'Format: Log Type \xff\xfe\x00 end\r\n')])
        self.run_console(bench, '--duration-s', '1', '--no-stdin')
        line = self.of(self.trace(), 'line')[0]
        self.assertEqual(bytes.fromhex(line['hex']), b'Format: Log Type \xff\xfe\x00 end')
        self.assertIn('�', line['text'])
        self.assertNotIn('hex', self.of(self.trace(), 'start')[0])

    def test_a_prompt_with_no_newline_is_written_once_the_port_is_quiet(self):
        bench = FakeBench(port=[(0.2, b'\r\nuno-q login: '), (2.0, b'arduino\r\n')])
        self.run_console(bench, '--duration-s', '3', '--no-stdin')
        lines = self.of(self.trace(), 'line')
        self.assertEqual([(r['text'], r.get('partial', False)) for r in lines],
                         [('', False), ('uno-q login: ', True), ('arduino', False)])
        self.assertGreaterEqual(lines[1]['host_monotonic_ns'], bench.at(0.2 + console.FRAGMENT_S))
        self.assertLess(lines[1]['host_monotonic_ns'], bench.at(0.2 + console.FRAGMENT_S + console.POLL_S))

    def test_a_line_longer_than_max_line_is_cut_into_partial_records(self):
        bench = FakeBench(port=[(0.1, b'x' * (console.MAX_LINE * 2 + 10)), (0.2, b'\n' + b'y' * 5000 + b'\n')])
        self.run_console(bench, '--duration-s', '1', '--no-stdin')
        lines = self.of(self.trace(), 'line')
        self.assertEqual([(len(r['text']), r.get('partial', False)) for r in lines],
                         [(console.MAX_LINE, True), (console.MAX_LINE, True), (10, False), (5000, False)])

    def test_the_console_text_goes_to_stderr_unless_quiet(self):
        bench = FakeBench(port=[(0.1, EXIT)])
        self.run_console(bench, '--duration-s', '1', '--no-stdin')
        self.assertEqual(bench.said, [EXIT[:-2].decode()])
        bench = FakeBench(port=[(0.1, EXIT)])
        os.remove(self.out)
        self.run_console(bench, '--duration-s', '1', '--no-stdin', '--quiet')
        self.assertEqual(bench.said, [])


class SendTest(ConsoleTest):
    def test_scheduled_carriage_returns_are_sent_on_time_and_marked(self):
        bench = FakeBench()
        self.run_console(bench, '--duration-s', '5', '--no-stdin', '--send-cr-at', '3', '--send-cr-at', '1.5')
        self.assertEqual(bench.written, [(1.5, b'\r'), (3.0, b'\r')])
        sent = self.of(self.trace(), 'sent')
        self.assertEqual([(r['text'], r['via'], r['host_monotonic_ns']) for r in sent],
                         [('', 'schedule', bench.at(1.5)), ('', 'schedule', bench.at(3))])

    def test_a_line_typed_on_stdin_is_sent_with_a_carriage_return_and_marked(self):
        bench = FakeBench(stdin=[(1.0, b'uname -a\n'), (1.2, b'\n'), (2.0, b'quit\n')])
        status, end = self.run_console(bench)
        self.assertEqual(bench.written, [(1.0, b'uname -a\r'), (1.2, b'\r')])
        sent = self.of(self.trace(), 'sent')
        self.assertEqual([(r['text'], r['via']) for r in sent], [('uname -a', 'stdin'), ('', 'stdin')])
        self.assertEqual((status, end['reason'], end['sent']), (0, 'quit', 2))

    def test_quit_is_not_sent_and_nothing_typed_after_it_is(self):
        bench = FakeBench(stdin=[(1.0, b'quit\nreboot\n')])
        status, end = self.run_console(bench)
        self.assertEqual((bench.written, end['reason']), ([], 'quit'))

    def test_a_line_typed_in_two_reads_is_sent_once_whole(self):
        bench = FakeBench(stdin=[(1.0, b'ec'), (1.1, b'ho hi\r\n'), (2.0, b'')])
        status, end = self.run_console(bench)
        self.assertEqual(bench.written, [(1.1, b'echo hi\r')])
        self.assertEqual(end['reason'], 'stdin_closed')

    def test_no_stdin_is_not_read(self):
        bench = FakeBench(stdin=[(0.1, b'')])
        status, end = self.run_console(bench, '--no-stdin', '--duration-s', '1')
        self.assertEqual((end['reason'], len(bench.stdin)), ('duration', 1))

    def test_a_send_offset_must_fall_inside_the_duration(self):
        for argv in (['--duration-s', '2', '--send-cr-at', '2'], ['--send-cr-at', '-1'], ['--duration-s', 'nan']):
            bench = FakeBench()
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out, \
                    self.assertRaises(SystemExit) as e:
                console.main(['--serial', SERIAL, '--out', self.out] + argv, bench)
            self.assertEqual((e.exception.code, out.getvalue(), bench.opened), (2, '', []), argv)


class EndingTest(ConsoleTest):
    def test_every_ending_leaves_capture_end_as_the_last_line(self):
        cases = {
            'quit': (dict(stdin=[(1.0, b'quit\n')]), (), 0),
            'stdin_closed': (dict(stdin=[(1.0, b'')]), (), 0),
            'duration': (dict(), ('--duration-s', '2', '--no-stdin'), 0),
            'interrupted': (dict(signals=[(1.0, signal.SIGINT)]), ('--no-stdin',), 0),
            'terminated': (dict(signals=[(1.0, signal.SIGTERM)]), ('--no-stdin',), 0),
            'port_lost': (dict(port=[(1.0, console.PortLost('OSError: [Errno 6] Device not configured'))]),
                          ('--no-stdin',), 1),
        }
        for reason, (fake, argv, code) in cases.items():
            with self.subTest(reason):
                if os.path.exists(self.out):
                    os.remove(self.out)
                before = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
                status, end = self.run_console(FakeBench(**fake), *argv)
                self.assertEqual((status, end['reason']), (code, reason))
                self.ends_with_capture_end(self.trace(), end)
                self.assertEqual((signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)), before)

    def test_the_port_is_closed_on_every_ending(self):
        bench = FakeBench(signals=[(0.5, signal.SIGINT)])
        self.run_console(bench, '--no-stdin')
        self.assertEqual(bench.closed, [PORT])

    def test_an_operators_ending_reads_on_until_the_port_is_quiet(self):
        bench = FakeBench(port=[(1.05, EXIT), (1.15, ENTRY), (5.0, b'late\n')], stdin=[(1.0, b'quit\n')])
        status, end = self.run_console(bench)
        self.assertEqual([r['text'] for r in self.of(self.trace(), 'line')], [EXIT[:-2].decode(), ENTRY[:-2].decode()])
        self.assertEqual(end['reason'], 'quit')

    def test_the_drain_gives_up_after_drain_s_on_a_port_that_never_goes_quiet(self):
        chatter = [(1.0 + i * 0.05, b'%d\n' % i) for i in range(100)]
        bench = FakeBench(port=chatter, signals=[(1.0, signal.SIGINT)])
        status, end = self.run_console(bench, '--no-stdin')
        self.assertLessEqual(end['host_monotonic_ns'] - bench.at(1.0), int((console.DRAIN_S + 0.1) * 1e9))
        self.assertEqual(end['reason'], 'interrupted')

    def test_a_lost_port_keeps_its_last_bytes_and_is_not_read_again(self):
        bench = FakeBench(port=[(0.5, b'[  205.1] PM: susp'), (0.6, console.PortLost('end of file')), (0.7, b'x\n')])
        status, end = self.run_console(bench, '--no-stdin')
        records = self.trace()
        self.assertEqual((status, end['reason'], end['detail']), (1, 'port_lost', 'end of file'))
        self.assertEqual(records[-2]['text'], '[  205.1] PM: susp')
        self.assertTrue(records[-2]['partial'])
        self.assertEqual(bench.reads_after_loss, 0)

    def test_a_write_that_fails_ends_the_capture_port_lost(self):
        bench = FakeBench()

        def broken(fd, data):
            raise console.PortLost('OSError: [Errno 6] Device not configured')
        bench.write = broken
        status, end = self.run_console(bench, '--no-stdin', '--send-cr-at', '0.5')
        self.assertEqual((status, end['reason']), (1, 'port_lost'))
        self.assertEqual(self.of(self.trace(), 'sent'), [], 'a send that failed is not marked as sent')

    def test_a_defect_ends_the_capture_internal_error_with_the_trace_closed(self):
        bench = FakeBench(port=[(0.5, b'ok\n'), (1.0, b'boom\n')])
        real = bench.read

        def read(fd):
            data = real(fd)
            if data == b'boom\n':
                raise ZeroDivisionError('a defect')
            return data
        bench.read = read
        status, end = self.run_console(bench, '--no-stdin')
        self.assertEqual((status, end['reason'], end['detail']), (1, 'internal_error', 'ZeroDivisionError: a defect'))
        self.ends_with_capture_end(self.trace(), end)

    def test_a_port_lost_during_an_operators_drain_is_the_reason(self):
        bench = FakeBench(port=[(1.05, b'half a li'), (1.1, console.PortLost('end of file'))], stdin=[(1.0, b'quit\n')])
        status, end = self.run_console(bench)
        records = self.trace()
        self.assertEqual((status, end['reason']), (1, 'port_lost'))
        self.assertEqual((records[-2]['text'], records[-2]['partial']), ('half a li', True))

    def test_a_drain_that_reaches_its_deadline_on_a_read_waits_no_more(self):
        # Bytes every 0.1 s, one of them at the drain's deadline, 1 s after the signal: no wait of 0 s follows it.
        bench = FakeBench(port=[((10 + i) / 10, b'%d\n' % i) for i in range(16)], signals=[(1.0, signal.SIGINT)])
        waits = []
        real = bench.wait

        def wait(fds, timeout):
            waits.append(timeout)
            return real(fds, timeout)
        bench.wait = wait
        status, end = self.run_console(bench, '--no-stdin')
        self.assertTrue(all(w > 0 for w in waits), waits)
        self.assertEqual(end['lines'], 11)
        self.assertEqual(end['reason'], 'interrupted')

    def test_a_signal_during_the_drain_does_not_change_the_reason(self):
        bench = FakeBench(port=[(1.05, EXIT)], stdin=[(1.0, b'quit\n')], signals=[(1.05, signal.SIGINT)])
        status, end = self.run_console(bench)
        self.assertEqual(end['reason'], 'quit')


class RefusalTest(ConsoleTest):
    def test_only_the_adapter_with_the_serial_is_opened(self):
        bench = FakeBench(ports=[OTHER, OURS])
        self.run_console(bench, '--no-stdin', '--duration-s', '1')
        self.assertEqual(bench.opened, [DEVICE])

    def test_no_port_with_the_serial_is_refused_and_nothing_is_opened(self):
        for ports in ([OTHER], [], [dict(OURS, vid=0x10C4)], [dict(OURS, pid=0x6001)]):
            bench = FakeBench(ports=ports)
            status, r = self.run_console(bench, '--no-stdin')
            self.assertEqual((status, r['error'], r['serial']), (2, 'adapter-not-found', SERIAL))
            self.assertEqual((bench.opened, os.path.exists(self.out)), ([], False))

    def test_two_ports_with_the_serial_are_refused(self):
        bench = FakeBench(ports=[OURS, dict(OURS, device='/dev/tty.usbserial-FAKE0001')])
        status, r = self.run_console(bench, '--no-stdin')
        self.assertEqual((status, r['error'], len(r['devices'])), (2, 'adapter-ambiguous', 2))
        self.assertEqual(bench.opened, [])

    def test_a_port_that_cannot_be_opened_is_refused_with_no_trace(self):
        bench = FakeBench(open_fails=PermissionError(13, 'Permission denied'))
        status, r = self.run_console(bench, '--no-stdin')
        self.assertEqual((status, r['error'], r['device']), (2, 'port-unavailable', DEVICE))
        self.assertFalse(os.path.exists(self.out))

    def test_an_existing_trace_is_refused_untouched_and_the_port_closed(self):
        with open(self.out, 'w') as f:
            f.write('keep\n')
        bench = FakeBench()
        status, r = self.run_console(bench, '--no-stdin')
        self.assertEqual((status, r['error'], bench.closed), (2, 'trace-exists', [PORT]))
        with open(self.out) as f:
            self.assertEqual(f.read(), 'keep\n')

    def test_an_unwritable_trace_is_refused(self):
        self.out = os.path.join(self.dir.name, 'missing', 'console.ndjson')
        status, r = self.run_console(FakeBench(), '--no-stdin')
        self.assertEqual((status, r['error']), (2, 'trace-unwritable'))

    def test_the_serial_is_never_a_device_path(self):
        for serial in ('/dev/cu.usbserial-DP040T7C', '', 'a b'):
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out, \
                    self.assertRaises(SystemExit):
                console.main(['--serial', serial, '--out', self.out], FakeBench())
            self.assertEqual(out.getvalue(), '')

    def test_the_serial_may_come_from_the_environment(self):
        with mock.patch.dict(os.environ, {'BUGHOPPER_SERIAL': SERIAL}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = console.main(['--out', self.out, '--no-stdin', '--duration-s', '1'], FakeBench())
        self.assertEqual(status, 0)
        self.assertNotIn('DP040T7C', TOOL.read_text().replace(console.__doc__, ''))


class ListPortsTest(unittest.TestCase):
    """The real Bench's port list, against a stand-in `serial.tools.list_ports`; pyserial itself is not used."""

    def test_ports_are_read_from_pyserials_list(self):
        class Info:
            def __init__(self, d):
                self.__dict__.update(d)
        lp = types.ModuleType('serial.tools.list_ports')
        lp.comports = lambda: [Info(OURS), Info(OTHER), Info(dict(device='/dev/cu.Bluetooth', serial_number=None,
                                                                  vid=None, pid=None))]
        tools = types.ModuleType('serial.tools')
        tools.list_ports = lp
        serial = types.ModuleType('serial')
        serial.tools = tools
        with mock.patch.dict(sys.modules, {'serial': serial, 'serial.tools': tools, 'serial.tools.list_ports': lp}):
            ports = console.Bench().ports()
            self.assertEqual(console.resolve(console.Bench(), SERIAL), DEVICE)
        self.assertEqual(ports[:2], [OURS, OTHER])

    def test_without_pyserial_a_capture_is_refused(self):
        with mock.patch.dict(sys.modules, {'serial': None, 'serial.tools': None, 'serial.tools.list_ports': None}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = console.main(['--serial', SERIAL, '--out', os.devnull + '.never'])
        self.assertEqual((status, json.loads(out.getvalue())['error']), (2, 'pyserial-unavailable'))


class PtyTest(ConsoleTest):
    """The real Bench on a pseudo-terminal: how the port is set up, read and written. Not an FT230X."""

    def pty(self):
        """A pair whose slave end stays open (macOS refuses writes to a master with no slave) and is raw from the
        start, so nothing written before the recorder opens it is changed by a line discipline."""
        master, slave = os.openpty()
        tty.setraw(slave)
        self.addCleanup(os.close, slave)
        return master, slave

    def test_the_real_bench_records_a_pty(self):
        master, slave = self.pty()
        self.addCleanup(os.close, master)
        path = os.ttyname(slave)

        class PtyBench(console.Bench):
            def ports(self):
                return [dict(OURS, device=path)]
        os.write(master, ENTRY + b'uno-q login: ')
        bench = PtyBench()
        bench.say = lambda text: None
        seen = {}
        real_open = bench.open

        def open_and_look(device):
            fd = real_open(device)
            seen['attr'] = termios.tcgetattr(fd)
            return fd
        bench.open = open_and_look
        status, end = self.run_console(bench, '--no-stdin', '--duration-s', '1.2', '--send-cr-at', '0.1')
        records = self.trace()
        self.assertEqual((status, end['reason']), (0, 'duration'))
        self.assertEqual([(r['text'], r.get('partial', False)) for r in self.of(records, 'line')],
                         [(ENTRY[:-2].decode(), False), ('uno-q login: ', True)])
        self.assertEqual(os.read(master, 100), b'\r')
        attr = seen['attr']
        self.assertEqual((attr[4], attr[5]), (termios.B115200, termios.B115200))
        self.assertTrue(attr[2] & termios.CLOCAL and attr[2] & termios.CREAD)
        self.assertFalse(attr[2] & termios.HUPCL)
        self.assertFalse(attr[3] & (termios.ICANON | termios.ECHO), 'raw: no line discipline, no echo')

    def test_the_real_bench_reports_a_pty_whose_other_end_closed_as_lost(self):
        master, slave = self.pty()
        path = os.ttyname(slave)
        waits = []

        class PtyBench(console.Bench):
            def ports(self):
                return [dict(OURS, device=path)]

            def wait(self, fds, timeout):
                waits.append(timeout)
                if len(waits) == 1:
                    os.write(master, b'last words')
                elif len(waits) == 2:
                    os.close(master)  # the other end goes away, as an adapter unplugged might
                return super().wait(fds, timeout)
        bench = PtyBench()
        bench.say = lambda text: None
        status, end = self.run_console(bench, '--no-stdin', '--duration-s', '3')
        records = self.trace()
        self.assertEqual((status, end['reason']), (1, 'port_lost'))
        self.assertEqual((records[-2]['text'], records[-2]['partial']), ('last words', True))


if __name__ == '__main__':
    unittest.main()
