"""target/sleepstats.py and trial.py's use of it, against a fake /sys (issue #153).

The tree holds what the kernel's source at the board's commit says these files
are (docs/VALIDATION.md); the counts in it are made up. Nothing here runs
`modprobe`, reads the real /sys or has met the board: what its debugfs and
cpuidle give is not known until a trial there records it.
"""
import contextlib
import io
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_trial import FakeTarget, trial  # noqa: E402

sleepstats = trial.sleepstats

STATS = 'sys/kernel/debug/qcom_stats'
GENPD = 'sys/kernel/debug/pm_genpd/pm_genpd_summary'
CPUS = 'sys/devices/system/cpu'


def rpm(count, accumulated):
    return ('Count: %d\nLast Entered At: 5\nLast Exited At: 9\nAccumulated Duration: %d\nClient Votes: 0x0\n'
            % (count, accumulated))


def put(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text + '\n')


def tree(root):
    """Two CPUs, each a WFI state with no s2idle entry and a deeper one with."""
    put(root, STATS + '/vmin', rpm(0, 0))
    put(root, STATS + '/vlow', rpm(3, 700))
    put(root, GENPD, 'domain  status\npower-domain-cpu0  off-0')
    for cpu in ('cpu0', 'cpu1'):
        for state, name, s2idle in (('state0', 'WFI', False), ('state1', 'cpu-sleep-0', True)):
            base = '%s/%s/cpuidle/%s' % (CPUS, cpu, state)
            put(root, base + '/name', name)
            put(root, base + '/usage', '100')
            put(root, base + '/time', '5000')
            if s2idle:
                put(root, base + '/s2idle/usage', '2')
                put(root, base + '/s2idle/time', '40')
    (root / CPUS / 'cpufreq').mkdir(exist_ok=True)  # beside the CPUs on a real /sys, and not one of them


class SleepingTarget(FakeTarget):
    """A suspend moves the counters; `modprobe` is a stand-in that may make the qcom_stats directory appear."""

    def __init__(self, root, *, loaded=True, modprobe=0, **outcome):
        super().__init__(root, **outcome)
        self.root, self.modprobe, self.commands, self.events = root, modprobe, [], []
        tree(root)
        if not loaded:
            shutil.rmtree(str(root / STATS))

    def boottime_ns(self):
        return 0  # the real one asks for CLOCK_BOOTTIME, which a Mac does not have

    def run_command(self, argv, stdout, stderr, timeout):
        self.commands.append((argv, timeout))
        self.events.append('modprobe')
        if isinstance(self.modprobe, BaseException):
            raise self.modprobe
        if self.modprobe == 0:
            put(self.root, STATS + '/vmin', rpm(0, 0))
            put(self.root, STATS + '/vlow', rpm(3, 700))
        return self.modprobe

    def write(self, path, text):
        if pathlib.Path(path).name == 'wakealarm':
            self.events.append('alarm')
        super().write(path, text)

    def run_suspend(self, mode, stdout, stderr):
        self.events.append('suspend')
        if (self.root / STATS / 'vlow').exists():
            put(self.root, STATS + '/vlow', rpm(4, 19900))
        put(self.root, CPUS + '/cpu0/cpuidle/state0/usage', '107')
        put(self.root, CPUS + '/cpu0/cpuidle/state1/s2idle/usage', '3')
        put(self.root, CPUS + '/cpu0/cpuidle/state1/s2idle/time', '18000040')
        return super().run_suspend(mode, stdout, stderr)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)

    def trial(self, argv=(), **how):
        target = SleepingTarget(self.root, **how)
        args = trial.parse(['s2idle', '--out', str(self.root / 'out'), '--observe-s', '5', *argv])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = trial.run(args, target)
        log = [json.loads(line) for line in (self.root / 'out/trial.ndjson').read_text().splitlines()]
        return status, json.loads(buf.getvalue()), log, target

    def read(self):
        return sleepstats.read(self.root / 'sys')


