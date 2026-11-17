"""target/snapshot.py against a fake /sys, /proc and /etc (issue #15).

Nothing here reads or writes a board. FakeTarget keeps a small tree under a
temporary directory. Every value in it is a stand-in made up for the test:
the serial numbers, the os-release text, the kernel version line, the device
paths and the device tree are not the UNO Q's. The fake imitates two sysfs
behaviours the restore depends on: writing a state name to mem_sleep moves
the brackets, and writing to a power/wakeup attribute replaces its value.
What the UNO Q's own tree holds, and whether its kernel accepts these writes,
is a bench step in issue #15 and is not shown here.

The script's own `write` is what runs (issue #54): the fake tree sits under
`os.open`, `os.write` and `os.close` (fake_sysfs.py), and `target.writes` is
every write it received, refused ones included.
"""
import contextlib
import importlib.util
import io
import json
import hashlib
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fake_sysfs import FakeSysfs  # noqa: E402

SNAPSHOT = pathlib.Path(__file__).resolve().parents[1] / 'target' / 'snapshot.py'
spec = importlib.util.spec_from_file_location('snapshot_under_test', SNAPSHOT)
snapshot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot)

KEYS = 'devices/platform/gpio-keys/power/wakeup'
RTC = 'devices/platform/soc@0/rtc@6000/power/wakeup'
USB = 'devices/platform/soc@0/usb@4e00000/power/wakeup'
OS_RELEASE = 'PRETTY_NAME="Stand-in Linux 1"\nVERSION_ID="1"'
PROC_VERSION = 'Linux version 0.0.0-standin (builder@host) #1 SMP PREEMPT'
DTS = '/dts-v1/;\n\n/ {\n\tmodel = "Stand-in board";\n};\n'

TREE = {
    'sys/devices/soc0/serial_number': '1000000001',
    'sys/devices/soc0/machine': 'STANDIN',
    'sys/devices/soc0/power/control': 'auto',  # a power/ directory with no wakeup attribute
    'sys/firmware/devicetree/base/serial-number': 'aaaa0001\0',
    'sys/firmware/devicetree/base/model': 'Stand-in board\0',
    'sys/firmware/devicetree/base/compatible': 'standin,board\0standin,soc\0',
    'sys/firmware/devicetree/base/chosen/u-boot,version': '0000.00-standin\0',
    'sys/power/state': 'freeze mem',
    'sys/power/mem_sleep': 's2idle [deep]',
    'sys/power/suspend_stats/success': '0',
    'sys/power/suspend_stats/fail': '0',
    'sys/' + KEYS: 'enabled',
    'sys/' + RTC: 'enabled',
    'sys/' + USB: 'disabled',
    'sys/devices/platform/soc@0/usb@4e00000/power/wakeup_count': '0',  # not the attribute
    'sys/devices/platform/soc@0/rtc@6000/wakeup/wakeup0/name': 'rtc',  # a wakeup/ directory is not one either
    'sys/devices/platform/gpio-keys/input/wakeup': 'enabled',  # nor is a file of that name outside power/
    'proc/meminfo': 'MemTotal:        4000000 kB\nMemFree:         1000000 kB',
    'proc/version': PROC_VERSION,
    'proc/cmdline': 'root=/dev/standin rw quiet',
    'etc/os-release': OS_RELEASE,
}


