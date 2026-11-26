"""host/cycle.py's SSH control path and its pass-through of trial.py options, against fakes (issue #61).

No ssh, scp or adb command is run and no board is reached by anything here.
FakeSsh stands in for the one class through which cycle.py runs a command: it
answers the four commands cycle.py sends through `unoq-ssh.sh` as a board
that stops answering a second after a trial starts, answers again 22 s after
it and has the verdict 26 s after it, with no reboot. Those figures, the 8 s
an unanswered ssh costs, the addresses (192.0.2.0/24, reserved for
documentation) and the boot IDs are made up. `unoq-ssh.sh` itself is not run:
the last test class runs cycle.py's real command runner against a stand-in
script written here, which is not ssh either. What the UNO Q does is in
docs/VALIDATION.md; that `sudo -S` takes the password from an SSH session
with no terminal is not shown by a fake.

Since issue #81 FakeSsh also answers `systemctl is-active` about the trial's
unit, the second read of the record and `sudo journalctl`, as FakeHost does
over adb; the unit is `active` until the verdict is written, and the journal's
text is made up.
"""
import contextlib
import io
import json
import os
import pathlib
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest

from test_cycle import CYCLE, JOURNAL, PASSWORD, SERIAL, WHY_STOPPED, CycleTest, FakeHost, cycle, stopped, verdict

BOARD = '192.0.2.77'
CLIENT = '192.0.2.10'
SCRIPT = str(cycle.SSH_SCRIPT)
PROBE = 'echo "$SSH_CONNECTION"'
MCU = ['--probe', 'rpc', '--arm-ms', '20000', '--uart-wakeup', 'enabled']  # the options of the run of 2026-11-16


def tar_of(name, files, extra=()):
    """A tar as `tar -C parent -cf - name` writes one: the directory, then its files. `extra` adds members as given."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tar:
        d = tarfile.TarInfo(name)
        d.type, d.mode = tarfile.DIRTYPE, 0o755
        tar.addfile(d)
        for leaf, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name + '/' + leaf)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info, data in extra:
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    return buf.getvalue()


class FakeSsh(cycle.Host):
    """A board reached through unoq-ssh.sh. `script[i]` changes what cycle i+1 does; cycles beyond it behave."""

    def __init__(self, script=(), *, environ=None, probe_status=0, probe_says=None, probe_stderr='', clock_moves=True):
        self.script = list(script)
        self.environ = {'UNOQ_SUDO': PASSWORD} if environ is None else environ
        self.probe_status, self.clock_moves = probe_status, clock_moves
        self.probe_says = '%s 50000 %s 22\n' % (CLIENT, BOARD) if probe_says is None else probe_says
        self.t, self.calls, self.slept, self.started_at, self.remote = 1000.0, [], [], [], {}
        self.probe_stderr, self.notes = probe_stderr, []

    def note(self, text):
        self.notes.append(text)

    def step(self, index):
        base = dict(quiet_from=1.0, quiet_until=22.0, verdict_after=26.0, answers_again=True, start_status=0,
                    start_says='', start_hangs=False, pull_status=0, pull_hangs=False, verdict=verdict(),
                    boot_id='boot-A', extra=(), interrupt=False, files=None, cat_cost=0.0, ends_after=None,
                    no_record=False, unit_says=None, journal=JOURNAL, journal_status=0, finishes_when_asked=False)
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

    def spend(self, seconds):
        if self.clock_moves:
            self.t += seconds

    def quiet(self):
        """Whether the board is not answering ssh now: asleep, or never back."""
        if not self.started_at:
            return False
        step, since = self.step(len(self.started_at) - 1), self.t - self.started_at[-1]
        return since >= step['quiet_from'] and (since < step['quiet_until'] or not step['answers_again'])

    def files(self, path):
        step, since = self.remote[path], self.t - self.remote[path]['at']
        if step['files'] is not None:
            return step['files']
        lines = [json.dumps({'type': 'start'})]
        if self.has_verdict(step):
            lines.append(json.dumps(step['verdict']))
        files = {'trial.ndjson': '\n'.join(lines) + '\n', 'suspend.err': ''}
        if step['boot_id']:
            files['suspend.json'] = json.dumps({'phase': 'before', 'boot_id': step['boot_id']}) + '\n'
        return files

    def has_verdict(self, step):
        return (step['ends_after'] is None and step['verdict'] is not None
                and self.t - step['at'] >= step['verdict_after'])

    def unit_state(self, step):
        """What `systemctl is-active` prints about the trial's unit: `active` until the verdict or the unit's end."""
        if step['unit_says'] is not None:
            return step['unit_says']
        if step['finishes_when_asked']:  # the verdict is written as the question is asked
            step['verdict_after'] = self.t - step['at']
        ended = step['ends_after'] is not None and self.t - step['at'] >= step['ends_after']
        return 'inactive' if ended or self.has_verdict(step) else 'active'

    def step_of_unit(self, unit):
        return next(s for s in self.remote.values() if s['unit'] == unit)

    def run(self, argv, stdin=None, timeout=None, env=None, binary=False):
        self.calls.append({'argv': list(argv), 'stdin': stdin, 'timeout': timeout, 'env': env, 'binary': binary,
                           't': self.t})
        assert argv[0] == SCRIPT and len(argv) == 2, argv  # nothing but the script, and one string for the board's shell
        command = argv[1]
        self.spend(0.05)
        empty = b'' if binary else ''
        if command == PROBE:
            if self.probe_status is None:
                return cycle.Result(None, stderr='FileNotFoundError: no such script')
            if self.probe_status != 0:
                return cycle.Result(self.probe_status, '', 'unoq-ssh: no address for the board.')
            return cycle.Result(0, self.probe_says, self.probe_stderr)
        if command.startswith('sudo ') and 'journalctl' in shlex.split(command):
            if self.quiet():
                self.spend(8.0)
                return cycle.Result(255, '', 'ssh: connect to host %s port 22: Operation timed out' % BOARD)
            words = shlex.split(command)
            assert words[:4] == ['sudo', '-S', '-p', ''] and stdin == PASSWORD + '\n', command
            step = self.step_of_unit(words[words.index('--unit') + 1])
            return cycle.Result(step['journal_status'], step['journal'], '')
        if command.startswith('sudo '):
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
            words = shlex.split(command)
            self.remote[words[words.index('--out') + 1]] = dict(step, at=self.t, unit=words[words.index('--unit') + 1])
            return cycle.Result(0, 'Running as unit: run-r0.service\n')
        if self.quiet():
            self.spend(8.0)
            return cycle.Result(255, empty, 'ssh: connect to host %s port 22: Operation timed out' % BOARD)
        words = shlex.split(command)
        if words[:2] == ['systemctl', 'is-active']:
            assert len(words) == 3 and stdin is None, command
            state = self.unit_state(self.step_of_unit(words[2]))
            return cycle.Result(0 if state == 'active' else 3, state + '\n')
        if words[0] == 'test':
            assert words[:3] == ['test', '!', '-e'] and words[4:6] == ['||', 'cat'] and words[3] == words[6], command
            path = words[3][:-len('/trial.ndjson')]
            return cycle.Result(0, '' if self.remote[path]['no_record'] else self.files(path)['trial.ndjson'])
        if words[0] == 'cat':
            path = words[1][:-len('/trial.ndjson')]
            assert words[1].endswith('/trial.ndjson') and path in self.remote, command
            self.spend(self.remote[path]['cat_cost'])
            if self.remote[path]['no_record']:
                return cycle.Result(1, '', 'cat: %s: No such file or directory' % words[1])
            return cycle.Result(0, self.files(path)['trial.ndjson'])
        assert words[:2] == ['tar', '-C'] and words[3:5] == ['-cf', '-'] and binary, command
        path = words[2].rstrip('/') + '/' + words[5]
        step = self.remote[path]
        if step['pull_hangs']:
            return cycle.Result(None, timed_out=True)
        if step['pull_status'] != 0:
            return cycle.Result(step['pull_status'], b'', 'tar: %s: Cannot open: No such file or directory' % words[5])
        return cycle.Result(0, tar_of(words[5], self.files(path), step['extra']))

    def starts(self):
        return [c for c in self.calls if c['argv'][1].startswith('sudo ') and 'systemd-run' in c['argv'][1]]

    def questions(self):
        """The requests about the trial's unit: `systemctl is-active`, the second read and the journal."""
        return [c for c in self.calls if c['argv'][1].startswith(('systemctl ', 'test ')) or 'journalctl' in c['argv'][1]]

    def pulls(self):
        return [c for c in self.calls if c['argv'][1].startswith('tar ')]


