"""host/concmd.py against a fake board on a fake port and a fake clock (issue #83).

No serial port of any adapter is listed or opened here, and no password of any
board is used. FakeBoard stands in for the one class through which concmd.py
touches the outside, as test_console.py's FakeBench does for console.py, and
answers what is typed as a console with a getty and a shell would: a carriage
return at the login prompt gets the prompt again, a user name gets
`Password: `, the right password gets a shell prompt and a wrong one `Login
incorrect` and the login prompt, and a command line gets its echo, the
BEGIN line, the output and the END line. It answers in order, as one serial
line does: nothing it sends overtakes what it has already queued. The prompts and the banner copy the
form of `voldown-wake-2026-11-18T013603Z/console-excerpt.txt` and Debian's
login; none is a capture, and the 3 s a failed login takes is made up. What
the board's getty, login and shell do is not shown by a fake.

LeakTest is the point of the file. Its check, no_leak(), reads the trace and
stdout and stderr both as bytes and decoded, walks every string in every JSON
object, and looks for the password, its UTF-8, its hex, its JSON escape and
any eight of its characters in a row.
The password has a quote, a backslash and a non-ASCII letter in it, so that a
leak through json.dumps's escaping is not missed. GateTest shows that check
failing when scrub() is removed (D5).
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import re
import signal
import tempfile
import unittest
from unittest import mock

TOOL = pathlib.Path(__file__).resolve().parents[1] / 'host' / 'concmd.py'
spec = importlib.util.spec_from_file_location('concmd_under_test', TOOL)
concmd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(concmd)

SERIAL = 'FAKE0001'
DEVICE = '/dev/cu.usbserial-FAKE0001'
OURS = {'device': DEVICE, 'serial_number': SERIAL, 'vid': 0x0403, 'pid': 0x6015}
OTHER = {'device': '/dev/cu.usbserial-1420', 'serial_number': '1420', 'vid': 0x067B, 'pid': 0x2303}
PORT = 7
ENV = 'EEL_TEST_LOGIN'
PASSWORD = 'n0t "the" b\\oard\'s pässword'  # made up; a quote, a backslash and a non-ASCII letter
SECRET = PASSWORD.encode()
NONCE = '0123456789abcdef'
LOGIN_PROMPT = b'uno-q login: '
SHELL_PROMPT = b'arduino@uno-q:~$ '
ROOT_PROMPT = b'root@uno-q:~# '
BANNER = b'\r\nDebian GNU/Linux 13 uno-q ttyMSM0\r\n\r\n'
MOTD = b'\r\nLinux uno-q 6.16.7 #1 SMP PREEMPT aarch64\r\nLast login: Thu Jan  1 00:00:00 UTC 1970 on ttyMSM0\r\n'
FRAGMENT = 8  # no run this long of the password's characters is in anything written; none of the fake's lines has one
# The terminal reset systemd printed before a getty's line, as recorded on the board (bridge-reboot-2026-11-18).
RESET = b'\x1b[!p\x1b]104\x07\x1b[?7h\x1b[6n\x1b[32766;32766H\x1b[6n'
TYPED = re.compile(rb'^echo "EEL-""BEGIN-(\w+)"; (.*); echo "EEL-""END-\1:\$\?"$')


class FakeBoard(concmd.Bench):
    """A console on a clock that moves only when the tool waits. The board answers each write `delay_s` later.

    `state` is where the console starts: `login`, `password` (someone else's login half made), `shell` or `root`.
    `commands` maps a command to (output bytes, exit status); a command not in it prints nothing and exits 0.
    `echo_password` is a board that echoes what is typed at the password prompt, as it must not, and `raw_echo`
    what it echoes there instead. `hangs` holds commands that never end, which print `hang_output` (bytes, or a
    tuple of reads) after their BEGIN line; `silent` is a console that answers nothing; `stale` is bytes in the
    port's buffer before the open; `write_fails` is (n, exception), raised by the nth write after it is taken.
    `follower` is a console held by a program in the foreground that prints those reads, a tenth of a second
    apart, after whatever is typed, and answers nothing else. `shell_prompt` replaces the plain prompt.
    """

    def __init__(self, state='login', *, password=PASSWORD, commands=None, echo_password=False, hangs=(),
                 hang_output=b'', silent=False, stale=b'', ports=(OURS, OTHER), environ=None, open_fails=None,
                 signals=(), delay_s=0.05, incorrect_s=3.0, write_fails=None, raw_echo=None, asks_password=True,
                 logs_out=True, split=False, follower=None, shell_prompt=SHELL_PROMPT,
                 split_gap_s=0.01):
        self.t = 5_000_000_000
        self.state, self.secret = state, password.encode()
        self.commands, self.echo_password, self.hangs, self.silent = dict(commands or {}), echo_password, hangs, silent
        self.hang_output, self.listed, self.open_fails = hang_output, list(ports), open_fails
        self.environ = {ENV: PASSWORD} if environ is None else environ
        self.signals, self.delay, self.incorrect_s, self.write_fails = list(signals), delay_s, incorrect_s, write_fails
        self.raw_echo = raw_echo  # bytes the board echoes at the password prompt in place of what was typed
        self.asks_password, self.logs_out = asks_password, logs_out  # a user with no password; an `exit` unanswered
        self.split, self.split_gap = split, int(split_gap_s * 1e9)  # each answer in two reads: first byte, the rest
        self.follower, self.shell_prompt = follower, shell_prompt
        self.queue = [(self.t, stale)] if stale else []
        self.opened, self.closed, self.written, self.lost, self.reads_after_loss = [], [], [], False, 0
        self.t0 = None

    def env(self, name):
        return self.environ.get(name)

    def token(self):
        return NONCE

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

    def answer(self, data, after=None):
        """Bytes from the board, `after` seconds from now and never before what it has already queued: one serial line."""
        when = self.t + int((self.delay if after is None else after) * 1e9)
        for piece in (data[:1], data[1:]) if self.split and len(data) > 1 else (data,):
            self.queue.append((max([when] + [q[0] for q in self.queue[-1:]]), piece))
            when += self.split_gap

    def write(self, fd, data):
        assert fd == PORT
        self.written.append(data)
        if self.write_fails is not None and len(self.written) == self.write_fails[0]:
            raise self.write_fails[1]
        if self.silent:
            return
        if self.follower is not None:
            self.answer(b'\r\n')
            for i, chunk in enumerate(self.follower):
                self.answer(chunk, after=self.delay + 0.1 * (i + 1))
            return
        if data == b'\x03':
            if self.state == 'busy':
                self.state = 'shell'
                self.answer(b'^C\r\n' + self.shell_prompt)
            return
        line = data[:-1]
        assert data.endswith(b'\r'), data
        if self.state == 'login':
            if line and not self.asks_password:
                self.state = 'shell'
                self.answer(line + MOTD + self.shell_prompt)
            elif line:
                self.state = 'password'
                self.answer(line + b'\r\nPassword: ')
            else:
                self.answer(b'\r\n' + LOGIN_PROMPT)
        elif self.state == 'password':
            echoed = self.raw_echo if self.raw_echo is not None else (line if self.echo_password else b'')
            if line == self.secret:
                self.state = 'shell'
                self.answer(echoed + MOTD + self.shell_prompt)
            else:
                self.state = 'login'
                self.answer(echoed + b'\r\n')
                self.answer(b'\r\nLogin incorrect\r\n' + LOGIN_PROMPT, after=self.incorrect_s)
        elif self.state in ('shell', 'root'):
            prompt = ROOT_PROMPT if self.state == 'root' else self.shell_prompt
            if line == b'exit' and self.logs_out:
                self.state = 'login'
                self.answer(b'exit\r\nlogout\r\n' + BANNER + LOGIN_PROMPT)
            elif line == b'exit':
                self.answer(b'exit\r\n')
            elif not line:
                self.answer(b'\r\n' + prompt)
            else:
                m = TYPED.match(line)
                assert m, line
                nonce, command = m.group(1), m.group(2).decode()
                self.answer(line + b'\r\n')
                if command in self.hangs:
                    self.state = 'busy'
                    self.answer(b'EEL-BEGIN-' + nonce + b'\r\n')
                    chunks = self.hang_output if isinstance(self.hang_output, tuple) else (self.hang_output,)
                    for i, chunk in enumerate(c for c in chunks if c):  # one read each, a tenth of a second apart
                        self.answer(chunk, after=self.delay + 0.1 * (i + 1))
                    return
                output, status = self.commands.get(command, (b'', 0))
                self.answer(b'EEL-BEGIN-' + nonce + b'\r\n' + output + b'EEL-END-' + nonce + b':%d\r\n' % status
                            + prompt)

    def wait(self, fds, timeout):
        assert timeout >= 0
        limit = self.t + max(1, round(timeout * 1e9))
        heads = [q[0] for q in self.queue[:1]] + [self.at(s[0]) for s in self.signals[:1]]
        if self.lost:
            heads.append(self.t)
        nxt = min(heads) if heads else None
        if nxt is None or nxt > limit:
            self.t = limit
            return []
        self.t = max(self.t, nxt)
        while self.signals and self.at(self.signals[0][0]) <= self.t:
            os.kill(os.getpid(), self.signals.pop(0)[1])
        ready = self.lost or (self.queue and self.queue[0][0] <= self.t)
        return [PORT] if ready and PORT in fds else []

    def at(self, seconds):
        return self.t0 + int(seconds * 1e9)

    def read(self, fd):
        assert fd == PORT
        if self.lost:
            self.reads_after_loss += 1
            raise concmd.PortLost('OSError: [Errno 6] Device not configured')
        _, data = self.queue.pop(0)
        return data

    def now_ns(self):
        return self.t

    def wall(self):
        return '2026-11-20T00:00:00Z'

    def say(self, text):
        raise AssertionError('concmd.py copies nothing to stderr: %r' % text)


class LosingBoard(FakeBoard):
    """A board whose port is lost after the write numbered `lose_at` (1 is the first), with `then` delivered first."""

    def __init__(self, lose_at, then=b'', **kw):
        super().__init__(**kw)
        self.lose_at, self.then = lose_at, then

    def write(self, fd, data):
        super().write(fd, data)
        if len(self.written) == self.lose_at:
            self.queue = [(self.t + int(self.delay * 1e9), self.then)] if self.then else []
            self.losing = True

    def read(self, fd):
        if getattr(self, 'losing', False) and not self.queue:
            self.lost = True
        return super().read(fd)

    def wait(self, fds, timeout):
        if getattr(self, 'losing', False) and not self.queue:
            self.lost = True
        return super().wait(fds, timeout)


class ConcmdTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out = os.path.join(self.dir.name, 'cmd.ndjson')

    def run_tool(self, bench, command='cat /sys/power/mem_sleep', *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = concmd.main(['--serial', SERIAL, '--password-env', ENV, '--out', self.out] + list(extra)
                                 + [command], bench)
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        lines = self.stdout.splitlines()
        self.assertEqual(len(lines), 1, 'exactly one JSON object on stdout')
        self.assertEqual(self.stderr, '', 'nothing on stderr')
        return status, json.loads(lines[0])

    def trace(self):
        with open(self.out) as f:
            return [json.loads(line) for line in f]

    def sent(self, records=None):
        return [r['via'] for r in (records or self.trace()) if r['type'] == 'sent']

    def texts(self, records=None):
        return [r['text'] for r in (records or self.trace()) if r['type'] == 'line']

    def ends_with_command_end(self, result):
        records = self.trace()
        self.assertEqual(records[0]['type'], 'start')
        self.assertEqual(records[-1], result)
        self.assertEqual(sum(r['type'] == 'command_end' for r in records), 1)
        self.assertTrue(all('host_monotonic_ns' in r for r in records))
        return records

    def no_leak(self):
        """The password is nowhere this tool writes: the trace and stdout as bytes, as JSON and as every string in it."""
        forms = {SECRET, SECRET.hex().encode(), json.dumps(PASSWORD)[1:-1].encode(),
                 json.dumps(PASSWORD, ensure_ascii=False)[1:-1].encode()}
        written = {'stdout': self.stdout.encode(), 'stderr': self.stderr.encode()}
        if os.path.exists(self.out):
            with open(self.out, 'rb') as f:
                written['trace'] = f.read()
        pieces = {PASSWORD[i:i + FRAGMENT] for i in range(len(PASSWORD) - FRAGMENT + 1)}
        for where, data in written.items():
            for form in forms:
                self.assertNotIn(form, data, 'the password, as %r, is in %s' % (form[:6], where))
            for line in data.decode('utf-8', 'replace').splitlines():
                record = json.loads(line) if line.startswith('{') else None
                if isinstance(record, dict) and isinstance(record.get('hex'), str):
                    raw = bytes.fromhex(record['hex'])
                    self.assertNotIn(SECRET, raw, 'the password is in a hex field in %s' % where)
                    for piece in pieces:
                        self.assertNotIn(piece.encode(), raw, 'a piece of the password is in a hex field')
                for text in strings(record) if record is not None else [line]:
                    self.assertNotIn(PASSWORD, text, 'the password is in a string in %s' % where)
                    self.assertNotIn(SECRET.hex(), text, 'the password\'s hex is in a string in %s' % where)
                    for piece in pieces:
                        self.assertNotIn(piece, text, '%d characters of the password are in %s' % (FRAGMENT, where))


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


class RunTest(ConcmdTest):
    def test_it_logs_in_runs_the_command_and_logs_out(self):
        board = FakeBoard(commands={'cat /sys/power/mem_sleep': (b'[s2idle] deep\r\n', 0)})
        status, end = self.run_tool(board)
        self.assertEqual((status, end['outcome'], end['ok'], end['exit_status'], end['output']),
                         (0, 'completed', True, 0, ['[s2idle] deep']))
        self.assertEqual((end['logged_in'], end['logged_out'], end['interrupt_sent'], end['cleanup']),
                         (True, True, False, None))
        records = self.ends_with_command_end(end)
        self.assertEqual(self.sent(records), ['wake', 'user', 'password', 'command', 'logout'])
        self.assertEqual(board.state, 'login', 'the login it made is ended')
        self.assertEqual(board.written[1], b'arduino\r')
        self.assertEqual(board.written[2], SECRET + b'\r', 'the password reached the port, once, at the prompt')
        self.assertEqual(sum(SECRET in w for w in board.written), 1)
        start = records[0]
        self.assertEqual((start['adapter_serial'], start['device'], start['baud'], start['user'], start['command'],
                          start['nonce']), (SERIAL, DEVICE, 115200, 'arduino', 'cat /sys/power/mem_sleep', NONCE))

    def test_the_command_is_typed_between_two_lines_its_echo_cannot_match(self):
        board = FakeBoard('shell')
        self.run_tool(board, 'uname -r')
        typed = board.written[1]
        self.assertEqual(typed, b'echo "EEL-""BEGIN-%s"; uname -r; echo "EEL-""END-%s:$?"\r'
                         % (NONCE.encode(), NONCE.encode()))
        self.assertNotIn(b'EEL-BEGIN-' + NONCE.encode(), typed)
        self.assertNotIn(b'EEL-END-' + NONCE.encode(), typed)

    def test_a_shell_found_logged_in_is_used_and_left_as_found(self):
        board = FakeBoard('shell', commands={'id -u': (b'1000\r\n', 0)})
        status, end = self.run_tool(board, 'id -u')
        self.assertEqual((status, end['output'], end['logged_in'], end['logged_out']), (0, ['1000'], False, None))
        self.assertEqual(self.sent(), ['wake', 'command'])
        self.assertEqual(board.state, 'shell')
        self.assertFalse(any(SECRET in w for w in board.written), 'no password is typed when none is asked for')

    def test_a_login_that_asks_no_password_is_not_given_one(self):
        board = FakeBoard(asks_password=False)
        status, end = self.run_tool(board, 'true')
        self.assertEqual((status, end['logged_in'], end['logged_out']), (0, True, True))
        self.assertEqual(self.sent(), ['wake', 'user', 'command', 'logout'])
        self.assertFalse(any(SECRET in w for w in board.written))

    def test_a_logout_that_does_not_come_back_is_not_ok(self):
        board = FakeBoard(logs_out=False)
        status, end = self.run_tool(board, 'true', '--prompt-timeout-s', '2')
        self.assertEqual((status, end['outcome'], end['exit_status'], end['logged_out'], end['ok']),
                         (1, 'completed', 0, False, False))

    def test_an_end_line_from_another_run_is_output_and_not_the_end(self):
        old = b'EEL-END-ffffffffffffffff:0'
        board = FakeBoard('shell', commands={'cat old.log': (old + b'\r\nreal\r\n', 3)})
        status, end = self.run_tool(board, 'cat old.log')
        self.assertEqual((end['exit_status'], end['output']), (3, [old.decode(), 'real']))

    def test_a_root_prompt_is_a_shell(self):
        status, end = self.run_tool(FakeBoard('root', commands={'id -u': (b'0\r\n', 0)}), 'id -u')
        self.assertEqual((status, end['output']), (0, ['0']))

    def test_a_non_zero_exit_status_is_reported_and_is_not_ok(self):
        board = FakeBoard('shell', commands={'false': (b'', 1), 'ls /nope': (b'ls: /nope: No such file\r\n', 2)})
        status, end = self.run_tool(board, 'ls /nope')
        self.assertEqual((status, end['outcome'], end['ok'], end['exit_status'], end['output']),
                         (1, 'completed', False, 2, ['ls: /nope: No such file']))

    def test_output_with_no_last_newline_is_kept(self):
        board = FakeBoard('shell', commands={"printf abc": (b'line\r\nabc', 0)})
        status, end = self.run_tool(board, 'printf abc')
        self.assertEqual(end['output'], ['line', 'abc'])

    def test_output_with_blank_lines_and_bytes_that_are_not_utf8(self):
        board = FakeBoard('shell', commands={'x': (b'\r\na\xffb\r\n\r\n', 0)})
        status, end = self.run_tool(board, 'x')
        self.assertEqual(end['output'], ['', 'a�b', ''])
        hexed = [r for r in self.trace() if r['type'] == 'line' and 'hex' in r]
        self.assertEqual([r['hex'] for r in hexed], ['61ff62'])

    def test_a_stale_prompt_in_the_buffer_is_not_taken_for_the_answer(self):
        board = FakeBoard('login', stale=b'\r\n' + SHELL_PROMPT)  # an old shell prompt; the console has since logged out
        status, end = self.run_tool(board)
        self.assertEqual((status, end['logged_in']), (0, True))
        self.assertEqual(self.sent(), ['wake', 'user', 'password', 'command', 'logout'])

    def test_a_stale_prompt_is_not_taken_for_the_answer_when_the_answer_comes_in_pieces(self):
        board = FakeBoard('login', stale=b'\r\n' + SHELL_PROMPT, split=True)  # the wake's answer: b'\r', then the rest
        status, end = self.run_tool(board)
        self.assertEqual((status, end['logged_in']), (0, True))
        self.assertEqual(self.sent(), ['wake', 'user', 'password', 'command', 'logout'])

    def test_a_stale_prompt_is_not_taken_for_the_answer_when_the_answer_pauses_after_its_first_byte(self):
        board = FakeBoard('login', stale=b'\r\n' + SHELL_PROMPT, split=True, split_gap_s=0.5)
        status, end = self.run_tool(board)
        self.assertEqual((status, end['logged_in']), (0, True))
        self.assertEqual(self.sent(), ['wake', 'user', 'password', 'command', 'logout'])

    def test_a_login_left_half_made_is_finished_by_the_wake_and_then_made(self):
        board = FakeBoard('password')  # someone typed a user name and left
        status, end = self.run_tool(board)
        self.assertEqual((status, end['outcome'], end['logged_in']), (0, 'completed', True))
        self.assertEqual(self.sent(), ['wake', 'user', 'password', 'command', 'logout'])
        self.assertEqual(board.written[0], b'\r', 'the wake is an empty answer to the old prompt, not a password')

    def test_kernel_lines_between_prompts_are_recorded_and_do_not_confuse_the_login(self):
        board = FakeBoard('login')
        board.queue.append((board.t + 10_000_000, b'[  203.337794] PM: suspend entry (s2idle)\r\n'))
        status, end = self.run_tool(board)
        self.assertEqual(status, 0)
        self.assertIn('[  203.337794] PM: suspend entry (s2idle)', self.texts())


class PromptTest(ConcmdTest):
    """What is and is not taken for a prompt: the review's case of a log follower on a logged-in console (D49)."""

    def types_only_the_wake(self, board, *extra):
        status, end = self.run_tool(board, 'true', '--prompt-timeout-s', '3', *extra)
        self.assertEqual((status, end['outcome'], end['phase']), (1, 'timed_out', 'prompt'))
        self.assertEqual(board.written, [b'\r'], 'nothing is typed after the wake')
        return end

    def test_a_log_follower_whose_reads_end_in_login_and_password_is_not_answered(self):
        self.types_only_the_wake(FakeBoard(follower=(b'Nov 20 uno-q login[812]: pam_unix(login:',
                                                     b' session): bad password:', b' for arduino\r\n')))

    def test_a_follower_that_prints_the_login_prompt_and_goes_on_within_quiet_s_is_not_answered(self):
        self.types_only_the_wake(FakeBoard(follower=(LOGIN_PROMPT, b'arduino logged in\r\n') * 3))

    def test_a_login_prompt_of_another_host_is_not_answered(self):
        board = FakeBoard()
        board.answer = lambda data, after=None: FakeBoard.answer(board, data.replace(b'uno-q login', b'rpi login'),
                                                                 after)
        self.types_only_the_wake(board)

    def test_a_shell_prompt_of_another_host_is_not_answered(self):
        self.types_only_the_wake(FakeBoard('shell', shell_prompt=b'arduino@other:~$ '))

    def test_the_host_name_can_be_given(self):
        board = FakeBoard('shell', shell_prompt=b'arduino@other:~$ ')
        status, end = self.run_tool(board, 'true', '--hostname', 'other')
        self.assertEqual((status, end['outcome']), (0, 'completed'))

    def test_a_password_prompt_not_directly_after_the_user_names_echo_is_not_answered(self):
        board = FakeBoard()
        real = board.answer

        def answer(data, after=None):
            real(data.replace(b'arduino\r\nPassword: ', b'arduino\r\n[ 1.0] a kernel line\r\nPassword: '), after)
        board.answer = answer
        status, end = self.run_tool(board, 'true', '--prompt-timeout-s', '3')
        self.assertEqual((end['outcome'], end['phase'], end['logged_in']), ('timed_out', 'login', False))
        self.assertEqual(self.sent(), ['wake', 'user'])
        self.assertFalse(any(SECRET in w for w in board.written))

    def test_a_coloured_prompt_with_bracketed_paste_codes_is_a_shell(self):
        prompt = b'\x1b[?2004h\x1b[01;32marduino@uno-q\x1b[00m:\x1b[01;34m~\x1b[00m$ '
        board = FakeBoard('shell', shell_prompt=prompt, commands={'id -u': (b'1000\r\n', 0)})
        status, end = self.run_tool(board, 'id -u')
        self.assertEqual((status, end['output']), (0, ['1000']))

    def test_prompts_after_the_recorded_terminal_reset_and_with_a_title_code_are_prompts(self):
        title = b'\x1b]0;arduino@uno-q: ~/My Dir\x07'
        board = FakeBoard(shell_prompt=title + b'arduino@uno-q:~/My Dir$ ')
        real = board.answer
        board.answer = lambda data, after=None: real(data.replace(LOGIN_PROMPT, RESET + LOGIN_PROMPT), after)
        status, end = self.run_tool(board, 'true')
        self.assertEqual((status, end['outcome'], end['logged_in'], end['logged_out']), (0, 'completed', True, True))

    def test_a_string_code_and_a_two_byte_code_are_removed_too(self):
        self.assertEqual(concmd.clean(b'\x1bP1$r0m\x1b\\\x1b=\x1b(Buno-q login: '), LOGIN_PROMPT)
        self.assertEqual(concmd.clean(b'\x1b]8;;http://x\x1b\\a\x1b]8;;\x1b\\b'), b'ab')

    def test_a_prompt_is_answered_only_after_quiet_s(self):
        board = FakeBoard('shell')
        self.run_tool(board, 'true')
        sends = [r['host_monotonic_ns'] for r in self.trace() if r['type'] == 'sent']
        lines = [r['host_monotonic_ns'] for r in self.trace() if r['type'] == 'line']
        self.assertGreaterEqual(sends[1] - max(t for t in lines if t < sends[1]), int(concmd.QUIET_S * 1e9))


class EndingTest(ConcmdTest):
    def test_a_console_that_answers_nothing_times_out_at_the_prompt_and_types_nothing_more(self):
        board = FakeBoard(silent=True)
        status, end = self.run_tool(board, 'true', '--prompt-timeout-s', '2')
        self.assertEqual((status, end['outcome'], end['phase'], end['ok']), (1, 'timed_out', 'prompt', False))
        self.assertEqual(board.written, [b'\r'])
        self.assertAlmostEqual((board.t - board.t0) / 1e9, 2.4, places=6,
                               msg='a quiet wait before the wake, the two seconds, and a quiet wait after')
        self.ends_with_command_end(end)

    def test_a_command_that_does_not_end_gets_one_ctrl_c_and_the_login_is_ended(self):
        board = FakeBoard(hangs=('sleep 99',))
        status, end = self.run_tool(board, 'sleep 99', '--timeout-s', '5')
        self.assertEqual((status, end['outcome'], end['phase'], end['interrupt_sent'], end['logged_out']),
                         (1, 'timed_out', 'command', True, True))
        self.assertEqual(self.sent(), ['wake', 'user', 'password', 'command', 'interrupt', 'logout'])
        self.assertEqual(board.written.count(b'\x03'), 1)
        self.assertEqual(board.state, 'login')
        self.ends_with_command_end(end)

    def test_a_failed_login_is_not_tried_again_and_no_command_is_typed(self):
        board = FakeBoard(password='the board\'s other password')
        status, end = self.run_tool(board)
        self.assertEqual((status, end['outcome'], end['phase'], end['logged_in'], end['logged_out']),
                         (1, 'login_failed', 'login', False, None))
        self.assertEqual(self.sent(), ['wake', 'user', 'password'])
        self.assertEqual(sum(SECRET in w for w in board.written), 1)
        self.ends_with_command_end(end)

    def test_a_login_that_gives_neither_answer_in_time_is_ended_in_case_it_was_made(self):
        board = FakeBoard(password='other', incorrect_s=30)
        status, end = self.run_tool(board, 'true', '--prompt-timeout-s', '2')
        self.assertEqual((end['outcome'], end['phase'], end['logged_in'], end['logged_out']),
                         ('timed_out', 'login', None, False))
        self.assertEqual(self.sent(), ['wake', 'user', 'password', 'logout'])

    def test_ctrl_c_and_sigterm_end_the_run_with_ctrl_c_typed_and_the_login_ended(self):
        for signum, outcome in ((signal.SIGINT, 'interrupted'), (signal.SIGTERM, 'terminated')):
            with self.subTest(outcome=outcome):
                self.setUp()
                before = signal.getsignal(signum)
                board = FakeBoard(hangs=('sleep 99',), signals=[(2.0, signum)])
                status, end = self.run_tool(board, 'sleep 99')
                self.assertEqual((status, end['outcome'], end['phase'], end['interrupt_sent'], end['logged_out']),
                                 (1, outcome, 'command', True, True))
                self.assertIs(signal.getsignal(signum), before, 'the handler is put back')
                self.ends_with_command_end(end)

    def test_a_signal_during_the_login_types_nothing_more_than_the_logout(self):
        board = FakeBoard(signals=[(0.65, signal.SIGINT)], delay_s=0.1)  # the user name is typed at 0.5 s
        status, end = self.run_tool(board)
        self.assertEqual((end['outcome'], end['phase'], end['logged_out']), ('interrupted', 'login', None))
        self.assertEqual(self.sent(), ['wake', 'user'])

    def test_a_signal_before_the_wake_types_nothing(self):
        board = FakeBoard(signals=[(0.1, signal.SIGTERM)])
        status, end = self.run_tool(board)
        self.assertEqual((end['outcome'], end['phase'], board.written), ('terminated', 'prompt', []))

    def test_a_lost_port_is_sent_nothing_more_and_not_read_again(self):
        board = LosingBoard(4, then=b'echo partial out')
        status, end = self.run_tool(board)
        self.assertEqual((status, end['outcome'], end['phase'], end['interrupt_sent'], end['logged_out']),
                         (1, 'port_lost', 'command', False, None))
        self.assertEqual(len(board.written), 4)
        self.assertEqual(board.reads_after_loss, 1)
        records = self.ends_with_command_end(end)
        self.assertEqual(records[-2], dict(records[-2], type='line', text=None, partial=True, withheld=True))
        self.assertNotIn('withheld_bytes', records[-2], 'not even the length of what was withheld')

    def test_a_write_that_fails_ends_the_run_port_lost(self):
        board = FakeBoard('shell', write_fails=(2, concmd.PortLost('write did not complete in 1 s')))
        status, end = self.run_tool(board)
        self.assertEqual((status, end['outcome'], end['detail']), (1, 'port_lost', 'write did not complete in 1 s'))

    def test_a_line_with_no_newline_past_max_line_ends_the_run(self):
        with mock.patch.object(concmd, 'MAX_LINE', 64):
            board = FakeBoard('shell', hangs=('yes',), hang_output=b'y' * 100)
            status, end = self.run_tool(board, 'yes')
        self.assertEqual((status, end['outcome'], end['phase'], end['interrupt_sent']),
                         (1, 'line_too_long', 'command', True))
        partial = [r for r in self.trace() if r.get('partial')]
        self.assertEqual((partial[0]['text'], partial[0]['withheld']), (None, True))
        self.assertEqual(end['withheld_lines'], len([r for r in self.trace() if r['type'] == 'line' and r['text'] is None]))
        self.ends_with_command_end(end)

    def test_sighup_ends_the_run_hung_up(self):
        board = FakeBoard(hangs=('sleep 99',), signals=[(2.0, signal.SIGHUP)])
        status, end = self.run_tool(board, 'sleep 99')
        self.assertEqual((status, end['outcome'], end['interrupt_sent'], end['logged_out']), (1, 'hung_up', True, True))

    def test_a_signal_before_the_port_is_opened_is_a_refusal_with_nothing_typed(self):
        board = FakeBoard()
        listed = board.ports
        board.ports = lambda: (os.kill(os.getpid(), signal.SIGINT), listed())[1]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = concmd.main(['--serial', SERIAL, '--password-env', ENV, '--out', self.out, 'true'], board)
        self.assertEqual((status, json.loads(out.getvalue())), (2, {'error': 'interrupted', 'signal': 'interrupted'}))
        self.assertEqual((board.written, board.opened, board.closed), ([], [], []), 'the port is not even opened')
        self.assertFalse(os.path.exists(self.out))

    def test_a_trace_that_fails_after_the_password_was_typed_still_ends_the_login(self):
        board = FakeBoard()
        real = concmd.Session.write

        def write(session, record, at_ns=None):
            if record.get('via') == 'password':
                raise OSError(28, 'No space left on device')
            return real(session, record, at_ns)
        with mock.patch.object(concmd.Session, 'write', write):
            status, end = self.run_tool(board)
        self.assertEqual((end['outcome'], end['logged_in'], end['logged_out']), ('internal_error', None, True))
        self.assertEqual(board.written[-1], b'exit\r')
        self.assertEqual(board.state, 'login')

    def test_a_defect_while_the_session_is_made_is_one_scrubbed_result_and_ends_the_trace(self):
        board = FakeBoard('shell')
        board.token = mock.Mock(side_effect=RuntimeError('token ' + PASSWORD))
        status, end = self.run_tool(board, 'true')
        self.assertEqual((status, end['outcome'], end['detail'], board.written), (1, 'internal_error',
                                                                                 'RuntimeError: token [redacted]', []))
        self.assertEqual(self.trace(), [end])
        self.no_leak()

    def test_a_nonce_that_would_make_the_password_is_drawn_again(self):
        word = 'cafe1234'
        board = FakeBoard('shell', environ={ENV: word}, commands={})
        board.token = mock.Mock(side_effect=['cafe1234cafe1234', '00' + 'cafe12' + '34' + '00000000', NONCE])
        status, end = self.run_tool(board, 'true')
        self.assertEqual((status, board.token.call_count), (0, 3))
        self.assertFalse(any(word.encode() in w for w in board.written), 'the password is not typed at the shell')

    def test_no_nonce_that_keeps_the_password_out_is_an_internal_error_with_nothing_typed(self):
        board = FakeBoard('shell', environ={ENV: 'cafe1234'})
        board.token = mock.Mock(return_value='cafe1234cafe1234')
        status, end = self.run_tool(board, 'true')
        self.assertEqual((status, end['outcome'], board.written), (1, 'internal_error', []))

    def test_a_defect_whose_message_is_not_valid_unicode_is_still_one_result(self):
        with mock.patch.object(concmd.Session, 'finished', side_effect=ValueError('\ud800')):
            status, end = self.run_tool(FakeBoard('shell'))
        self.assertEqual((status, end['outcome']), (1, 'internal_error'))
        self.ends_with_command_end(end)

    def test_a_defect_is_internal_error_with_one_result_and_the_trace_ended(self):
        board = FakeBoard('shell')
        with mock.patch.object(concmd.Session, 'finished', side_effect=ZeroDivisionError('a defect')):
            status, end = self.run_tool(board)
        self.assertEqual((status, end['outcome'], end['detail']), (1, 'internal_error', 'ZeroDivisionError: a defect'))
        self.ends_with_command_end(end)
        self.assertEqual(board.closed, [PORT])


class RefusalTest(ConcmdTest):
    def refused(self, bench, *extra, env=ENV, command='true'):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = concmd.main(['--serial', SERIAL, '--password-env', env, '--out', self.out] + list(extra)
                                 + [command], bench)
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        self.assertEqual(status, 2)
        self.assertEqual(bench.written, [], 'nothing is sent')
        return json.loads(self.stdout)

    def test_an_unset_or_empty_password_variable_is_refused_before_any_port_is_looked_for(self):
        for environ in ({}, {ENV: ''}):
            board = FakeBoard(environ=environ)
            why = self.refused(board)
            self.assertEqual(why, {'error': 'password-env-unset', 'option': '--password-env'})
            self.assertEqual(board.opened, [])
            self.assertFalse(os.path.exists(self.out))

    def test_the_variables_name_is_not_echoed_in_case_it_is_a_password(self):
        board = FakeBoard(environ={})
        self.refused(board, env=PASSWORD)
        self.no_leak()

    def test_a_password_with_a_control_character_is_refused_and_not_repeated(self):
        for bad in ('zq\nxj', 'zq\rxj', 'zq\x03', 'zq\x7f'):
            board = FakeBoard(environ={ENV: bad})
            why = self.refused(board)
            self.assertEqual(why['error'], 'password-unusable')
            self.assertNotIn('zq', self.stdout)
            self.assertEqual(board.opened, [])

    def test_a_short_password_and_one_inside_the_marker_are_refused(self):
        refusals = []
        for bad in ('abc', 'dact', '[redacted]', 'exit', 'BEGIN', 'echo', 'EEL-', 'line', 'status', 'type', 'hung_',
                    'login prompt', 'newline', 'redaction'):
            board = FakeBoard(environ={ENV: bad})
            why = self.refused(board)
            refusals.append(why)
            self.assertEqual(why['error'], 'password-unusable', bad)
            self.assertEqual(board.opened, [])
        self.assertEqual(len({json.dumps(w) for w in refusals}), 1, 'the refusal is the same whatever the password')

    def test_a_password_in_the_command_or_a_name_is_refused_before_any_port_is_looked_for(self):
        word = 'hunter22'
        for extra, command, where in (([], 'grep %s x' % word, 'command'), (['--user', word], 'true', '--user'),
                                      (['--hostname', word], 'true', '--hostname')):
            board = FakeBoard(environ={ENV: word})
            why = self.refused(board, *extra, command=command)
            self.assertEqual((why['error'], why['argument']), ('password-in-argument', where))
            self.assertNotIn(word, self.stdout)
            self.assertEqual(board.opened, [])

    def test_only_the_adapter_with_the_serial_is_opened(self):
        board = FakeBoard('shell')
        self.run_tool(board, 'true')
        self.assertEqual(board.opened, [DEVICE])

    def test_no_adapter_and_two_adapters_are_refused(self):
        why = self.refused(FakeBoard(ports=(OTHER,)))
        self.assertEqual(why, {'error': 'adapter-not-found', 'serial': SERIAL, 'ports_listed': 1})
        why = self.refused(FakeBoard(ports=(OURS, dict(OURS, device='/dev/cu.usbserial-FAKE0001b'))))
        self.assertEqual(why['error'], 'adapter-ambiguous')

    def test_a_port_that_cannot_be_opened_and_a_trace_that_exists_or_cannot_be_written(self):
        why = self.refused(FakeBoard(open_fails=PermissionError(13, 'Permission denied')))
        self.assertEqual((why['error'], why['device']), ('port-unavailable', DEVICE))
        with open(self.out, 'w') as f:
            f.write('kept\n')
        board = FakeBoard()
        self.assertEqual(self.refused(board)['error'], 'trace-exists')
        self.assertEqual(board.closed, [PORT])
        with open(self.out) as f:
            self.assertEqual(f.read(), 'kept\n')
        self.out = os.path.join(self.dir.name, 'missing', 'cmd.ndjson')
        self.assertEqual(self.refused(FakeBoard())['error'], 'trace-unwritable')

    def test_the_command_line_is_the_parsers(self):
        for argv in (['--serial', DEVICE], ['--serial', ''], ['--serial', 'A B'], ['--user', 'a b'], ['--user', ''],
                     ['--user', 'a$'], ['--hostname', 'uno q'], ['--hostname', 'a(b'], ['--timeout-s', '0'],
                     ['--prompt-timeout-s', 'nan']):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                concmd.parse(['--serial', SERIAL, '--password-env', ENV, '--out', self.out] + argv + ['true'])
        for command in ('', '  ', 'a\nb', 'a\rb', 'x\x03', 'sleep 1 &', 'a;', 'a |', 'a \\', 'ls \udcff'):
            with self.subTest(command=command), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                concmd.parse(['--serial', SERIAL, '--password-env', ENV, '--out', self.out, command])

    def test_no_option_takes_a_password_and_a_refused_word_is_not_repeated(self):
        for argv in (['--password', PASSWORD, 'true'], ['--pass', PASSWORD, 'true'], ['true', PASSWORD],
                     ['--timeout-s', PASSWORD, 'true'], ['-h' + PASSWORD, 'true'], ['--help=' + PASSWORD, 'true'],
                     ['-' + PASSWORD, 'true'], ['--' + PASSWORD, 'true'], ['--user', PASSWORD, 'true']):
            out, err = io.StringIO(), io.StringIO()  # `-h...` prints the help on stdout on Python 3.11 and later
            with self.subTest(argv=argv[:1]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    self.assertRaises(SystemExit):
                concmd.parse(['--serial', SERIAL, '--password-env', ENV, '--out', self.out] + argv)
            said = out.getvalue() + err.getvalue()
            self.assertNotIn(PASSWORD, said)
            for i in range(len(PASSWORD) - FRAGMENT + 1):
                self.assertNotIn(PASSWORD[i:i + FRAGMENT], said, 'a piece of it repeated')

    def test_the_serial_may_come_from_the_environment(self):
        with mock.patch.dict(os.environ, {'BUGHOPPER_SERIAL': SERIAL}):
            a = concmd.parse(['--password-env', ENV, '--out', self.out, 'true'])
        self.assertEqual(a.serial, SERIAL)


class LeakTest(ConcmdTest):
    """The password reaches the port at the prompt, and nothing this tool writes, on every ending."""

    def leaks_nothing(self, board, *extra, command='true'):
        status, end = self.run_tool(board, command, *extra)
        self.no_leak()
        return status, end

    def test_a_good_login_and_command(self):
        status, end = self.leaks_nothing(FakeBoard())
        self.assertEqual(status, 0)
        sent = [r for r in self.trace() if r['type'] == 'sent' and r['via'] == 'password']
        self.assertEqual(sent, [dict(sent[0], text='[redacted]', redacted=True)])

    def test_a_board_that_echoes_the_password(self):
        status, end = self.leaks_nothing(FakeBoard(echo_password=True))
        self.assertIn('Password: [redacted]', self.texts())

    def test_an_echo_that_is_not_utf8_is_scrubbed_before_its_hex(self):
        self.leaks_nothing(FakeBoard(raw_echo=b'\xff' + SECRET + b'\xfe'))
        hexed = [r['hex'] for r in self.trace() if r['type'] == 'line' and 'hex' in r]
        self.assertEqual(hexed, [(b'Password: \xff[redacted]\xfe').hex()])

    def test_an_echo_that_arrives_in_pieces_with_quiet_between(self):
        board = FakeBoard(raw_echo=b'')
        real = board.answer

        def pieces(data, after=None):
            if data.startswith(MOTD):  # the right password was typed: echo it in three reads, a second apart
                for i, piece in enumerate((SECRET[:4], SECRET[4:9], SECRET[9:])):
                    real(piece, after=0.05 + i)
                real(data, after=3.1)
            else:
                real(data, after)
        board.answer = pieces
        self.leaks_nothing(board)

    def test_an_echo_cut_off_by_a_lost_port_leaves_no_beginning_of_the_password(self):
        board = LosingBoard(3, then=b'\r\n' + SECRET[:-1])
        status, end = self.leaks_nothing(board)
        self.assertEqual(end['outcome'], 'port_lost')
        self.assertEqual((self.trace()[-2]['text'], self.trace()[-2]['withheld']), (None, True))
        self.assertNotIn('bytes_received', end, 'no count that would give the length of the withheld echo')

    def test_a_failed_login_with_the_password_echoed(self):
        status, end = self.leaks_nothing(FakeBoard(password='other', echo_password=True))
        self.assertEqual(end['outcome'], 'login_failed')

    def test_a_time_out_at_the_password(self):
        board = FakeBoard(password='other', incorrect_s=30, echo_password=True)
        status, end = self.leaks_nothing(board, '--prompt-timeout-s', '2')
        self.assertEqual(end['outcome'], 'timed_out')

    def test_ctrl_c_and_sigterm_after_the_password(self):
        for signum in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signum=signum):
                self.setUp()
                board = FakeBoard(password='other', echo_password=True, signals=[(1.0, signum)])
                self.leaks_nothing(board)

    def test_output_that_holds_the_password(self):
        board = FakeBoard('shell', commands={'cat x': (b'x:' + SECRET + b'\r\n', 1)})
        status, end = self.leaks_nothing(board, command='cat x')
        self.assertEqual(end['output'], ['x:[redacted]'])

    def test_an_end_line_right_after_the_password_keeps_no_piece_of_it_in_the_output(self):
        board = FakeBoard('shell', commands={'cat x': (SECRET, 0)})  # no newline: the END line follows it
        status, end = self.leaks_nothing(board, command='cat x')
        self.assertEqual(end['output'], ['[redacted]'])

    def test_no_word_of_a_record_or_of_what_the_tool_says_is_marked_in_a_good_run(self):
        self.run_tool(FakeBoard(), 'true')
        with open(self.out) as f:
            self.assertNotIn('[redacted]', f.read().replace('"text": "[redacted]", "via": "password"', ''))

    def test_the_passwords_record_is_the_marker_without_the_scrub_at_write(self):
        with mock.patch.object(concmd, 'scrubbed', lambda value, secret: value):
            self.leaks_nothing(FakeBoard())

    def test_output_that_runs_into_the_end_line_keeps_no_piece_of_a_password_it_overlaps(self):
        word = 'zzqqEE'  # its end is the END line's beginning: the output `zzqq` and the END line hold it
        board = FakeBoard('shell', environ={ENV: word}, commands={'cat x': (b'zzqq', 0)})
        status, end = self.run_tool(board, 'cat x', '--timeout-s', '2')
        self.assertEqual((end['outcome'], end['output']), ('completed', ['[redacted]']), 'found, and its piece marked')
        self.assertNotIn('zzqq', self.stdout)
        with open(self.out) as f:
            self.assertNotIn('zzqq', f.read())

    def test_a_refusal_after_the_password_is_read_is_scrubbed(self):
        self.out = os.path.join(self.dir.name, 'no ' + PASSWORD, 'cmd.ndjson')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = concmd.main(['--serial', SERIAL, '--password-env', ENV, '--out', self.out, 'true'], FakeBoard())
        self.stdout, self.stderr = out.getvalue(), ''
        self.assertEqual((status, json.loads(self.stdout)['error']), (2, 'trace-unwritable'))
        self.no_leak()

    def test_a_line_cut_at_max_line_inside_an_echo_of_the_password(self):
        for at in (1, 5, len(SECRET) - 1):
            with self.subTest(at=at), mock.patch.object(concmd, 'MAX_LINE', 64):
                self.setUp()
                hang_output = (b'y' * (65 - at) + SECRET[:at], SECRET[at:] + b' tail\r\n')
                board = FakeBoard('shell', hangs=('yes',), hang_output=hang_output)
                status, end = self.leaks_nothing(board, command='yes')
                self.assertEqual(end['outcome'], 'line_too_long')
                withheld = [r for r in self.trace() if r['type'] == 'line' and r['text'] is None]
                self.assertEqual([r.get('partial', False) for r in withheld[:2]], [True, False], 'both pieces, whole')
                self.assertFalse(any('tail' in t for t in self.texts() if t), 'no piece of the cut line is written')

    def test_a_defect_whose_message_holds_the_password(self):
        board = FakeBoard()
        with mock.patch.object(concmd.Session, 'finished', side_effect=ValueError('bad %s' % PASSWORD)):
            status, end = self.leaks_nothing(board)
        self.assertEqual((end['outcome'], end['detail']), ('internal_error', 'ValueError: bad [redacted]'))

    def test_a_defect_before_the_session_whose_message_holds_the_password(self):
        board = FakeBoard()
        board.ports = mock.Mock(side_effect=RuntimeError('listed %s' % PASSWORD))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = concmd.main(['--serial', SERIAL, '--password-env', ENV, '--out', self.out, 'true'], board)
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        self.assertEqual((status, json.loads(self.stdout)['error'], self.stderr), (2, 'internal-error', ''))
        self.no_leak()

    def test_a_lost_port_while_the_password_is_typed(self):
        board = FakeBoard(write_fails=(3, concmd.PortLost('OSError: [Errno 6] Device not configured')))
        status, end = self.leaks_nothing(board)
        self.assertEqual(end['outcome'], 'port_lost')


class ScrubTest(unittest.TestCase):
    def test_every_occurrence_is_replaced(self):
        self.assertEqual(concmd.scrub(b'a' + SECRET + b'b' + SECRET, SECRET), b'a[redacted]b[redacted]')

    def test_overlapping_and_touching_occurrences_are_one(self):
        self.assertEqual(concmd.scrub(b'xabcabcabcy', b'abcabc'), b'x[redacted]y')
        self.assertEqual(concmd.scrub(b'abcdabcd', b'abcd'), b'[redacted]')
        self.assertEqual(concmd.scrub(b'aaaaa', b'aaaa'), b'[redacted]')

    def test_text_is_scrubbed_as_text_and_every_string_in_a_record(self):
        self.assertEqual(concmd.scrub('e: ' + PASSWORD, SECRET), 'e: [redacted]')
        self.assertEqual(concmd.scrub('\ud800' + PASSWORD, SECRET), '\ud800[redacted]')
        self.assertIsNone(concmd.scrub(None, SECRET))
        for message in (repr(PASSWORD), ascii(PASSWORD), repr(SECRET), repr('"' + PASSWORD), repr("'" + PASSWORD),
                        str(OSError(2, 'No such file', '/x/' + PASSWORD)), str(OSError(2, 'x', SECRET)),
                        json.dumps(PASSWORD), json.dumps(PASSWORD, ensure_ascii=False)):
            with self.subTest(message=message):
                self.assertEqual(concmd.scrub(message, SECRET).count('[redacted]'), 1, message)
                self.assertNotIn('oard', concmd.scrub(message, SECRET))
        mixed = 'päss\xa0wörd"\''  # repr() keeps ä and ö and escapes the no-break space
        for message in (str(OSError(2, 'No such file', '/x/' + mixed)), repr(mixed), ascii(mixed)):
            with self.subTest(message=message):
                self.assertEqual(concmd.scrub(message, mixed.encode()).count('[redacted]'), 1, message)
        record = {'a': [PASSWORD, {PASSWORD: 1}], 'b': 2, 'c': None}
        self.assertEqual(concmd.scrubbed(record, SECRET), {'a': ['[redacted]', {'[redacted]': 1}], 'b': 2, 'c': None})


class ExclusiveTest(unittest.TestCase):
    def test_the_real_bench_asks_for_the_port_exclusive(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        with mock.patch.object(concmd.fcntl, 'ioctl', wraps=concmd.fcntl.ioctl) as ioctl:
            fd = concmd.Bench().open(os.ttyname(slave))
        os.close(fd)
        self.assertEqual([c.args[1] for c in ioctl.call_args_list], [concmd.termios.TIOCEXCL])

    def test_the_port_is_closed_when_it_cannot_be_made_exclusive(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        closed = []
        real_close = os.close
        with mock.patch.object(concmd.fcntl, 'ioctl', side_effect=OSError(25, 'Inappropriate ioctl')), \
                mock.patch.object(concmd.os, 'close', side_effect=lambda fd: (closed.append(fd), real_close(fd))), \
                self.assertRaises(OSError):
            concmd.Bench().open(os.ttyname(slave))
        self.assertEqual(len(closed), 1)


class TraceModeTest(ConcmdTest):
    def test_the_trace_is_readable_by_its_owner_alone(self):
        self.run_tool(FakeBoard('shell'), 'true')
        self.assertEqual(os.stat(self.out).st_mode & 0o777, 0o600)


class GateTest(ConcmdTest):
    """The leak check can fail (D5): with scrub() made to pass everything, it finds the password."""

    def test_without_scrub_the_check_finds_the_echoed_password(self):
        with mock.patch.object(concmd, 'scrub', lambda data, secret: data):
            self.run_tool(FakeBoard(echo_password=True))
        with self.assertRaises(AssertionError):
            self.no_leak()

    def test_without_scrub_the_check_finds_it_in_a_failures_detail(self):
        with mock.patch.object(concmd, 'scrub', lambda data, secret: data), \
                mock.patch.object(concmd.Session, 'finished', side_effect=ValueError(PASSWORD)):
            self.run_tool(FakeBoard())
        with self.assertRaises(AssertionError):
            self.no_leak()

    def test_the_check_finds_a_piece_of_the_password(self):
        self.stdout, self.stderr = json.dumps({'text': 'x' + PASSWORD[3:3 + FRAGMENT]}) + '\n', ''
        with self.assertRaises(AssertionError):
            self.no_leak()

    def test_the_check_finds_a_piece_of_the_password_in_a_hex_field(self):
        self.stdout, self.stderr = json.dumps({'type': 'line', 'hex': (b'\xff' + SECRET[:FRAGMENT]).hex()}) + '\n', ''
        with self.assertRaises(AssertionError):
            self.no_leak()

    def test_the_check_reads_through_json_escaping(self):
        self.stdout, self.stderr = json.dumps({'text': 'x' + PASSWORD}) + '\n', ''
        self.assertNotIn(SECRET, self.stdout.encode(), 'json.dumps hides it from a search of the bytes')
        with self.assertRaises(AssertionError):
            self.no_leak()


if __name__ == '__main__':
    unittest.main()