class Reading(Base):
    def test_everything_that_is_there_is_read(self):
        tree(self.root)
        r = self.read()
        vlow = r['qcom_stats']['files']['vlow']
        self.assertEqual((vlow['count'], vlow['accumulated_duration']), (3, 700))
        self.assertEqual(vlow['text'], rpm(3, 700).strip())
        self.assertNotIn('directory', r['qcom_stats'])
        self.assertEqual(sorted(r['cpuidle']), ['cpu0', 'cpu1'])
        self.assertEqual(r['cpuidle']['cpu1']['state1'],
                         {'name': 'cpu-sleep-0', 'usage': 100, 'time': 5000, 's2idle_usage': 2, 's2idle_time': 40})
        self.assertIn('power-domain-cpu0', r['pm_genpd_summary'])

    def test_a_state_with_no_s2idle_directory_is_absent_there_and_not_zero(self):
        tree(self.root)
        wfi = self.read()['cpuidle']['cpu0']['state0']
        for key in ('s2idle_usage', 's2idle_time'):
            self.assertIn('FileNotFoundError', wfi[key]['absent'])
        self.assertEqual(wfi['usage'], 100)

    def test_nothing_there_is_absent_with_the_reason_everywhere(self):
        r = self.read()
        self.assertIn('FileNotFoundError', r['qcom_stats']['directory']['absent'])
        for name in ('vmin', 'vlow'):
            self.assertIn('FileNotFoundError', r['qcom_stats']['files'][name]['absent'])
        self.assertIn('FileNotFoundError', r['cpuidle']['absent'])
        self.assertIn('FileNotFoundError', r['pm_genpd_summary']['absent'])
        self.assertFalse(r['qcom_stats']['module_in_sys'])

    def test_a_refused_file_says_it_was_refused(self):
        # A directory where a file should be: a read that fails for another reason than absence, as any user can make.
        tree(self.root)
        (self.root / GENPD).unlink()
        (self.root / GENPD).mkdir()
        self.assertIn('IsADirectoryError', self.read()['pm_genpd_summary']['absent'])

    def test_a_cpu_without_cpuidle_is_named_with_the_reason(self):
        tree(self.root)
        shutil.rmtree(str(self.root / CPUS / 'cpu1/cpuidle'))
        r = self.read()['cpuidle']
        self.assertIn('FileNotFoundError', r['cpu1']['absent'])
        self.assertIn('state1', r['cpu0'])

    def test_an_empty_cpuidle_directory_and_no_cpu_are_not_empty_results(self):
        (self.root / CPUS / 'cpu0/cpuidle').mkdir(parents=True)
        self.assertEqual(self.read()['cpuidle']['cpu0'], {'absent': 'no idle state'})
        shutil.rmtree(str(self.root / CPUS / 'cpu0'))
        self.assertEqual(self.read()['cpuidle'], {'absent': 'no cpu directory'})

    def test_what_does_not_parse_is_absent_and_the_text_is_kept(self):
        tree(self.root)
        put(self.root, STATS + '/vmin', 'Count: many')
        put(self.root, CPUS + '/cpu0/cpuidle/state0/usage', '')
        r = self.read()
        vmin = r['qcom_stats']['files']['vmin']
        self.assertEqual(vmin['text'], 'Count: many')
        self.assertIn('not a number', vmin['count']['absent'])
        self.assertEqual(vmin['accumulated_duration'], {'absent': "no 'Accumulated Duration' line"})
        self.assertIn('not a number', r['cpuidle']['cpu0']['state0']['usage']['absent'])

    def test_a_record_the_rpm_names_otherwise_is_read_too(self):
        tree(self.root)
        put(self.root, STATS + '/xosd', rpm(1, 2))
        (self.root / STATS / 'vmin').unlink()
        r = self.read()
        self.assertEqual(r['qcom_stats']['files']['xosd']['count'], 1)
        self.assertIn('FileNotFoundError', r['qcom_stats']['files']['vmin']['absent'])
        self.assertEqual(sleepstats.rose(r, r)['qcom_stats']['xosd']['count'], 0)

    def test_the_module_in_sys_is_reported(self):
        (self.root / 'sys/module/qcom_stats').mkdir(parents=True)
        self.assertTrue(self.read()['qcom_stats']['module_in_sys'])

    def test_states_are_in_numeric_order(self):
        for n in (10, 2):
            put(self.root, '%s/cpu0/cpuidle/state%d/name' % (CPUS, n), 's%d' % n)
        self.assertEqual(list(self.read()['cpuidle']['cpu0']), ['state2', 'state10'])


class Rise(Base):
    def test_a_reading_never_made_has_no_difference(self):
        tree(self.root)
        r = self.read()
        got = sleepstats.rose(r, None)
        self.assertEqual(got['qcom_stats']['vlow']['count'], {'absent': 'after: not read'})
        self.assertEqual(got['cpuidle']['cpu0']['state1']['usage'], {'absent': 'after: not read'})
        neither = sleepstats.rose(None, None)
        self.assertEqual(neither['qcom_stats']['vmin']['count'], {'absent': 'before: not read'})
        self.assertEqual(neither['cpuidle'], {'absent': 'not read'})

    def test_an_absent_side_is_named_and_a_fall_is_not_hidden(self):
        tree(self.root)
        before = self.read()
        put(self.root, CPUS + '/cpu0/cpuidle/state0/usage', '40')
        (self.root / STATS / 'vlow').unlink()
        shutil.rmtree(str(self.root / CPUS / 'cpu1/cpuidle'))
        got = sleepstats.rose(before, self.read())
        self.assertEqual(got['cpuidle']['cpu0']['state0']['usage'], -60)
        self.assertTrue(got['qcom_stats']['vlow']['count']['absent'].startswith('after: FileNotFoundError'))
        self.assertTrue(got['cpuidle']['cpu1']['state0']['usage']['absent'].startswith('after: FileNotFoundError'))

    def test_no_cpuidle_on_either_side_keeps_its_reason(self):
        (self.root / CPUS / 'cpu0').mkdir(parents=True)
        r = self.read()
        self.assertIn('FileNotFoundError', sleepstats.rose(r, r)['cpuidle']['cpu0']['absent'])
        shutil.rmtree(str(self.root / 'sys'))
        r = self.read()
        self.assertIn('FileNotFoundError', sleepstats.rose(r, r)['cpuidle']['absent'])