class SshTest(CycleTest):
    def argv(self, cycles=3, extra=(), serial=None):
        words = ['s2idle', '--control', 'ssh', '--cycles', str(cycles), '--out', str(self.out),
                 '--trial-py', '/home/arduino/eel/trial.py', '--password-env', 'UNOQ_SUDO', *extra]
        return words + (['--serial', serial] if serial else [])


class ACompletedRunOverSsh(SshTest):
    def test_every_cycle_passes_and_the_summary_says_how_it_was_driven(self):
        host = FakeSsh()
        status, summary = self.go(host, cycles=3)
        self.assertEqual(status, 0)
        self.assertEqual((summary['cycles_requested'], summary['cycles_attempted'], summary['cycles_passed']), (3, 3, 3))
        self.assertTrue(summary['pass'])
        self.assertEqual((summary['control'], summary['reboot_between_trials'], summary['host']), ('ssh', False, BOARD))
        self.assertEqual((summary['same_boot'], summary['boot_ids']), (True, ['boot-A']))
        self.assertIsNone(summary['serial'])
        self.assertEqual(summary['trial_options'], [])
        self.assertEqual(len(host.starts()), 3)
        self.assertEqual(json.loads((self.out / 'summary.json').read_text()), summary)

    def test_the_trial_is_started_detached_and_is_not_told_to_reboot(self):
        host = FakeSsh()
        self.go(host, cycles=1, extra=['--alarm-s', '25', '--observe-s', '15', '--remote-dir', '/data/my trials/'])
        name = self.lines()[0]['name']
        self.assertEqual(shlex.split(host.starts()[0]['argv'][1]),
                         ['sudo', '-S', '-p', '', 'systemd-run', '--unit', 'eel-trial-%s.service' % name, '--collect',
                          'python3', '/home/arduino/eel/trial.py',
                          's2idle', '--out', '/data/my trials/' + name, '--alarm-s', '25', '--observe-s', '15'])
        self.assertEqual(shlex.split(host.pulls()[0]['argv'][1]), ['tar', '-C', '/data/my trials', '-cf', '-', name])

    def test_a_remote_directory_that_is_the_root_is_still_a_directory(self):
        host = FakeSsh()
        status, _ = self.go(host, cycles=1, extra=['--remote-dir', '/'])
        self.assertEqual((status, shlex.split(host.pulls()[0]['argv'][1])[:3]), (0, ['tar', '-C', '/']))

    def test_nothing_but_the_script_is_run_and_never_adb(self):
        host = FakeSsh()
        self.go(host, cycles=2, extra=['--trial-timeout-s', '200'])
        for c in host.calls:
            self.assertEqual(c['argv'][0], SCRIPT)  # FakeSsh.run asserts it too; an adb command would have failed there
            self.assertNotIn('adb', c['argv'][1])
            self.assertIsNotNone(c['timeout'], c['argv'])
            self.assertTrue(0 < c['timeout'] <= 200, c)

    def test_the_address_is_found_once_and_every_later_command_is_held_to_it(self):
        host = FakeSsh()
        self.go(host, cycles=2)
        self.assertEqual([c['argv'][1] for c in host.calls].count(PROBE), 1)
        self.assertEqual(host.calls[0]['argv'][1], PROBE)
        self.assertNotIn('UNOQ_HOST', host.calls[0]['env'] or {})  # the first is the script's own lookup
        for c in host.calls[1:]:
            self.assertEqual(c['env'], {'UNOQ_HOST': BOARD}, c['argv'])

    def test_an_address_the_operator_gave_is_the_one_used(self):
        host = FakeSsh(environ={'UNOQ_SUDO': PASSWORD, 'UNOQ_HOST': 'unoq.example'}, probe_says='\n')
        status, summary = self.go(host, cycles=1)
        self.assertEqual((status, summary['host']), (0, 'unoq.example'))
        for c in host.calls[1:]:
            self.assertEqual(c['env']['UNOQ_HOST'], 'unoq.example')

    def test_a_serial_is_optional_and_names_the_boards_key_and_remembered_address(self):
        host = FakeSsh()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = cycle.main(self.argv(1, serial=SERIAL), host)
        self.assertEqual((status, json.loads(buf.getvalue())['serial']), (0, SERIAL))
        self.assertEqual(host.calls[0]['env'], {'UNOQ_SERIAL': SERIAL})
        for c in host.calls[1:]:
            self.assertEqual(c['env'], {'UNOQ_SERIAL': SERIAL, 'UNOQ_HOST': BOARD})

    def test_what_the_script_says_while_finding_the_board_is_passed_on_once_and_is_not_in_the_summary(self):
        said = 'unoq-ssh: nothing is remembered under UNOQ_SERIAL=%s; using the address %s' % (SERIAL, BOARD)
        host = FakeSsh(probe_stderr=said + '\n')
        status, summary = self.go(host, cycles=2)  # go() has asserted that stdout is still the one JSON object
        self.assertEqual((status, host.notes), (0, [said]))
        self.assertNotIn('nothing is remembered', self.everything_written(summary))
        quiet = FakeSsh()
        self.out = self.out.parent / 'quiet'
        self.go(quiet, cycles=1)
        self.assertEqual(quiet.notes, [])

    def test_a_note_never_carries_the_password_and_is_never_long(self):
        host = FakeSsh(probe_stderr='warning: %s %s\n' % (PASSWORD, 'x' * 2000))
        self.go(host, cycles=1)
        self.assertEqual(len(host.notes), 1)
        self.assertNotIn('correct horse', host.notes[0])
        self.assertLessEqual(len(host.notes[0]), cycle.CHARS_KEPT)

    def test_each_record_is_copied_whole_into_its_own_new_directory(self):
        self.go(FakeSsh(), cycles=3)
        dirs = sorted(p.name for p in self.out.iterdir() if p.is_dir())
        self.assertEqual(len(dirs), 3)
        self.assertEqual(dirs, [line['dir'] for line in self.lines()])
        for d in dirs:
            self.assertEqual(sorted(p.name for p in (self.out / d).iterdir()),
                             ['suspend.err', 'suspend.json', 'trial.ndjson'])
            self.assertEqual(cycle.verdict_of(self.out / d / 'trial.ndjson')['pass'], True)

    def test_the_times_reported_are_to_the_verdict_and_there_is_no_drop_or_return(self):
        _, summary = self.go(FakeSsh([{'verdict': verdict(suspended_s=19.4)}]), cycles=2)
        self.assertEqual([t['estimated_suspended_s'] for t in summary['trials']], [19.4, 18.2])
        for t in summary['trials']:
            # The fake has its verdict 26 s after the start; an unanswered poll costs 8 s and the interval is 2 s.
            self.assertTrue(26 <= t['time_to_verdict_s'] < 37, t)
            self.assertEqual((t['time_to_drop_s'], t['time_to_return_s']), (None, None))
            self.assertEqual(t['boot_id'], 'boot-A')
        self.assertIs(self.lines()[0]['device_returned'], True)

    def test_the_line_is_on_disk_before_the_next_trial_starts(self):
        seen, out = [], self.out

        class Watching(FakeSsh):
            def run(self, argv, **kw):
                if argv[1].startswith('sudo '):
                    f = out / 'cycles.ndjson'
                    seen.append(len(f.read_text().splitlines()) if f.exists() else 0)
                return super().run(argv, **kw)

        self.go(Watching(), cycles=3)
        self.assertEqual(seen, [0, 1, 2])

    def test_the_settling_time_runs_from_the_copy_to_the_next_start(self):
        host = FakeSsh()
        self.go(host, cycles=3, extra=['--settle-s', '5'])
        gaps = [s['t'] - (p['t'] + 0.05) for s, p in zip(host.starts()[1:], host.pulls())]
        self.assertEqual([round(g, 6) for g in gaps], [5, 5])

    def test_the_password_goes_to_sudo_on_stdin_and_nowhere_else(self):
        host = FakeSsh()
        _, summary = self.go(host, cycles=2)
        for c in host.calls:
            self.assertNotIn(PASSWORD, ' '.join(c['argv']))
            self.assertNotIn(PASSWORD, json.dumps(c['env']))
            self.assertEqual(c['stdin'], PASSWORD + '\n' if c['argv'][1].startswith('sudo ') else None)
        self.assertNotIn('correct horse', self.everything_written(summary))

    def test_no_more_trials_than_asked_for(self):
        for n in (1, 2, 5):
            with self.subTest(cycles=n), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                host = FakeSsh()
                _, summary = self.go(host, cycles=n)
                self.assertEqual((len(host.starts()), summary['cycles_attempted']), (n, n))


