"""target/suspend.py against a fake /sys/power and a fake clock (issue #5).

REQ-012: the requested state is entered only if the image offers it, and no
other state is substituted. REQ-013: a record before and after, and from them
the suspended duration and whether the boot ID changed.

Nothing here is a kernel. FakeKernel imitates the two sysfs behaviours the
script depends on, as the kernel's documentation describes them: writing a
state name to mem_sleep moves the brackets, and writing "mem" to state blocks
until resume. Whether the UNO Q's image behaves that way is measured on the
board (#10), not here. The script is not run as root, sleeps for no real time
and suspends nothing.

The fake kernel counts the writes it receives (issue #52). One write(2) from
the script is one entry in its log, whether it arrives through `os.write` or
through Python's buffered file objects, which the fake leaves as they are:
what they do with a write the kernel refuses is theirs, not imitated here.
Each refusal is a new exception object, never the configured one (issue #59).
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SUSPEND = pathlib.Path(__file__).resolve().parents[1] / 'target' / 'suspend.py'
BOOT_ID = '/proc/sys/kernel/random/boot_id'

spec = importlib.util.spec_from_file_location('suspend_under_test', SUSPEND)
suspend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suspend)


class FakeClock:
    """Stands in for the `time` module. CLOCK_BOOTTIME counts suspended time; the monotonic clock does not."""

    CLOCK_BOOTTIME = 'CLOCK_BOOTTIME'

    def __init__(self):
        self.boottime_ns = 900_000_000_000
        self.mono_ns = 400_000_000_000
        self.slept = []

    def clock_gettime_ns(self, clock):
        if clock != self.CLOCK_BOOTTIME:
            raise AssertionError('unexpected clock: %r' % (clock,))
        return self.boottime_ns

    def monotonic_ns(self):
        return self.mono_ns

    def run(self, ns):
        self.boottime_ns += ns
        self.mono_ns += ns

    def suspend(self, ns):
        self.boottime_ns += ns

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.run(int(seconds * 1e9))


class FakeKernel:
    """A directory standing in for /sys/power, and what a write to it does."""

    AWAKE_NS = 3_000_000  # time spent awake on the way into and out of suspend

    def __init__(self, root, mem_sleep='s2idle [deep]', state='freeze mem', suspended_ns=12_500_000_000,
                 honours_selection=True, boot_id='11111111-2222-3333-4444-555555555555',
                 boot_id_after=None, state_write_fails=None, mem_sleep_write_fails=None):
        self.root = pathlib.Path(root)
        self.clock = FakeClock()
        self.suspended_ns = suspended_ns
        self.honours_selection = honours_selection
        self.boot_id = boot_id
        self.boot_id_after = boot_id_after
        self.state_write_fails = state_write_fails
        self.mem_sleep_write_fails = mem_sleep_write_fails
        self.log = []
        self.fds = {}  # the descriptors the script holds open: number -> file name
        self.next_fd = 1000
        stats = self.root / 'suspend_stats'
        stats.mkdir()
        (stats / 'success').write_text('4\n')
        (stats / 'fail').write_text('0\n')
        (stats / 'last_failed_dev').write_text('\n')
        (stats / 'a_directory').mkdir()
        if mem_sleep is not None:
            (self.root / 'mem_sleep').write_text(mem_sleep + '\n')
        if state is not None:
            (self.root / 'state').write_text(state + '\n')

    def selected(self):
        return (self.root / 'mem_sleep').read_text().strip()

    def write(self, name, data):
        self.log.append((name, data))
        value = data.strip()
        if name == 'mem_sleep' and self.mem_sleep_write_fails:
            raise self.refusal(self.mem_sleep_write_fails)
        elif name == 'mem_sleep':
            offered = self.selected().replace('[', '').replace(']', '').split()
            if self.honours_selection and value in offered:
                (self.root / 'mem_sleep').write_text(
                    ' '.join('[%s]' % m if m == value else m for m in offered) + '\n')
        elif name == 'state' and value == 'mem' and self.state_write_fails:
            fail = self.root / 'suspend_stats' / 'fail'
            fail.write_text('%d\n' % (int(fail.read_text()) + 1))
            raise self.refusal(self.state_write_fails)
        elif name == 'state' and value == 'mem':
            self.clock.run(self.AWAKE_NS)
            self.clock.suspend(self.suspended_ns)
            if self.boot_id_after is not None:
                self.boot_id = self.boot_id_after
            success = self.root / 'suspend_stats' / 'success'
            if success.exists():
                success.write_text('%d\n' % (int(success.read_text()) + 1))
        else:
            raise AssertionError('unexpected write to %s: %r' % (name, data))

    @staticmethod
    def refusal(configured):
        """A new exception for each refused write, as each failed write(2) is. Raising the configured object
        twice, at a buffered writer's flush and at its close, made it its own __context__ (issue #59)."""
        return type(configured)(*configured.args)

    def count(self, name):
        """How many writes to that file the kernel received, refused ones included."""
        return sum(1 for entry in self.log if entry != 'sync' and entry[0] == name)

    def failures(self):
        return (self.root / 'suspend_stats' / 'fail').read_text().strip()

    def os_open(self, path, flags, *args, **kwargs):
        """Stands in for os.open: a descriptor on a file of the fake /sys/power, for writing only."""
        path = pathlib.Path(path)
        if path.parent != self.root:
            raise AssertionError('open outside the fake /sys/power: %s' % path)
        if flags != os.O_WRONLY:
            # O_CREAT would make a file the kernel does not offer; nothing is read through a descriptor.
            raise AssertionError('unexpected flags opening %s: %#o' % (path, flags))
        if not path.exists():
            raise FileNotFoundError(2, 'No such file or directory', str(path))
        self.next_fd += 1
        self.fds[self.next_fd] = path.name
        return self.next_fd

    def os_write(self, fd, data):
        """Stands in for os.write: one call is one write(2), and the kernel sees it at once."""
        if fd not in self.fds:
            raise AssertionError('write to a descriptor the fake did not open: %r' % (fd,))
        if not isinstance(data, bytes):
            raise TypeError("a bytes-like object is required, not '%s'" % type(data).__name__)
        self.write(self.fds[fd], data.decode())
        return len(data)

    def os_close(self, fd):
        if fd not in self.fds:
            raise AssertionError('close of a descriptor the fake did not open: %r' % (fd,))
        del self.fds[fd]

    def path_class(kernel):
        """A Path whose writes under the fake root go to this kernel, and which serves its boot ID."""
        class SysfsFile(io.RawIOBase):
            """The unbuffered file under Python's buffered writer: each write(2) goes to the kernel."""

            def __init__(self, name):
                self.name = name

            def writable(self):
                return True

            def write(self, data):
                kernel.write(self.name, bytes(data).decode())
                return len(data)

        class SysfsPath(type(pathlib.Path())):
            def write_text(self, data, *args, **kwargs):
                if self.parent != kernel.root:
                    raise AssertionError('write outside the fake /sys/power: %s' % self)
                # The objects open(path, 'w') builds, over the fake's file. Their buffering is Python's own.
                with io.TextIOWrapper(io.BufferedWriter(SysfsFile(self.name)), encoding='utf-8') as f:
                    return f.write(data)

            def read_text(self, *args, **kwargs):
                if str(self) == BOOT_ID:
                    return kernel.boot_id + '\n'
                if kernel.root not in self.parents:
                    raise AssertionError('read outside the fake /sys/power: %s' % self)
                return super().read_text(*args, **kwargs)
        return SysfsPath


