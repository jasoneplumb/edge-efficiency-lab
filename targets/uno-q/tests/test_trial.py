"""target/trial.py against a fake /sys and a stand-in for suspend.py (issue #29).

Nothing here suspends, sleeps or reboots anything. FakeTarget keeps a small
tree under a temporary directory and imitates what the trial depends on:
suspend.py's two records and exit status, the suspend counters, and the USB
device controller's state. What the UNO Q actually does is in
docs/VALIDATION.md, measured on the board.

The script's own `write` is what runs (issue #54): the fake tree sits under
`os.open`, `os.write` and `os.close` (fake_sysfs.py) and counts each write it
receives, refused ones included, in `target.sysfs.log`.
"""
import contextlib
import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fake_sysfs import FakeSysfs  # noqa: E402

TRIAL = pathlib.Path(__file__).resolve().parents[1] / 'target' / 'trial.py'
spec = importlib.util.spec_from_file_location('trial_under_test', TRIAL)
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


def stats(success, fail):
    return {'success': str(success), 'fail': str(fail)}


class FakeTarget(trial.Target):
    def __init__(self, root, *, exit_status=0, after=True, same_boot=True, suspended_s=18.2,
                 success_after=1, fail_after=0, usb_after='not attached', mem_sleep='s2idle [deep]',
                 alarm_error=None, restore_error=None, refusal=None):
        super().__init__(root / 'sys', root / 'proc')
        self.outcome = dict(exit_status=exit_status, after=after, same_boot=same_boot, suspended_s=suspended_s,
                            success_after=success_after, fail_after=fail_after, usb_after=usb_after, refusal=refusal)
        self.slept, self.rebooted, self.alarm_writes, self.alarm_error = [], 0, [], alarm_error
        self.restore_error = restore_error
        self.sysfs = FakeSysfs(root, self.received)  # the whole tree: --uart-wakeup-path may name a file outside sys/
        for path, text in {
            'sys/power/mem_sleep': mem_sleep, 'sys/power/suspend_stats/success': '0',
            'sys/power/suspend_stats/fail': '0', 'sys/class/rtc/rtc0/wakealarm': '',
            'sys/class/udc/4e00000.usb/state': 'configured', 'proc/uptime': '100.00 50.00',
        }.items():
            p = root / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text + '\n')

    def write(self, path, text):
        with self.sysfs.under(trial):  # the script's own write, with the fake tree under its `os`
            super().write(path, text)

    def received(self, path, text):
        """The kernel's side of one write(2) to the fake /sys."""
        if pathlib.Path(path).name == 'wakealarm':
            if self.alarm_error:
                raise self.sysfs.refusal(self.alarm_error)
            self.alarm_writes.append(text.strip())
        if pathlib.Path(path).name == 'mem_sleep':
            if self.restore_error:
                raise self.sysfs.refusal(self.restore_error)
            self.select(text.strip())  # as the kernel does: the brackets move, the list stays
            return
        FakeSysfs.replace(path, text)

    def select(self, mode):
        p = self.sys / 'power' / 'mem_sleep'
        words = p.read_text().replace('[', '').replace(']', '').split()
        p.write_text(' '.join('[%s]' % w if w == mode else w for w in words) + '\n')

    def sleep(self, seconds):
        self.slept.append(seconds)

    def reboot(self):
        self.rebooted += 1

    def sync(self):
        pass

    def run_suspend(self, mode, stdout, stderr):
        o = self.outcome
        power = self.sys / 'power'
        # suspend.py selects the requested state and leaves it selected.
        self.select(mode)
        stdout.write(json.dumps({'phase': 'before', 'suspend_stats': stats(0, 0)}) + '\n')
        power.joinpath('suspend_stats/success').write_text('%d\n' % o['success_after'])
        power.joinpath('suspend_stats/fail').write_text('%d\n' % o['fail_after'])
        (self.sys / 'class/udc/4e00000.usb/state').write_text(o['usb_after'] + '\n')
        if o['after']:
            stdout.write(json.dumps({'phase': 'after', 'same_boot': o['same_boot'],
                                     'estimated_suspended_s': o['suspended_s'],
                                     'suspend_stats': stats(o['success_after'], o['fail_after'])}) + '\n')
        elif o['refusal']:
            stdout.write(json.dumps(o['refusal']) + '\n')
        else:
            stderr.write('OSError: [Errno 22] Invalid argument\n')
        return o['exit_status']


class TrialTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)

    def trial(self, argv=(), mode='s2idle', **outcome):
        target = FakeTarget(self.root, **outcome)
        out = self.root / 'out'
        args = trial.parse([mode, '--out', str(out), *argv])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = trial.run(args, target)
        log = [json.loads(line) for line in (out / 'trial.ndjson').read_text().splitlines()]
        return status, json.loads(buf.getvalue()), log, target

    def test_a_resumed_suspend_passes_every_check(self):
        status, verdict, log, target = self.trial()
        self.assertEqual(status, 0)
        self.assertTrue(verdict['pass'])
        self.assertTrue(all(verdict['checks'].values()))
        self.assertEqual(verdict['estimated_suspended_s'], 18.2)
        self.assertEqual(log[-1]['type'], 'verdict')
        self.assertEqual(target.alarm_writes, ['0', '+20'])

    def test_the_verdict_on_stdout_is_the_one_on_disk(self):
        _, verdict, log, _ = self.trial()
        self.assertEqual(verdict, log[-1])

    def test_a_refused_suspend_fails_and_names_what_failed(self):
        # What the board did for `deep` on 2026-11-16: exit 1, no after-record, fail counter at 2.
        status, verdict, _, _ = self.trial(mode='deep', exit_status=1, after=False, success_after=0, fail_after=2)
        self.assertEqual(status, 1)
        self.assertFalse(verdict['pass'])
        self.assertFalse(verdict['checks']['suspend_exit_zero'])
        self.assertFalse(verdict['checks']['after_record'])
        self.assertIsNone(verdict['estimated_suspended_s'])

    def test_the_verdict_carries_the_kernels_refusal(self):
        # suspend.py's object since issue #24, for the board's refusal of `deep` (issue #28).
        refusal = {'error': 'suspend-failed', 'mode': 'deep', 'detail': 'OSError: [Errno 22] Invalid argument'}
        _, verdict, log, _ = self.trial(mode='deep', exit_status=1, after=False, success_after=0, fail_after=1,
                                        refusal=refusal)
        self.assertEqual(verdict['suspend_refusal'], refusal)
        self.assertIsNone(verdict['error'])  # the wrapper itself did not fail
        self.assertEqual(log[-1]['suspend_refusal'], refusal)

    def test_a_suspend_that_returned_has_no_refusal(self):
        _, verdict, _, _ = self.trial()
        self.assertIsNone(verdict['suspend_refusal'])

    def test_a_refusal_before_any_record_is_carried_too(self):
        refusal = {'error': 'mode-not-offered', 'mode': 'deep', 'mem_sleep': '[s2idle]', 'state': 'freeze mem'}
        self.assertEqual(trial.judge([refusal], 2)['suspend_refusal'], refusal)

    def test_each_check_can_fail_on_its_own(self):
        cases = {
            'same_boot': dict(same_boot=False),
            'suspended_positive': dict(suspended_s=0.0),
            'success_rose_by_one': dict(success_after=0),
            'fail_unchanged': dict(fail_after=1),
            'suspend_exit_zero': dict(exit_status=1),
        }
        for check, outcome in cases.items():
            with self.subTest(check=check):
                with tempfile.TemporaryDirectory() as d:
                    self.root = pathlib.Path(d)
                    _, verdict, _, _ = self.trial(**outcome)
                    self.assertFalse(verdict['pass'])
                    failed = [k for k, ok in verdict['checks'].items() if not ok]
                    self.assertEqual(failed, [check])

    def test_an_immediate_return_is_not_a_pass(self):
        # A board that tries to suspend and comes straight back is a failure, not a sleep baseline.
        _, verdict, _, _ = self.trial(suspended_s=0.0)
        self.assertFalse(verdict['pass'])

    def test_the_sleep_selection_found_is_put_back(self):
        _, verdict, _, target = self.trial(mode='s2idle')  # the tree starts with deep selected
        self.assertEqual(target.read(target.sys / 'power/mem_sleep'), 's2idle [deep]')
        self.assertEqual(verdict['mem_sleep_end'], 's2idle [deep]')
        self.assertTrue(verdict['checks']['sleep_selection_restored'])

    def test_it_is_put_back_when_the_suspend_fails_too(self):
        _, _, _, target = self.trial(mode='s2idle', exit_status=1, after=False, success_after=0)
        self.assertEqual(target.read(target.sys / 'power/mem_sleep'), 's2idle [deep]')

    def test_a_failed_restore_fails_the_trial(self):
        # The suspend itself resumed cleanly; leaving the board's sleep default changed is still a failure.
        status, verdict, log, target = self.trial(mode='s2idle', restore_error=OSError(5, 'Input/output error'))
        self.assertEqual(status, 1)
        self.assertEqual([k for k, ok in verdict['checks'].items() if not ok], ['sleep_selection_restored'])
        self.assertIn('restore_failed', [r['type'] for r in log])
        self.assertEqual(verdict['mem_sleep_end'], '[s2idle] deep')

    def test_usb_is_observed_and_recorded(self):
        _, verdict, log, target = self.trial(['--observe-s', '15'])
        observed = [r for r in log if r['type'] == 'observe']
        self.assertEqual([r['after_s'] for r in observed], [5, 10, 15])
        self.assertEqual({r['usb_state'] for r in observed}, {'not attached'})
        self.assertEqual(verdict['usb_state_end'], 'not attached')
        self.assertEqual(target.slept, [5, 5, 5])

    def test_a_window_that_is_not_a_multiple_of_the_step_is_not_overshot(self):
        _, _, log, target = self.trial(['--observe-s', '12'])
        self.assertEqual([r['after_s'] for r in log if r['type'] == 'observe'], [5, 10, 12])
        self.assertEqual(target.slept, [5, 5, 2])

    def test_a_failure_of_the_wrapper_itself_still_ends_in_a_verdict(self):
        # A sysfs write can fail on real hardware; the trial must not end in a traceback.
        status, verdict, log, target = self.trial(alarm_error=OSError(16, 'Device or resource busy'))
        self.assertEqual(status, 1)
        self.assertFalse(verdict['pass'])
        self.assertFalse(verdict['checks']['wrapper_completed'])
        self.assertIn('Device or resource busy', verdict['error'])
        self.assertEqual([r['type'] for r in log], ['start', 'error', 'verdict'])
        self.assertEqual(target.read(target.sys / 'power/mem_sleep'), 's2idle [deep]')  # never changed

    def test_no_reboot_unless_asked(self):
        _, _, log, target = self.trial()
        self.assertEqual(target.rebooted, 0)
        self.assertNotIn('reboot', [r['type'] for r in log])

    def test_reboot_when_asked_and_usb_is_lost(self):
        _, _, log, target = self.trial(['--reboot-if-usb-lost'])
        self.assertEqual(target.rebooted, 1)
        self.assertEqual(log[-1]['type'], 'reboot')
        self.assertEqual(log[-2]['type'], 'verdict')  # the verdict is on disk before the reboot

    def test_no_reboot_when_usb_came_back(self):
        _, _, _, target = self.trial(['--reboot-if-usb-lost'], usb_after='configured')
        self.assertEqual(target.rebooted, 0)

    def test_an_existing_output_directory_is_refused(self):
        (self.root / 'out').mkdir()
        target = FakeTarget(self.root)
        with self.assertRaises(FileExistsError):
            trial.run(trial.parse(['s2idle', '--out', str(self.root / 'out')]), target)
        self.assertEqual(target.alarm_writes, [])  # nothing was armed

    def test_a_short_alarm_is_refused(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            trial.parse(['s2idle', '--out', 'x', '--alarm-s', '2'])

    def test_selected(self):
        self.assertEqual(trial.selected('s2idle [deep]'), 'deep')
        self.assertEqual(trial.selected('[s2idle] deep'), 's2idle')
        self.assertIsNone(trial.selected('s2idle deep'))
        self.assertIsNone(trial.selected(None))

    def test_a_refusal_from_suspend_is_neither_record(self):
        # suspend.py's refusal is a JSON object on stdout since issue #24; it must not pass for a before or an after.
        recs = [{'phase': 'before', 'boot_id': 'a', 'suspend_stats': {'success': '4', 'fail': '0'}},
                {'error': 'suspend-failed', 'mode': 'deep', 'detail': 'OSError: [Errno 22] Invalid argument'}]
        checks = trial.judge(recs, 1)['checks']
        self.assertFalse(checks['after_record'])
        self.assertFalse(trial.judge([{'error': 'not-root', 'mode': 'deep'}], 2)['pass'])

    def test_records_drops_what_is_not_a_json_object(self):
        p = self.root / 's.json'
        p.write_text('{"phase": "before"}\nTraceback (most recent call last):\n[1, 2]\n\n{"phase": "after"}\n')
        self.assertEqual([r['phase'] for r in trial.records(p)], ['before', 'after'])
        self.assertEqual(trial.records(self.root / 'missing'), [])


ALARM = 'sys/class/rtc/rtc0/wakealarm'
MEM_SLEEP = 'sys/power/mem_sleep'


class OneWritePerRequest(unittest.TestCase):
    """Issue #54: each write to /sys is one unbuffered write(2), so a refused one is not made again."""

    setUp, trial = TrialTest.setUp, TrialTest.trial

    def test_every_write_is_one_unbuffered_write_and_its_descriptor_is_closed(self):
        _, verdict, _, target = self.trial()
        self.assertTrue(verdict['pass'])
        self.assertEqual(target.sysfs.log, [(ALARM, '0\n'), (ALARM, '+20\n'), (MEM_SLEEP, 'deep\n')])
        self.assertEqual(target.sysfs.fds, {})

    def test_an_alarm_the_kernel_refuses_is_asked_for_once(self):
        _, verdict, _, target = self.trial(alarm_error=OSError(16, 'Device or resource busy'))
        self.assertIn('Device or resource busy', verdict['error'])
        self.assertEqual(target.sysfs.log, [(ALARM, '0\n')])
        self.assertEqual(target.sysfs.fds, {})

    def test_a_restore_the_kernel_refuses_is_asked_for_once(self):
        _, verdict, log, target = self.trial(restore_error=OSError(5, 'Input/output error'))
        self.assertIn('restore_failed', [r['type'] for r in log])
        self.assertEqual(target.sysfs.count(MEM_SLEEP), 1)
        self.assertEqual(target.sysfs.fds, {})

    def test_the_fake_receives_a_refused_buffered_write_twice(self):
        # That the tests above can fail (D5): the write the script used to make, `Path.write_text`, reaches the
        # fake twice when refused, once at the flush and once more when the file is closed.
        target = FakeTarget(self.root, alarm_error=OSError(16, 'Device or resource busy'))
        with self.assertRaises(OSError):
            target.sysfs.buffered_write(self.root / ALARM, '0\n')
        self.assertEqual(target.sysfs.count(ALARM), 2)
        accepting = FakeTarget(self.root)
        accepting.sysfs.buffered_write(self.root / ALARM, '0\n')
        self.assertEqual(accepting.sysfs.count(ALARM), 1)  # a write the kernel accepts is made once either way

    def test_an_attribute_that_is_not_there_is_not_created(self):
        target = FakeTarget(self.root)
        missing = target.sys / 'class/rtc/rtc0/absent'
        with self.assertRaises(FileNotFoundError):
            target.write(missing, '0\n')
        self.assertFalse(missing.exists())
        self.assertEqual((target.sysfs.log, target.sysfs.fds), ([], {}))

    def test_the_write_off_the_fake_is_one_os_write_and_closes_its_descriptor(self):
        # The same method with the real `os` under it, on a temporary file: not sysfs, and not a refusal.
        calls, real = [], (trial.os.write, trial.os.close)
        self.addCleanup(lambda: (setattr(trial.os, 'write', real[0]), setattr(trial.os, 'close', real[1])))
        trial.os.write = lambda fd, data: calls.append(('write', data)) or real[0](fd, data)
        trial.os.close = lambda fd: calls.append(('close',)) or real[1](fd)
        attribute = self.root / 'attribute'
        attribute.write_text('')
        trial.Target().write(attribute, 'enabled\n')
        self.assertEqual(calls, [('write', b'enabled\n'), ('close',)])
        self.assertEqual(attribute.read_text(), 'enabled\n')


if __name__ == '__main__':
    unittest.main()