class WhetherTheTrialsSharedABoot(SshTest):
    def test_a_boot_that_changed_between_trials_is_reported_and_does_not_stop_the_run(self):
        host = FakeSsh([{}, {'boot_id': 'boot-B'}, {'boot_id': 'boot-B'}])
        status, summary = self.go(host, cycles=3)
        self.assertEqual((status, summary['cycles_passed']), (0, 3))
        self.assertEqual((summary['same_boot'], summary['boot_ids']), (False, ['boot-A', 'boot-B']))
        self.assertEqual([t['boot_id'] for t in summary['trials']], ['boot-A', 'boot-B', 'boot-B'])

    def test_a_trial_whose_record_names_no_boot_leaves_it_unsaid(self):
        _, summary = self.go(FakeSsh([{}, {'boot_id': None}]), cycles=2)
        self.assertEqual((summary['same_boot'], summary['boot_ids']), (None, ['boot-A']))
        self.assertIsNone(summary['trials'][1]['boot_id'])

    def test_two_boots_are_two_boots_whatever_else_is_missing(self):
        _, summary = self.go(FakeSsh([{}, {'boot_id': None}, {'boot_id': 'boot-C'}]), cycles=3)
        self.assertIs(summary['same_boot'], False)

    def test_over_adb_each_trial_is_on_a_boot_of_its_own(self):
        host = FakeHost()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = cycle.main(CycleTest.argv(self, 3), host)
        summary = json.loads(buf.getvalue())
        self.assertEqual((status, summary['control'], summary['reboot_between_trials']), (0, 'adb', True))
        self.assertEqual((summary['same_boot'], summary['boot_ids']), (False, ['boot-001', 'boot-002', 'boot-003']))
        self.assertEqual((summary['serial'], summary['host']), (SERIAL, None))
        for t in summary['trials']:
            self.assertIsNone(t['time_to_verdict_s'])

    def test_the_boot_is_read_from_the_before_record(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 'suspend.json'
            self.assertIsNone(cycle.boot_of(p))
            p.write_text('not json\n[1]\n{"phase": "after", "boot_id": "later"}\n{"phase": "before", "boot_id": 7}\n')
            self.assertIsNone(cycle.boot_of(p))
            p.write_text('{"phase": "before", "boot_id": "b1"}\n{"phase": "after", "boot_id": "b2"}\n')
            self.assertEqual(cycle.boot_of(p), 'b1')


class StopConditionsOverSsh(SshTest):
    def stopped_at_two(self, step, **extra):
        host = FakeSsh([{}, step])
        status, summary = self.go(host, cycles=5, **extra)
        self.assertEqual(status, 1)
        self.assertFalse(summary['pass'])
        self.assertEqual((summary['cycles_requested'], summary['cycles_attempted'], summary['cycles_passed']), (5, 2, 1))
        self.assertEqual(len(host.starts()), 2, 'a trial was started after the one that stopped the run')
        self.assertEqual(summary['first_failure']['cycle'], 2)
        self.assertEqual([line['outcome'] for line in self.lines()], ['pass', summary['stopped']])
        self.assertEqual(summary['first_failure']['outcome'], summary['stopped'])
        self.assertNotIn('error', summary)
        return summary, host

    def test_a_verdict_that_is_not_pass(self):
        failed = verdict(False, failed=('mcu_fired_once',), suspended_s=59.8)
        failed['checks']['mcu_fired_once'] = False
        summary, _ = self.stopped_at_two({'verdict': failed})
        self.assertEqual((summary['stopped'], summary['first_failure']['failed_checks']), ('verdict_fail', ['mcu_fired_once']))
        self.assertTrue((self.out / self.lines()[1]['dir'] / 'trial.ndjson').is_file())  # the failed record is kept

    def test_a_trial_that_stopped_before_the_suspend_says_why_on_this_path_too(self):
        summary, _ = self.stopped_at_two({'verdict': stopped()})  # issue #79: the verdict's reading is one for both paths
        self.assertEqual((summary['stopped'], summary['first_failure']['detail']), ('verdict_fail', WHY_STOPPED))
        self.assertIn('rpc_probe_before', summary['first_failure']['failed_checks'])

    def test_the_board_does_not_answer_again(self):
        summary, host = self.stopped_at_two({'answers_again': False}, extra=['--trial-timeout-s', '120'])
        failure = summary['first_failure']
        self.assertEqual((summary['stopped'], failure['phase'], failure['device_returned']), ('timed_out', 'wait_verdict', False))
        self.assertIs(summary['timed_out'], True)
        self.assertTrue(120 <= host.t - host.starts()[1]['t'] < 129, host.t - host.starts()[1]['t'])
        self.assertEqual(len(host.pulls()), 1)  # cycle 1's only
        for c in host.calls:
            self.assertGreater(c['timeout'], 0, c)  # nothing is asked once the time is up

    def test_the_board_answers_and_no_verdict_comes(self):
        summary, host = self.stopped_at_two({'verdict': None}, extra=['--trial-timeout-s', '90'])
        failure = summary['first_failure']
        self.assertEqual((summary['stopped'], failure['phase'], failure['device_returned']), ('timed_out', 'wait_verdict', True))
        self.assertEqual(len(host.pulls()), 1)
        self.assertIsNone(summary['trials'][1]['time_to_verdict_s'])

    def test_an_unanswered_poll_is_not_a_verdict_and_not_the_end(self):
        # Quiet for 60 s of a 100 s limit: every poll in between exits 255, and the run goes on to the verdict.
        host = FakeSsh([{'quiet_until': 60.0, 'verdict_after': 61.0}])
        status, summary = self.go(host, cycles=1, extra=['--trial-timeout-s', '100'])
        self.assertEqual(status, 0)
        self.assertTrue(61 <= summary['trials'][0]['time_to_verdict_s'] < 72)

    def test_the_start_command_fails_or_does_not_return(self):
        summary, _ = self.stopped_at_two({'start_status': 1, 'start_says': 'Failed to start transient service unit'})
        self.assertEqual(summary['stopped'], 'start_failed')
        self.assertIn('Failed to start transient service unit', summary['first_failure']['detail'])
        with tempfile.TemporaryDirectory() as d:
            self.out = pathlib.Path(d) / 'run'
            summary, _ = self.stopped_at_two({'start_hangs': True})
            self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'start'))

    def test_a_wrong_password_stops_the_run_at_the_first_trial(self):
        host = FakeSsh(environ={'UNOQ_SUDO': 'not it'})
        status, summary = self.go(host, cycles=3)
        self.assertEqual((status, summary['stopped'], summary['cycles_passed']), (1, 'start_failed', 0))
        self.assertNotIn('not it', self.everything_written(summary))

    def test_the_record_cannot_be_copied(self):
        summary, _ = self.stopped_at_two({'pull_status': 2})
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('pull_failed', 'pull'))
        self.assertIn('Cannot open', summary['first_failure']['detail'])
        self.assertIsNone(self.lines()[1]['dir'])
        with tempfile.TemporaryDirectory() as d:
            self.out = pathlib.Path(d) / 'run'
            summary, _ = self.stopped_at_two({'pull_hangs': True})
            self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'pull'))
            self.assertIs(summary['first_failure']['device_returned'], True)

    def test_the_timeout_runs_from_the_start_command_through_the_copy(self):
        host = FakeSsh()
        self.go(host, cycles=1, extra=['--trial-timeout-s', '200'])
        self.assertAlmostEqual(host.pulls()[0]['timeout'], host.starts()[0]['t'] + 200 - host.pulls()[0]['t'], places=6)

    def test_no_poll_is_given_longer_than_the_time_the_trial_has_left(self):
        host = FakeSsh()
        self.go(host, cycles=2, extra=['--trial-timeout-s', '40', '--alarm-s', '20', '--observe-s', '5'])
        ends = [s['t'] for s in host.starts()[1:]] + [float('inf')]
        for start, end in zip(host.starts(), ends):
            polls = [c for c in host.calls if c['argv'][1].startswith('cat ') and start['t'] < c['t'] < end]
            self.assertTrue(polls)
            for c in polls:
                self.assertLessEqual(c['timeout'], start['t'] + 40 - c['t'] + 1e-6, c)
                self.assertLessEqual(c['timeout'], cycle.COMMAND_CAP_S)
            self.assertLess(min(c['timeout'] for c in polls), cycle.COMMAND_CAP_S)  # the limit bit, in this run

    def test_a_board_still_quiet_when_the_time_is_up_is_not_asked_again(self):
        # Quiet until 26 s of a 30 s limit: the poll begun at about 25.1 s costs 8 s and returns after the limit.
        summary, host = self.stopped_at_two({'quiet_until': 26.0}, extra=['--trial-timeout-s', '30', '--alarm-s', '10',
                                                                         '--observe-s', '5'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_verdict'))
        self.assertEqual(len(host.pulls()), 1)

    def test_a_verdict_seen_after_the_time_is_up_is_not_copied(self):
        # Each answered poll takes 10 s here: the one that returns the verdict began inside the 30 s and ends past it.
        # The board never sleeps, so that the questions about the unit between polls (#81) cost no 8 s unanswered.
        summary, host = self.stopped_at_two({'cat_cost': 10.0, 'quiet_from': 100.0}, extra=['--trial-timeout-s', '30', '--alarm-s', '10',
                                                                      '--observe-s', '5'])
        self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'pull'))
        self.assertGreater(summary['trials'][1]['time_to_verdict_s'], 30)
        self.assertEqual(len(host.pulls()), 1)  # cycle 1's only

    def test_an_archive_that_reaches_outside_the_trials_directory_is_refused(self):
        second = '2026-01-01T000001Z-s2idle-rtc20-cycle002'  # the fake's stamp counts the trials started before it
        outside = tarfile.TarInfo('../escaped.txt')
        outside.size = 2
        absolute = tarfile.TarInfo('/tmp/eel-escaped.txt')
        absolute.size = 2
        link = tarfile.TarInfo(second + '/link')
        link.type, link.linkname = tarfile.SYMTYPE, '/etc/passwd'
        nested = tarfile.TarInfo(second + '/../../escaped.txt')
        nested.size = 2
        for info, data in ((outside, b'no'), (absolute, b'no'), (link, None), (nested, b'no')):
            with self.subTest(member=info.name), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                summary, _ = self.stopped_at_two({'extra': [(info, data)]})
                self.assertEqual(self.lines()[1]['name'], second)
                self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('pull_failed', 'pull'))
                self.assertIn('unexpected', summary['first_failure']['detail'])
                self.assertEqual(list(pathlib.Path(d).rglob('escaped.txt')), [])
                self.assertFalse(pathlib.Path('/tmp/eel-escaped.txt').exists())
                self.assertEqual([p for p in self.out.rglob('*') if p.is_symlink()], [])

    def test_bytes_that_are_no_archive(self):
        self.assertRaises(ValueError, cycle.unpack, b'', 'n', self.out)
        self.assertRaises(ValueError, cycle.unpack, b'Welcome to the board\n', 'n', self.out)
        self.assertRaises(ValueError, cycle.unpack, tar_of('other', {'trial.ndjson': ''}), 'n', self.out)
        nothing = io.BytesIO()
        tarfile.open(fileobj=nothing, mode='w').close()
        self.assertRaises(ValueError, cycle.unpack, nothing.getvalue(), 'n', self.out)  # an archive, with no trial in it
        self.assertFalse(self.out.exists())

    def test_the_last_verdict_in_a_record_is_the_verdict(self):
        text = '\n'.join(json.dumps(r) for r in ({'type': 'verdict', 'pass': True}, {'type': 'observe'},
                                                 {'type': 'verdict', 'pass': False}, {'type': 'reboot'}))
        self.assertIs(cycle.verdict_in(text)['pass'], False)
        self.assertIsNone(cycle.verdict_in('{"type": "start"}\n{"type": "verdict", "pass": tr'))  # a line still being written

    def test_an_interrupt_ends_in_a_summary(self):
        host = FakeSsh([{}, {'interrupt': True}])
        status, summary = self.go(host, cycles=5)
        self.assertEqual((status, summary['stopped'], summary['pass']), (1, 'interrupted', False))
        self.assertEqual((summary['cycles_attempted'], summary['cycles_passed'], summary['control']), (2, 1, 'ssh'))

    def test_a_clock_that_stands_still_does_not_make_the_wait_run_for_ever(self):
        host = FakeSsh([{'verdict': None}], clock_moves=False)
        status, summary = self.go(host, cycles=3, extra=['--trial-timeout-s', '100', '--poll-s', '2'])
        self.assertEqual((status, summary['stopped']), (1, 'timed_out'))
        # The probe, the start, and 51 polls of a 100 s limit at 2 s, each one request for the record and, the record
        # holding no verdict, one question about the unit (#81).
        self.assertLessEqual(len(host.calls), 2 + 2 * 51)
        self.assertEqual(len(host.questions()), 51)


