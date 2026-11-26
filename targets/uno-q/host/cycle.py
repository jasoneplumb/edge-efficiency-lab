#!/usr/bin/env python3
"""A bounded run of suspend trials on one UNO Q, driven from the host over adb or SSH, ending in one JSON summary.

    UNOQ_SUDO=... python3 cycle.py s2idle --serial 2707241677 --cycles 5 \\
        --trial-py /home/arduino/eel/trial.py --password-env UNOQ_SUDO --out runs/NAME

    UNOQ_SUDO=... python3 cycle.py s2idle --control ssh --cycles 100 --alarm-s 60 --observe-s 2 \\
        --trial-py /home/arduino/eel/trial.py --password-env UNOQ_SUDO --out runs/NAME \\
        -- --probe rpc --arm-ms 20000 --uart-wakeup enabled

Each cycle starts target/trial.py on the board as its docstring says, gets the
trial's directory into a new directory under --out and reads its verdict. One
JSON line per trial is appended to OUT/cycles.ndjson as it happens; the
summary is the one line on stdout and OUT/summary.json.

Two control paths, --control (issue #61):

    adb (default)  the board is named by --serial. A suspend loses the USB port
                   (issue #27), so the trial is told to reboot, and the run waits
                   for the board to leave adb and to come back before `adb pull`.
                   Every trial that suspends is on a boot of its own. A trial
                   that stops before the suspend never leaves adb: while the
                   board is still listed its record is asked for at each poll,
                   and one that holds a verdict and no `reboot` record is pulled
                   and judged then, not at the time limit (issue #79).
    ssh            every command goes through unoq-ssh.sh beside this file, which
                   finds the board from UNOQ_HOST, adb or the address it remembers.
                   The address is found once, at the start, and held for the run.
                   No reboot: the run polls the trial's record until it holds a
                   verdict, then copies the directory as a tar stream. --serial is
                   optional and names the board's host key, as UNOQ_SERIAL does.
                   What that first command writes to stderr is repeated on this
                   script's stderr, once: the script's own line about which
                   remembered address it used (issue #67), and whatever the
                   ssh it runs says of its own, which arrive on one stream.

Words after a bare `--` are options for trial.py, passed as they are after the
ones this script sets (--out, --alarm-s, --observe-s and, over adb,
--reboot-if-usb-lost), which may not be among them. They are checked against
the trial.py beside this script before any board is asked anything; the copy
on the board is the one that runs.

A trial that ends with no verdict is seen on either path (issue #81): each trial
runs as a unit this script names, `eel-trial-NAME.service`, and while the board
answers a request for the record with no verdict in it, `systemctl is-active`
is asked about that unit. A unit that is `inactive` or `failed`, whose record
still holds no verdict when read once more, ends the trial `unit_ended` at
once, and the end of the unit's journal, read through sudo, is its `detail`.

What bounds it (issue #14), on either path: --cycles is required, every trial
has --trial-timeout-s from its start command to its verdict, and the run stops
at the first trial that does not pass or does not finish. It never starts
another trial after that one.

A wake driven from the host (issue #83): with --vol-down-at-s S, the run
sleeps after each trial's start command until S seconds after it was sent,
runs `bughopper.py --serial SERIAL vol-down-pulse --ms MS` beside this file,
and only then waits for the verdict. The RTC alarm stays the backstop. A pulse
that cannot be started within LATE_S of its time is not sent. Three checks of
this script's own are added to a trial whose verdict passed: the pulse was
made (`vol_down_pulsed`), started on time and returned before the backstop
(`vol_down_on_time`), and Linux was suspended no longer than --alarm-s less
--vol-down-margin-s (`woke_before_backstop`); one that fails ends the trial
`wake_fail`. The adapter is asked for its `status` before the first trial,
and a run is refused unless it answers in I/O mode with nothing held (an
adapter not driven since it enumerated holds nothing, issue #95). The
summary names the wake source, `host_timed_vol_down`, and claims no
acceptance criterion: such a wake counts toward AC-003 (D52), but AC-003 also
needs a valid energy window, which this script does not measure, so
`ac_003_claimed` is always false.

The bench host's sleep (issue #100): every time this script keeps is by
time.monotonic(), which on macOS is mach_absolute_time() and, by Apple's
documentation, does not advance while the host sleeps (upstream, not measured
here); on Linux it is CLOCK_MONOTONIC, which does not count a suspend either.
Two things are done about it. On macOS the run holds an idle-sleep assertion,
`caffeinate -i -w PID` on this process, from its first trial to its summary,
and the summary's `sleep_assertion` says whether it was held and, when not,
why; one not held is a warning there, not a refusal. And on either system,
time.monotonic() is compared with the wall clock, which counts sleep, after
the start command, before a host-timed pulse, at every poll, after the copy
and after the settling time. When they part by more than HOST_SLEPT_S since
the trial or the settling time began, the host slept (or its wall clock was
set) and every host-side time of it is void: the trial ends `host_slept` at
once, with the seconds parted in `host_slept_s`, and the run stops, as at any
other failure. A pulse whose time is reached after such a sleep is not sent.
The trial's record is left on the board, not copied. A `caffeinate -i`
assertion does not hold off a sleep the operator asks for or a closed lid.

What it does not do: recover a board that does not come back. It has no power
switch to actuate. Such a run ends `timed_out` with `device_returned` false and
the board is left as it is, so this is a tool for an operator who is present,
not for an unattended run.

The summary says which control path was used, whether the trials were told to
reboot, and whether they shared a boot: the boot ID is read from each trial's
own record, not assumed from the path. The sudo password is read from the
environment variable --password-env names, handed to sudo on the control
process's stdin, and written nowhere. Exit status 0 when every cycle passed,
1 when the run stopped early, 2 with one `error` object when it was refused
(issue #24).
"""
import argparse
import contextlib
import importlib.util
import io
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path, PurePosixPath

