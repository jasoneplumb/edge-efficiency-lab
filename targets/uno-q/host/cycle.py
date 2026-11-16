#!/usr/bin/env python3
"""A bounded run of suspend trials on one UNO Q, driven from the host over adb, ending in one JSON summary.

    UNOQ_SUDO=... python3 cycle.py s2idle --serial 2707241677 --cycles 5 \\
        --trial-py /home/arduino/eel/trial.py --password-env UNOQ_SUDO --out runs/NAME

Each cycle starts target/trial.py on the board as its docstring says, waits for
the board to leave adb and to come back (the trial reboots it, issue #27),
pulls the trial's directory into a new directory under --out and reads its
verdict. One JSON line per trial is appended to OUT/cycles.ndjson as it
happens; the summary is the one line on stdout and OUT/summary.json.

What bounds it (issue #14): --cycles is required, every trial has
--trial-timeout-s from its start command to its verdict, and the run stops at
the first trial that does not pass or does not finish. It never starts another
trial after that one.

What it does not do: recover a board that does not come back. It has no power
switch to actuate. Such a run ends `timed_out` with `device_returned` false and
the board is left as it is, so this is a tool for an operator who is present,
not for an unattended run.

The board is named by its adb serial. The sudo password is read from the
environment variable --password-env names, handed to sudo on the adb process's
stdin, and written nowhere. Exit status 0 when every cycle passed, 1 when the
run stopped early, 2 with one `error` object when it was refused (issue #24).
"""
import argparse
import json
import math
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ADB = 'adb'
MAX_CYCLES = 1000    # a typing slip must not become a week of reboots
COMMAND_CAP_S = 30   # no single `adb devices` is waited on for longer
REDACTED = '[redacted]'
CHARS_KEPT = 400     # of a command's output, in a record


class Result:
    """What one command did. `status` is None when it did not finish or could not be run."""

    def __init__(self, status, stdout='', stderr='', timed_out=False):
        self.status, self.stdout, self.stderr, self.timed_out = status, stdout, stderr, timed_out


class Host:
    """Everything the run touches outside its output directory, so tests can stand in a fake."""

    def run(self, argv, stdin=None, timeout=None):
        try:
            # With nothing to send, the child gets no stdin at all: `adb shell` would otherwise read ours.
            p = subprocess.run(argv, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                               universal_newlines=True, errors='replace')
        except subprocess.TimeoutExpired:
            return Result(None, timed_out=True)
        except OSError as e:
            return Result(None, stderr='%s: %s' % (type(e).__name__, e))
        return Result(p.returncode, p.stdout, p.stderr)

    def now(self):
        return time.monotonic()

    def sleep(self, seconds):
        time.sleep(seconds)

    def stamp(self):
        return time.strftime('%Y-%m-%dT%H%M%SZ', time.gmtime())

    def env(self, name):
        return os.environ.get(name)


class Refusal(Exception):
    """A run that is not made, or not finished. `why` is what main() prints: `error` names the rule."""

    def __init__(self, error, **why):
        super().__init__(error)
        self.why = {'error': error, **why}


def said(result, secret=None):
    """A command's output, for a record: never the password, and never all of a long one."""
    text = ' '.join((result.stderr + ' ' + result.stdout).split())
    if secret:
        text = text.replace(secret, REDACTED)
    return 'exit status %s: %s' % (result.status, text[:CHARS_KEPT])


def listed(stdout, serial):
    """Whether `adb devices` output lists the serial as `device`. `offline` and `unauthorized` cannot be driven."""
    return any(line.split() == [serial, 'device'] for line in stdout.splitlines())


def present(host, serial, timeout):
    """True when `adb devices` lists the serial as `device`, False when it does not, None when adb gave no answer."""
    r = host.run([ADB, 'devices'], timeout=timeout)
    return listed(r.stdout, serial) if r.status == 0 else None


