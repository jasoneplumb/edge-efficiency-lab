"""host/capture.py against a fake serial port (issue #4).

capture.py runs as a child process, as the operator runs it, with its stdin
held open and silent: the operator is watching the other terminal. The
`serial` it imports is tests/fake_serial/serial.py, not pyserial, so these
tests need no board and no pyserial, and they say nothing about what
pyserial raises when a real port is lost.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
CAPTURE = HERE.parent / 'host' / 'capture.py'
# Long enough for a slow CI runner, short against a hang, which never ends.
DEADLINE_S = 20


class Capture:
    """One run of capture.py. `stdin` stays open until `finish`."""

    def __init__(self, mode):
        self.dir = tempfile.TemporaryDirectory()
        self.trace = pathlib.Path(self.dir.name) / 'trace.ndjson'
        # PATH is only the run's own empty directory, so no caffeinate is found and none is run (#146): the capture
        # goes on with no sleep assertion. sys.executable is absolute and capture.py runs no other program.
        env = dict(os.environ, FAKE_SERIAL_MODE=mode, PYTHONPATH=str(HERE / 'fake_serial'), PATH=self.dir.name)
        self.proc = subprocess.Popen(
            [sys.executable, str(CAPTURE), '--port', 'fake', '--out', str(self.trace)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.seen = []

    def send(self, text):
        self.proc.stdin.write(text.encode())
        self.proc.stdin.flush()

    def shown(self, record_type):
        """Block until capture.py prints a record of this type, and return it.

        If it never does, the watchdog kills the child, stdout ends, and the
        missing record fails the test.
        """
        watchdog = threading.Timer(DEADLINE_S, self.proc.kill)
        watchdog.start()
        try:
            for line in self.proc.stdout:
                self.seen.append(json.loads(line))
                if self.seen[-1].get('type') == record_type:
                    return self.seen[-1]
            raise AssertionError('capture.py never printed a %r record' % record_type)
        finally:
            watchdog.cancel()

    def finish(self, close_stdin=False):
        """Wait for exit without closing stdin, unless the test asks for that.

        Returns (exit code or None if it had to be killed, trace records,
        stdout records, stderr).
        """
        if close_stdin:
            self.proc.stdin.close()
        try:
            code = self.proc.wait(timeout=DEADLINE_S)
        except subprocess.TimeoutExpired:
            code = None
            self.proc.kill()
            self.proc.wait()
        out, err = self.proc.stdout.read(), self.proc.stderr.read()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            stream.close()
        records = [json.loads(l) for l in self.trace.read_text().splitlines()]
        self.dir.cleanup()
        return code, records, self.seen + [json.loads(l) for l in out.splitlines()], err.decode()


class Refused(unittest.TestCase):
    """A capture that cannot begin, as the operator sees it: one JSON object, exit status 2, no traceback (issue #24)."""

    def refused(self, mode, existing=None):
        with tempfile.TemporaryDirectory() as tmp:
            trace = pathlib.Path(tmp) / 'trace.ndjson'
            if existing is not None:
                trace.write_bytes(existing)
            env = dict(os.environ, FAKE_SERIAL_MODE=mode, PYTHONPATH=str(HERE / 'fake_serial'))
            done = subprocess.run([sys.executable, str(CAPTURE), '--port', 'fake', '--out', str(trace)],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=DEADLINE_S)
            self.assertEqual((done.returncode, done.stderr), (2, ''))
            return json.loads(done.stdout), trace.read_bytes() if trace.exists() else None

    def test_an_existing_trace(self):
        earlier = b'{"type": "mark", "name": "earlier run", "t_us": 1}\n'
        why, left = self.refused('ok', existing=earlier)
        self.assertEqual(why['error'], 'trace-exists')
        self.assertEqual(left, earlier)

    def test_a_port_that_cannot_be_opened(self):
        why, left = self.refused('absent')
        self.assertEqual((why['error'], why['port']), ('port-unavailable', 'fake'))
        self.assertIsNone(left)


class LostRecorder(unittest.TestCase):
    def assert_ended(self, mode, reason, text=None):
        capture = Capture(mode)
        if text:
            capture.send(text)
        code, records, shown, err = capture.finish()
        self.assertIsNotNone(code, 'capture.py was still waiting for input after %d s' % DEADLINE_S)
        self.assertEqual(code, 1, err)
        last = records[-1]
        self.assertEqual((last['type'], last['reason']), ('capture_end', reason))
        self.assertIn('fake: ', last['detail'])
        self.assertIsInstance(last['host_monotonic_ns'], int)
        self.assertEqual([r['type'] for r in records].count('capture_end'), 1)
        self.assertEqual(shown[-1], last, 'the operator is shown the same record')
        self.assertNotIn('Traceback', err)
        self.assertNotIn('Fatal Python error', err)
        return records

    def test_serial_failure_ends_the_capture_without_operator_input(self):
        records = self.assert_ended('drop', 'recorder_lost')
        self.assertEqual(records[0]['type'], 'start', 'what arrived before the loss is kept')

    def test_reader_dying_for_another_reason_ends_the_capture(self):
        self.assert_ended('crash', 'internal_error')

    def test_failed_command_write_ends_the_capture(self):
        self.assert_ended('writefail', 'recorder_lost', 'MARK a\n')


class OperatorEnds(unittest.TestCase):
    def assert_clean(self, reason, text='', interrupt=0, wait=True, **how):
        # With `wait`, the mark is seen before the capture is ended, as an
        # operator typing by hand sees it. A signal needs that: one that
        # arrives before the command has been read leaves it unsent. Without
        # `wait`, the command and the ending arrive together (issue #23).
        capture = Capture('ok')
        if wait:
            capture.send('MARK a\n')
            capture.shown('mark')
            if text:
                capture.send(text)
        else:
            capture.send('MARK a\n' + text)
        for _ in range(interrupt):
            capture.proc.send_signal(signal.SIGINT)
            time.sleep(.05)
        code, records, shown, err = capture.finish(**how)
        self.assertEqual(code, 0, err)
        self.assertEqual([r['type'] for r in records], ['start', 'mark', 'capture_end'])
        self.assertEqual(records[1]['name'], 'a')
        self.assertEqual(records[-1]['reason'], reason)
        self.assertIsNone(records[-1]['detail'])
        self.assertEqual(shown, records)
        # A daemon thread is still blocked on stdin when the interpreter exits.
        self.assertNotIn('Traceback', err)
        self.assertNotIn('Fatal Python error', err)

    def test_quit(self):
        self.assert_clean('quit', text='quit\n')

    def test_stdin_closed(self):
        self.assert_clean('stdin_closed', close_stdin=True)

    def test_a_mark_sent_just_before_quit_is_recorded(self):
        self.assert_clean('quit', text='quit\n', wait=False)

    def test_a_mark_sent_just_before_stdin_closes_is_recorded(self):
        self.assert_clean('stdin_closed', wait=False, close_stdin=True)

    @unittest.skipIf(os.name == 'nt', 'SIGINT cannot be sent to a child process this way on Windows')
    def test_interrupt(self):
        self.assert_clean('interrupted', interrupt=1)

    @unittest.skipIf(os.name == 'nt', 'SIGINT cannot be sent to a child process this way on Windows')
    def test_repeated_interrupt_still_writes_the_last_record(self):
        # An operator's second and third Ctrl-C arrive while the capture is ending.
        self.assert_clean('interrupted', interrupt=3)


if __name__ == '__main__':
    unittest.main()