ADB = 'adb'
MAX_CYCLES = 1000    # a typing slip must not become a week of reboots
COMMAND_CAP_S = 30   # no single `adb devices` is waited on for longer
REDACTED = '[redacted]'
CHARS_KEPT = 400     # of a command's output, in a record
HERE = Path(__file__).resolve().parent
SSH_SCRIPT = HERE / 'unoq-ssh.sh'
TRIAL_PY = HERE.parent / 'target' / 'trial.py'  # this repository's copy: what the options after `--` are checked against
SSH_NO_ANSWER = 255  # ssh's own exit status when it reached or logged in to nothing; any other is the remote command's
OWNED = ('--out', '--alarm-s', '--observe-s', '--reboot-if-usb-lost')  # trial.py options this script sets itself
UNIT_ENDED = ('inactive', 'failed')  # what `systemctl is-active` prints for a unit not running; nothing else is an end
JOURNAL_LINES = 20   # of an ended unit's journal, asked for; the record keeps the last CHARS_KEPT characters
BUGHOPPER = HERE / 'bughopper.py'
BUGHOPPER_ENV = 'BUGHOPPER_SERIAL'
VOL_DOWN_MS = (50, 500)  # bughopper.py's own bounds for vol-down-pulse --ms, checked here so a run fails at its start
VOL_DOWN_DEFAULT_MS = 200
LATE_S = 1.0         # a pulse not started within this of its time is not sent: a candidate, as is the margin
PULSE_CAP_S = 15     # for one bughopper.py run: its worst case is about 8 transfers of 1 s and the pulse itself
WAKE_SOURCE = 'host_timed_vol_down'
HOST_SLEPT_S = 5.0   # wall clock less monotonic, since a trial or a settling time began, that is a sleep: a candidate
AC_003 = ('a wake by a VOL_DOWN pulse the host timed counts toward AC-003 (D52), which also needs a valid energy window; '
          'this run measures no energy, so it does not meet AC-003 and claims nothing toward it')


class Result:
    """What one command did. `status` is None when it did not finish or could not be run."""

    def __init__(self, status, stdout='', stderr='', timed_out=False):
        self.status, self.stdout, self.stderr, self.timed_out = status, stdout, stderr, timed_out


class Host:
    """Everything the run touches outside its output directory, so tests can stand in a fake."""

    def run(self, argv, stdin=None, timeout=None, env=None, binary=False):
        """`env` is added to this process's environment for the child. `binary` leaves stdout as the bytes received."""
        text = {} if binary else {'universal_newlines': True, 'errors': 'replace'}
        try:
            # With nothing to send, the child gets no stdin at all: `adb shell` and ssh would otherwise read ours.
            p = subprocess.run(argv, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                               env={**os.environ, **env} if env else None, **text)
        except subprocess.TimeoutExpired:
            return Result(None, timed_out=True)
        except OSError as e:
            return Result(None, stderr='%s: %s' % (type(e).__name__, e))
        return Result(p.returncode, p.stdout, p.stderr.decode(errors='replace') if binary else p.stderr)

    awake = None  # the caffeinate process holding the sleep assertion, while it is held

    def now(self):
        return time.monotonic()

    def wall(self):
        """A clock that counts the host's sleep, which now() does not (#100); only its differences are used."""
        return time.time()

    def hold_awake(self):
        """Take an idle-sleep assertion for this process, on macOS. What was done, for the summary."""
        if sys.platform != 'darwin':
            return {'held': False, 'by': None, 'detail': 'not macOS: no sleep assertion is taken'}
        tool = shutil.which('caffeinate')
        if not tool:
            return {'held': False, 'by': None, 'detail': 'caffeinate is not on PATH'}
        argv = [tool, '-i', '-w', str(os.getpid())]  # -w: it ends with this process, however this process ends
        try:
            self.awake = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL)
        except OSError as e:
            return {'held': False, 'by': None, 'detail': '%s: %s' % (type(e).__name__, e)}
        if self.awake.poll() is not None:
            status, self.awake = self.awake.returncode, None
            return {'held': False, 'by': ' '.join(argv), 'detail': 'caffeinate exited at once, status %s' % status}
        return {'held': True, 'by': ' '.join(argv), 'detail': None}

    def release_awake(self):
        if self.awake is not None:
            self.awake.terminate()
            try:
                self.awake.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.awake.kill()
            self.awake = None

    def sleep(self, seconds):
        time.sleep(seconds)

    def stamp(self):
        return time.strftime('%Y-%m-%dT%H%M%SZ', time.gmtime())

    def env(self, name):
        return os.environ.get(name)

    def note(self, text):
        """A line for the operator, on stderr: stdout is the one JSON object and nothing else."""
        print(text, file=sys.stderr, flush=True)


class Refusal(Exception):
    """A run that is not made, or not finished. `why` is what main() prints: `error` names the rule."""

    def __init__(self, error, **why):
        super().__init__(error)
        self.why = {'error': error, **why}


class HostSlept(Exception):
    """The host's monotonic clock and its wall clock parted by more than HOST_SLEPT_S: it slept, or was set (#100)."""

    def __init__(self, phase, parted_s):
        super().__init__(phase)
        self.phase, self.parted_s = phase, round(parted_s, 3)

    def detail(self, since):
        return ('the wall clock moved %.3f s more than time.monotonic() since the %s began, more than %g s: the host '
                'slept or its wall clock was set, and every host-side time of it is void'
                % (self.parted_s, since, HOST_SLEPT_S))