def wait(host, serial, want, deadline, poll_s):
    """Poll until the board's presence is `want`; the clock reading when it was, or None at the deadline.

    Bounded twice, by the clock and by a count of polls, so a clock that stands still cannot make it run for ever.
    An `adb devices` that fails is neither answer.
    """
    for _ in range(int(math.ceil(max(deadline - host.now(), 0) / poll_s)) + 1):
        left = deadline - host.now()
        if left <= 0:
            return None
        if present(host, serial, min(left, COMMAND_CAP_S)) is want:
            return host.now()
        host.sleep(max(min(poll_s, deadline - host.now()), 0))
    return None


def verdict_of(path):
    """The last `verdict` record trial.py wrote, or None. The file ends with a `reboot` record when it rebooted."""
    found = None
    try:
        lines = Path(path).read_text(errors='replace').splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict) and r.get('type') == 'verdict':
            found = r
    return found


def start_command(a, remote):
    """One string for the board's shell: `adb shell` joins its arguments with spaces, which would lose the empty prompt."""
    words = ['sudo', '-S', '-p', '', 'systemd-run', '--collect', 'python3', a.trial_py, a.mode, '--out', remote,
             '--alarm-s', str(a.alarm_s), '--observe-s', str(a.observe_s), '--reboot-if-usb-lost']
    return ' '.join(shlex.quote(w) for w in words)


def trial(host, a, password, index, out):
    """One cycle, from its start command to its verdict. Returns its record."""
    name = '%s-%s-rtc%d-cycle%03d' % (host.stamp(), a.mode, a.alarm_s, index)
    remote = a.remote_dir.rstrip('/') + '/' + name
    rec = {'type': 'trial', 'cycle': index, 'name': name, 'outcome': None, 'phase': None, 'detail': None,
           'failed_checks': None, 'estimated_suspended_s': None, 'time_to_drop_s': None, 'time_to_return_s': None,
           'device_returned': None, 'dir': None}

    def end(outcome, phase=None, detail=None):
        rec.update(outcome=outcome, phase=phase, detail=detail)
        return rec

    started = host.now()
    deadline = started + a.trial_timeout_s
    r = host.run([ADB, '-s', a.serial, 'shell', start_command(a, remote)], stdin=password + '\n',
                 timeout=a.trial_timeout_s)
    if r.timed_out:
        return end('timed_out', 'start')
    if r.status != 0:
        return end('start_failed', 'start', said(r, password))

    dropped = wait(host, a.serial, False, deadline, a.poll_s)
    if dropped is None:
        return end('timed_out', 'wait_drop')
    rec['time_to_drop_s'] = round(dropped - started, 3)

    back = wait(host, a.serial, True, deadline, a.poll_s)
    rec['device_returned'] = back is not None
    if back is None:
        return end('timed_out', 'wait_return')
    rec['time_to_return_s'] = round(back - started, 3)

    left = deadline - host.now()
    if left <= 0:
        return end('timed_out', 'pull')
    local = out / name
    r = host.run([ADB, '-s', a.serial, 'pull', remote, str(local)], timeout=left)
    if local.is_dir():
        rec['dir'] = name  # whatever arrived is kept, whether or not the pull finished
    if r.timed_out:
        return end('timed_out', 'pull')
    if r.status != 0:
        return end('pull_failed', 'pull', said(r, password))

    verdict = verdict_of(local / 'trial.ndjson')
    if verdict is None:
        return end('no_verdict', 'verdict', 'no verdict record in %s/trial.ndjson' % name)
    suspended = verdict.get('estimated_suspended_s')
    rec['estimated_suspended_s'] = suspended if isinstance(suspended, (int, float)) else None
    if verdict.get('pass') is not True:
        checks = verdict.get('checks')
        rec['failed_checks'] = sorted(k for k, ok in checks.items() if ok is not True) if isinstance(checks, dict) else None
        return end('verdict_fail', 'verdict', verdict.get('error') if isinstance(verdict.get('error'), str) else None)
    return end('pass')


