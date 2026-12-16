"""host/cycle.py against a fake command runner, a fake clock and a made-up board (issue #14).

No adb command is run and no board is reached by anything here. FakeHost
stands in for everything cycle.py touches outside its output directory: it
answers `adb devices`, `adb shell` and `adb pull` as a board that drops off
USB some seconds after a trial starts and returns after a reboot, and its
clock moves only when the run sleeps or runs a command. The figures in it
(25 s to drop, 70 s to return, 18.2 s suspended) are made up. What the UNO Q
does is in docs/VALIDATION.md; that `adb shell` hands its stdin to `sudo -S`
on the board is not shown by a fake.

Since issue #79 the fake also answers `adb shell 'cat <dir>/trial.ndjson'`
with the trial's record as it stands, and can be a board whose trial stops
before the suspend and so never leaves USB. The second at which it stops and
the reason it gives are made up; the reason follows trial.py's wording and
was not copied from a record, because no record of such a trial was kept.

Since issue #81 it also answers `systemctl is-active` about the trial's unit,
the second read of the record that follows an answer of `inactive`, and
`sudo journalctl` for the unit's journal, and can be a board whose unit ends
with no verdict. The unit is `active` until its trial is over and `inactive`
after. The journal's text is made up in the form of a Python traceback; no
journal of the board was read, and what `systemctl` and `journalctl` print
there is not shown by a fake.
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile
import unittest

CYCLE = pathlib.Path(__file__).resolve().parents[1] / 'host' / 'cycle.py'
spec = importlib.util.spec_from_file_location('cycle_under_test', CYCLE)
cycle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cycle)

SERIAL = '0000FAKE01'
PASSWORD = 'correct horse "battery" staple'
CHECKS = ('wrapper_completed', 'sleep_selection_restored', 'suspend_exit_zero', 'after_record', 'same_boot',
          'suspended_positive', 'success_rose_by_one', 'fail_unchanged')


def verdict(passed=True, failed=(), suspended_s=18.2):
    return {'type': 'verdict', 'pass': passed, 'checks': {c: c not in failed for c in CHECKS}, 'error': None,
            'estimated_suspended_s': suspended_s}


WHY_STOPPED = 'rpc probe before the suspend: remote-error: method eel_state not available'
JOURNAL = ("Traceback (most recent call last):\n  File \"/home/arduino/eel/trial.py\", line 399, in run\n"
           "FileExistsError: [Errno 17] File exists: '/home/arduino/eel-trials/x'\n")  # made up, in a traceback's form


def stopped(why=WHY_STOPPED):
    """The verdict of a trial that stopped before the suspend, as trial.py judges one: no suspend, so no after-record."""
    v = verdict(False, failed=CHECKS[2:], suspended_s=None)
    v['checks'].update(rpc_probe_before=False, rpc_probe_after=False, rpc_clock_not_backwards=False,
                       rpc_clock_advanced=False)
    v['stopped_before_suspend'] = why
    return v


class FakeHost(cycle.Host):
    """A board on adb. `script[i]` changes what cycle i+1 does; cycles beyond the script behave.

    A trial that suspends has its verdict and its `reboot` record written while the board is off USB. One with
    `stops_after` has its verdict that many seconds after the start command, with no suspend.json, and a `reboot`
    record only with `says_reboot`; whether its board leaves USB is still `drops`.
    """

    def __init__(self, script=(), *, environ=None, listed_as='device', adb_status=0, clock_moves=True):
        self.script = list(script)
        self.environ = {'UNOQ_SUDO': PASSWORD} if environ is None else environ
        self.listed_as, self.adb_status, self.clock_moves = listed_as, adb_status, clock_moves
        self.t, self.calls, self.slept, self.started_at, self.remote = 1000.0, [], [], [], {}
        self.gone_from, self.back_at = None, None

    def step(self, index):
        base = dict(drop_after=25.0, return_after=70.0, drops=True, returns=True, start_status=0, start_says='',
                    start_hangs=False, pull_status=0, pull_hangs=False, record='verdict', verdict=verdict(),
                    devices_fail=False, devices_cost=0.0, interrupt=False, boot_id='boot-%03d' % (index + 1),
                    stops_after=None, says_reboot=False, record_status=0, record_hangs=False, record_cost=0.0,
                    devices_fail_from=None, ends_after=None, no_record=False, unit_says=None, journal=JOURNAL,
                    journal_status=0, finishes_when_asked=False, second_read_status=0)
        if index < len(self.script):
            base.update(self.script[index])
        return base

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append((self.t, seconds))
        if self.clock_moves:
            self.t += seconds

    def stamp(self):
        return '2026-01-01T%06dZ' % len(self.started_at)

    def env(self, name):
        return self.environ.get(name)

    # The host's sleep (#100): `dozed` is how far the wall clock has run ahead of now(); nothing here sleeps the host.
    dozed, assertion, released = 0.0, {'held': True, 'by': 'a stand-in for caffeinate', 'detail': None}, 0

    def wall(self):
        return self.t + self.dozed

    def hold_awake(self):
        return self.assertion

    def release_awake(self):
        self.released += 1

    def on_usb(self):
        return self.gone_from is None or not self.gone_from <= self.t < self.back_at

    def over(self, step):
        """Whether the trial has written its verdict, and whether it then says it reboots."""
        since = self.t - step['at']
        if step['ends_after'] is not None:  # a unit that exits with no verdict (#81)
            return False, False
        if step['stops_after'] is not None:
            return since >= step['stops_after'], step['says_reboot']
        return step['drops'] and since >= step['drop_after'], True

    def record(self, step):
        """trial.ndjson on the board now, as records: the verdict once the trial is over, then `reboot` if it reboots."""
        over, reboots = self.over(step)
        return [{'type': 'start'}] + ([step['verdict']] + [{'type': 'reboot'}] * reboots if over else [])

    def unit_state(self, step):
        """What `systemctl is-active` prints about the trial's unit: `active` until it is over or has ended."""
        if step['unit_says'] is not None:
            return step['unit_says']
        if step['finishes_when_asked']:  # the verdict is written as the question is asked: the race unit_ended() reads past
            step['stops_after'] = self.t - step['at']
        ended = step['ends_after'] is not None and self.t - step['at'] >= step['ends_after']
        return 'inactive' if ended or self.over(step)[0] else 'active'

    def text_of(self, step):
        return ''.join(json.dumps(r) + '\n' for r in self.record(step))

    def asked_about_the_unit(self, command, timeout):
        """`systemctl is-active`, the second read, or `sudo journalctl`, for a board on USB. None for another command."""
        words = shlex.split(command)
        unit = next((w for w in words if w.startswith('eel-trial-')), None)
        if unit is None or 'systemd-run' in words:
            return None
        step = next(s for s in self.remote.values() if s['unit'] == unit)
        if not self.on_usb():
            return cycle.Result(1, '', "adb: device '%s' not found" % SERIAL)
        if words[:2] == ['systemctl', 'is-active']:
            assert words == ['systemctl', 'is-active', unit], command
            state = self.unit_state(step)
            return cycle.Result(0 if state == 'active' else 3, state + '\n')
        assert words[:4] == ['sudo', '-S', '-p', ''] and 'journalctl' in words, command
        return cycle.Result(step['journal_status'], step['journal'], '')

    def second_read(self, command):
        """`test ! -e <record> || cat <record>`: nothing and status 0 when there is no record."""
        words = shlex.split(command)
        assert words[:3] == ['test', '!', '-e'] and words[4:6] == ['||', 'cat'] and words[3] == words[6], command
        assert words[3].endswith('/trial.ndjson'), command
        step = self.remote[words[3][:-len('/trial.ndjson')]]
        if not self.on_usb():
            return cycle.Result(1, '', "adb: device '%s' not found" % SERIAL)
        if step['second_read_status'] != 0:
            return cycle.Result(step['second_read_status'], '', 'cat: %s: Input/output error' % words[3])
        return cycle.Result(0, '' if step['no_record'] else self.text_of(step))

    def asked_for_the_record(self, command, timeout):
        """`cat <dir>/trial.ndjson` through `adb shell`: what the board holds now, if it is on USB to be asked."""
        words = shlex.split(command)
        assert words[0] == 'cat' and len(words) == 2 and words[1].endswith('/trial.ndjson'), command
        step = self.remote[words[1][:-len('/trial.ndjson')]]
        if not self.on_usb():
            return cycle.Result(1, '', "adb: device '%s' not found" % SERIAL)
        if step['record_hangs']:
            if self.clock_moves:
                self.t += timeout
            return cycle.Result(None, timed_out=True)
        if self.clock_moves:
            self.t += step['record_cost']
        if step['no_record']:  # the trial never made its directory
            return cycle.Result(1, '', 'cat: %s: No such file or directory' % words[1])
        text = self.text_of(step)
        if step['record_status'] != 0:  # with what it had read: the status is what says not to believe it
            return cycle.Result(step['record_status'], text, 'cat: %s: Input/output error' % words[1])
        return cycle.Result(0, text)

    def run(self, argv, stdin=None, timeout=None):
        self.calls.append({'argv': list(argv), 'stdin': stdin, 'timeout': timeout, 't': self.t})
        if self.clock_moves:
            self.t += 0.05
        current = self.step(max(len(self.started_at) - 1, 0))
        if argv == ['adb', 'devices']:
            if self.adb_status != 0:
                return cycle.Result(self.adb_status, '', 'adb: cannot connect to daemon')
            if self.clock_moves and self.started_at:
                self.t += current['devices_cost']
            failing_from = current['devices_fail_from']  # seconds after the start command; None for never
            if self.started_at and (current['devices_fail'] or failing_from is not None
                                    and self.t - self.started_at[-1] >= failing_from):
                return cycle.Result(None, timed_out=True)
            lines = ['List of devices attached', 'OTHERBOARD\tdevice']
            if self.on_usb():
                lines.append('%s\t%s' % (SERIAL, self.listed_as))
            return cycle.Result(0, '\n'.join(lines) + '\n\n')
        assert argv[:3] == ['adb', '-s', SERIAL], argv
        if argv[3] == 'shell':
            about = self.asked_about_the_unit(argv[4], timeout)
            if about is not None:
                return about
            if argv[4].startswith('test '):
                return self.second_read(argv[4])
        if argv[3] == 'shell' and not argv[4].startswith('sudo '):
            return self.asked_for_the_record(argv[4], timeout)
        if argv[3] == 'shell':
            step = self.step(len(self.started_at))
            self.started_at.append(self.t)
            if step['interrupt']:
                raise KeyboardInterrupt
            if step['start_hangs']:
                return cycle.Result(None, timed_out=True)
            if stdin != PASSWORD + '\n':
                return cycle.Result(1, '', 'sudo: 1 incorrect password attempt')
            if step['start_status'] != 0:
                return cycle.Result(step['start_status'], '', step['start_says'])
            words = shlex.split(argv[4])
            step['at'], step['unit'] = self.t, words[words.index('--unit') + 1]
            self.remote[words[words.index('--out') + 1]] = step
            if step['drops']:
                self.gone_from = self.t + step['drop_after']
                self.back_at = self.t + step['return_after'] if step['returns'] else float('inf')
            return cycle.Result(0, 'Running as unit: run-r0.service\n')
        assert argv[3] == 'pull', argv
        step = self.remote[argv[4]]
        if step['pull_hangs']:
            return cycle.Result(None, timed_out=True)
        if step['pull_status'] != 0:
            return cycle.Result(step['pull_status'], '', "adb: error: failed to stat remote object")
        local = pathlib.Path(argv[5])
        local.mkdir()  # as adb does for a remote directory: the local path must not exist
        if step['record'] == 'verdict':
            (local / 'trial.ndjson').write_text(''.join(json.dumps(r) + '\n' for r in self.record(step)))
            # As suspend.py's before-record names the boot; a trial that stopped before the suspend never ran it.
            if step['boot_id'] and step['stops_after'] is None:
                (local / 'suspend.json').write_text(json.dumps({'phase': 'before', 'boot_id': step['boot_id']}) + '\n')
        elif step['record'] == 'no-verdict':
            (local / 'trial.ndjson').write_text(json.dumps({'type': 'start'}) + '\nTraceback (most recent call\n[1]\n')
        return cycle.Result(0, '1 file pulled.\n')

    def starts(self):
        return [c for c in self.calls if c['argv'][3:4] == ['shell'] and c['argv'][4].startswith('sudo ')
                and 'systemd-run' in c['argv'][4]]

    def questions(self):
        """The requests about the trial's unit: `systemctl is-active`, the second read and the journal."""
        return [c for c in self.calls if c['argv'][3:4] == ['shell'] and (
            c['argv'][4].startswith(('systemctl ', 'test ')) or 'journalctl' in c['argv'][4])]

    def asks(self):
        """The requests for a trial's record through `adb shell`."""
        return [c for c in self.calls if c['argv'][3:4] == ['shell'] and c['argv'][4].startswith('cat ')]

    def pulls(self):
        return [c for c in self.calls if c['argv'][3:4] == ['pull']]


class CycleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = pathlib.Path(tmp.name) / 'run'

    def argv(self, cycles=3, extra=()):
        return ['s2idle', '--serial', SERIAL, '--cycles', str(cycles), '--out', str(self.out),
                '--trial-py', '/home/arduino/eel/trial.py', '--password-env', 'UNOQ_SUDO', *extra]

    def go(self, host, cycles=3, extra=()):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = cycle.main(self.argv(cycles, extra), host)
        lines = buf.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)  # one JSON object on stdout, whatever happened
        return status, json.loads(lines[0])

    def lines(self):
        return [json.loads(line) for line in (self.out / 'cycles.ndjson').read_text().splitlines()]

    def everything_written(self, stdout):
        text = json.dumps(stdout)
        for p in sorted(self.out.rglob('*')):
            if p.is_file():
                text += p.read_text()
        return text


class ACompletedRun(CycleTest):
    def test_every_cycle_passes(self):
        host = FakeHost()
        status, summary = self.go(host, cycles=3)
        self.assertEqual(status, 0)
        self.assertEqual((summary['cycles_requested'], summary['cycles_attempted'], summary['cycles_passed']), (3, 3, 3))
        self.assertTrue(summary['pass'])
        self.assertEqual(summary['stopped'], 'completed')
        self.assertFalse(summary['timed_out'])
        self.assertIsNone(summary['first_failure'])
        self.assertNotIn('error', summary)
        self.assertEqual(len(host.starts()), 3)

    def test_per_trial_times_are_reported(self):
        _, summary = self.go(FakeHost([{'verdict': verdict(suspended_s=19.9)}]), cycles=2)
        first, second = summary['trials']
        self.assertEqual((first['estimated_suspended_s'], second['estimated_suspended_s']), (19.9, 18.2))
        for t in summary['trials']:
            # The fake drops at 25 s and returns at 70 s; a 2 s poll sees each within one poll and its commands.
            self.assertTrue(25 <= t['time_to_drop_s'] < 27.5, t)
            self.assertTrue(70 <= t['time_to_return_s'] < 72.5, t)
            self.assertEqual(t['outcome'], 'pass')

    def test_each_trial_is_pulled_into_its_own_new_directory(self):
        self.go(FakeHost(), cycles=3)
        dirs = sorted(p.name for p in self.out.iterdir() if p.is_dir())
        self.assertEqual(len(dirs), 3)
        self.assertEqual(dirs, [line['dir'] for line in self.lines()])
        for d in dirs:
            self.assertTrue((self.out / d / 'trial.ndjson').is_file())

    def test_one_line_per_trial_and_the_summary_on_disk_is_the_one_on_stdout(self):
        _, summary = self.go(FakeHost(), cycles=3)
        self.assertEqual([line['cycle'] for line in self.lines()], [1, 2, 3])
        self.assertEqual(json.loads((self.out / 'summary.json').read_text()), summary)

    def test_the_line_is_on_disk_before_the_next_trial_starts(self):
        seen = []
        out = self.out

        class Watching(FakeHost):
            def run(self, argv, stdin=None, timeout=None):
                if argv[3:4] == ['shell'] and argv[4].startswith('sudo '):
                    f = out / 'cycles.ndjson'
                    seen.append(len(f.read_text().splitlines()) if f.exists() else 0)
                return super().run(argv, stdin, timeout)

        self.go(Watching(), cycles=3)
        self.assertEqual(seen, [0, 1, 2])

    def test_the_trial_is_started_as_the_measured_runs_were(self):
        host = FakeHost()
        self.go(host, cycles=1, extra=['--alarm-s', '25', '--observe-s', '15', '--remote-dir', '/data/my trials/'])
        call = host.starts()[0]
        self.assertEqual(call['argv'][:4], ['adb', '-s', SERIAL, 'shell'])
        self.assertEqual(len(call['argv']), 5)  # one string: adb would join separate words and lose the empty prompt
        name = self.lines()[0]['name']
        self.assertEqual(shlex.split(call['argv'][4]),
                         ['sudo', '-S', '-p', '', 'systemd-run', '--unit', 'eel-trial-%s.service' % name, '--collect',
                          'python3', '/home/arduino/eel/trial.py',
                          's2idle', '--out', '/data/my trials/' + name, '--alarm-s', '25', '--observe-s', '15',
                          '--reboot-if-usb-lost'])
        pull = [c['argv'] for c in host.calls if c['argv'][3:4] == ['pull']]
        self.assertEqual(pull, [['adb', '-s', SERIAL, 'pull', '/data/my trials/' + name, str(self.out / name)]])

    def test_the_board_is_always_named_by_serial(self):
        host = FakeHost()
        self.go(host, cycles=2)
        for c in host.calls:
            self.assertTrue(c['argv'] == ['adb', 'devices'] or c['argv'][:3] == ['adb', '-s', SERIAL], c['argv'])

    def test_no_command_is_run_without_a_timeout(self):
        host = FakeHost()
        self.go(host, cycles=2, extra=['--trial-timeout-s', '200'])
        for c in host.calls:
            self.assertIsNotNone(c['timeout'], c['argv'])
            self.assertTrue(0 < c['timeout'] <= 200, c)