class Watch:
    """time.monotonic() held against the wall clock, from a reset: whether the host slept in between (#100)."""

    def __init__(self, host):
        self.host = host
        self.reset()

    def reset(self):
        self.mono, self.wall = self.host.now(), self.host.wall()

    def parted(self):
        return (self.host.wall() - self.wall) - (self.host.now() - self.mono)

    def check(self, phase):
        parted = self.parted()
        if abs(parted) > HOST_SLEPT_S:
            raise HostSlept(phase, parted)


def said(result, secret=None, last=False):
    """A command's output, for a record: never the password, and never all of a long one. `last` keeps its end."""
    text = ' '.join((result.stderr + ' ' + (result.stdout if isinstance(result.stdout, str) else '')).split())
    if secret:
        text = text.replace(secret, REDACTED)
    return 'exit status %s: %s' % (result.status, text[-CHARS_KEPT:] if last else text[:CHARS_KEPT])


def quoted(*words):
    """One string for the board's shell: `adb shell` and ssh each join separate arguments with spaces."""
    return ' '.join(shlex.quote(w) for w in words)


def record_of(remote):
    """The trial's record on the board, quoted for its shell."""
    return shlex.quote(remote + '/trial.ndjson')


def unit_of(name):
    """The systemd unit a trial runs as, named here so that it can be asked about (issue #81)."""
    return 'eel-trial-%s.service' % name


def bughopper(host, a, *words, timeout=COMMAND_CAP_S):
    """Run bughopper.py beside this file on the adapter named. (the command's Result, its one JSON object or None)."""
    r = host.run([sys.executable, str(BUGHOPPER), '--serial', a.bughopper_serial, *words], timeout=timeout)
    found = objects(r.stdout) if isinstance(r.stdout, str) else []
    return r, (found[-1] if found else None)


def adapter_ready(host, a):
    """Refused unless the adapter answers `status` in I/O mode with no output held: asked once, before any trial.
    An adapter not driven since it enumerated (`bitbang` false, `held` null, issue #95) holds nothing."""
    r, result = bughopper(host, a, 'status')
    undriven = bool(result) and result.get('bitbang') is False and result.get('held') is None
    if r.status != 0 or not result or result.get('ok') is not True or result.get('io_mode') is not True \
            or (result.get('held') != [] and not undriven):
        detail = 'timed out' if r.timed_out else json.dumps(result) if result else said(r)
        raise Refusal('bughopper-unavailable', serial=a.bughopper_serial, detail=detail[:CHARS_KEPT])


def pulse(host, a, started, watch):
    """The host-timed VOL_DOWN pulse of one trial: sleep until its time, then run bughopper.py. Returns its record.

    Lateness is by time.monotonic(), which does not count the host's sleep; a pulse whose time is reached after a
    sleep is not sent however late it seems (#100), and the trial then ends `host_slept`.
    """
    due = started + a.vol_down_at_s
    host.sleep(max(due - host.now(), 0))
    at = host.now()
    w = {'source': WAKE_SOURCE, 'at_s': a.vol_down_at_s, 'ms': a.vol_down_ms, 'late_s': round(at - due, 3),
         'sent_s': None, 'returned_s': None, 'exit_status': None, 'result': None, 'detail': None}
    try:
        watch.check('pulse')
    except HostSlept as e:
        w['detail'] = 'not sent: the host slept between the start command and the pulse (%.3f s parted)' % e.parted_s
        return w
    if at - due > LATE_S:
        w['detail'] = 'not sent: %.3f s after its time, more than %g s' % (at - due, LATE_S)
        return w
    r, result = bughopper(host, a, 'vol-down-pulse', '--ms', str(a.vol_down_ms), timeout=PULSE_CAP_S)
    # A run killed at its limit did not return: it has no return time, and the line's state is not known.
    w.update(sent_s=round(at - started, 3), returned_s=None if r.timed_out else round(host.now() - started, 3),
             exit_status=r.status, result=result)
    if r.timed_out:
        w['detail'] = 'bughopper.py did not return in %d s; whether VOL_DOWN was released is not known' % PULSE_CAP_S
    elif result is None:
        w['detail'] = 'bughopper.py gave no JSON object: ' + said(r)
    elif result.get('ok') is not True:
        why = result.get('failure') or result.get('error')
        w['detail'] = '%s: %s' % (why, result.get('detail')) if result.get('detail') else str(why)
    return w


def wake_checks(a, w, suspended):
    """This script's checks of a host-timed wake, beside the verdict's: the pulse made, on time, and the wake early."""
    backstop = a.alarm_s - a.vol_down_margin_s
    result = w['result'] or {}
    return {'vol_down_pulsed': w['exit_status'] == 0 and result.get('ok') is True,
            'vol_down_on_time': w['sent_s'] is not None and w['returned_s'] is not None and w['returned_s'] < backstop,
            'woke_before_backstop': isinstance(suspended, (int, float)) and not isinstance(suspended, bool)
            and suspended <= backstop}


