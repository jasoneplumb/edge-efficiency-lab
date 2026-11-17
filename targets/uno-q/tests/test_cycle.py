"""host/cycle.py against a fake command runner, a fake clock and a made-up board (issue #14).

No adb command is run and no board is reached by anything here. FakeHost
stands in for everything cycle.py touches outside its output directory: it
answers `adb devices`, `adb shell` and `adb pull` as a board that drops off
USB some seconds after a trial starts and returns after a reboot, and its
clock moves only when the run sleeps or runs a command. The figures in it
(25 s to drop, 70 s to return, 18.2 s suspended) are made up. What the UNO Q
does is in docs/VALIDATION.md; that `adb shell` hands its stdin to `sudo -S`
on the board is not shown by a fake.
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


class FakeHost(cycle.Host):
    """A board on adb. `script[i]` changes what cycle i+1 does; cycles beyond the script behave."""

    def __init__(self, script=(), *, environ=None, listed_as='device', adb_status=0, clock_moves=True):
        self.script = list(script)
        self.environ = {'UNOQ_SUDO': PASSWORD} if environ is None else environ
        self.listed_as, self.adb_status, self.clock_moves = listed_as, adb_status, clock_moves
        self.t, self.calls, self.slept, self.started_at, self.remote = 1000.0, [], [], [], {}
        self.gone_from, self.back_at = None, None

    def step(self, index):
        base = dict(drop_after=25.0, return_after=70.0, drops=True, returns=True, start_status=0, start_says='',
                    start_hangs=False, pull_status=0, pull_hangs=False, record='verdict', verdict=verdict(),
                    devices_fail=False, devices_cost=0.0, interrupt=False, boot_id='boot-%03d' % (index + 1))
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

    def on_usb(self):
        return self.gone_from is None or not self.gone_from <= self.t < self.back_at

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
            if current['devices_fail'] and self.started_at:
                return cycle.Result(None, timed_out=True)
            lines = ['List of devices attached', 'OTHERBOARD\tdevice']
            if self.on_usb():
                lines.append('%s\t%s' % (SERIAL, self.listed_as))
            return cycle.Result(0, '\n'.join(lines) + '\n\n')
        assert argv[:3] == ['adb', '-s', SERIAL], argv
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
            lines = [json.dumps({'type': 'start'}), json.dumps(step['verdict']), json.dumps({'type': 'reboot'})]
            (local / 'trial.ndjson').write_text('\n'.join(lines) + '\n')
            if step['boot_id']:  # as suspend.py's before-record names the boot; each trial here ends in a reboot
                (local / 'suspend.json').write_text(json.dumps({'phase': 'before', 'boot_id': step['boot_id']}) + '\n')
        elif step['record'] == 'no-verdict':
            (local / 'trial.ndjson').write_text(json.dumps({'type': 'start'}) + '\nTraceback (most recent call\n[1]\n')
        return cycle.Result(0, '1 file pulled.\n')

    def starts(self):
        return [c for c in self.calls if c['argv'][3:4] == ['shell']]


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
                if argv[3:4] == ['shell']:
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
                         ['sudo', '-S', '-p', '', 'systemd-run', '--collect', 'python3', '/home/arduino/eel/trial.py',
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
        self.assertLessEqual(len(host.calls), 60)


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
            self.assertEqual(c['stdin'], PASSWORD + '\n' if c['argv'][3:4] == ['shell'] else None)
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
