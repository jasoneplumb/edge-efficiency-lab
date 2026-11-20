#!/usr/bin/env python3
"""Run one command on the UNO Q's serial console through the BugHopper, logging in when asked, ending in one JSON result (issue #83).

    read -rs UNOQ_LOGIN && export UNOQ_LOGIN     # typed at no prompt, kept out of the shell's history
    python3 concmd.py --serial DP040T7C --password-env UNOQ_LOGIN --out runs/cmd.ndjson 'cat /sys/power/mem_sleep'

The adapter is found by its USB serial number (--serial or BUGHOPPER_SERIAL),
VID 0403 PID 6015, never by a device path, and its port is opened by
host/console.py's own code, as console.py opens it, and then held exclusive
(TIOCEXCL), so that no program opens it after this one. No other port is
opened, and no child process is started.

The password (D49):
  - comes only from the environment variable --password-env names. No option
    takes it, no option is abbreviated, and the parser repeats neither a word
    it does not recognise nor a value it refuses. One shorter than 4 bytes,
    one inside the marker, one with a control character, and one that the
    command or --user holds are refused before any port is looked for;
  - is typed once, and only at a password prompt: a line that is exactly
    `Password: `, quiet for QUIET_S, directly after the echo of the user name
    this tool typed at a login prompt, `HOSTNAME login: `, itself exactly that
    and quiet. A failed login is not tried again;
  - is never written. The trace's `sent` record for it holds the fixed marker
    [redacted]. Every string in every record written to the trace or stdout,
    and every console line before its `hex` is taken, has each occurrence of
    the password replaced by the marker, overlapping ones as one. A console
    line is written only when its newline arrives; bytes that are not a whole
    line (those left with no newline at the end, and a line past MAX_LINE,
    which ends the run, to its newline) are withheld, with neither their text
    nor their length written, so that no piece of an echo is written either.
    A password inside what the tool types or writes of its own (`exit`, the
    command's frame, a record's words) is refused, since its redaction there
    would show it.

What the port holds when it is opened is read and recorded first. Only then
is a carriage return sent. An answer is a prompt on a line that began after
what was last typed, matched whole after colour codes are removed, and quiet.

The command's end is a line the shell prints. The command is typed as one line,

    echo "EEL-""BEGIN-<nonce>"; COMMAND; echo "EEL-""END-<nonce>:$?"

with a nonce new to each run. The shell's echo of what was typed does not hold
`EEL-BEGIN-<nonce>` or `EEL-END-<nonce>`, which the quotes split; its output
does. The command's output is the lines between the two, and its exit status
the number on the END line. A command that has not ended in --timeout-s is
sent one Ctrl-C and the run ends `timed_out`.

The trace (--out, which must not exist; created readable by its owner alone)
is NDJSON, every record with `host_monotonic_ns`:

    start        the adapter's serial, the device, the baud rate, the host name and
                 user, the command as typed, the nonce and the two time limits
    line         one console line, `text` and, when it is not UTF-8, `hex`; or, for
                 bytes withheld, `text` null and `withheld` true, with `partial`
                 when no newline ended them
    sent         `text` and `via`: `wake` (a carriage return), `user`, `password`
                 (`text` is the marker and `redacted` is true), `command`,
                 `interrupt` (Ctrl-C) or `logout` (`exit`)
    command_end  the one JSON result, which is also printed on stdout

A login this tool made, or may have made, is ended by it: whatever ended the
command but a lost port, `exit` is typed and the login prompt waited for. A
shell found logged in is left logged in, as it was found. Nothing is copied to
stderr, and no core file is written.

`outcome` is `completed` (the END line arrived), `login_failed`, `timed_out`
(`phase` `prompt`, `login` or `command`), `interrupted` (SIGINT), `terminated`
(SIGTERM), `hung_up` (SIGHUP), `line_too_long`, `port_lost` or
`internal_error`. Exit status 0 when the command completed with exit status 0
and any login this tool made was ended; 1 otherwise; 2 with one `error`
object, no trace and nothing sent when it was refused (issue #24). pyserial
is needed only to list the host's ports.
"""
import argparse
import fcntl
import functools
import importlib.util
import json
import math
import os
import re
import secrets
import signal
import sys
import termios
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _console():
    """host/console.py beside this file: the port is found and opened by its code, not by a copy of it."""
    spec = importlib.util.spec_from_file_location('eel_console_for_concmd', str(HERE / 'console.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


console = _console()
Refusal, PortLost, described, ns = console.Refusal, console.PortLost, console.described, console.ns

MARKER = b'[redacted]'
MIN_PASSWORD = 4        # bytes; a shorter one would mark ordinary text all through the record
USER, HOSTNAME = 'arduino', 'uno-q'  # as the board's console printed them (tools-bughopper-2026-11-18T025457Z)
TIMEOUT_S = 30          # for the command, from the line typed to its END line; a candidate, as concmd.py's
PROMPT_TIMEOUT_S = 10   # for each prompt; a failed login is answered after about 3 s on Debian. A candidate
QUIET_S = 0.2           # a prompt is answered only once nothing has followed it for this long. A candidate
MAX_LINE = 65536        # bytes with no newline beyond this are withheld, and end the run
NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*')
# Escape codes in a prompt: CSI (colour, cursor, bracketed paste), OSC (a title; the OSC 104 the board's console
# printed in bridge-reboot-2026-11-18), DCS and the other strings, and two-byte codes.
ANSI = re.compile(rb'\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[PX^_][^\x1b]*\x1b\\|[ -/]*[0-~])')
INCORRECT = b'Login incorrect'
SIGNALS = ((signal.SIGINT, 'interrupted'), (signal.SIGTERM, 'terminated'), (signal.SIGHUP, 'hung_up'))
UNSAFE_END = '&;|\\'    # a command ending in one of these cannot be followed by `; echo ...`
# What this tool says of its own in a `detail`, `cleanup` or refusal, kept here so that a password among them is refused.
SAYS_CONTROL = 'it holds a control character, which the console would act on'
SAYS_OWN = ('it is shorter than %d bytes, or is part of what this tool types or writes of its own, so it would be typed '
            'where it is echoed or be shown by its own redaction')
SAYS_ARGUMENT = 'it would be typed where it is echoed, and it is in the process list already'
SAYS_LONG = 'more than %d bytes with no newline'
SAYS_QUIET = 'no answer in %g s'
SAYS_REFUSED = 'the login prompt came back after the password'
SAYS_NONCE = 'no nonce of 8 drawn kept the password out of the line typed'
SAYS = (SAYS_CONTROL, SAYS_OWN, SAYS_ARGUMENT, SAYS_LONG, SAYS_QUIET, SAYS_REFUSED, SAYS_NONCE, 'port_lost: ',
        'internal_error: ', 'writing command_end: ')
TEMPLATE = (b'echo "EEL-""BEGIN-', b'"; ', b'; echo "EEL-""END-', b':$?"')  # the line typed: these, nonce, command
# Everything this tool types or writes of its own: a password among them would be typed where it is echoed, or would
# be shown by its own redaction in a record whose form is known. Words are joined by a newline, which no password has.
VOCABULARY = b'\n'.join([MARKER, b'exit', b'EEL-BEGIN-', b'EEL-END-', b'\x03'] + list(TEMPLATE) + [w.encode() for w in (
    'type start line sent command_end adapter_serial device baud wall_utc hostname user command nonce timeout_s '
    'prompt_timeout_s text hex withheld partial via wake password interrupt logout redacted host_monotonic_ns '
    'outcome phase detail ok exit_status output logged_in logged_out interrupt_sent cleanup lines withheld_lines '
    'completed login_failed timed_out interrupted terminated hung_up line_too_long port_lost internal_error prompt '
    'login error option argument signal out serial ports_listed devices password-env-unset password-unusable '
    'password-in-argument pyserial-unavailable adapter-not-found adapter-ambiguous port-unavailable trace-exists '
    'trace-unwritable internal-error --password-env --user --hostname true false null').split()] + [
    w.encode() for w in SAYS])


@functools.lru_cache(maxsize=4)
def forms(secret):
    """The ways the secret can appear in a str: as it is, and as repr() and ascii() write it in an exception's message.

    Quotes are escaped or not as the string around it decides, so each is taken both ways, and bytes as b'' writes them.
    """
    text = os.fsdecode(secret)
    found = {text, json.dumps(text)[1:-1], json.dumps(text, ensure_ascii=False)[1:-1]}
    for each in (repr, ascii):  # one character at a time: repr() escapes some non-ASCII characters and not others
        base = ''.join(each(c)[1:-1] for c in text)
        found |= {base, base.replace("'", "\\'"), base.replace('"', '\\"')}
    raw = ''.join('\\\\' if b == 0x5C else chr(b) if 0x20 <= b < 0x7F else '\\x%02x' % b for b in secret)
    found |= {raw, raw.replace("'", "\\'"), raw.replace('"', '\\"')}
    return tuple(sorted(found, key=len, reverse=True))


def scrub(data, secret):
    """`data` (bytes or str) with each run of the secret replaced by the marker, overlapping or touching runs as one.

    In a str, the secret's escaped forms are replaced too. Every string this tool writes passes here, through
    scrubbed(). With no secret, `data` is returned as it is.
    """
    if not secret or data is None:
        return data
    marker = MARKER if isinstance(data, bytes) else MARKER.decode()
    found = []
    for form in (secret,) if isinstance(data, bytes) else forms(secret):
        i = data.find(form)
        while i != -1:
            found.append((i, i + len(form)))
            i = data.find(form, i + 1)
    spans = []
    for start, end in sorted(found):
        if spans and start <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    parts, at = [], 0
    for start, end in spans:
        parts += [data[at:start], marker]
        at = end
    return data[:0].join(parts + [data[at:]])


def scrubbed(value, secret):
    """`value` with every string in it, keys included, scrubbed: the one way a record reaches the trace or stdout."""
    if isinstance(value, (str, bytes)):
        return scrub(value, secret)
    if isinstance(value, dict):
        return {scrubbed(k, secret): scrubbed(v, secret) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrubbed(v, secret) for v in value]
    return value


def clean(line):
    """A line as a prompt is matched: colour codes and carriage returns removed."""
    return ANSI.sub(b'', line).replace(b'\r', b'')


class Ending(Exception):
    """The run cannot go on: `outcome` and `detail` say why."""

    def __init__(self, outcome, detail=None):
        super().__init__(outcome)
        self.outcome, self.detail = outcome, detail


class Bench(console.Bench):
    """console.py's Bench, holding the port exclusive, and the two things this tool reads besides: the environment and a nonce."""

    def open(self, device):
        fd = super().open(device)
        try:
            fcntl.ioctl(fd, termios.TIOCEXCL)  # a later open by anyone but root fails with EBUSY
        except BaseException:
            os.close(fd)
            raise
        return fd

    def env(self, name):
        return os.environ.get(name)

    def token(self):
        return secrets.token_hex(8)


def no_core_files():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # a Ctrl-\ must not write the password to a core file
    except (ImportError, ValueError, OSError):
        pass


def password(bench, a):
    """The password, as bytes, from the variable named, checked against what it must not be. Refusals say nothing of it."""
    value = bench.env(a.password_env)
    if not value:
        # The option's value is not echoed: a password typed there by mistake must not reach stdout either.
        raise Refusal('password-env-unset', option='--password-env')
    secret = os.fsencode(value)
    if any(b < 0x20 or b == 0x7F for b in secret):
        raise Refusal('password-unusable', option='--password-env',
                      detail=SAYS_CONTROL)
    if len(secret) < MIN_PASSWORD or secret in VOCABULARY:
        raise Refusal('password-unusable', option='--password-env',
                      detail=SAYS_OWN % MIN_PASSWORD)
    for where, text in (('command', a.command), ('--user', a.user), ('--hostname', a.hostname)):
        if secret in text.encode('utf-8', 'surrogateescape'):
            raise Refusal('password-in-argument', argument=where,
                          detail=SAYS_ARGUMENT)
    return secret


class Session:
    def __init__(self, bench, a, fd, trace, device, secret, why):
        self.bench, self.a, self.fd, self.trace, self.device, self.secret = bench, a, fd, trace, device, secret
        self.why = why  # the names of the signals received, appended by main()'s handlers
        for _ in range(8):  # a nonce that, with what is around it, makes the password is drawn again
            self.nonce = bench.token().encode()
            parts = TEMPLATE[0], self.nonce, TEMPLATE[1], a.command.encode(), TEMPLATE[2], self.nonce, TEMPLATE[3]
            self.typed = b''.join(parts)
            if secret not in self.typed and secret not in b'EEL-END-' + self.nonce + b':':
                break
        else:
            raise RuntimeError(SAYS_NONCE)
        self.begin = re.compile(rb'EEL-BEGIN-' + self.nonce)
        self.end = re.compile(rb'EEL-END-' + self.nonce + rb':(\d+)')
        host, user = re.escape(a.hostname.encode()), re.escape(a.user.encode())
        self.login_line = re.compile(host + rb' login: ')
        self.echo_line = re.compile(host + rb' login: ' + user)
        self.shell_line = re.compile(rb'[A-Za-z0-9_][A-Za-z0-9_.-]*@' + host + rb':.*[$#] ')  # a directory may have spaces
        self.buf, self.heard, self.phase, self.cut = b'', [], 'prompt', False  # heard: whole lines since the last send
        self.counts = {'lines': 0, 'withheld_lines': 0, 'sent': 0}  # no byte count: it would give a withheld piece's length
        self.result = {'outcome': None, 'phase': None, 'detail': None, 'exit_status': None, 'output': None,
                       'logged_in': False, 'logged_out': None, 'interrupt_sent': False, 'cleanup': None}

    def write(self, record, at_ns=None):
        record['host_monotonic_ns'] = self.bench.now_ns() if at_ns is None else at_ns
        self.trace.write(json.dumps(scrubbed(record, self.secret)) + '\n')
        return record

    def start(self):
        a = self.a
        self.write({'type': 'start', 'adapter_serial': a.serial, 'device': self.device, 'baud': console.BAUD,
                    'wall_utc': self.bench.wall(), 'hostname': a.hostname, 'user': a.user, 'command': a.command,
                    'nonce': self.nonce.decode(), 'timeout_s': a.timeout_s, 'prompt_timeout_s': a.prompt_timeout_s})

    def line(self, raw, at_ns):
        shown = scrub(raw, self.secret)  # before `hex` is taken
        try:
            record = {'type': 'line', 'text': shown.decode('utf-8')}
        except UnicodeDecodeError:
            record = {'type': 'line', 'text': shown.decode('utf-8', errors='replace'), 'hex': shown.hex()}
        self.counts['lines'] += 1
        self.write(record, at_ns)

    def withhold(self, raw, at_ns, partial):
        """Bytes that are not a whole line: their count is written and not their text, whatever they hold."""
        record = {'type': 'line', 'text': None, 'withheld': True}  # not their length either: an echo's is the password's
        if partial:
            record['partial'] = True
        self.counts['lines'] += 1
        self.counts['withheld_lines'] += 1
        self.write(record, at_ns)

    def received(self, data, at_ns):
        self.buf += data
        while b'\n' in self.buf:
            raw, self.buf = self.buf.split(b'\n', 1)
            raw = raw[:-1] if raw.endswith(b'\r') else raw
            if self.cut:  # the rest of a line cut at MAX_LINE
                self.withhold(raw, at_ns, partial=False)
                self.cut = False
            else:
                self.line(raw, at_ns)
            self.heard.append(raw)
        if len(self.buf) > MAX_LINE:
            raw, self.buf = self.buf, b''
            self.withhold(raw, at_ns, partial=True)
            if not self.cut:
                self.cut = True
                raise Ending('line_too_long', SAYS_LONG % MAX_LINE)

    def read_port(self):
        data = self.bench.read(self.fd)
        if data:
            self.received(data, self.bench.now_ns())

    def flush(self):
        """The bytes with no newline at the end: withheld, as a piece of a line is."""
        if self.buf:
            raw, self.buf = self.buf, b''
            self.withhold(raw, self.bench.now_ns(), partial=True)

    def send(self, data, via):
        """Type `data` and a carriage return (Ctrl-C alone for `interrupt`), and write what was typed."""
        at = self.bench.now_ns()
        self.bench.write(self.fd, data if via == 'interrupt' else data + b'\r')
        self.heard = []
        self.counts['sent'] += 1
        if via == 'password':
            record = {'type': 'sent', 'text': MARKER.decode(), 'via': via, 'redacted': True}
        else:
            record = {'type': 'sent', 'text': data.decode('utf-8', 'replace'), 'via': via}
        self.write(record, at)

    def at(self, *prompts):
        """The first of `prompts` that the unfinished line is, whole, once a line has been heard since the last send."""
        if not self.heard:  # every answer waited for begins on a new line: an old unfinished one is not an answer
            return None
        tail = clean(self.buf)
        for name in prompts:
            if name == 'login' and self.login_line.fullmatch(tail):
                return name
            if name == 'shell' and self.shell_line.fullmatch(tail):
                return name
            if name == 'password' and tail == b'Password: ' and self.echo_line.fullmatch(clean(self.heard[-1])):
                return name
            if name == 'refused' and any(INCORRECT in line for line in self.heard):
                return name
        return None

    def wait_for(self, seconds, found, stop=None, quiet=False):
        """found()'s answer after a read (with `quiet`, once nothing has followed it for QUIET_S).

        Ending at the deadline or on a signal; with `stop`, None instead, and on `stop()` too.
        """
        deadline, answer, heard_at = self.bench.now_ns() + ns(seconds), None, None
        while True:
            if stop is not None and stop():
                return None
            if self.why and stop is None:
                raise Ending(self.why[0])
            now = self.bench.now_ns()
            if answer and now - heard_at >= ns(QUIET_S):  # measured from the read, not from a wait a signal cut short
                return answer
            if now >= deadline:
                if stop is not None:
                    return None
                raise Ending('timed_out', SAYS_QUIET % seconds)
            step = min(deadline - now, heard_at + ns(QUIET_S) - now if answer else ns(console.POLL_S))
            if self.fd in self.bench.wait([self.fd], step / 1e9):
                self.read_port()
                answer, heard_at = found(), self.bench.now_ns()
                if answer and not quiet:
                    return answer

    def finished(self):
        """(exit status, output lines) once the END line has arrived since the command was typed; None before."""
        for i, raw in enumerate(self.heard):
            m = self.end.search(raw)
            if m:
                first = next((j + 1 for j in range(i - 1, -1, -1) if self.begin.search(self.heard[j])), 0)
                lines = [scrub(x, self.secret) for x in self.heard[first:i]]
                if m.start():
                    lines.append(self.before(raw, m.start()))
                return int(m.group(1)), [x.decode('utf-8', 'replace') for x in lines]
        return None

    def before(self, raw, at):
        """raw[:at], scrubbed, for output: an occurrence of the password that runs on past `at` is cut off and marked."""
        cut, i = at, raw.find(self.secret)
        while i != -1 and i < at:
            if i + len(self.secret) > at:
                cut = min(cut, i)
            i = raw.find(self.secret, i + 1)
        return scrub(raw[:cut], self.secret) + (MARKER if cut < at else b'')

    def run(self):
        a = self.a
        self.drain()  # what the port already holds is recorded before the wake, so it is never taken for the answer
        if self.why:
            raise Ending(self.why[0])
        self.send(b'', 'wake')
        if self.wait_for(a.prompt_timeout_s, lambda: self.at('login', 'shell'), quiet=True) == 'login':
            self.phase = 'login'
            self.send(a.user.encode(), 'user')
            if self.wait_for(a.prompt_timeout_s, lambda: self.at('password', 'shell'), quiet=True) == 'password':
                self.result['logged_in'] = None  # from before the password is typed: a failure after it ends the login
                self.send(self.secret, 'password')
                answer = self.wait_for(a.prompt_timeout_s, lambda: self.at('refused', 'shell', 'login'), quiet=True)
                if answer != 'shell':
                    self.result['logged_in'] = False
                    raise Ending('login_failed', SAYS_REFUSED)
            self.result['logged_in'] = True
        self.phase = 'command'
        self.send(self.typed, 'command')
        status, output = self.wait_for(a.timeout_s, self.finished)
        self.result.update(outcome='completed', exit_status=status, output=output)
        self.phase = None

    def cleanup(self):
        """A command still running gets one Ctrl-C; a login this tool may have made is ended. A new signal ends it."""
        signals = len(self.why)

        def stop():
            return len(self.why) > signals

        if self.phase == 'command' and self.result['outcome'] != 'completed':
            self.send(b'\x03', 'interrupt')
            self.result['interrupt_sent'] = True
        if self.result['logged_in'] is not False:
            self.send(b'exit', 'logout')
            self.result['logged_out'] = self.wait_for(self.a.prompt_timeout_s, lambda: self.at('login'), stop,
                                                      quiet=True) == 'login'
        self.drain()

    def drain(self):
        """Read until the port is quiet for one wait, or for console.py's DRAIN_S."""
        end = self.bench.now_ns() + ns(console.DRAIN_S)
        while True:
            left = end - self.bench.now_ns()
            if left <= 0 or self.fd not in self.bench.wait([self.fd], min(ns(console.DRAIN_QUIET_S), left) / 1e9):
                return
            self.read_port()

    def ending(self):
        r = dict(self.result)
        r['ok'] = (r['outcome'] == 'completed' and r['exit_status'] == 0 and r['logged_out'] is not False
                   and r['cleanup'] is None)
        return {'type': 'command_end', **r, **self.counts}


def session(bench, a, fd, trace, device, secret, why):
    """The run, ended by exactly one command_end, whatever ends it. Returns that record, scrubbed."""
    s = Session(bench, a, fd, trace, device, secret, why)
    try:
        s.start()
        s.run()
    except Ending as e:
        s.result.update(outcome=e.outcome, phase=s.phase, detail=e.detail)
    except PortLost as e:
        s.result.update(outcome='port_lost', phase=s.phase, detail=str(e))
    except Exception as e:
        s.result.update(outcome='internal_error', phase=s.phase, detail=described(e))
    if s.result['outcome'] != 'port_lost':  # a lost port is sent nothing more and not read again
        try:
            s.cleanup()
        except Ending as e:
            s.result['cleanup'] = '%s: %s' % (e.outcome, e.detail)
        except PortLost as e:
            s.result['cleanup'] = 'port_lost: %s' % e
        except Exception as e:
            s.result['cleanup'] = 'internal_error: ' + described(e)
    try:
        s.flush()
    except Exception as e:
        s.result['cleanup'] = s.result['cleanup'] or 'internal_error: ' + described(e)
    end = s.ending()
    try:
        s.write(end)
    except Exception as e:  # the trace cannot take it; stdout still gets the one result, and says so
        end.update(outcome='internal_error', ok=False, detail='writing command_end: ' + described(e))
    return scrubbed(end, secret)


class Parser(argparse.ArgumentParser):
    """An argument parser that repeats nothing it was given when it refuses: a password typed there stays off stderr."""

    def parse_args(self, args=None, namespace=None):
        a, extra = self.parse_known_args(args, namespace)
        if extra:
            self.refuse('%d unrecognized argument(s), not repeated here' % len(extra))
        return a

    def error(self, message):
        """argparse's own refusals: one that quotes what it was given keeps only the argument's name."""
        if "'" in message or '"' in message:
            message = message.split(':', 1)[0] + ': refused; what was given is not repeated here'
        self.refuse(message)

    def refuse(self, message):
        super().error(message)


def seconds(text):
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError('not a finite number of seconds above 0')
    return value


def parse(argv=None):
    p = Parser(description=__doc__.splitlines()[0], allow_abbrev=False,
               epilog='The password is read from the variable --password-env names, and from nowhere else.')
    p.add_argument('--serial', default=os.environ.get(console.SERIAL_ENV),
                   help='the adapter\'s USB serial number, never a device path (default: $%s)' % console.SERIAL_ENV)
    p.add_argument('--password-env', required=True,
                   help='NAME of the environment variable holding the login password; never the password')
    p.add_argument('--user', default=USER, help='the user to log in as, when the console asks (default %(default)s)')
    p.add_argument('--hostname', default=HOSTNAME,
                   help='the board\'s host name, as its login and shell prompts show it (default %(default)s)')
    p.add_argument('--out', required=True, help='the trace to write; must not exist')
    p.add_argument('--timeout-s', type=seconds, default=TIMEOUT_S,
                   help='from the command typed to its END line (default %(default)s)')
    p.add_argument('--prompt-timeout-s', type=seconds, default=PROMPT_TIMEOUT_S,
                   help='for each prompt the login waits for (default %(default)s)')
    p.add_argument('command', help='one line for the board\'s shell')
    a = p.parse_args(argv)
    if not a.serial or '/' in a.serial or a.serial != ''.join(a.serial.split()):
        p.refuse('--serial (or $%s) is the adapter\'s USB serial number, not a device path' % console.SERIAL_ENV)
    for option, value in (('--user', a.user), ('--hostname', a.hostname)):
        if not NAME.fullmatch(value):
            p.refuse('%s is one word of letters, digits, `_`, `.` and `-`' % option)
    try:
        a.command.encode('utf-8')
    except UnicodeEncodeError:
        p.refuse('the command is not UTF-8')
    if not a.command.strip() or any(ord(c) < 0x20 or ord(c) == 0x7F for c in a.command):
        p.refuse('the command is one line with no control character')
    if a.command.rstrip()[-1] in UNSAFE_END:
        p.refuse('the command is typed followed by `; echo ...`, so it cannot end in any of %s' % ' '.join(UNSAFE_END))
    return a


def create(path):
    """The trace, new, readable and writable by its owner alone, line-buffered."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', buffering=1)


def stopped(why):
    """A signal before anything was typed: nothing to end, so nothing more is begun."""
    if why:
        raise Refusal('interrupted', signal=why[0])


def run(a, bench, why):
    secret = fd = None
    try:
        secret = password(bench, a)  # before the port is looked for: a refused run opens nothing
        stopped(why)
        device = console.resolve(bench, a.serial)
        stopped(why)
        try:
            fd = bench.open(device)
        except OSError as e:
            raise Refusal('port-unavailable', device=device, detail=described(e))
        stopped(why)
        try:
            trace = create(a.out)
        except OSError as e:
            raise Refusal('trace-exists' if isinstance(e, FileExistsError) else 'trace-unwritable', out=a.out,
                          detail=described(e))
    except Refusal as r:
        if fd is not None:
            bench.close(fd)
        print(json.dumps(scrubbed(r.why, secret)), flush=True)
        return 2
    except Exception as e:  # a defect before anything was sent is still one JSON object, with no password in it
        if fd is not None:
            bench.close(fd)
        print(json.dumps(scrubbed({'error': 'internal-error', 'detail': described(e)}, secret)), flush=True)
        return 2
    try:
        with trace:
            try:
                end = session(bench, a, fd, trace, device, secret, why)
            except Exception as e:  # a defect before the session could record anything: still one result, scrubbed
                end = scrubbed({'type': 'command_end', 'outcome': 'internal_error', 'phase': None, 'ok': False,
                                'detail': described(e)}, secret)
                try:
                    trace.write(json.dumps(end) + '\n')
                except Exception:
                    pass
    finally:
        bench.close(fd)
    print(json.dumps(end), flush=True)
    return 0 if end['ok'] else 1


def main(argv=None, bench=None):
    a = parse(argv)
    if bench is None:
        bench = Bench()
        no_core_files()
    why, previous = [], {}
    for signum, name in SIGNALS:  # from before the port is looked for until the result is printed
        previous[signum] = signal.signal(signum, lambda *_, name=name: why.append(name))
    try:
        return run(a, bench, why)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


if __name__ == '__main__':
    sys.exit(main())