def unit_ended(control, password, unit, remote, deadline):
    """None while the trial's unit may still be running or cannot be asked; once it has ended with no verdict, why.

    Asked by either path after a request for the record was answered with no verdict in it. Only an answer of
    `inactive` or `failed` is an end: no answer, an error or any other state is a unit that may still be running.
    The record is then read once more, by a request that succeeds with nothing when there is no record, so that a
    verdict written between the first request and the question is taken for a verdict and not for an end, and a
    request that fails is not taken for an empty record. What the unit said is the end of its journal, read through
    sudo with the password on stdin; it is part of the reason and does not decide it.
    """
    host = control.host
    left = deadline - host.now()
    if left <= 0:
        return None
    r = control.shell(quoted('systemctl', 'is-active', unit), timeout=min(left, COMMAND_CAP_S))
    state = r.stdout.strip() if isinstance(r.stdout, str) else ''
    if state not in UNIT_ENDED:
        return None
    left = deadline - host.now()
    if left <= 0:
        return None
    path = record_of(remote)
    r = control.shell('test ! -e %s || cat %s' % (path, path), timeout=min(left, COMMAND_CAP_S))
    if r.status != 0 or verdict_in(r.stdout) is not None:
        return None
    left = deadline - host.now()
    journal = 'not read: no time left'
    if left > 0:
        journal = said(control.shell(quoted('sudo', '-S', '-p', '', 'journalctl', '--unit', unit, '--output', 'cat',
                                            '--no-pager', '--lines', str(JOURNAL_LINES)),
                                     stdin=password + '\n', timeout=min(left, COMMAND_CAP_S)), password, last=True)
    return 'unit %s is %s and its record holds no verdict; its journal: %s' % (unit, state, journal)


def listed(stdout, serial):
    """Whether `adb devices` output lists the serial as `device`. `offline` and `unauthorized` cannot be driven."""
    return any(line.split() == [serial, 'device'] for line in stdout.splitlines())


def present(host, serial, timeout):
    """True when `adb devices` lists the serial as `device`, False when it does not, None when adb gave no answer."""
    r = host.run([ADB, 'devices'], timeout=timeout)
    return listed(r.stdout, serial) if r.status == 0 else None


def polls(host, deadline, poll_s, watch, phase):
    """The time left, before each poll, until the deadline; the interval is slept between one poll and the next.

    Bounded twice, by the clock and by a count of polls, so a clock that stands still cannot make it run for ever.
    Before each poll the watch is asked whether the host slept, which raises HostSlept for `phase` (#100).
    """
    for _ in range(int(math.ceil(max(deadline - host.now(), 0) / poll_s)) + 1):
        watch.check(phase)
        left = deadline - host.now()
        if left <= 0:
            return
        yield left
        host.sleep(max(min(poll_s, deadline - host.now()), 0))


def wait(host, serial, deadline, poll_s, watch):
    """Poll until adb lists the board; the clock reading when it did, or None at the deadline.

    Bounded as polls() is, and watched as it is. An `adb devices` that fails is not the board being there.
    """
    for left in polls(host, deadline, poll_s, watch, 'wait_return'):
        if present(host, serial, min(left, COMMAND_CAP_S)):
            return host.now()
    return None


def objects(text):
    """The lines of a record that are JSON objects; the rest are dropped."""
    found = []
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict):
            found.append(r)
    return found


def read(path):
    try:
        return Path(path).read_text(errors='replace')
    except OSError:
        return ''


def verdict_in(text):
    """The last `verdict` record in trial.py's record, or None. The record ends with a `reboot` record when it rebooted."""
    return next((r for r in reversed(objects(text)) if r.get('type') == 'verdict'), None)


def verdict_of(path):
    return verdict_in(read(path))


def over_and_staying(text):
    """Whether a record says its trial is over and its board is not about to leave: a verdict, and no `reboot` record."""
    types = [r.get('type') for r in objects(text)]
    return 'verdict' in types and 'reboot' not in types


def boot_of(path):
    """The boot the trial ran on: the boot ID in suspend.py's before-record, or None when the record names none."""
    boot = next((r.get('boot_id') for r in objects(read(path)) if r.get('phase') == 'before'), None)
    return boot if isinstance(boot, str) and boot else None


def unpack(data, name, local):
    """Write the tar of one trial directory, `name`, as `local`. ValueError, with nothing more written, on anything else.

    Only plain files and directories inside `name` are taken: the archive comes from the board, and a link or a
    path that leaves the directory is not a trial record.
    """
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for m in tar:
                parts = PurePosixPath(m.name).parts
                if parts[:1] != (name,) or '..' in parts or not (m.isdir() or m.isfile()):
                    raise ValueError('unexpected member in the archive: %r' % m.name)
                target = local.joinpath(*parts[1:])
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(tar.extractfile(m).read())
    except tarfile.TarError as e:
        raise ValueError('not a tar archive: %s' % e)
    if not local.is_dir():
        raise ValueError('no directory %r in the archive' % name)