class FakeTarget(snapshot.Target):
    def __init__(self, root, *, euid=0, dts=(DTS, None), write_errors=None, ignored=(), drop=(),
                 unreadable=(), **replace):
        super().__init__(root / 'sys', root / 'proc', root / 'etc')
        self.root, self.fake_euid, self.fake_dts = root, euid, dts
        self.write_errors = write_errors or {}  # relative sysfs path -> the OSError its write raises
        self.ignored = set(ignored)             # relative sysfs paths whose writes the kernel accepts and ignores
        self.unreadable = set(unreadable)       # paths under the root that exist and cannot be read
        self.sysfs = FakeSysfs(self.sys, self.received)
        self.writes = self.sysfs.log  # (relative sysfs path, text) for each write(2) the fake received
        tree = dict(TREE)
        tree.update({k.replace('__', '/'): v for k, v in replace.items()})
        for path in drop:
            del tree[path]
        for path, text in tree.items():
            p = root / path
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists():
                p.write_text(text if text.endswith('\0') else text + '\n')
        loop = root / 'sys/devices/platform/gpio-keys/subsystem'  # sysfs is full of links back up the tree
        loop.parent.mkdir(parents=True, exist_ok=True)
        if not loop.is_symlink():
            loop.symlink_to(root / 'sys/devices', target_is_directory=True)

    def read(self, path):
        if pathlib.Path(path).relative_to(self.root).as_posix() in self.unreadable:
            return None
        return super().read(path)

    def set(self, rel, text):
        (self.sys / rel).write_text(text + '\n')

    def get(self, rel):
        return self.read(self.sys / rel)

    def write(self, path, text):
        with self.sysfs.under(snapshot):  # the script's own write, with the fake tree under its `os`
            super().write(path, text)

    def received(self, path, text):
        """The kernel's side of one write(2) to the fake /sys."""
        rel = self.sysfs.rel(path)
        if rel in self.write_errors:
            raise self.sysfs.refusal(self.write_errors[rel])
        if rel in self.ignored:
            return
        if rel == 'power/mem_sleep':  # as the kernel does: the brackets move, the list stays
            words = snapshot.offered(self.get(rel))
            text = ' '.join('[%s]' % w if w == text.strip() else w for w in words) + '\n'
        FakeSysfs.replace(path, text)

    def euid(self):
        return self.fake_euid

    def now_utc(self):
        return '2000-01-01T00:00:00Z'

    def dts(self):
        return self.fake_dts


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.file = self.root / 'backup' / 'linux-snapshot.json'

    def run_main(self, argv, target):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = snapshot.main(argv, target)
        lines = buf.getvalue().splitlines()
        self.assertEqual(len(lines), 1, 'exactly one JSON result on stdout')
        return status, json.loads(lines[0])

    def take(self, target=None, also=()):
        target = target or FakeTarget(self.root)
        argv = ['snapshot', '--out', str(self.file)]
        for path in also:
            argv += ['--also', str(path)]
        status, out = self.run_main(argv, target)
        return status, out, target

    def restore(self, target, *flags):
        return self.run_main(['restore', '--from', str(self.file), *flags], target)

    def rows(self, out):
        return {r['setting']: r for r in out['settings']}