class AUnitThatEndsWithNoVerdictOverSsh(SshTest):
    """Issue #81 over SSH: a trial whose unit exits without writing a verdict, on a board that stays awake."""

    ENDS = {'ends_after': 0.5, 'no_record': True, 'quiet_from': 1e9}

    def test_the_issues_case_is_reported_at_once_with_what_the_unit_said(self):
        host = FakeSsh([{}, self.ENDS])
        status, summary = self.go(host, cycles=3)
        failure = summary['first_failure']
        self.assertEqual((status, summary['stopped'], failure['phase'], failure['device_returned']),
                         (1, 'unit_ended', 'wait_verdict', True))
        self.assertEqual(len(host.starts()), 2)
        unit = self.lines()[1]['unit']
        self.assertTrue(failure['detail'].startswith('unit %s is inactive and its record holds no verdict' % unit))
        self.assertIn('FileExistsError', failure['detail'])
        self.assertLess(host.calls[-1]['t'] - host.starts()[1]['t'], 5.0)
        self.assertEqual(len(host.pulls()), 1)

    def test_the_questions_and_what_goes_on_their_stdin(self):
        host = FakeSsh([self.ENDS])
        self.go(host, cycles=1)
        last = host.questions()[-3:]  # before them, the unit was asked about at a poll that found it running
        self.assertEqual({shlex.split(c['argv'][1])[0] for c in host.questions()[:-3]}, {'systemctl'})
        self.assertEqual([shlex.split(c['argv'][1])[:2] for c in last], [['systemctl', 'is-active'], ['test', '!'],
                                                                         ['sudo', '-S']])
        self.assertEqual([c['stdin'] for c in last], [None, None, PASSWORD + '\n'])
        self.assertTrue(all(c['env'] == {'UNOQ_HOST': BOARD} for c in host.questions()))
        self.assertNotIn(PASSWORD, self.everything_written({}))

    def test_a_unit_still_running_or_not_answering_is_not_an_end(self):
        for step in (dict(self.ENDS, unit_says='active'), dict(self.ENDS, unit_says=''),
                     {'verdict': None, 'quiet_from': 1e9}):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as d:
                self.out = pathlib.Path(d) / 'run'
                _, summary = self.go(FakeSsh([step]), cycles=1, extra=['--trial-timeout-s', '60'])
                self.assertEqual((summary['stopped'], summary['first_failure']['phase']), ('timed_out', 'wait_verdict'))

    def test_a_verdict_written_as_the_unit_is_asked_about_is_a_verdict(self):
        host = FakeSsh([{'verdict_after': 1e9, 'finishes_when_asked': True, 'quiet_from': 1e9}])
        status, summary = self.go(host, cycles=1)
        self.assertEqual((status, summary['trials'][0]['outcome']), (0, 'pass'))
        self.assertFalse([c for c in host.questions() if 'journalctl' in c['argv'][1]])

    def test_an_unanswered_poll_asks_nothing_about_the_unit(self):
        host = FakeSsh()
        status, _ = self.go(host, cycles=1)
        self.assertEqual(status, 0)
        start = host.starts()[0]['t']
        for c in host.questions():  # the board is quiet from 1 s to 22 s after the start, in which no poll is answered
            self.assertFalse(1.0 <= c['t'] - start < 22.0 - 8.0, c)
            self.assertEqual(shlex.split(c['argv'][1])[0], 'systemctl')