def run(a, host):
    password = host.env(a.password_env)
    if not password:
        # The option's value is not echoed: a password typed there by mistake must not reach a record either.
        raise Refusal('password-env-unset', option='--password-env')
    out = Path(a.out)
    try:
        out.mkdir(parents=True, exist_ok=False)  # before adb is asked anything: a refused run reaches for no board
    except FileExistsError:
        raise Refusal('out-exists', out=str(out))
    except OSError as e:
        raise Refusal('out-unwritable', out=str(out), detail='%s: %s' % (type(e).__name__, e))
    probe = host.run([ADB, 'devices'], timeout=COMMAND_CAP_S)
    if probe.status != 0 or not listed(probe.stdout, a.serial):
        out.rmdir()  # ours and empty; a run that made no trial leaves nothing behind
        if probe.status != 0:
            raise Refusal('adb-unavailable', detail='timed out' if probe.timed_out else said(probe, password))
        raise Refusal('device-not-found', serial=a.serial)

    trials, stopped, index = [], 'completed', 0
    try:
        for index in range(1, a.cycles + 1):
            rec = trial(host, a, password, index, out)
            with open(out / 'cycles.ndjson', 'a') as f:
                f.write(json.dumps(rec) + '\n')
            trials.append(rec)
            if rec['outcome'] != 'pass':
                stopped = rec['outcome']
                break
            if index < a.cycles:
                host.sleep(a.settle_s)  # the board is back and its record is in; let it settle before the next
    except KeyboardInterrupt:
        stopped = 'interrupted'

    passed = sum(1 for t in trials if t['outcome'] == 'pass')
    failure = next((t for t in trials if t['outcome'] != 'pass'), None)
    summary = {
        'type': 'summary', 'serial': a.serial, 'mode': a.mode, 'out': str(out),
        'cycles_requested': a.cycles, 'cycles_attempted': index, 'cycles_passed': passed,
        'pass': stopped == 'completed' and passed == a.cycles,
        'stopped': stopped, 'timed_out': stopped == 'timed_out',
        'first_failure': failure and {k: failure[k] for k in ('cycle', 'name', 'outcome', 'phase', 'detail',
                                                             'failed_checks', 'device_returned')},
        'trials': [{k: t[k] for k in ('cycle', 'name', 'outcome', 'estimated_suspended_s', 'time_to_drop_s',
                                      'time_to_return_s')} for t in trials],
    }
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def parse(argv):
    # No abbreviations: `--password SECRET` would otherwise be read as --password-env and put a password in argv's place.
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)

    def seconds(text):
        value = float(text)
        if not math.isfinite(value) or value < 0:
            raise argparse.ArgumentTypeError('not a finite, non-negative number of seconds: %r' % text)
        return value

    p.add_argument('mode', choices=['deep', 's2idle'])
    p.add_argument('--serial', required=True, help='the board, as `adb devices` lists it; not a device path')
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
    p.add_argument('--poll-s', type=seconds, default=2, help='interval between `adb devices` polls (default 2)')
    p.add_argument('--alarm-s', type=int, default=20, help="trial.py's RTC alarm (default 20)")
    p.add_argument('--observe-s', type=int, default=30, help="trial.py's observation after the resume (default 30)")
    a = p.parse_args(argv)
    if not 1 <= a.cycles <= MAX_CYCLES:
        p.error('--cycles must be 1 to %d' % MAX_CYCLES)
    if not a.serial or '/' in a.serial or a.serial != ''.join(a.serial.split()):
        p.error('--serial is the adb serial, not a device path')
    if a.alarm_s < 5 or a.observe_s < 0:
        p.error('--alarm-s below 5 can fire before the suspend is entered, and --observe-s cannot be negative')
    if a.trial_timeout_s <= a.alarm_s + a.observe_s:
        p.error('--trial-timeout-s must exceed --alarm-s plus --observe-s, or no trial can finish inside it')
    if a.poll_s < 0.1:
        p.error('--poll-s below 0.1')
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