class SnapshotTest(Case):
    def test_it_records_what_the_issue_lists(self):
        status, out, _ = self.take()
        self.assertEqual((status, out['ok'], out['refused'], out['missing']), (0, True, None, []))
        snap = json.loads(self.file.read_text())
        self.assertEqual(snap['schema'], snapshot.SCHEMA)
        self.assertEqual(snap['taken_utc'], '2000-01-01T00:00:00Z')
        self.assertEqual(snap['unit'], {
            'soc_serial': '1000000001', 'dt_serial': 'aaaa0001', 'model': 'Stand-in board',
            'compatible': ['standin,board', 'standin,soc'], 'mem_total_kb': 4000000,
            'soc0': {'machine': 'STANDIN', 'serial_number': '1000000001'}})
        self.assertEqual(snap['image'], {'os_release': OS_RELEASE, 'proc_version': PROC_VERSION,
                                         'cmdline': 'root=/dev/standin rw quiet'})
        self.assertEqual(snap['boot_firmware'], {'dt_chosen_u_boot_version': '0000.00-standin',
                                                 'dmi_bios_version': None})
        self.assertEqual(snap['power'], {'state': 'freeze mem', 'mem_sleep': 's2idle [deep]',
                                         'mem_sleep_selected': 'deep',
                                         'suspend_stats': {'success': '0', 'fail': '0'}})
        self.assertEqual(snap['device_tree'], {'dts': DTS, 'sha256': hashlib.sha256(DTS.encode()).hexdigest(),
                                               'error': None})

    def test_every_power_wakeup_attribute_and_nothing_else(self):
        self.take()
        self.assertEqual(json.loads(self.file.read_text())['wakeup'],
                         {KEYS: 'enabled', RTC: 'enabled', USB: 'disabled'})

    def test_the_result_names_the_file_and_its_hash(self):
        _, out, _ = self.take()
        self.assertEqual(out['written'], str(self.file))
        self.assertEqual(out['sha256'], hashlib.sha256(self.file.read_bytes()).hexdigest())
        self.assertEqual(out['unit'], {'soc_serial': '1000000001', 'dt_serial': 'aaaa0001'})
        self.assertEqual((out['wakeup_attributes'], out['mem_sleep']), (3, 's2idle [deep]'))

    def test_taking_a_snapshot_writes_nothing_to_the_board(self):
        _, _, target = self.take(FakeTarget(self.root, euid=1000))
        self.assertEqual(target.writes, [])

    def test_an_existing_file_is_refused_and_left_as_it_was(self):
        self.file.parent.mkdir()
        self.file.write_text('earlier snapshot\n')
        status, out, _ = self.take()
        self.assertEqual((status, out['ok'], out['refused']), (2, False, 'exists'))
        self.assertEqual(self.file.read_text(), 'earlier snapshot\n')

    def test_a_board_that_names_no_unit_is_refused_and_nothing_is_written(self):
        status, out, _ = self.take(FakeTarget(self.root, drop=['sys/devices/soc0/serial_number']))
        self.assertEqual((status, out['refused']), (2, 'unit-unreadable'))
        self.assertFalse(self.file.exists())

    def test_each_thing_that_cannot_be_read_is_named_and_fails_the_snapshot(self):
        cases = {
            'unit.dt_serial': dict(drop=['sys/firmware/devicetree/base/serial-number']),
            'unit.model': dict(drop=['sys/firmware/devicetree/base/model']),
            'unit.mem_total_kb': dict(proc__meminfo='MemFree: 1 kB'),
            'image.os_release': dict(drop=['etc/os-release']),
            'image.proc_version': dict(drop=['proc/version']),
            'image.cmdline': dict(drop=['proc/cmdline']),
            'boot_firmware': dict(drop=['sys/firmware/devicetree/base/chosen/u-boot,version']),
            'power.state': dict(drop=['sys/power/state']),
            'power.mem_sleep_selected': dict(sys__power__mem_sleep='s2idle deep'),
            'power.suspend_stats': dict(drop=['sys/power/suspend_stats/success', 'sys/power/suspend_stats/fail']),
            'power.suspend_stats:fail': dict(unreadable=['sys/power/suspend_stats/fail']),
            'wakeup': dict(drop=['sys/' + KEYS, 'sys/' + RTC, 'sys/' + USB]),
            'wakeup:' + USB: dict(**{('sys/' + USB).replace('/', '__'): ''}),
            'device_tree.dts': dict(dts=(None, 'FileNotFoundError: dtc')),
        }
        for name, how in cases.items():
            with self.subTest(missing=name), tempfile.TemporaryDirectory() as d:
                self.root = pathlib.Path(d)
                self.file = self.root / 'snap.json'
                status, out, _ = self.take(FakeTarget(self.root, **how))
                self.assertEqual((status, out['ok'], out['refused'], out['missing']), (1, False, None, [name]))
                self.assertTrue(self.file.exists())  # what could be read is kept

    def test_why_there_is_no_device_tree_is_recorded(self):
        self.take(FakeTarget(self.root, dts=(None, 'FileNotFoundError: dtc')))
        self.assertEqual(json.loads(self.file.read_text())['device_tree'],
                         {'dts': None, 'sha256': None, 'error': 'FileNotFoundError: dtc'})

    def test_extra_files_are_recorded_and_an_unreadable_one_is_named(self):
        version = self.root / 'image-version'
        version.write_text('standin-image 1\n')
        gone = self.root / 'gone'
        status, out, _ = self.take(also=[version, gone])
        self.assertEqual((status, out['missing']), (1, ['extra_files:%s' % gone]))
        self.assertEqual(json.loads(self.file.read_text())['extra_files'],
                         {str(version): 'standin-image 1', str(gone): None})

    def test_the_real_dts_reader_reports_a_missing_or_failing_dtc_instead_of_raising(self):
        target = snapshot.Target(self.root / 'sys')
        real_run = snapshot.subprocess.run
        self.addCleanup(setattr, snapshot.subprocess, 'run', real_run)

        def absent(*a, **k):
            raise FileNotFoundError(2, 'No such file or directory', 'dtc')
        snapshot.subprocess.run = absent
        self.assertEqual(target.dts(), (None, "FileNotFoundError: [Errno 2] No such file or directory: 'dtc'"))

        class Done:
            returncode, stdout, stderr = 1, b'', b'FATAL ERROR: no tree\n'
        snapshot.subprocess.run = lambda *a, **k: Done
        self.assertEqual(target.dts(), (None, 'dtc exited 1: FATAL ERROR: no tree'))
        Done.returncode, Done.stdout = 0, DTS.encode()
        self.assertEqual(target.dts(), (DTS, None))