class Adb:
    """The board on USB, named by its adb serial. A suspend loses the port (#27); the trial's reboot brings it back."""

    name, reboots, address = 'adb', True, None

    def __init__(self, host, a):
        self.host, self.serial, self.watch = host, a.serial, Watch(host)

    def probe(self, password):
        r = self.host.run([ADB, 'devices'], timeout=COMMAND_CAP_S)
        if r.status != 0:
            raise Refusal('adb-unavailable', detail='timed out' if r.timed_out else said(r, password))
        if not listed(r.stdout, self.serial):
            raise Refusal('device-not-found', serial=self.serial)

    def shell(self, command, stdin=None, timeout=None):
        return self.host.run([ADB, '-s', self.serial, 'shell', command], stdin=stdin, timeout=timeout)

    def left_or_over(self, a, password, deadline, remote, unit):
        """Poll until the board leaves adb, or its trial is over. (how, what); (None, None) at the deadline.

        `how` is 'left', with the time, for a board that left. It is 'over', with the time, for one still listed whose
        record, asked for through `adb shell` as the SSH path asks for it, holds a verdict and no `reboot` record: a
        trial that stops before the suspend never loses the port (#79). It is 'ended', with unit_ended()'s reason,
        for one whose unit has ended and left no verdict (#81). A request that does not return, or holds no verdict
        from a unit still running, is a trial still running, and one that says it is rebooting is a board about to
        leave; neither ends the wait.
        """
        record = 'cat ' + record_of(remote)
        for left in polls(self.host, deadline, a.poll_s, self.watch, 'wait_drop'):
            listed_now = present(self.host, self.serial, min(left, COMMAND_CAP_S))
            if listed_now is False:
                return 'left', self.host.now()
            left = deadline - self.host.now()
            if listed_now and left > 0:  # not when adb gave no answer: there is then nobody to ask
                r = self.shell(record, timeout=min(left, COMMAND_CAP_S))
                if r.status == 0 and over_and_staying(r.stdout):
                    return 'over', self.host.now()
                # No record, or one with no verdict: whether the unit is still there to write one. A verdict followed
                # by `reboot` is a board about to leave, whose unit ends with the reboot; it is not asked about.
                if r.status is not None and not (r.status == 0 and verdict_in(r.stdout) is not None):
                    ended = unit_ended(self, password, unit, remote, deadline)
                    if ended:
                        return 'ended', ended
        return None, None

    def collect(self, a, rec, password, started, deadline, remote, local):
        """Wait for the board to leave adb and to return, then pull. None, or the (outcome, phase, detail) it ended on.

        A board whose trial ended without it leaving is pulled as soon as that is seen, with no return to wait for.
        """
        how, when = self.left_or_over(a, password, deadline, remote, rec['unit'])
        if how is None:
            return 'timed_out', 'wait_drop', None
        if how == 'ended':
            return 'unit_ended', 'wait_drop', when
        if how == 'left':
            rec['time_to_drop_s'] = round(when - started, 3)
            back = wait(self.host, self.serial, deadline, a.poll_s, self.watch)
            rec['device_returned'] = back is not None
            if back is None:
                return 'timed_out', 'wait_return', None
            rec['time_to_return_s'] = round(back - started, 3)
        else:
            rec['time_to_verdict_s'] = round(when - started, 3)  # the board never left: no drop and no return to time

        left = deadline - self.host.now()
        if left <= 0:
            return 'timed_out', 'pull', None
        r = self.host.run([ADB, '-s', self.serial, 'pull', remote, str(local)], timeout=left)
        if r.timed_out:
            return 'timed_out', 'pull', None
        if r.status != 0:
            return 'pull_failed', 'pull', said(r, password)
        return None


class Ssh:
    """The board over SSH, through unoq-ssh.sh. No reboot: the link answers again after a resume (issues #27, #61)."""

    name, reboots = 'ssh', False

    def __init__(self, host, a):
        self.host, self.script, self.address, self.watch = host, a.ssh_script, None, Watch(host)
        self.env = {'UNOQ_SERIAL': a.serial} if a.serial else {}  # the script's name for the board's key and address

    def probe(self, password):
        """One command through the script, which finds the board; the address it was reached at is then held."""
        r = self.shell('echo "$SSH_CONNECTION"', timeout=COMMAND_CAP_S)
        if r.status != 0:
            raise Refusal('ssh-unavailable', detail='timed out' if r.timed_out else said(r, password))
        if r.stderr.strip():  # which remembered address the script chose (#67), and anything its ssh said: one stream
            self.host.note(r.stderr.strip().replace(password, REDACTED)[:CHARS_KEPT])
        words = r.stdout.split()  # client address and port, then the board's: what sshd says it was reached at
        address = self.host.env('UNOQ_HOST') or (words[2] if len(words) == 4 else None)
        if not address:
            raise Refusal('ssh-address-unknown', detail='UNOQ_HOST is not set and the board did not say where it was '
                                                        'reached: ' + said(r, password))
        self.address = self.env['UNOQ_HOST'] = address  # a lookup that changed its answer mid-run would be another board

    def shell(self, command, stdin=None, timeout=None, binary=False):
        """One string for the board's shell, as ssh joins its arguments with spaces too."""
        return self.host.run([str(self.script), command], stdin=stdin, timeout=timeout, env=dict(self.env),
                             binary=binary)

    def collect(self, a, rec, password, started, deadline, remote, local):
        """Poll the record until it holds a verdict, then copy the directory. None, or what it ended on.

        An ssh that reaches nothing is the board asleep or gone, and one that is answered without a verdict is a
        trial still running, unless its unit has ended (#81): only that ends the wait early. Bounded twice, and watched,
        as wait() is.
        """
        host, seen, answered, ended = self.host, None, None, None
        record = 'cat ' + record_of(remote)
        for _ in range(int(math.ceil(max(deadline - host.now(), 0) / a.poll_s)) + 1):
            self.watch.check('wait_verdict')
            left = deadline - host.now()
            if left <= 0:
                break
            r = self.shell(record, timeout=min(left, COMMAND_CAP_S))
            answered = r.status is not None and r.status != SSH_NO_ANSWER
            if r.status == 0 and verdict_in(r.stdout) is not None:
                seen = host.now()
                break
            if answered:  # no record, or one with no verdict: whether the unit is still there to write one
                ended = unit_ended(self, password, rec['unit'], remote, deadline)
                if ended:
                    break
            host.sleep(max(min(a.poll_s, deadline - host.now()), 0))
        rec['device_returned'] = answered  # whether the last poll was answered; None when there was no time for one
        if ended:
            return 'unit_ended', 'wait_verdict', ended
        if seen is None:
            return 'timed_out', 'wait_verdict', None
        rec['time_to_verdict_s'] = round(seen - started, 3)

        left = deadline - host.now()
        if left <= 0:
            return 'timed_out', 'pull', None
        parent, _, name = remote.rpartition('/')
        r = self.shell(quoted('tar', '-C', parent or '/', '-cf', '-', name), timeout=left, binary=True)
        if r.timed_out:
            return 'timed_out', 'pull', None
        if r.status != 0:
            return 'pull_failed', 'pull', said(r, password)
        try:
            unpack(r.stdout, name, local)
        except (ValueError, OSError) as e:
            return 'pull_failed', 'pull', '%s: %s' % (type(e).__name__, e)
        return None