class TheBound(CycleTest):
    def test_no_more_trials_than_asked_for(self):
        for n in (1, 2, 5):
            with self.subTest(cycles=n), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                host = FakeHost()
                _, summary = self.go(host, cycles=n)
                self.assertEqual(len(host.starts()), n)
                self.assertEqual(summary['cycles_attempted'], n)

    def test_a_run_without_a_bound_or_with_a_bad_one_is_refused_by_the_parser(self):
        base = self.argv()
        without = [w for i, w in enumerate(base) if w != '--cycles' and base[i - 1] != '--cycles']
        cases = [without] + [self.argv(extra=['--cycles', n]) for n in ('0', '-3', str(cycle.MAX_CYCLES + 1), 'many')]
        for argv in cases:
            with self.subTest(argv=argv[-2:]), self.assertRaises(SystemExit) as e, \
                    contextlib.redirect_stderr(io.StringIO()):
                cycle.parse(argv)
            self.assertEqual(e.exception.code, 2)
        self.assertEqual(cycle.parse(self.argv(extra=['--cycles', str(cycle.MAX_CYCLES)])).cycles, cycle.MAX_CYCLES)

    def test_times_that_would_unbound_a_wait_are_refused_by_the_parser(self):
        for extra in (['--trial-timeout-s', 'inf'], ['--trial-timeout-s', 'nan'], ['--trial-timeout-s', '-1'],
                      ['--trial-timeout-s', '50'],  # not more than the 20 s alarm and the 30 s observation
                      ['--settle-s', 'inf'], ['--settle-s', '-1'], ['--poll-s', '0'], ['--poll-s', 'nan'],
                      ['--alarm-s', '2'], ['--observe-s', '-1']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                cycle.parse(self.argv(extra=extra))
        self.assertEqual(cycle.parse(self.argv(extra=['--trial-timeout-s', '50.5'])).trial_timeout_s, 50.5)

    def test_a_device_path_is_not_a_serial(self):
        for serial in ('/dev/cu.usbmodem27072416772', 'usb/1-1', 'two words', ''):
            argv = self.argv()
            argv[argv.index('--serial') + 1] = serial
            with self.subTest(serial=serial), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                cycle.parse(argv)

    def test_the_defaults(self):
        a = cycle.parse(self.argv())
        self.assertEqual((a.settle_s, a.trial_timeout_s, a.alarm_s, a.observe_s), (10, 300, 20, 30))

    def test_a_clock_that_stands_still_does_not_make_a_wait_run_for_ever(self):
        # Never true of time.monotonic; the count of polls is what ends this.
        host = FakeHost([{'drops': False}], clock_moves=False)
        status, summary = self.go(host, cycles=3, extra=['--trial-timeout-s', '100', '--poll-s', '2'])
        self.assertEqual((status, summary['stopped']), (1, 'timed_out'))
        # 51 polls of a 100 s limit at 2 s, each `adb devices`, one request for the record and, the record holding
        # no verdict, one question about the unit (#81), after two commands.
        self.assertLessEqual(len(host.calls), 2 + 3 * 51)
        self.assertEqual((len(host.asks()), len(host.questions())), (51, 51))


    def test_a_poll_interval_longer_than_the_time_left_does_not_carry_the_wait_past_the_limit(self):
        host = FakeHost([{'drops': False}])
        _, summary = self.go(host, cycles=1, extra=['--trial-timeout-s', '90', '--poll-s', '50'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_drop'))
        took = host.t - host.starts()[0]['t']
        self.assertTrue(90 <= took < 90.5, took)  # the second sleep was cut to the 40 s that were left


class StopConditions(CycleTest):
    def stopped_at_two(self, step, **extra):
        host = FakeHost([{}, step])
        status, summary = self.go(host, cycles=5, **extra)
        self.assertEqual(status, 1)
        self.assertFalse(summary['pass'])
        self.assertEqual((summary['cycles_requested'], summary['cycles_attempted'], summary['cycles_passed']), (5, 2, 1))
        self.assertEqual(len(host.starts()), 2, 'a trial was started after the one that stopped the run')
        self.assertEqual(summary['first_failure']['cycle'], 2)
        self.assertEqual([t['outcome'] for t in summary['trials']], ['pass', summary['stopped']])
        self.assertEqual([line['outcome'] for line in self.lines()], ['pass', summary['stopped']])
        self.assertEqual(summary['first_failure']['outcome'], summary['stopped'])
        self.assertNotIn('error', summary)
        return summary, host

    def test_a_verdict_that_is_not_pass(self):
        summary, _ = self.stopped_at_two({'verdict': verdict(False, failed=('same_boot', 'fail_unchanged'), suspended_s=0.4)})
        self.assertEqual(summary['stopped'], 'verdict_fail')
        self.assertFalse(summary['timed_out'])
        self.assertEqual(summary['first_failure']['failed_checks'], ['fail_unchanged', 'same_boot'])
        self.assertEqual(summary['trials'][1]['estimated_suspended_s'], 0.4)
        self.assertTrue((self.out / self.lines()[1]['dir'] / 'trial.ndjson').is_file())  # the failed record is kept

    def test_only_true_is_a_pass(self):
        for value in (None, 1, 'true', 'pass'):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                v = verdict()
                v['pass'] = value
                self.assertEqual(self.stopped_at_two({'verdict': v})[0]['stopped'], 'verdict_fail')

    def test_a_verdict_carrying_the_wrappers_own_error(self):
        v = verdict(False, failed=('wrapper_completed',))
        v['error'] = 'OSError: [Errno 16] Device or resource busy'
        summary, _ = self.stopped_at_two({'verdict': v})
        self.assertIn('Device or resource busy', summary['first_failure']['detail'])

    def test_the_board_does_not_come_back(self):
        summary, host = self.stopped_at_two({'returns': False}, extra=['--trial-timeout-s', '120'])
        self.assertEqual(summary['stopped'], 'timed_out')
        self.assertIs(summary['timed_out'], True)
        failure = summary['first_failure']
        self.assertEqual((failure['phase'], failure['device_returned']), ('wait_return', False))
        self.assertIsNone(summary['trials'][1]['time_to_return_s'])
        self.assertTrue(25 <= summary['trials'][1]['time_to_drop_s'] < 27.5)
        started = host.starts()[1]['t']
        self.assertTrue(120 <= host.t - started < 123, host.t - started)  # it gave up at the timeout, not long after
        self.assertEqual([c['argv'][3] for c in host.calls if len(c['argv']) > 3].count('pull'), 1)  # cycle 1's only
        for c in host.calls:
            self.assertGreater(c['timeout'], 0, c)  # nothing is asked of adb once the time is up

    def test_the_board_never_leaves(self):
        summary, host = self.stopped_at_two({'drops': False}, extra=['--trial-timeout-s', '90'])
        failure = summary['first_failure']
        self.assertEqual((summary['stopped'], failure['phase'], failure['device_returned']), ('timed_out', 'wait_drop', None))
        self.assertTrue(90 <= host.t - host.starts()[1]['t'] < 93)

    def test_the_start_command_does_not_return(self):
        summary, _ = self.stopped_at_two({'start_hangs': True})
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'start'))

    def test_the_pull_does_not_return(self):
        summary, _ = self.stopped_at_two({'pull_hangs': True})
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'pull'))
        self.assertIs(summary['first_failure']['device_returned'], True)

    def test_the_timeout_runs_from_the_start_command_through_the_pull(self):
        host = FakeHost()
        self.go(host, cycles=1, extra=['--trial-timeout-s', '200'])
        pull = next(c for c in host.calls if c['argv'][3:4] == ['pull'])
        self.assertAlmostEqual(pull['timeout'], host.starts()[0]['t'] + 200 - pull['t'], places=6)

    def test_a_return_seen_after_the_timeout_is_not_pulled(self):
        # Each `adb devices` takes 10 s here: the one begun at 66 s of 72 sees the board back, at 76 s.
        summary, host = self.stopped_at_two({'devices_cost': 10.0}, extra=['--trial-timeout-s', '72', '--poll-s', '1'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'pull'))
        self.assertEqual(len([c for c in host.calls if c['argv'][3:4] == ['pull']]), 1)  # cycle 1's only

    def test_adb_answering_nothing_is_not_the_board_leaving(self):
        summary, _ = self.stopped_at_two({'devices_fail': True}, extra=['--trial-timeout-s', '90'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_drop'))

    def test_adb_answering_nothing_is_not_the_board_coming_back(self):
        # The board leaves at 25 s and is seen to; from 30 s `adb devices` gives no answer, and the board is never back.
        summary, host = self.stopped_at_two({'returns': False, 'devices_fail_from': 30.0}, extra=['--trial-timeout-s', '90'])
        failure = summary['first_failure']
        self.assertEqual((summary['stopped'], failure['phase'], failure['device_returned']), ('timed_out', 'wait_return', False))
        self.assertEqual(len(host.pulls()), 1)  # cycle 1's only

    def test_the_trial_cannot_be_started(self):
        summary, _ = self.stopped_at_two({'start_status': 1, 'start_says': 'Failed to start transient service unit'})
        self.assertEqual(summary['stopped'], 'start_failed')
        self.assertIn('Failed to start transient service unit', summary['first_failure']['detail'])
        self.assertIn('exit status 1', summary['first_failure']['detail'])

    def test_the_record_cannot_be_pulled(self):
        summary, _ = self.stopped_at_two({'pull_status': 1})
        self.assertEqual(summary['stopped'], 'pull_failed')
        self.assertIn('failed to stat', summary['first_failure']['detail'])
        self.assertIsNone(self.lines()[1]['dir'])

    def test_a_record_with_no_verdict_in_it(self):
        for record in ('no-verdict', 'empty'):
            with self.subTest(record=record), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                self.assertEqual(self.stopped_at_two({'record': record})[0]['stopped'], 'no_verdict')

    def test_the_first_trial_can_stop_the_run(self):
        host = FakeHost([{'verdict': verdict(False, failed=('after_record',), suspended_s=None)}])
        status, summary = self.go(host, cycles=4)
        self.assertEqual((status, summary['cycles_attempted'], summary['cycles_passed']), (1, 1, 0))
        self.assertEqual(len(host.starts()), 1)
        self.assertIsNone(summary['trials'][0]['estimated_suspended_s'])

    def test_an_interrupt_ends_in_a_summary(self):
        host = FakeHost([{}, {'interrupt': True}])
        status, summary = self.go(host, cycles=5)
        self.assertEqual((status, summary['stopped'], summary['pass']), (1, 'interrupted', False))
        self.assertEqual((summary['cycles_attempted'], summary['cycles_passed']), (2, 1))
        self.assertEqual(len(host.starts()), 2)


class AVerdictWithTheBoardStillOnAdb(CycleTest):
    """A trial that ends without the board leaving adb is read when it ends, not at the time limit (issue #79)."""

    STOPS = {'drops': False, 'stops_after': 1.0}  # the board stays on USB, and the verdict is there a second in

    def stops(self, **more):
        return dict(self.STOPS, **{'verdict': stopped(), **more})

    def test_a_trial_that_stops_before_the_suspend_ends_the_run_at_once_with_its_failed_checks(self):
        host = FakeHost([{}, self.stops()])
        status, summary = self.go(host, cycles=5)
        self.assertEqual((status, summary['stopped'], summary['timed_out']), (1, 'verdict_fail', False))
        self.assertEqual((summary['cycles_attempted'], summary['cycles_passed'], len(host.starts())), (2, 1, 2))
        failure = summary['first_failure']
        self.assertEqual((failure['cycle'], failure['outcome'], failure['phase']), (2, 'verdict_fail', 'verdict'))
        self.assertEqual(failure['failed_checks'], sorted(k for k, ok in stopped()['checks'].items() if not ok))
        self.assertIn('rpc_probe_before', failure['failed_checks'])
        self.assertEqual(failure['detail'], WHY_STOPPED)
        took = host.t - host.starts()[1]['t']
        self.assertLess(took, 5, took)  # a second to the verdict, then no more than two polls of 2 s: not the 300 s
        self.assertEqual(len(host.pulls()), 2)

    def test_the_record_says_the_board_never_left_and_when_the_verdict_was_seen(self):
        _, summary = self.go(FakeHost([{}, self.stops()]), cycles=5)
        first, second = summary['trials']
        self.assertEqual((second['time_to_drop_s'], second['time_to_return_s']), (None, None))
        self.assertTrue(1 <= second['time_to_verdict_s'] < 5, second)
        self.assertIsNone(first['time_to_verdict_s'])  # a trial that left adb is timed by its drop and return, as before
        self.assertTrue(25 <= first['time_to_drop_s'] < 27.5 and 70 <= first['time_to_return_s'] < 72.5, first)
        line = self.lines()[1]
        self.assertIsNone(line['device_returned'])  # it did not return: it never left
        self.assertIsNone(line['estimated_suspended_s'])
        self.assertEqual(cycle.verdict_of(self.out / line['dir'] / 'trial.ndjson'), stopped())  # the record is kept

    def test_the_first_trial_of_a_run_is_the_issues_case(self):
        host = FakeHost([self.stops()])
        status, summary = self.go(host, cycles=100)
        self.assertEqual((status, summary['stopped'], summary['cycles_attempted'], summary['cycles_passed']),
                         (1, 'verdict_fail', 1, 0))
        self.assertEqual(len(host.starts()), 1)
        self.assertLess(host.t - host.starts()[0]['t'], 5)
        self.assertEqual((summary['same_boot'], summary['boot_ids']), (None, []))  # no suspend.json: no boot is named

    def test_the_record_is_asked_for_by_serial_as_one_quoted_string_with_no_password(self):
        host = FakeHost([self.stops()])
        self.go(host, cycles=1, extra=['--remote-dir', '/data/my trials/'])
        name = self.lines()[0]['name']
        self.assertTrue(host.asks())
        for c in host.asks():
            self.assertEqual(c['argv'][:4], ['adb', '-s', SERIAL, 'shell'])
            self.assertEqual(len(c['argv']), 5)
            self.assertEqual(shlex.split(c['argv'][4]), ['cat', '/data/my trials/' + name + '/trial.ndjson'])
            self.assertIsNone(c['stdin'])
        self.assertEqual(host.pulls()[0]['argv'][3:], ['pull', '/data/my trials/' + name, str(self.out / name)])

    def test_it_is_asked_only_of_a_board_that_adb_lists_and_never_for_longer_than_one_command_may_take(self):
        host = FakeHost([{}, {'returns': False}])
        self.go(host, cycles=2, extra=['--trial-timeout-s', '120'])
        self.assertTrue(host.asks())
        for c in host.asks():
            self.assertTrue(0 < c['timeout'] <= cycle.COMMAND_CAP_S, c)
        for start, end in zip(host.starts(), (host.starts()[1]['t'], float('inf'))):
            asks = [c['t'] for c in host.asks() if start['t'] <= c['t'] < end]
            # The fake's board is gone from 25 s after a start: no request is made once a poll has seen that.
            self.assertTrue(asks and max(asks) - start['t'] < 25, asks)

    def test_no_request_is_given_longer_than_the_trial_has_left_and_none_is_made_with_no_time_left(self):
        # Each `adb devices` takes 10 s here, so the time left has moved on when the request is made; the one begun
        # at 66 s of 72 returns after the limit, and nothing is then asked.
        host = FakeHost([{'drops': False, 'devices_cost': 10.0}])
        _, summary = self.go(host, cycles=1, extra=['--trial-timeout-s', '72', '--poll-s', '1'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_drop'))
        self.assertEqual(len(host.asks()), 6)
        for c in host.asks():
            self.assertTrue(0 < c['timeout'] <= host.starts()[0]['t'] + 72 - c['t'] + 1e-6, c)
        self.assertLess(min(c['timeout'] for c in host.asks()), cycle.COMMAND_CAP_S)  # the last ones were cut to fit

    def test_a_record_with_no_verdict_yet_is_a_trial_still_running(self):
        summary, host = StopConditions.stopped_at_two(self, {'drops': False}, extra=['--trial-timeout-s', '90'])
        failure = summary['first_failure']
        self.assertEqual((summary['stopped'], failure['phase'], failure['device_returned']), ('timed_out', 'wait_drop', None))
        self.assertTrue(90 <= host.t - host.starts()[1]['t'] < 93)
        self.assertGreater(len([c for c in host.asks() if c['t'] > host.starts()[1]['t']]), 30)  # asked at every poll
        self.assertEqual(len(host.pulls()), 1)  # cycle 1's only: a trial with no verdict on adb is not pulled
        self.assertIsNone(summary['trials'][1]['time_to_verdict_s'])

    def test_a_verdict_that_comes_late_is_still_read_when_it_comes(self):
        host = FakeHost([self.stops(stops_after=140.0)])
        _, summary = self.go(host, cycles=1)
        self.assertEqual(summary['stopped'], 'verdict_fail')
        self.assertTrue(140 <= summary['trials'][0]['time_to_verdict_s'] < 143, summary['trials'][0])

    def test_a_request_that_fails_or_does_not_return_is_not_a_verdict_and_not_an_error(self):
        for how in ({'record_status': 1}, {'record_hangs': True}):
            with self.subTest(how=how), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                # A trial that suspends: the fake's board leaves at 25 s and is back at 70 s, whatever the request did.
                host = FakeHost([dict(how)])
                status, summary = self.go(host, cycles=1)
                self.assertEqual((status, summary['stopped']), (0, 'completed'))
                t = summary['trials'][0]
                # A request that hangs is given up after 30 s, so the drop is seen that much late at most.
                self.assertTrue(25 <= t['time_to_drop_s'] < 25 + cycle.COMMAND_CAP_S + 2.5, t)
                self.assertIsNone(t['time_to_verdict_s'])
        with tempfile.TemporaryDirectory() as d:
            self.out = pathlib.Path(d) / 'run'
            host = FakeHost([self.stops(record_status=1)])  # the verdict is there and cannot be read: nothing is assumed
            _, summary = self.go(host, cycles=1, extra=['--trial-timeout-s', '90'])
            self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_drop'))

    def test_adb_answering_nothing_is_not_asked_for_the_record(self):
        host = FakeHost([{}, self.stops(devices_fail=True)])
        _, summary = self.go(host, cycles=2, extra=['--trial-timeout-s', '90'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_drop'))
        self.assertEqual([c for c in host.asks() if c['t'] > host.starts()[1]['t']], [])

    def test_a_verdict_followed_by_the_trials_reboot_record_is_a_board_about_to_leave(self):
        # The trial says it is rebooting, and the board is listed for five seconds more: the drop is waited for.
        host = FakeHost([self.stops(drops=True, says_reboot=True, drop_after=6.0, verdict=verdict())])
        status, summary = self.go(host, cycles=1)
        t = summary['trials'][0]
        self.assertEqual((status, t['outcome'], t['time_to_verdict_s']), (0, 'pass', None))
        self.assertTrue(6 <= t['time_to_drop_s'] < 8.5 and 70 <= t['time_to_return_s'] < 72.5, t)
        self.assertGreaterEqual(len(host.asks()), 2)  # asked again after the verdict was first there, and not acted on
        self.assertGreaterEqual(host.pulls()[0]['t'] - host.starts()[0]['t'], 70)  # pulled after the return, once
        self.assertEqual(len(host.pulls()), 1)

    def test_a_verdict_that_passes_with_the_board_still_on_adb_is_a_pass_and_the_run_goes_on(self):
        # Not seen on the UNO Q, where a suspend loses the port (#27): the verdict is the trial's, and is not second-guessed.
        host = FakeHost([dict(self.STOPS, stops_after=52.0)])
        status, summary = self.go(host, cycles=2)
        self.assertEqual((status, summary['stopped'], summary['cycles_passed']), (0, 'completed', 2))
        first, second = summary['trials']
        self.assertEqual((first['outcome'], first['time_to_drop_s'], first['time_to_return_s']), ('pass', None, None))
        self.assertTrue(52 <= first['time_to_verdict_s'] < 55, first)
        self.assertEqual(round(host.starts()[1]['t'] - (host.pulls()[0]['t'] + 0.05), 6), 10)  # settled as after any pass

    def test_a_verdict_first_seen_after_the_timeout_is_not_pulled(self):
        # Each request takes 10 s here: the one begun at 66 s of 72 is answered, with the verdict of 70 s, at 76 s.
        host = FakeHost([self.stops(stops_after=70.0, record_cost=10.0)])
        _, summary = self.go(host, cycles=1, extra=['--trial-timeout-s', '72', '--poll-s', '1'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'pull'))
        self.assertEqual(host.pulls(), [])
        self.assertGreater(summary['trials'][0]['time_to_verdict_s'], 72)

    def test_the_pull_of_such_a_record_can_fail_or_hang_as_any_other(self):
        for how, outcome in (({'pull_status': 1}, 'pull_failed'), ({'pull_hangs': True}, 'timed_out')):
            with self.subTest(how=how), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                _, summary = self.go(FakeHost([self.stops(**how)]), cycles=1)
                self.assertEqual((summary['stopped'], summary['first_failure']['phase']), (outcome, 'pull'))

    def test_what_ends_the_wait_is_a_verdict_and_no_reboot_record(self):
        start, reboot = json.dumps({'type': 'start'}), json.dumps({'type': 'reboot'})
        over = json.dumps(stopped())
        self.assertTrue(cycle.over_and_staying('\n'.join([start, over]) + '\n'))
        self.assertTrue(cycle.over_and_staying(start + '\r\n' + over + '\r\n'))  # as an adb with a terminal ends lines
        for text in ('', start + '\n', 'cat: no such file\n', over[:-1] + '\n', '\n'.join([start, over, reboot]) + '\n',
                     json.dumps([stopped()]) + '\n', json.dumps({'type': 'verdicts'}) + '\n'):
            self.assertFalse(cycle.over_and_staying(text), text)


class TheReasonATrialGives(CycleTest):
    """`detail` of a failed verdict: the wrapper's own error, or why the trial stopped before the suspend (issue #79)."""

    def detail(self, v):
        _, summary = self.go(FakeHost([{'verdict': v}]), cycles=1)
        self.assertEqual(summary['stopped'], 'verdict_fail')
        return summary['first_failure']['detail']

    def test_why_it_stopped_before_the_suspend(self):
        self.assertEqual(self.detail(stopped()), WHY_STOPPED)

    def test_the_wrappers_error_when_it_had_one_and_nothing_when_neither_is_a_sentence(self):
        for error, why, want in (('OSError: busy', None, 'OSError: busy'), (None, None, None), (None, 7, None),
                                 (3, WHY_STOPPED, WHY_STOPPED), ('OSError: busy', WHY_STOPPED, 'OSError: busy')):
            with self.subTest(error=error, why=why), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                v = stopped(why)
                v['error'] = error
                self.assertEqual(self.detail(v), want)

    def test_a_verdict_with_no_such_field_has_no_reason(self):
        self.assertIsNone(self.detail(verdict(False, failed=('same_boot',))))


class AUnitThatEndsWithNoVerdict(CycleTest):
    """Issue #81 over adb: a trial whose unit exits without writing a verdict, and a board that never leaves."""

    ENDS = {'drops': False, 'ends_after': 0.5, 'no_record': True}  # a trial.py refused before it made its directory

    def ended(self, step, cycles=3, extra=()):
        host = FakeHost([{}, step])
        status, summary = self.go(host, cycles=cycles, extra=['--trial-timeout-s', '300', *extra])
        self.assertEqual((status, summary['stopped'], summary['cycles_attempted']), (1, 'unit_ended', 2))
        self.assertEqual(len(host.starts()), 2, 'a trial was started after the one that stopped the run')
        failure = summary['first_failure']
        self.assertEqual((failure['cycle'], failure['outcome'], failure['phase']), (2, 'unit_ended', 'wait_drop'))
        self.assertFalse(summary['timed_out'])
        return host, summary, failure

    def test_the_issues_case_is_reported_at_once_with_what_the_unit_said(self):
        host, summary, failure = self.ended(self.ENDS)
        unit = self.lines()[1]['unit']
        self.assertEqual(unit, 'eel-trial-%s.service' % self.lines()[1]['name'])
        self.assertTrue(failure['detail'].startswith('unit %s is inactive and its record holds no verdict; its journal: '
                                                     'exit status 0: Traceback' % unit), failure['detail'])
        self.assertIn('FileExistsError: [Errno 17] File exists', failure['detail'])
        took = host.calls[-1]['t'] - host.starts()[1]['t']
        self.assertLess(took, 5.0)  # within two polls of the end, not the 300 s limit
        self.assertEqual(len(host.pulls()), 1)  # cycle 1's only: there is no record to pull
        self.assertIsNone(self.lines()[1]['dir'])

    def test_a_record_with_no_verdict_from_a_unit_that_ended_is_the_same_end(self):
        _, _, failure = self.ended({'drops': False, 'ends_after': 3.0})
        self.assertIn('is inactive', failure['detail'])

    def test_a_unit_that_says_failed_has_ended_too(self):
        _, _, failure = self.ended(dict(self.ENDS, unit_says='failed'))
        self.assertIn('is failed and', failure['detail'])

    def test_no_other_answer_is_an_end(self):
        for says in ('active', 'activating', 'deactivating', 'reloading', 'unknown', '', 'Failed to connect to bus'):
            with self.subTest(says=says), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                host = FakeHost([dict(self.ENDS, unit_says=says)])
                _, summary = self.go(host, cycles=1, extra=['--trial-timeout-s', '60'])
                self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_drop'))
                self.assertFalse([c for c in host.questions() if 'journalctl' in c['argv'][4]])

    def test_a_second_read_that_fails_is_not_an_empty_record(self):
        host = FakeHost([dict(self.ENDS, second_read_status=1)])
        _, summary = self.go(host, cycles=1, extra=['--trial-timeout-s', '60'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_drop'))

    def test_a_verdict_written_as_the_unit_is_asked_about_is_a_verdict(self):
        host = FakeHost([{'drops': False, 'stops_after': 1e9, 'finishes_when_asked': True, 'verdict': stopped()}])
        _, summary = self.go(host, cycles=1)
        failure = summary['first_failure']
        self.assertEqual((failure['outcome'], failure['phase'], failure['detail']), ('verdict_fail', 'verdict', WHY_STOPPED))
        self.assertFalse([c for c in host.questions() if 'journalctl' in c['argv'][4]])

    def test_a_refused_suspend_is_the_reason_of_the_failure(self):
        refusal = {'error': 'suspend-failed', 'mode': 'deep', 'detail': 'OSError: [Errno 22] Invalid argument'}
        v = dict(verdict(False, failed=('suspend_exit_zero', 'after_record'), suspended_s=None),
                 suspend_refusal=refusal)
        _, summary = self.go(FakeHost([{'verdict': v}]), cycles=1)
        failure = summary['first_failure']
        self.assertEqual((failure['outcome'], failure['phase']), ('verdict_fail', 'verdict'))
        self.assertEqual(json.loads(failure['detail']), refusal)

    def test_the_wrappers_own_error_comes_before_the_refusal(self):
        v = dict(verdict(False, failed=('wrapper_completed',), suspended_s=None),
                 error='OSError: made up', suspend_refusal={'error': 'suspend-failed', 'mode': 'deep'})
        _, summary = self.go(FakeHost([{'verdict': v}]), cycles=1)
        self.assertEqual(summary['first_failure']['detail'], 'OSError: made up')

    def test_the_questions_and_what_goes_on_their_stdin(self):
        host, _, _ = self.ended(dict(self.ENDS, journal='x' * 1000 + ' the last line ' + PASSWORD))
        unit = self.lines()[1]['unit']
        remote = '/home/arduino/eel-trials/' + self.lines()[1]['name'] + '/trial.ndjson'
        last = host.questions()[-3:]  # before them, the unit was asked about at polls that found it running
        self.assertEqual({shlex.split(c['argv'][4])[0] for c in host.questions()[:-3]}, {'systemctl'})
        asked = [shlex.split(c['argv'][4]) for c in last]
        self.assertEqual(asked, [['systemctl', 'is-active', unit], ['test', '!', '-e', remote, '||', 'cat', remote],
                                 ['sudo', '-S', '-p', '', 'journalctl', '--unit', unit, '--output', 'cat', '--no-pager',
                                  '--lines', '20']])
        self.assertEqual([c['stdin'] for c in last], [None, None, PASSWORD + '\n'])
        for c in host.questions():
            self.assertTrue(0 < c['timeout'] <= cycle.COMMAND_CAP_S, c)
        detail = self.lines()[1]['detail']
        self.assertTrue(detail.endswith('x the last line ' + cycle.REDACTED), detail)  # the end of a long journal is kept
        self.assertNotIn(PASSWORD, self.everything_written({}))

    def test_a_journal_that_cannot_be_read_still_ends_the_trial(self):
        _, _, failure = self.ended(dict(self.ENDS, journal='sudo: 1 incorrect password attempt', journal_status=1))
        self.assertTrue(failure['detail'].endswith('its journal: exit status 1: sudo: 1 incorrect password attempt'))

    def test_a_trial_that_suspends_is_asked_about_and_never_read_a_journal(self):
        host = FakeHost()
        status, summary = self.go(host, cycles=2)
        self.assertEqual((status, summary['cycles_passed']), (0, 2))
        self.assertTrue(host.questions())
        self.assertEqual({shlex.split(c['argv'][4])[0] for c in host.questions()}, {'systemctl'})
        self.assertEqual(len({line['unit'] for line in self.lines()}), 2)  # a unit of its own for each trial

    def test_a_verdict_followed_by_reboot_is_not_asked_about(self):
        host = FakeHost([{'stops_after': 3.0, 'says_reboot': True, 'drop_after': 9.0, 'return_after': 40.0}])
        _, summary = self.go(host, cycles=1)
        self.assertEqual(summary['trials'][0]['outcome'], 'pass')
        start = host.starts()[0]['t']
        self.assertTrue(all(c['t'] - start < 3.0 for c in host.questions()), host.questions())

    def test_nothing_is_asked_with_no_time_left(self):
        host = FakeHost([dict(self.ENDS, ends_after=1e9)])
        self.go(host, cycles=1, extra=['--trial-timeout-s', '60'])
        start = host.starts()[0]['t']
        for c in host.questions():
            self.assertLessEqual(c['timeout'], start + 60 - c['t'] + 1e-6, c)


class Settling(CycleTest):
    def gaps(self, host):
        """For each trial after the first: seconds from the last trial's record being in to the start command."""
        pulled = [c['t'] + 0.05 for c in host.calls if c['argv'][3:4] == ['pull']]  # the fake's pull takes 0.05 s
        return [s['t'] - p for s, p in zip(host.starts()[1:], pulled)]

    def test_the_default_is_ten_seconds_after_the_return(self):
        host = FakeHost()
        self.go(host, cycles=3)
        self.assertEqual([round(g, 6) for g in self.gaps(host)], [10, 10])

    def test_it_is_the_time_asked_for(self):
        host = FakeHost()
        self.go(host, cycles=3, extra=['--settle-s', '45'])
        self.assertEqual([round(g, 6) for g in self.gaps(host)], [45, 45])

    def test_nothing_is_waited_after_the_last_trial_or_a_failed_one(self):
        host = FakeHost()
        self.go(host, cycles=1, extra=['--settle-s', '45'])
        self.assertNotIn(45, [round(s) for _, s in host.slept])
        with tempfile.TemporaryDirectory() as d:
            self.out = pathlib.Path(d) / 'run'
            host = FakeHost([{'pull_status': 1}])
            self.go(host, cycles=3, extra=['--settle-s', '45'])
            self.assertNotIn(45, [round(s) for _, s in host.slept])


class ThePassword(CycleTest):
    def test_it_goes_to_sudo_on_stdin_and_nowhere_else(self):
        host = FakeHost()
        _, summary = self.go(host, cycles=2)
        for c in host.calls:
            self.assertNotIn(PASSWORD, ' '.join(c['argv']))
            self.assertEqual(c['stdin'], PASSWORD + '\n' if c in host.starts() else None)  # not with a record request
        self.assertNotIn('correct horse', self.everything_written(summary))

    def test_it_is_not_recorded_when_the_board_says_it_back(self):
        host = FakeHost([{'start_status': 1, 'start_says': 'sudo: bad: %s rejected' % PASSWORD}])
        _, summary = self.go(host, cycles=2)
        self.assertEqual(summary['stopped'], 'start_failed')
        self.assertIn(cycle.REDACTED, summary['first_failure']['detail'])
        self.assertNotIn('correct horse', self.everything_written(summary))

    def test_a_wrong_password_stops_the_run_at_the_first_trial(self):
        host = FakeHost(environ={'UNOQ_SUDO': 'not it'})
        status, summary = self.go(host, cycles=3)
        self.assertEqual((status, summary['stopped'], summary['cycles_passed']), (1, 'start_failed', 0))
        self.assertNotIn('not it', self.everything_written(summary))

    def test_an_unset_or_empty_variable_is_refused_before_anything_is_run(self):
        for environ in ({}, {'UNOQ_SUDO': ''}):
            host = FakeHost(environ=environ)
            status, refusal = self.go(host)
            self.assertEqual((status, refusal), (2, {'error': 'password-env-unset', 'option': '--password-env'}))
            self.assertEqual(host.calls, [])
            self.assertFalse(self.out.exists())

    def test_there_is_no_option_that_takes_the_password(self):
        for flag in ('--password', '--sudo-password'):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                cycle.parse(self.argv(extra=[flag, PASSWORD]))
        a = cycle.parse(self.argv())
        self.assertEqual(a.password_env, 'UNOQ_SUDO')
        self.assertNotIn(PASSWORD, repr(vars(a)))

    def test_an_internal_error_does_not_carry_it(self):
        class Broken(FakeHost):
            def run(self, argv, stdin=None, timeout=None):
                if stdin:
                    raise RuntimeError('could not send %r' % stdin)
                return super().run(argv, stdin, timeout)

        status, refusal = self.go(Broken())
        self.assertEqual((status, refusal['error']), (2, 'internal-error'))
        self.assertIn('RuntimeError', refusal['detail'])
        self.assertNotIn('correct horse', self.everything_written(refusal))


class Refusals(CycleTest):
    def test_an_existing_output_directory(self):
        self.out.mkdir()
        (self.out / 'kept').write_text('as it was')
        host = FakeHost()
        status, refusal = self.go(host)
        self.assertEqual((status, refusal), (2, {'error': 'out-exists', 'out': str(self.out)}))
        self.assertEqual(host.calls, [])  # not even `adb devices`
        self.assertEqual([(p.name, p.read_text()) for p in self.out.iterdir()], [('kept', 'as it was')])

    def test_an_output_path_that_cannot_be_created(self):
        self.out.parent.joinpath('file').write_text('')
        self.out = self.out.parent / 'file' / 'run'
        host = FakeHost()
        status, refusal = self.go(host)
        self.assertEqual((status, refusal['error']), (2, 'out-unwritable'))
        self.assertEqual(host.starts(), [])

    def test_adb_that_does_not_answer(self):
        host = FakeHost(adb_status=1)
        status, refusal = self.go(host)
        self.assertEqual((status, refusal['error']), (2, 'adb-unavailable'))
        self.assertIn('cannot connect', refusal['detail'])
        self.assertFalse(self.out.exists())
        self.assertEqual(host.starts(), [])

    def test_a_board_that_is_not_there(self):
        for listed_as in ('offline', 'unauthorized', None):
            host = FakeHost(listed_as=listed_as)
            if listed_as is None:
                host.gone_from, host.back_at = 0, float('inf')
            status, refusal = self.go(host)
            self.assertEqual((status, refusal), (2, {'error': 'device-not-found', 'serial': SERIAL}))
            self.assertFalse(self.out.exists())
            self.assertEqual(host.starts(), [])

    def test_another_boards_serial_is_not_this_one(self):
        self.assertTrue(cycle.listed('List of devices attached\nAB12\tdevice\n', 'AB12'))
        for text in ('List of devices attached\nAB123\tdevice\n', 'AB12\toffline\n', 'XAB12\tdevice\n', '',
                     'AB12 device extra\n'):
            self.assertFalse(cycle.listed(text, 'AB12'), text)


class TheRealHost(unittest.TestCase):
    """cycle.Host itself, on commands that are not adb, and the script as a child with no adb to find."""

    def test_run_reports_status_output_timeout_and_a_missing_program(self):
        host = cycle.Host()
        r = host.run([sys.executable, '-c', 'import sys; print(sys.stdin.read() + "!"); sys.exit(3)'], stdin='in')
        self.assertEqual((r.status, r.stdout.strip(), r.timed_out), (3, 'in!', False))
        r = host.run([sys.executable, '-c', 'import sys; print(repr(sys.stdin.read()))'])
        self.assertEqual(r.stdout.strip(), "''")
        r = host.run([sys.executable, '-c', 'import time; time.sleep(30)'], timeout=0.2)
        self.assertEqual((r.status, r.timed_out), (None, True))
        r = host.run([os.path.join(os.sep, 'no', 'such', 'program')])
        self.assertEqual((r.status, r.timed_out), (None, False))
        self.assertIn('FileNotFoundError', r.stderr)

    def test_a_command_given_nothing_to_send_does_not_read_this_process_stdin(self):
        # Our stdin is made a pipe nobody writes to: a child that inherited it would wait on it until the timeout.
        r, w = os.pipe()
        saved = os.dup(0)
        try:
            os.dup2(r, 0)
            result = cycle.Host().run([sys.executable, '-c', 'import sys; print(repr(sys.stdin.read()))'], timeout=20)
        finally:
            os.dup2(saved, 0)
            for fd in (saved, r, w):
                os.close(fd)
        self.assertEqual((result.timed_out, result.stdout.strip()), (False, "''"))

    def child(self, out, environ):
        # PATH holds nothing, so no adb can be found whatever this run does: the bench's board is not to be reached.
        with tempfile.TemporaryDirectory() as empty:
            env = dict(environ, PATH=empty)
            return subprocess.run([sys.executable, str(CYCLE), 's2idle', '--serial', SERIAL, '--cycles', '2',
                                   '--out', str(out), '--trial-py', '/x/trial.py', '--password-env', 'UNOQ_SUDO'],
                                  env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True, timeout=60)

    def test_refusals_as_a_child_process(self):
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / 'run'
            p = self.child(out, {})
            self.assertEqual((p.returncode, p.stderr), (2, ''))
            self.assertEqual(json.loads(p.stdout)['error'], 'password-env-unset')
            p = self.child(out, {'UNOQ_SUDO': PASSWORD})
            self.assertEqual((p.returncode, p.stderr), (2, ''))
            refusal = json.loads(p.stdout)
            self.assertEqual(refusal['error'], 'adb-unavailable')  # there is no adb on that PATH
            self.assertNotIn('correct horse', p.stdout)
            self.assertFalse(out.exists())
            out.mkdir()
            p = self.child(out, {'UNOQ_SUDO': PASSWORD})
            self.assertEqual((p.returncode, p.stderr, json.loads(p.stdout)['error']), (2, '', 'out-exists'))


if __name__ == '__main__':
    unittest.main()