class RestoreTest(Case):
    def changed(self, **kw):
        """A snapshot of the defaults, then the changes the experiment makes."""
        _, _, target = self.take(FakeTarget(self.root, **kw))
        target.set('power/mem_sleep', '[s2idle] deep')
        target.set(USB, 'enabled')
        target.set(KEYS, 'disabled')
        return target

    def test_it_puts_back_what_changed_and_says_what_it_found_and_wrote(self):
        target = self.changed()
        status, out = self.restore(target)
        self.assertEqual((status, out['ok'], out['refused'], out['written']), (0, True, None, 3))
        rows = self.rows(out)
        self.assertEqual(rows['power/mem_sleep'], {
            'setting': 'power/mem_sleep', 'recorded': 's2idle [deep]', 'found': '[s2idle] deep',
            'wrote': 'deep', 'after': 's2idle [deep]', 'error': None, 'matches': True})
        self.assertEqual(rows[USB], {'setting': USB, 'recorded': 'disabled', 'found': 'enabled',
                                     'wrote': 'disabled', 'after': 'disabled', 'error': None, 'matches': True})
        self.assertEqual(rows[KEYS]['wrote'], 'enabled')
        self.assertEqual((target.get('power/mem_sleep'), target.get(USB), target.get(KEYS)),
                         ('s2idle [deep]', 'disabled', 'enabled'))

    def test_a_setting_that_already_matches_is_not_written(self):
        target = self.changed()
        _, out = self.restore(target)
        self.assertEqual(sorted(rel for rel, _ in target.writes), sorted(['power/mem_sleep', USB, KEYS]))
        self.assertEqual(self.rows(out)[RTC], {'setting': RTC, 'recorded': 'enabled', 'found': 'enabled',
                                               'wrote': None, 'after': 'enabled', 'error': None, 'matches': True})

    def test_an_unchanged_board_is_reported_with_no_write(self):
        _, _, target = self.take()
        status, out = self.restore(target)
        self.assertEqual((status, out['ok'], out['written'], target.writes), (0, True, 0, []))
        self.assertEqual(len(out['settings']), 4)  # mem_sleep and the three attributes

    def test_a_dry_run_reports_the_differences_and_writes_nothing(self):
        target = self.changed(euid=1000)  # and needs no root
        status, out = self.restore(target, '--dry-run')
        self.assertEqual((status, out['ok'], out['refused'], out['written'], target.writes), (1, False, None, 0, []))
        self.assertEqual(sorted(s for s, r in self.rows(out).items() if not r['matches']),
                         sorted(['power/mem_sleep', USB, KEYS]))
        self.assertEqual(self.rows(out)[USB]['after'], 'enabled')

    def test_change_restore_compare(self):
        # The bench step in miniature: after a restore, the comparison against the snapshot is clean.
        target = self.changed()
        self.assertEqual(self.restore(target, '--dry-run')[0], 1)
        self.assertEqual(self.restore(target)[0], 0)
        status, out = self.restore(target, '--dry-run')
        self.assertEqual((status, out['ok']), (0, True))

    def test_without_root_it_is_refused_before_any_write(self):
        target = self.changed(euid=1000)
        status, out = self.restore(target)
        self.assertEqual((status, out['ok'], out['refused'], target.writes), (2, False, 'not-root', []))
        self.assertNotIn('settings', out)

    def test_another_unit_or_another_image_is_refused_and_nothing_is_written(self):
        cases = {
            'sys/devices/soc0/serial_number': ('1000000002', 'unit-differs', 'unit.soc_serial'),
            'sys/firmware/devicetree/base/serial-number': ('aaaa0002\0', 'unit-differs', 'unit.dt_serial'),
            'etc/os-release': (OS_RELEASE.replace('"1"', '"2"'), 'boot-image-differs', 'image.os_release'),
            'proc/version': (PROC_VERSION.replace('#1', '#2'), 'boot-image-differs', 'image.proc_version'),
        }
        for path, (text, refusal, name) in cases.items():
            with self.subTest(changed=path), tempfile.TemporaryDirectory() as d:
                self.root = pathlib.Path(d)
                self.file = self.root / 'snap.json'
                target = self.changed()
                (self.root / path).write_text(text)
                status, out = self.restore(target)
                self.assertEqual((status, out['ok'], out['refused'], target.writes), (2, False, refusal, []))
                self.assertEqual([n for n, row in out['identity'].items() if not row['same']], [name])
                self.assertIn(name, out['detail'])
                self.assertEqual(self.restore(target, '--dry-run')[1]['refused'], refusal)  # nor compared

    def test_an_identity_the_board_no_longer_reports_is_refused_too(self):
        for path, refusal in (('sys/devices/soc0/serial_number', 'unit-unreadable'),
                              ('sys/firmware/devicetree/base/serial-number', 'unit-differs'),
                              ('etc/os-release', 'boot-image-differs'), ('proc/version', 'boot-image-differs')):
            with self.subTest(gone=path), tempfile.TemporaryDirectory() as d:
                self.root = pathlib.Path(d)
                self.file = self.root / 'snap.json'
                target = self.changed()
                (self.root / path).unlink()
                status, out = self.restore(target)
                self.assertEqual((status, out['refused'], target.writes), (2, refusal, []))

    def test_an_image_the_snapshot_does_not_name_cannot_be_shown_to_be_the_same(self):
        # Neither side has an os-release: equal, and still not evidence of the same image.
        target = self.changed(drop=['etc/os-release'])
        status, out = self.restore(target)
        self.assertEqual((status, out['refused'], target.writes), (2, 'boot-image-differs', []))

    def test_a_board_with_no_device_tree_serial_on_either_side_is_not_refused_for_it(self):
        target = self.changed(drop=['sys/firmware/devicetree/base/serial-number'])
        status, out = self.restore(target)
        self.assertEqual((status, out['refused']), (0, None))
        self.assertTrue(out['identity']['unit.dt_serial']['same'])

    def test_a_changed_command_line_is_reported_and_does_not_refuse(self):
        target = self.changed()
        (self.root / 'proc/cmdline').write_text('root=/dev/standin rw quiet extra=1\n')
        status, out = self.restore(target)
        self.assertEqual((status, out['refused']), (0, None))
        self.assertEqual(out['identity']['image.cmdline'], {
            'snapshot': 'root=/dev/standin rw quiet', 'board': 'root=/dev/standin rw quiet extra=1', 'same': False})

    def test_a_file_that_is_not_a_snapshot_is_refused(self):
        target = FakeTarget(self.root)
        good = {'schema': snapshot.SCHEMA, 'unit': {}, 'image': {}, 'power': {}, 'wakeup': {}}
        cases = {
            'missing': None,
            'not json': 'Traceback (most recent call last):\n',
            'not an object': '[1, 2]\n',
            'another schema': json.dumps(dict(good, schema='uno-q-linux-snapshot/0')),
            'no wakeup object': json.dumps({k: v for k, v in good.items() if k != 'wakeup'}),
            'unit is not an object': json.dumps(dict(good, unit='1000000001')),
        }
        for name, text in cases.items():
            with self.subTest(file=name):
                if text is None:
                    self.assertFalse(self.file.exists())
                else:
                    self.file.parent.mkdir(exist_ok=True)
                    self.file.write_text(text)
                status, out = self.restore(target)
                self.assertEqual((status, out['ok'], out['refused'], target.writes),
                                 (2, False, 'snapshot-unreadable', []))
                self.assertTrue(out['detail'])

    def test_a_snapshot_that_names_a_path_that_is_not_a_wakeup_attribute_is_refused(self):
        # The restore writes as root to the paths the file names, so the file does not get to choose them.
        victim = self.root / 'sys' / 'victim'
        for rel in ('../etc/passwd', 'devices/../../victim/power/wakeup', 'power/mem_sleep',
                    'devices/platform/gpio-keys/power/control', 'class/rtc/rtc0/power/wakeup'):
            with self.subTest(path=rel), tempfile.TemporaryDirectory() as d:
                self.root = pathlib.Path(d)
                self.file = self.root / 'snap.json'
                target = self.changed()
                snap = json.loads(self.file.read_text())
                snap['wakeup'][rel] = 'enabled'
                self.file.write_text(json.dumps(snap))
                status, out = self.restore(target)
                self.assertEqual((status, out['refused'], target.writes), (2, 'snapshot-unreadable', []))
                self.assertIn(rel, out['detail'])
        self.assertFalse(victim.exists())

    def test_a_selection_no_longer_offered_is_not_replaced_by_another(self):
        target = self.changed()
        target.set('power/mem_sleep', '[s2idle]')
        status, out = self.restore(target)
        row = self.rows(out)['power/mem_sleep']
        self.assertEqual((status, out['ok'], row['wrote'], row['after'], row['matches']),
                         (1, False, None, '[s2idle]', False))
        self.assertIn("'deep' is not offered", row['error'])
        self.assertNotIn('power/mem_sleep', [rel for rel, _ in target.writes])
        self.assertTrue(self.rows(out)[USB]['matches'])  # the other settings are still put back

    def test_the_selection_is_what_is_compared_not_the_list_around_it(self):
        target = self.changed()
        target.set('power/mem_sleep', 's2idle shallow [deep]')
        _, out = self.restore(target)
        row = self.rows(out)['power/mem_sleep']
        self.assertEqual((row['wrote'], row['after'], row['matches']), (None, 's2idle shallow [deep]', True))

    def test_a_write_the_kernel_refuses_is_reported_and_the_rest_goes_on(self):
        target = self.changed(write_errors={USB: OSError(22, 'Invalid argument')})
        status, out = self.restore(target)
        row = self.rows(out)[USB]
        self.assertEqual((status, out['ok'], out['written']), (1, False, 2))
        self.assertEqual((row['wrote'], row['after'], row['matches']), (None, 'enabled', False))
        self.assertIn('Invalid argument', row['error'])
        self.assertEqual([s for s, r in self.rows(out).items() if not r['matches']], [USB])
        # One write(2) reached the fake for the refused attribute, and one for each of the others (issue #54).
        self.assertEqual(sorted(target.writes), sorted([('power/mem_sleep', 'deep\n'), (USB, 'disabled\n'),
                                                        (KEYS, 'enabled\n')]))
        self.assertEqual(target.sysfs.fds, {})

    def test_the_fake_receives_a_refused_buffered_write_twice(self):
        # That the test above can fail (D5): the write the script used to make, `Path.write_text`, reaches the
        # fake twice when refused, once at the flush and once more when the file is closed.
        target = self.changed(write_errors={USB: OSError(22, 'Invalid argument')})
        with self.assertRaises(OSError):
            target.sysfs.buffered_write(target.sys / USB, 'disabled\n')
        self.assertEqual(target.sysfs.count(USB), 2)
        target.sysfs.buffered_write(target.sys / KEYS, 'enabled\n')
        self.assertEqual(target.sysfs.count(KEYS), 1)  # a write the kernel accepts is made once either way

    def test_an_attribute_that_is_not_there_is_not_created(self):
        target = FakeTarget(self.root)
        missing = target.sys / 'devices/soc0/power/wakeup'
        with self.assertRaises(FileNotFoundError):
            target.write(missing, 'enabled\n')
        self.assertFalse(missing.exists())
        self.assertEqual((target.writes, target.sysfs.fds), ([], {}))

    def test_a_write_the_kernel_accepts_and_ignores_does_not_count_as_restored(self):
        for rel in ('power/mem_sleep', KEYS):
            with self.subTest(ignored=rel), tempfile.TemporaryDirectory() as d:
                self.root = pathlib.Path(d)
                self.file = self.root / 'snap.json'
                target = self.changed(ignored=[rel])
                status, out = self.restore(target)
                row = self.rows(out)[rel]
                self.assertEqual((status, out['ok'], row['matches'], row['error']), (1, False, False, None))
                self.assertIsNotNone(row['wrote'])  # it was written; reading it back is what decides

    def test_an_attribute_the_board_no_longer_has_is_reported(self):
        target = self.changed()
        (target.sys / USB).unlink()
        status, out = self.restore(target)
        row = self.rows(out)[USB]
        self.assertEqual((status, row['found'], row['wrote'], row['matches']), (1, None, None, False))
        self.assertIn('not readable', row['error'])

    def test_a_value_the_snapshot_does_not_hold_is_not_restored(self):
        target = self.changed()
        snap = json.loads(self.file.read_text())
        snap['wakeup'][USB] = None
        snap['power']['mem_sleep'] = None
        self.file.write_text(json.dumps(snap))
        status, out = self.restore(target)
        rows = self.rows(out)
        self.assertEqual(status, 1)
        self.assertEqual([(rows[s]['wrote'], rows[s]['matches']) for s in ('power/mem_sleep', USB)],
                         [(None, False), (None, False)])
        self.assertIn('no selection', rows['power/mem_sleep']['error'])
        self.assertIn('no value', rows[USB]['error'])

    def test_an_attribute_that_is_not_in_the_snapshot_is_listed_and_left_alone(self):
        target = self.changed()
        new = 'devices/platform/soc@0/usb@4e00000/usb1/power/wakeup'
        (target.sys / new).parent.mkdir(parents=True)
        target.set(new, 'enabled')
        status, out = self.restore(target)
        self.assertEqual((status, out['not_in_snapshot'], target.get(new)), (0, [new], 'enabled'))
        self.assertNotIn(new, [rel for rel, _ in target.writes])


class MainTest(Case):
    def test_a_failure_of_the_script_itself_still_ends_in_one_json_result(self):
        class Broken(FakeTarget):
            def dts(self):
                raise RuntimeError('boom')
        status, out = self.run_main(['snapshot', '--out', str(self.file)], Broken(self.root))
        self.assertEqual((status, out['command'], out['ok'], out['refused'], out['detail']),
                         (1, 'snapshot', False, None, 'RuntimeError: boom'))
        self.assertFalse(self.file.exists())

    def test_a_command_is_required(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            snapshot.parse([])

    def test_selected_and_offered(self):
        self.assertEqual(snapshot.selected('s2idle [deep]'), 'deep')
        self.assertIsNone(snapshot.selected('s2idle deep'))
        self.assertIsNone(snapshot.selected(None))
        self.assertEqual(snapshot.offered('[s2idle] deep'), ['s2idle', 'deep'])
        self.assertEqual(snapshot.offered(None), [])


if __name__ == '__main__':
    unittest.main()