CONTROLS = {'adb': Adb, 'ssh': Ssh}


def start_command(a, control, remote, unit):
    """One string for the board's shell: `adb shell` joins its arguments with spaces, which would lose the empty prompt.

    systemd-run returns at once and leaves the trial running outside the session that started it, which a suspend
    may end on either path. The unit is named here, so that whether it has ended can be asked (#81). Only a path
    that loses the board at a suspend asks the trial to reboot.
    """
    words = ['sudo', '-S', '-p', '', 'systemd-run', '--unit', unit, '--collect', 'python3', a.trial_py, a.mode,
             '--out', remote, '--alarm-s', str(a.alarm_s), '--observe-s', str(a.observe_s)]
    words += (['--reboot-if-usb-lost'] if control.reboots else []) + a.trial_options
    return quoted(*words)


def trial(host, a, control, password, index, out):
    """One cycle, from its start command to its verdict. Returns its record."""
    name = '%s-%s-rtc%d-cycle%03d' % (host.stamp(), a.mode, a.alarm_s, index)
    remote = a.remote_dir.rstrip('/') + '/' + name
    rec = {'type': 'trial', 'cycle': index, 'name': name, 'unit': unit_of(name), 'outcome': None, 'phase': None,
           'detail': None, 'failed_checks': None, 'estimated_suspended_s': None, 'time_to_drop_s': None, 'time_to_return_s': None,
           'time_to_verdict_s': None, 'device_returned': None, 'boot_id': None, 'dir': None, 'wake': None,
           'wake_checks': None, 'host_slept_s': None}

    def end(outcome, phase=None, detail=None):
        rec.update(outcome=outcome, phase=phase, detail=detail)
        return rec

    watch = control.watch
    watch.reset()
    started = host.now()
    deadline = started + a.trial_timeout_s
    local = out / name
    try:
        r = control.shell(start_command(a, control, remote, rec['unit']), stdin=password + '\n',
                          timeout=a.trial_timeout_s)
        watch.check('start')
        if r.timed_out:
            return end('timed_out', 'start')
        if r.status != 0:
            return end('start_failed', 'start', said(r, password))

        if a.vol_down_at_s is not None:  # before the wait: the run sleeps until the pulse's time, then waits as before
            rec['wake'] = pulse(host, a, started, watch)
            watch.check('pulse')

        failure = control.collect(a, rec, password, started, deadline, remote, local)
        watch.check('pull')  # a sleep after the last poll voids the times taken at it
    except HostSlept as e:  # a time taken before the sleep was seen is not one to keep
        rec.update(host_slept_s=e.parted_s, time_to_drop_s=None, time_to_return_s=None, time_to_verdict_s=None)
        failure = 'host_slept', e.phase, e.detail('trial')
    if local.is_dir():
        rec['dir'] = name  # whatever arrived is kept, whether or not the copy finished
    if failure:
        return end(*failure)

    rec['boot_id'] = boot_of(local / 'suspend.json')
    verdict = verdict_of(local / 'trial.ndjson')
    if verdict is None:
        return end('no_verdict', 'verdict', 'no verdict record in %s/trial.ndjson' % name)
    suspended = verdict.get('estimated_suspended_s')
    rec['estimated_suspended_s'] = suspended if isinstance(suspended, (int, float)) else None
    if verdict.get('pass') is not True:
        checks = verdict.get('checks')
        rec['failed_checks'] = sorted(k for k, ok in checks.items() if ok is not True) if isinstance(checks, dict) else None
        # The wrapper's own error, or why the trial stopped before the suspend; trial.py sets one of them at most.
        why = (verdict.get(k) for k in ('error', 'stopped_before_suspend'))
        return end('verdict_fail', 'verdict', next((w for w in why if isinstance(w, str)), None))
    if rec['wake'] is not None:
        rec['wake_checks'] = checks = wake_checks(a, rec['wake'], rec['estimated_suspended_s'])
        failed = sorted(k for k, ok in checks.items() if not ok)
        if failed:
            rec['failed_checks'] = failed
            return end('wake_fail', 'wake', rec['wake']['detail'])
    return end('pass')