class RefusalsOverSsh(SshTest):
    def refused(self, host, **kw):
        status, refusal = self.go(host, **kw)
        self.assertEqual(status, 2)
        self.assertEqual(host.starts(), [])
        self.assertFalse(self.out.exists())
        return refusal

    def test_a_board_that_ssh_does_not_reach(self):
        for status in (255, 2):
            refusal = self.refused(FakeSsh(probe_status=status))
            self.assertEqual(refusal['error'], 'ssh-unavailable')
            self.assertIn('no address for the board', refusal['detail'])

    def test_a_script_that_is_not_there(self):
        refusal = self.refused(FakeSsh(probe_status=None))
        self.assertEqual(refusal['error'], 'ssh-unavailable')
        self.assertIn('FileNotFoundError', refusal['detail'])

    def test_a_board_that_does_not_say_where_it_was_reached(self):
        for says in ('', '\n', 'Welcome\n', '%s 50000 %s\n' % (CLIENT, BOARD)):
            refusal = self.refused(FakeSsh(probe_says=says))
            self.assertEqual(refusal['error'], 'ssh-address-unknown')

    def test_the_password_and_the_output_directory_are_checked_before_ssh_is_asked_anything(self):
        host = FakeSsh(environ={})
        self.assertEqual(self.refused(host)['error'], 'password-env-unset')
        self.assertEqual(host.calls, [])
        self.out.mkdir()
        host = FakeSsh()
        status, refusal = self.go(host)
        self.assertEqual((status, refusal['error'], host.calls), (2, 'out-exists', []))

    def test_adb_still_needs_a_serial_and_there_are_two_control_paths(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cycle.parse([w for w in self.argv() if w not in ('--control', 'ssh')])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cycle.parse(self.argv(extra=['--control', 'telnet']))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cycle.parse(self.argv(serial='/dev/cu.usbmodem1'))
        a = cycle.parse(self.argv())
        self.assertEqual((a.control, a.serial, a.ssh_script), ('ssh', None, SCRIPT))
        self.assertEqual(cycle.parse(CycleTest.argv(self)).control, 'adb')  # the default is the path that has run


class TrialOptions(CycleTest):
    """Words after `--` go to trial.py as they are, on either control path."""

    def ssh_argv(self, cycles, extra):
        return SshTest.argv(self, cycles, extra)

    def test_they_follow_the_options_cycle_sets_on_ssh(self):
        host = FakeSsh()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = cycle.main(self.ssh_argv(2, ['--alarm-s', '60', '--observe-s', '2', '--', *MCU]), host)
        summary = json.loads(buf.getvalue())
        self.assertEqual((status, summary['trial_options']), (0, MCU))
        for start in host.starts():
            words = shlex.split(start['argv'][1])
            self.assertEqual(words[words.index('--alarm-s'):], ['--alarm-s', '60', '--observe-s', '2', *MCU])

    def test_they_follow_the_reboot_option_on_adb(self):
        host = FakeHost()
        status, summary = self.go(host, cycles=1, extra=['--alarm-s', '60', '--', *MCU])
        self.assertEqual((status, summary['trial_options']), (0, MCU))
        words = shlex.split(host.starts()[0]['argv'][4])
        self.assertEqual(words[words.index('--observe-s'):], ['--observe-s', '30', '--reboot-if-usb-lost', *MCU])

    def test_a_value_with_a_space_in_it_reaches_the_board_as_one_word(self):
        options = ['--uart-wakeup', 'enabled', '--uart-wakeup-path', '/sys/class/tty/tty HS1/power/wakeup']
        host = FakeHost()
        self.go(host, cycles=1, extra=['--', *options])
        self.assertEqual(shlex.split(host.starts()[0]['argv'][4])[-4:], options)

    def test_without_the_separator_the_command_is_as_it_was_and_trial_py_is_not_consulted(self):
        saved, cycle.TRIAL_PY = cycle.TRIAL_PY, pathlib.Path('/no/such/trial.py')
        self.addCleanup(setattr, cycle, 'TRIAL_PY', saved)
        for argv in (self.argv(), self.argv() + ['--']):
            self.assertEqual(cycle.parse(argv).trial_options, [])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            cycle.parse(self.argv() + ['--', '--probe', 'rpc'])
        self.assertIn('/no/such/trial.py', err.getvalue())  # options that cannot be checked are not sent unchecked

    def refused(self, options, extra=()):
        err, out = io.StringIO(), io.StringIO()
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            cycle.parse(self.argv(extra=[*extra, '--', *options]))
        self.assertEqual((e.exception.code, out.getvalue()), (2, ''), options)  # the parser's: usage on stderr only
        return err.getvalue()

    def test_an_option_cycle_sets_itself_is_refused_in_any_spelling(self):
        for options in (['--out', '/tmp/x'], ['--alarm-s', '5'], ['--alarm-s=5'], ['--observe-s', '0'], ['--obs', '0'],
                        ['--al', '5'], ['--reboot-if-usb-lost'], ['--reboot'], ['--o=/tmp/x'],
                        ['--probe', 'rpc', '--out', '/tmp/x']):
            self.assertIn('sets itself', self.refused(options), options)

    def test_what_trial_py_would_refuse_is_refused_before_any_board_is_asked(self):
        for options, extra, says in (
                (['--arm-ms', '20000'], ['--alarm-s', '60'], '--arm-ms needs --probe rpc'),
                (['--probe', 'rpc', '--arm-ms', '20000'], [], 'must fall before --alarm-s'),  # the default alarm is 20 s
                (['--probe', 'jtag'], [], 'invalid choice'),
                (['--no-such-option'], [], 'unrecognized arguments'),
                (['deep'], [], 'unrecognized arguments'),
                (['--uart-wakeup-path', '/x'], [], '--uart-wakeup-path needs --uart-wakeup'),
                (['--help'], [], 'trial.py'),
                (['--wake-margin-s', '25'], [], '--wake-margin-s'),
                (['--probe', 'rpc', '--arm-ms', '20000', '--arm-burst', '0'], ['--alarm-s', '60'], '--arm-burst'),
                (['--probe', 'rpc', '--arm-burst', '1'], ['--alarm-s', '60'], '--arm-burst needs --arm-ms')):
            message = self.refused(options, extra)
            self.assertIn(says, message, options)
            self.assertIn('trial.py', message, options)
            self.assertEqual(message.count('error: '), 1, message)  # one refusal, cycle.py's, quoting trial.py's reason
        self.assertEqual(cycle.parse(self.argv(extra=['--alarm-s', '60', '--', *MCU])).trial_options, MCU)
        burst = ['--probe', 'rpc', '--arm-ms', '20000', '--arm-burst', '1', '--uart-wakeup', 'enabled']  # issue #98
        self.assertEqual(cycle.parse(self.argv(extra=['--alarm-s', '60', '--', *burst])).trial_options, burst)
        self.assertEqual(cycle.parse(self.argv(extra=['--', '--expect-no-wake'])).trial_options, ['--expect-no-wake'])

    def test_a_refused_option_runs_nothing(self):
        host = FakeSsh()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cycle.main(self.ssh_argv(2, ['--', '--arm-ms', '20000']), host)
        self.assertEqual(host.calls, [])
        self.assertFalse(self.out.exists())


STAND_IN = r'''#!%(python)s
"""Not ssh and not a board: answers cycle.py's four commands from a directory on this machine."""
import os, shlex, subprocess, sys
state = %(state)r
with open(os.path.join(state, 'calls'), 'a') as f:
    f.write(repr((sys.argv[1], os.environ.get('UNOQ_HOST'), os.environ.get('UNOQ_SERIAL'))) + '\n')
command = sys.argv[1]
if command == 'echo "$SSH_CONNECTION"':
    print('192.0.2.10 50000 192.0.2.77 22')
elif command.startswith('sudo '):
    if sys.stdin.read() != %(password)r + '\n':
        sys.exit('sudo: 1 incorrect password attempt')
    words = shlex.split(command)
    out = words[words.index('--out') + 1]
    os.makedirs(out)
    with open(os.path.join(out, 'suspend.json'), 'w') as f:
        f.write('{"phase": "before", "boot_id": "boot-stand-in"}\n')
    with open(os.path.join(out, 'trial.ndjson'), 'wb') as f:
        f.write(b'{"type": "start"}\n\xff not utf-8\n{"type": "verdict", "pass": true, "checks": {}, '
                b'"estimated_suspended_s": 19.4}\n')
else:
    sys.exit(subprocess.call(shlex.split(command)))  # `cat` and `tar`, on this machine's files
'''


class TheRealHostOverAStandInScript(unittest.TestCase):
    """cycle.Host itself: the environment it adds, bytes it must not decode, and a whole run as a child process."""

    def test_run_adds_to_the_environment_and_returns_bytes_when_asked(self):
        host = cycle.Host()
        code = 'import os, sys; sys.stdout.buffer.write(bytes([0, 255, 10]) + os.environ["EEL_T"].encode()); sys.exit(4)'
        r = host.run([sys.executable, '-c', code], env={'EEL_T': 'given'}, binary=True)
        self.assertEqual((r.status, r.stdout, r.stderr), (4, b'\x00\xff\ngiven', ''))
        r = host.run([sys.executable, '-c', 'import os; print(os.environ.get("EEL_T"), bool(os.environ.get("PATH")))'])
        self.assertEqual(r.stdout.strip(), 'None True')  # nothing added, and the rest of the environment is kept
        r = host.run([sys.executable, '-c', 'import os; print(os.environ["EEL_T"], bool(os.environ.get("PATH")))'],
                     env={'EEL_T': 'x'})
        self.assertEqual(r.stdout.strip(), 'x True')
        r = host.run([sys.executable, '-c', 'import time; time.sleep(30)'], timeout=0.2, binary=True)
        self.assertEqual((r.status, r.timed_out), (None, True))

    @unittest.skipUnless(shutil.which('tar') and shutil.which('cat'), 'needs tar and cat on this machine')
    def test_a_run_as_a_child_process_through_a_stand_in_for_the_script(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            script, out, remote = d / 'stand-in.py', d / 'run', d / 'board' / 'eel trials'
            script.write_text(STAND_IN % {'python': sys.executable, 'state': str(d), 'password': PASSWORD})
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
            # PATH holds tar and cat and nothing else: no ssh and no adb can be found, whatever this run does.
            tools = d / 'bin'
            tools.mkdir()
            for tool in ('tar', 'cat'):
                (tools / tool).symlink_to(shutil.which(tool))
            p = subprocess.run([sys.executable, str(CYCLE), 's2idle', '--control', 'ssh', '--ssh-script', str(script),
                                '--cycles', '2', '--out', str(out), '--trial-py', '/x/trial.py',
                                '--password-env', 'UNOQ_SUDO', '--remote-dir', str(remote), '--settle-s', '0',
                                '--poll-s', '0.1', '--alarm-s', '60', '--', *MCU],
                               # COPYFILE_DISABLE: macOS's tar otherwise adds `._name` members for this machine's
                               # extended attributes, which cycle.py refuses as it should. A board's tar has none.
                               env={'UNOQ_SUDO': PASSWORD, 'PATH': str(tools), 'COPYFILE_DISABLE': '1'},
                               stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
            self.assertEqual((p.returncode, p.stderr), (0, ''), p.stdout)
            summary = json.loads(p.stdout)
            self.assertEqual((summary['cycles_passed'], summary['control'], summary['host'], summary['same_boot'],
                              summary['boot_ids'], summary['trial_options']),
                             (2, 'ssh', '192.0.2.77', True, ['boot-stand-in'], MCU))
            for t in summary['trials']:
                copied = out / t['name'] / 'trial.ndjson'
                self.assertEqual(copied.read_bytes(), (remote / t['name'] / 'trial.ndjson').read_bytes())  # byte for byte
            calls = [eval(line) for line in (d / 'calls').read_text().splitlines()]
            self.assertEqual(calls[0][1:], (None, None))
            self.assertTrue(all(c[1] == '192.0.2.77' for c in calls[1:]), calls)
            self.assertNotIn('correct horse', p.stdout + (out / 'cycles.ndjson').read_text() + repr(calls))


if __name__ == '__main__':
    unittest.main()