class SuspendCase(unittest.TestCase):
    def kernel(self, **kwargs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return FakeKernel(tmp.name, **kwargs)

    def run_script(self, kernel, *argv, euid=0):
        """Run suspend.main(). Returns the JSON objects it printed; raises what it raises."""
        path = kernel.path_class()
        out = io.StringIO()
        with mock.patch.object(suspend, 'Path', path), mock.patch.object(suspend, 'P', path(kernel.root)), \
                mock.patch.object(suspend, 'time', kernel.clock), \
                mock.patch.object(suspend.os, 'geteuid', lambda: euid, create=True), \
                mock.patch.object(suspend.os, 'sync', lambda: kernel.log.append('sync')), \
                mock.patch.object(suspend.os, 'open', kernel.os_open), \
                mock.patch.object(suspend.os, 'write', kernel.os_write), \
                mock.patch.object(suspend.os, 'close', kernel.os_close), \
                mock.patch.object(sys, 'argv', ['suspend.py', *argv]), contextlib.redirect_stdout(out):
            try:
                suspend.main()
            finally:
                self.printed = [json.loads(line) for line in out.getvalue().splitlines()]
        return self.printed

    def assert_refused(self, kernel, mode, error, euid=0, **why):
        """The refusal is the one JSON object printed, and the exit status is 2 (issue #24)."""
        with self.assertRaises(SystemExit) as raised:
            self.run_script(kernel, mode, euid=euid)
        self.assertEqual(raised.exception.code, 2)
        # Refused before any record was reported, and without asking for a suspend.
        self.assertEqual(self.printed, [dict(error=error, mode=mode, **why)])
        self.assertNotIn(('state', 'mem\n'), kernel.log)
        self.assertNotIn('sync', kernel.log)


class ReadingMemSleep(SuspendCase):
    """The brackets in mem_sleep mark the selected state; every name in the file is offered."""

    def test_requested_state_already_selected(self):
        k = self.kernel(mem_sleep='s2idle [deep]')
        before, after = self.run_script(k, 'deep')
        self.assertEqual(k.selected(), 's2idle [deep]')
        self.assertEqual(before['mem_sleep'], 's2idle [deep]')
        self.assertEqual(after['mem_sleep'], 's2idle [deep]')

    def test_requested_state_offered_but_not_selected(self):
        k = self.kernel(mem_sleep='[s2idle] deep')
        before, after = self.run_script(k, 'deep')
        self.assertEqual(before['mem_sleep'], 's2idle [deep]')
        # Selected, then synced, then suspended: in that order, and nothing else written.
        self.assertEqual(k.log, [('mem_sleep', 'deep\n'), 'sync', ('state', 'mem\n')])

    def test_s2idle_can_be_selected_away_from_deep(self):
        k = self.kernel(mem_sleep='s2idle [deep]')
        before, _ = self.run_script(k, 's2idle')
        self.assertEqual(before['mem_sleep'], '[s2idle] deep')

    def test_three_states_offered(self):
        k = self.kernel(mem_sleep='[s2idle] shallow deep')
        before, _ = self.run_script(k, 'deep')
        self.assertEqual(before['mem_sleep'], 's2idle shallow [deep]')

    def test_only_state_offered(self):
        k = self.kernel(mem_sleep='[s2idle]')
        before, _ = self.run_script(k, 's2idle')
        self.assertEqual(before['mem_sleep'], '[s2idle]')


class Refusals(SuspendCase):
    """REQ-012: stop with an error; never enter a state other than the one asked for."""

    def test_state_not_offered(self):
        k = self.kernel(mem_sleep='[s2idle]')
        self.assert_refused(k, 'deep', 'mode-not-offered', mem_sleep='[s2idle]', state='freeze mem')
        self.assertEqual(k.log, [])
        self.assertEqual(k.selected(), '[s2idle]')

    def test_state_not_offered_among_others(self):
        k = self.kernel(mem_sleep='[s2idle] shallow')
        self.assert_refused(k, 'deep', 'mode-not-offered', mem_sleep='[s2idle] shallow', state='freeze mem')
        self.assertEqual(k.log, [])

    def test_a_name_that_only_contains_the_request_is_not_an_offer(self):
        k = self.kernel(mem_sleep='[s2idle] deeper')
        self.assert_refused(k, 'deep', 'mode-not-offered', mem_sleep='[s2idle] deeper', state='freeze mem')
        self.assertEqual(k.log, [])

    def test_no_mem_sleep_file(self):
        k = self.kernel(mem_sleep=None)
        self.assert_refused(k, 'deep', 'mode-not-offered', mem_sleep=None, state='freeze mem')
        self.assert_refused(k, 's2idle', 'mode-not-offered', mem_sleep=None, state='freeze mem')
        self.assertEqual(k.log, [])

    def test_empty_mem_sleep_file(self):
        k = self.kernel(mem_sleep='')
        self.assert_refused(k, 's2idle', 'mode-not-offered', mem_sleep='', state='freeze mem')
        self.assertEqual(k.log, [])

    def test_kernel_does_not_offer_mem_in_state(self):
        for state in ('freeze', 'freeze disk', '', None):
            k = self.kernel(mem_sleep='s2idle [deep]', state=state)
            self.assert_refused(k, 'deep', 'mode-not-offered', mem_sleep='s2idle [deep]', state=state)
            self.assertEqual(k.log, [], state)

    def test_selection_that_does_not_take_is_refused(self):
        k = self.kernel(mem_sleep='[s2idle] deep', honours_selection=False)
        self.assert_refused(k, 'deep', 'mode-not-selected', mem_sleep='[s2idle] deep')
        # It asked for deep, the kernel kept s2idle, and it did not suspend in s2idle instead.
        self.assertEqual(k.log, [('mem_sleep', 'deep\n')])
        self.assertEqual(k.selected(), '[s2idle] deep')

    def test_not_root(self):
        k = self.kernel()
        for mode in ('deep', 's2idle', 'idle'):
            self.assert_refused(k, mode, 'not-root', euid=1000)
        self.assertEqual(k.log, [])

    def test_a_suspend_the_kernel_refuses_is_reported_and_not_a_traceback(self):
        # What the board did for `deep` on 2026-11-16 (#28): the write to `state` failed with errno 22.
        k = self.kernel(state_write_fails=OSError(22, 'Invalid argument'))
        with self.assertRaises(SystemExit) as raised:
            self.run_script(k, 'deep')
        # Exit status 1, as the uncaught OSError gave: a suspend was asked for and did not happen.
        self.assertEqual(raised.exception.code, 1)
        before, failed = self.printed  # and no after-record
        self.assertEqual(before['phase'], 'before')
        self.assertEqual(failed, dict(error='suspend-failed', mode='deep', detail='OSError: [Errno 22] Invalid argument'))
        self.assertEqual(k.log[-1], ('state', 'mem\n'))

    def test_a_suspend_the_kernel_refuses_is_asked_for_once(self):
        # On the board, 2026-11-16, each refused `deep` left two `PM: suspend entry (deep)` lines and added 2
        # to suspend_stats/fail; one `echo mem > /sys/power/state` left one line and added 1 (#28, #52).
        k = self.kernel(state_write_fails=OSError(22, 'Invalid argument'))
        with self.assertRaises(SystemExit) as raised:
            self.run_script(k, 'deep')
        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(k.count('state'), 1)
        self.assertEqual(k.failures(), '1')
        self.assertEqual(k.log, [('mem_sleep', 'deep\n'), 'sync', ('state', 'mem\n')])
        self.assertEqual(k.fds, {})  # and the descriptor is closed

    def test_a_selection_the_kernel_refuses_is_asked_for_once(self):
        # Still a traceback, by decision (D34): what is held to here is that the kernel got one write.
        k = self.kernel(mem_sleep='[s2idle] deep', mem_sleep_write_fails=OSError(22, 'Invalid argument'))
        with self.assertRaises(OSError) as raised:
            self.run_script(k, 'deep')
        self.assertEqual(raised.exception.errno, 22)
        self.assertEqual(self.printed, [])
        self.assertEqual(k.log, [('mem_sleep', 'deep\n')])
        self.assertEqual(k.selected(), '[s2idle] deep')
        self.assertEqual(k.fds, {})

    def test_the_fake_receives_a_refused_buffered_write_twice(self):
        # That the two tests above can fail (D5): the write the script used to make, `Path.write_text`, reaches
        # the fake kernel twice when refused, once at the flush and once more when the file is closed.
        for name, refusal in (('state', 'state_write_fails'), ('mem_sleep', 'mem_sleep_write_fails')):
            k = self.kernel(**{refusal: OSError(22, 'Invalid argument')})
            with self.assertRaises(OSError):
                (k.path_class()(k.root) / name).write_text('mem\n')
            self.assertEqual(k.count(name), 2, name)
            self.assertEqual(k.failures(), '2' if name == 'state' else '0')  # the doubled counter of #52
        k = self.kernel()
        (k.path_class()(k.root) / 'state').write_text('mem\n')
        self.assertEqual(k.count('state'), 1)  # a write the kernel accepts is made once either way

    def test_each_refusal_from_the_fake_is_a_new_exception(self):
        # A kernel's refusal is a new OSError at each write(2). One object raised at the flush and again at the
        # close became its own __context__, and Python before 3.11 never returns from the next raise while it
        # is being handled (#59). Caught by hand and asserted outside the handler, so this fails and does not hang.
        for name, refusal in (('state', 'state_write_fails'), ('mem_sleep', 'mem_sleep_write_fails')):
            configured = OSError(22, 'Invalid argument')
            k = self.kernel(**{refusal: configured})
            caught = []
            for attempt in (lambda: k.write(name, 'mem\n'), lambda: k.write(name, 'mem\n'),
                            lambda: (k.path_class()(k.root) / name).write_text('mem\n')):
                try:
                    attempt()
                except OSError as e:
                    caught.append(e)
            self.assertEqual([(type(e), e.args) for e in caught], [(OSError, (22, 'Invalid argument'))] * 3, name)
            self.assertEqual(len({id(e) for e in caught + [configured]}), 4, name)
            buffered = caught[-1]  # the second of the two the buffered writer was given, the first its context
            self.assertIsNot(buffered.__context__, buffered, name)
            self.assertNotIn(id(configured), (id(buffered.__context__), id(buffered.__cause__)), name)

    def test_every_write_is_one_unbuffered_write_and_its_descriptor_is_closed(self):
        k = self.kernel(mem_sleep='[s2idle] deep')
        opened = []
        k.os_open = lambda path, flags, *a, _open=k.os_open: opened.append(pathlib.Path(path).name) or _open(path, flags, *a)
        self.run_script(k, 'deep')
        self.assertEqual(opened, ['mem_sleep', 'state'])
        self.assertEqual(k.log, [('mem_sleep', 'deep\n'), 'sync', ('state', 'mem\n')])
        self.assertEqual(k.fds, {})

    def test_the_script_run_as_the_operator_runs_it_refuses_without_a_traceback(self):
        if not hasattr(os, 'geteuid') or os.geteuid() == 0:
            self.skipTest('needs a user that is not root')
        done = subprocess.run([sys.executable, str(SUSPEND), 'idle'], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (2, ''))
        self.assertEqual(json.loads(done.stdout), dict(error='not-root', mode='idle'))

    def test_unknown_mode_is_rejected_by_the_parser(self):
        k = self.kernel()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            self.run_script(k, 'shallow')
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(k.log, [])


class SuspendedTime(SuspendCase):
    """REQ-013: suspended time is the boot-time clock's advance less the monotonic clock's."""

    def test_suspended_duration(self):
        k = self.kernel(suspended_ns=12_500_000_000)
        before, after = self.run_script(k, 'deep')
        self.assertEqual(after['estimated_suspended_s'], 12.5)
        self.assertEqual(after['boottime_ns'] - before['boottime_ns'], 12_500_000_000 + k.AWAKE_NS)
        self.assertEqual(after['monotonic_ns'] - before['monotonic_ns'], k.AWAKE_NS)

    def test_time_awake_is_not_counted_as_suspended(self):
        k = self.kernel(suspended_ns=2_000_000_000)
        k.AWAKE_NS = 750_000_000
        _, after = self.run_script(k, 's2idle')
        self.assertEqual(after['estimated_suspended_s'], 2.0)

    def test_suspend_that_returns_at_once_reports_zero(self):
        # SPEC: a suspend that returns immediately is a failed trial. The script
        # does not judge it; it reports the zero that lets the caller do so.
        k = self.kernel(suspended_ns=0)
        _, after = self.run_script(k, 'deep')
        self.assertEqual(after['estimated_suspended_s'], 0.0)
        self.assertTrue(after['same_boot'])

    def test_sub_second_suspend(self):
        k = self.kernel(suspended_ns=250_000_000)
        _, after = self.run_script(k, 'deep')
        self.assertEqual(after['estimated_suspended_s'], .25)

    def test_idle_sleeps_and_reports_no_suspended_time(self):
        k = self.kernel(mem_sleep='[s2idle] deep')
        before, after = self.run_script(k, 'idle', '--idle-seconds', '7.5')
        self.assertEqual(k.clock.slept, [7.5])
        self.assertEqual(after['estimated_suspended_s'], 0.0)
        self.assertEqual(after['monotonic_ns'] - before['monotonic_ns'], 7_500_000_000)
        # Idle neither selects a state nor suspends.
        self.assertEqual(k.log, ['sync'])
        self.assertEqual(k.selected(), '[s2idle] deep')

    def test_idle_defaults_to_twenty_seconds(self):
        k = self.kernel()
        self.run_script(k, 'idle')
        self.assertEqual(k.clock.slept, [20])

    def test_idle_needs_no_sleep_state(self):
        k = self.kernel(mem_sleep=None, state=None)
        before, after = self.run_script(k, 'idle')
        self.assertIsNone(before['mem_sleep'])
        self.assertIsNone(before['state'])
        self.assertEqual(after['estimated_suspended_s'], 0.0)

    def test_suspending_does_not_sleep_in_the_script(self):
        k = self.kernel()
        self.run_script(k, 'deep')
        self.assertEqual(k.clock.slept, [])


class Records(SuspendCase):
    """REQ-013 and the contract: one JSON object before and one after, on stdout."""

    def test_two_records_with_the_reported_fields(self):
        k = self.kernel()
        before, after = self.run_script(k, 'deep')
        fields = {'phase', 'boot_id', 'boottime_ns', 'monotonic_ns', 'suspend_stats', 'mem_sleep', 'state'}
        self.assertEqual(set(before), fields)
        self.assertEqual(set(after), fields | {'estimated_suspended_s', 'same_boot'})
        self.assertEqual((before['phase'], after['phase']), ('before', 'after'))
        self.assertEqual(before['state'], 'freeze mem')
        self.assertEqual(before['boot_id'], '11111111-2222-3333-4444-555555555555')

    def test_same_boot(self):
        _, after = self.run_script(self.kernel(), 'deep')
        self.assertTrue(after['same_boot'])

    def test_changed_boot_id_is_reported(self):
        k = self.kernel(boot_id_after='99999999-8888-7777-6666-555555555555')
        before, after = self.run_script(k, 'deep')
        self.assertFalse(after['same_boot'])
        self.assertNotEqual(before['boot_id'], after['boot_id'])

    def test_suspend_statistics_are_read_before_and_after(self):
        k = self.kernel()
        before, after = self.run_script(k, 'deep')
        # Files only: the directory inside suspend_stats is skipped.
        self.assertEqual(before['suspend_stats'], {'success': '4', 'fail': '0', 'last_failed_dev': ''})
        self.assertEqual(after['suspend_stats'], {'success': '5', 'fail': '0', 'last_failed_dev': ''})

    def test_missing_suspend_statistics_are_an_empty_object(self):
        k = self.kernel()
        for p in sorted((k.root / 'suspend_stats').iterdir()):
            p.rmdir() if p.is_dir() else p.unlink()
        (k.root / 'suspend_stats').rmdir()
        before, _ = self.run_script(k, 'deep')
        self.assertEqual(before['suspend_stats'], {})


if __name__ == '__main__':
    unittest.main()