class AroundATrial(Base):
    def test_the_two_readings_are_in_the_record_and_what_rose_is_in_the_verdict(self):
        status, verdict, log, target = self.trial()
        self.assertEqual((status, verdict['pass']), (0, True))
        before, after = [r for r in log if r['type'] == 'sleep_stats']
        self.assertEqual((before['phase'], after['phase']), ('before', 'after'))
        self.assertEqual(before['qcom_stats']['files']['vlow']['count'], 3)
        self.assertEqual(after['qcom_stats']['files']['vlow']['count'], 4)
        got = verdict['sleep_states']
        self.assertEqual(got['qcom_stats']['vlow'], {'count': 1, 'accumulated_duration': 19200})
        self.assertEqual(got['qcom_stats']['vmin'], {'count': 0, 'accumulated_duration': 0})
        state1 = got['cpuidle']['cpu0']['state1']
        self.assertEqual((state1['name'], state1['s2idle_usage'], state1['s2idle_time'], state1['usage']),
                         ('cpu-sleep-0', 1, 18000000, 0))
        self.assertEqual(got['cpuidle']['cpu0']['state0']['usage'], 7)
        self.assertEqual(got['cpuidle']['cpu1']['state1']['s2idle_usage'], 0)

    def test_the_readings_stand_next_to_the_suspend(self):
        # After the alarm is armed and before anything the trial does once the suspend has returned.
        _, _, log, _ = self.trial()
        types = [r['type'] for r in log]
        self.assertEqual(types[types.index('alarm_armed'):types.index('observe')],
                         ['alarm_armed', 'sleep_stats', 'suspend_returned', 'sleep_stats'])

    def test_nothing_is_loaded_unless_asked_and_a_missing_directory_does_not_fail_the_trial(self):
        status, verdict, _, target = self.trial(loaded=False)
        self.assertEqual((status, target.commands), (0, []))
        self.assertNotIn('qcom_stats_loaded', verdict['checks'])
        self.assertNotIn('stopped_before_suspend', verdict)
        self.assertIn('FileNotFoundError', verdict['sleep_states']['qcom_stats']['vmin']['count']['absent'])

    def test_asked_to_load_it_loads_before_the_first_reading(self):
        status, verdict, log, target = self.trial(['--load-qcom-stats'], loaded=False)
        self.assertEqual(status, 0)
        self.assertEqual(target.commands, [(['modprobe', 'qcom_stats'], trial.MODPROBE_LIMIT_S)])
        self.assertEqual(target.events, ['modprobe', 'alarm', 'alarm', 'suspend'])
        self.assertIs(verdict['checks']['qcom_stats_loaded'], True)
        self.assertIsNone(verdict['stopped_before_suspend'])
        self.assertIs(log[0]['load_qcom_stats'], True)
        self.assertEqual(verdict['sleep_states']['qcom_stats']['vlow']['count'], 1)
        self.assertTrue((self.root / 'out/modprobe.err').is_file())

    def test_a_load_that_fails_stops_the_trial_before_the_suspend(self):
        cases = {
            'exit status 1': 1,
            'No such file': FileNotFoundError(2, 'No such file or directory'),
            'killed after': subprocess.TimeoutExpired('modprobe', trial.MODPROBE_LIMIT_S),
        }
        for said, modprobe in cases.items():
            with self.subTest(said=said), tempfile.TemporaryDirectory() as d:
                self.root = pathlib.Path(d)
                status, verdict, _, target = self.trial(['--load-qcom-stats'], modprobe=modprobe)
                self.assertEqual(status, 1)
                self.assertEqual(target.events, ['modprobe'])  # no alarm, no suspend
                self.assertIs(verdict['checks']['qcom_stats_loaded'], False)
                self.assertIs(verdict['checks']['wrapper_completed'], True)
                self.assertIn(said, verdict['stopped_before_suspend'])
                self.assertEqual(verdict['sleep_states']['cpuidle'], {'absent': 'not read'})

    def test_a_suspend_the_kernel_refuses_is_still_read_around(self):
        _, verdict, log, _ = self.trial(exit_status=1, after=False, success_after=0, fail_after=1)
        self.assertEqual([r['phase'] for r in log if r['type'] == 'sleep_stats'], ['before', 'after'])
        self.assertFalse(verdict['pass'])

    def test_the_awake_mode_refuses_the_option(self):
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            trial.parse(['awake', '--out', 'x', '--probe', 'rpc', '--load-qcom-stats'])
        self.assertIn('--load-qcom-stats: nothing is suspended', err.getvalue())


if __name__ == '__main__':
    unittest.main()