def run(a, host):
    password = host.env(a.password_env)
    if not password:
        # The option's value is not echoed: a password typed there by mistake must not reach a record either.
        raise Refusal('password-env-unset', option='--password-env')
    out = Path(a.out)
    try:
        out.mkdir(parents=True, exist_ok=False)  # before adb or ssh is asked anything: a refused run reaches for no board
    except FileExistsError:
        raise Refusal('out-exists', out=str(out))
    except OSError as e:
        raise Refusal('out-unwritable', out=str(out), detail='%s: %s' % (type(e).__name__, e))
    control = CONTROLS[a.control](host, a)
    try:
        control.probe(password)
        if a.vol_down_at_s is not None:
            adapter_ready(host, a)
    except Refusal:
        out.rmdir()  # ours and empty; a run that made no trial leaves nothing behind
        raise

    trials, stopped, index, slept = [], 'completed', 0, None
    assertion = host.hold_awake()  # a warning in the summary when not held; the watch is the check either way (#100)
    try:
        for index in range(1, a.cycles + 1):
            rec = trial(host, a, control, password, index, out)
            with open(out / 'cycles.ndjson', 'a') as f:
                f.write(json.dumps(rec) + '\n')
            trials.append(rec)
            if rec['outcome'] != 'pass':
                stopped = rec['outcome']
                if stopped == 'host_slept':
                    slept = {'cycle': index, 'phase': rec['phase'], 'parted_s': rec['host_slept_s'],
                             'detail': rec['detail']}
                break
            if index < a.cycles:
                control.watch.reset()
                host.sleep(a.settle_s)  # the board is back and its record is in; let it settle before the next
                try:
                    control.watch.check('settle')
                except HostSlept as e:  # the board waited for an unknown time: the run is not carried on
                    stopped, slept = 'host_slept', {'cycle': index, 'phase': e.phase, 'parted_s': e.parted_s,
                                                    'detail': e.detail('settling time after this cycle')}
                    break
    except KeyboardInterrupt:
        stopped = 'interrupted'
    finally:
        host.release_awake()

    passed = sum(1 for t in trials if t['outcome'] == 'pass')
    failure = next((t for t in trials if t['outcome'] != 'pass'), None)
    boots = list(dict.fromkeys(t['boot_id'] for t in trials if t['boot_id']))
    summary = {
        'type': 'summary', 'serial': a.serial, 'mode': a.mode, 'out': str(out),
        'control': control.name, 'host': control.address, 'reboot_between_trials': control.reboots,
        'trial_options': a.trial_options,
        # Whether an idle-sleep assertion was held for the run, and where the host was seen to have slept (#100).
        'sleep_assertion': assertion, 'host_slept': slept,
        # None: this script drives no wake. Never a claim toward an acceptance criterion: it measures no energy (D52).
        'wake': None if a.vol_down_at_s is None else {
            'source': WAKE_SOURCE, 'at_s': a.vol_down_at_s, 'ms': a.vol_down_ms, 'adapter_serial': a.bughopper_serial,
            'backstop_s': a.alarm_s - a.vol_down_margin_s, 'late_limit_s': LATE_S, 'ac_003_claimed': False,
            'ac_003': AC_003},
        # True: every trial's record names the one boot. False: two records name different boots. None: not known.
        'same_boot': False if len(boots) > 1 else True if trials and all(t['boot_id'] for t in trials) else None,
        'boot_ids': boots,
        'cycles_requested': a.cycles, 'cycles_attempted': index, 'cycles_passed': passed,
        'pass': stopped == 'completed' and passed == a.cycles,
        'stopped': stopped, 'timed_out': stopped == 'timed_out',
        'first_failure': failure and {k: failure[k] for k in ('cycle', 'name', 'outcome', 'phase', 'detail',
                                                             'failed_checks', 'device_returned')},
        'trials': [{k: t[k] for k in ('cycle', 'name', 'outcome', 'estimated_suspended_s', 'time_to_drop_s',
                                      'time_to_return_s', 'time_to_verdict_s', 'boot_id', 'wake_checks',
                                      'host_slept_s')}
                   for t in trials],
    }
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def trial_py_refuses(a):
    """What this repository's trial.py says against the options after `--`, or None when it takes them.

    Its own parser is asked, with the mode, alarm and observation this run will give it, so that an option it would
    refuse costs a line on stderr here and not a trial that never writes a verdict on the board.
    """
    try:
        spec = importlib.util.spec_from_file_location('eel_trial_py_for_cycle', str(TRIAL_PY))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as e:
        return 'they cannot be checked against %s: %s: %s' % (TRIAL_PY, type(e).__name__, e)
    heard, argv = io.StringIO(), [a.mode, '--out', 'unused', '--alarm-s', str(a.alarm_s), '--observe-s',
                                  str(a.observe_s), *a.trial_options]
    try:
        with contextlib.redirect_stderr(heard), contextlib.redirect_stdout(io.StringIO()):
            module.parse(argv)
    except SystemExit:  # argparse's refusal, and its --help, which is not an option of a trial
        lines = heard.getvalue().strip().splitlines()
        return lines[-1].partition('error: ')[2] or lines[-1] if lines else 'it would print its help and run no trial'
    return None


def parse(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    trial_options = []
    if '--' in argv:  # split here and not by argparse, whose reading of `--` differs between Python versions
        at = argv.index('--')
        argv, trial_options = argv[:at], argv[at + 1:]
    # No abbreviations: `--password SECRET` would otherwise be read as --password-env and put a password in argv's place.
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False,
                                epilog='Words after a bare `--` are options for trial.py, passed as they are.')

    def seconds(text):
        value = float(text)
        if not math.isfinite(value) or value < 0:
            raise argparse.ArgumentTypeError('not a finite, non-negative number of seconds: %r' % text)
        return value

    p.add_argument('mode', choices=['deep', 's2idle'])
    p.add_argument('--control', choices=sorted(CONTROLS), default='adb',
                   help='adb: wait for the reboot that restores USB. ssh: through --ssh-script, no reboot (default adb)')
    p.add_argument('--serial', help='the board, as `adb devices` lists it; not a device path. Required with adb; '
                                    'with ssh it is optional and is passed to the script as UNOQ_SERIAL')
    p.add_argument('--ssh-script', default=str(SSH_SCRIPT),
                   help='run as SCRIPT COMMAND to run one command on the board (default: unoq-ssh.sh beside this file)')
    p.add_argument('--cycles', required=True, type=int, help='how many trials at most, 1 to %d' % MAX_CYCLES)
    p.add_argument('--out', required=True, help='new directory for this run; must not exist')
    p.add_argument('--trial-py', required=True, help="trial.py's path on the board")
    p.add_argument('--password-env', required=True,
                   help='NAME of the environment variable holding the sudo password; never the password')
    p.add_argument('--remote-dir', default='/home/arduino/eel-trials',
                   help='directory on the board that holds each trial directory (default %(default)s)')
    p.add_argument('--trial-timeout-s', type=seconds, default=300,
                   help='from a trial\'s start command to its verdict; the run stops when it passes (default 300)')
    p.add_argument('--settle-s', type=seconds, default=10,
                   help='wait after a trial\'s record is in, the board being back, before the next starts (default 10)')
    p.add_argument('--poll-s', type=seconds, default=2, help='interval between polls of the control path (default 2)')
    p.add_argument('--alarm-s', type=int, default=20, help="trial.py's RTC alarm (default 20)")
    p.add_argument('--observe-s', type=int, default=30, help="trial.py's observation after the resume (default 30)")
    p.add_argument('--vol-down-at-s', type=seconds,
                   help='pulse VOL_DOWN through the BugHopper this long after each trial\'s start command; the RTC '
                        'alarm is the backstop (default: no pulse)')
    p.add_argument('--vol-down-ms', type=int,
                   help='the pulse\'s length, %d to %d (default %d)' % (VOL_DOWN_MS + (VOL_DOWN_DEFAULT_MS,)))
    p.add_argument('--vol-down-margin-s', type=seconds,
                   help='a wake counts as before the RTC alarm when the suspend lasted this much less (default 5)')
    p.add_argument('--bughopper-serial', default=os.environ.get(BUGHOPPER_ENV),
                   help='the BugHopper\'s USB serial number, never a device path (default: $%s)' % BUGHOPPER_ENV)
    a = p.parse_args(argv)
    a.trial_options = trial_options
    if not 1 <= a.cycles <= MAX_CYCLES:
        p.error('--cycles must be 1 to %d' % MAX_CYCLES)
    if a.serial is None and a.control == 'adb':
        p.error('--control adb needs --serial')
    if a.serial is not None and (not a.serial or '/' in a.serial or a.serial != ''.join(a.serial.split())):
        p.error('--serial is the adb serial, not a device path')
    if a.alarm_s < 5 or a.observe_s < 0:
        p.error('--alarm-s below 5 can fire before the suspend is entered, and --observe-s cannot be negative')
    if a.trial_timeout_s <= a.alarm_s + a.observe_s:
        p.error('--trial-timeout-s must exceed --alarm-s plus --observe-s, or no trial can finish inside it')
    if a.poll_s < 0.1:
        p.error('--poll-s below 0.1')
    if a.vol_down_at_s is None:
        if a.vol_down_ms is not None or a.vol_down_margin_s is not None:
            p.error('--vol-down-ms and --vol-down-margin-s need --vol-down-at-s')
    else:
        a.vol_down_ms = VOL_DOWN_DEFAULT_MS if a.vol_down_ms is None else a.vol_down_ms
        a.vol_down_margin_s = 5.0 if a.vol_down_margin_s is None else a.vol_down_margin_s
        serial = a.bughopper_serial
        if not serial or '/' in serial or serial != ''.join(serial.split()):
            p.error('--vol-down-at-s needs --bughopper-serial (or $%s), the adapter\'s USB serial number, not a '
                    'device path' % BUGHOPPER_ENV)
        if not VOL_DOWN_MS[0] <= a.vol_down_ms <= VOL_DOWN_MS[1]:
            p.error('--vol-down-ms must be %d to %d, as bughopper.py takes it' % VOL_DOWN_MS)
        if not 0 < a.vol_down_margin_s < a.alarm_s:
            p.error('--vol-down-margin-s must be above 0 and below --alarm-s')
        if not 0 < a.vol_down_at_s or a.vol_down_at_s + LATE_S >= a.alarm_s - a.vol_down_margin_s:
            p.error('--vol-down-at-s, and %g s more for a late start, must fall before --alarm-s less '
                    '--vol-down-margin-s, or a wake cannot be told from the backstop' % LATE_S)
    for word in trial_options:
        flag = word.split('=', 1)[0]  # trial.py takes abbreviations, so any prefix of an option set here is one too
        if len(flag) > 2 and any(owned.startswith(flag) for owned in OWNED):
            p.error('after `--`: %s is an option this script sets itself (%s)' % (word, ', '.join(OWNED)))
    if trial_options:
        refused = trial_py_refuses(a)
        if refused:
            p.error('after `--`, trial.py refuses the options: ' + refused)
    return a


def main(argv=None, host=None):
    a = parse(argv)
    host = host or Host()
    try:
        summary = run(a, host)
    except Refusal as r:
        print(json.dumps(r.why), flush=True)
        return 2
    except Exception as e:  # a defect here is still one JSON object; cycles.ndjson keeps the trials already made
        detail = '%s: %s' % (type(e).__name__, e)
        print(json.dumps({'error': 'internal-error', 'detail': detail.replace(host.env(a.password_env) or REDACTED,
                                                                              REDACTED)}), flush=True)
        return 2
    print(json.dumps(summary), flush=True)
    return 0 if summary['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
