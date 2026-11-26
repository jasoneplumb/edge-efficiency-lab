"""host/bughopper.py against a fake FT230X and a fake clock (issue #77).

No USB device is opened and no control request reaches any device here.
FakeFt230x stands in for the adapter at the level of the control transfer: it
accepts only the three vendor requests the scratch tools sent on 2026-11-17/18
(set bit mode, read pins, read an EEPROM word), with the arguments they used,
and fails the test on anything else. Its EEPROM is the 48 bytes `eeprom.py`
printed, read from the committed record, so the CBUS functions the tool sees
are the ones the bench's adapter reported. What its pins read back is made up
from what the scratch tools printed (`pins 0xf0` released, `0xf1` with CBUS0
held), and with `undriven` from what the bench's adapter read before any bit
mode on 2026-11-20 (`0xFF`, issue #95). Nothing here shows what the board does when a line is pulled low; that
is in docs/VALIDATION.md, from the scratch tools.
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import signal
import sys
import types
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
TOOL = HERE.parent / 'host' / 'bughopper.py'
spec = importlib.util.spec_from_file_location('bughopper_under_test', TOOL)
bughopper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bughopper)

OBSERVATIONS = HERE.parent / 'trials' / 'bughopper-control-lines-2026-11-18' / 'observations.txt'
SERIAL = 'FAKE0001'


def recorded_eeprom():
    """The bytes after `eeprom ` in the record: what eeprom.py read from the bench's adapter."""
    for line in OBSERVATIONS.read_text().splitlines():
        if line.startswith('eeprom '):
            return bytes.fromhex(line.split()[1])
    raise AssertionError('no eeprom line in %s' % OBSERVATIONS)


class FakeFt230x:
    """An FT230X at the control-transfer level. `levels` is the low nibble driven; `timeline` is (time, levels).
    `undriven`: no bit mode set since it enumerated, so the pins read 0xFF until the first set-bitmode (#95)."""

    def __init__(self, bench, eeprom=None, start_levels=0, fail_at=None, readback=None, undriven=False):
        self.bench, self.undriven = bench, undriven
        self.eeprom = bytearray(recorded_eeprom() if eeprom is None else eeprom) + bytearray(128)
        self.mode, self.levels = None, start_levels
        self.timeline, self.requests = [], []
        self.fail_at, self.readback = fail_at, readback  # fail_at: set-bitmode numbers (1-based) that raise

    def out(self, request, value, index):
        self.requests.append(('out', request, value, index))
        assert (request, index) == (0x0B, 1), 'only set-bitmode on interface 1 is sent: %r' % ((request, index),)
        assert value >> 8 == 0x20 and value & 0xF0 == 0xF0, 'CBUS bit-bang, all four outputs: 0x%04x' % value
        writes = sum(1 for r in self.requests if r[0] == 'out')
        if self.fail_at and writes in self.fail_at:
            raise bughopper.AdapterError('USBError: [Errno 19] No such device (fake)')
        self.mode, self.levels = 0x20, value & 0x0F
        self.timeline.append((self.bench.t, self.levels))

    def inp(self, request, value, index, length):
        self.requests.append(('in', request, value, index, length))
        if request == 0x0C:
            assert (value, index, length) == (0, 1, 1)
            if self.undriven and self.mode is None:
                return bytes([0xFF])
            low = self.levels if self.readback is None else self.readback
            return bytes([0xF0 | low])
        assert request == 0x90 and value == 0 and length == 2, 'only an EEPROM word read: %r' % (self.requests[-1],)
        return bytes(self.eeprom[2 * index:2 * index + 2])

    def writes(self):
        return [r for r in self.requests if r[0] == 'out']

    def ever(self, cbus):
        return any(levels >> cbus & 1 for _, levels in self.timeline)

    def asserted_for(self, cbus):
        """Seconds each assertion of one output lasted, by the fake clock."""
        spans, since = [], None
        for t, levels in self.timeline:
            if levels >> cbus & 1 and since is None:
                since = t
            elif not levels >> cbus & 1 and since is not None:
                spans.append(round(t - since, 6))
                since = None
        return spans


class FakeBench(bughopper.Bench):
    def __init__(self, adapters=None, unreadable=(), on_sleep=None):
        self.t = 100.0
        self.adapters = adapters
        self.unreadable, self.on_sleep, self.slept, self.asked = list(unreadable), on_sleep, [], []

    def find(self, serial):
        self.asked.append(serial)
        return [ad for number, ad in self.adapters if number == serial], self.unreadable

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        if self.on_sleep:
            self.on_sleep(len(self.slept))
        self.t += seconds


def bench_with(**fake):
    bench = FakeBench()
    ft = FakeFt230x(bench, **fake)
    bench.adapters = [(SERIAL, ft)]
    return bench, ft


def raising_at(n, exception):
    """An on_sleep that raises at the n-th sleep: the second is the pulse's assertion."""
    def on_sleep(count):
        if count == n:
            raise exception
    return on_sleep


def run(argv, bench):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        status = bughopper.main(argv, bench)
    lines = out.getvalue().splitlines()
    assert len(lines) == 1, 'exactly one JSON object on stdout: %r' % lines
    return status, json.loads(lines[0])


class RecordTest(unittest.TestCase):
    def test_the_recorded_eeprom_has_all_four_cbus_pins_in_io_mode(self):
        bench, ft = bench_with()
        status, r = run(['--serial', SERIAL, 'status'], bench)
        self.assertEqual(status, 0)
        self.assertEqual(r['eeprom_cbus'], ['IOMODE'] * 4)
        self.assertTrue(r['io_mode'])


class StatusTest(unittest.TestCase):
    def test_status_writes_nothing(self):
        bench, ft = bench_with()
        status, r = run(['--serial', SERIAL, 'status'], bench)
        self.assertEqual(ft.writes(), [])
        self.assertEqual((r['action'], r['ok'], r['pins_before'], r['held']), ('status', True, 0xF0, []))

    def test_status_reports_a_held_forced_boot(self):
        bench, ft = bench_with(start_levels=1)
        status, r = run(['--serial', SERIAL, 'status'], bench)
        self.assertEqual(r['held'], ['forced_boot'])
        self.assertTrue(r['levels_before']['forced_boot'])
        self.assertEqual(ft.writes(), [])

    def test_status_reports_an_eeprom_that_is_not_io_mode_and_is_not_refused(self):
        eeprom = bytearray(recorded_eeprom())
        eeprom[0x1A + 2] = 0x01
        bench, ft = bench_with(eeprom=eeprom)
        status, r = run(['--serial', SERIAL, 'status'], bench)
        self.assertEqual(status, 0)
        self.assertEqual(r['eeprom_cbus'], ['IOMODE', 'IOMODE', 'RXLED', 'IOMODE'])
        self.assertFalse(r['io_mode'])


class UndrivenAdapterTest(unittest.TestCase):
    """An adapter not driven since it enumerated reads 0xFF: its pins as inputs, not four outputs held (#95)."""

    def test_status_reports_no_bit_mode_and_no_held_outputs(self):
        bench, ft = bench_with(undriven=True)
        status, r = run(['--serial', SERIAL, 'status'], bench)
        self.assertEqual(status, 0)
        self.assertEqual((r['ok'], r['pins_before'], r['pins_after'], r['bitbang']), (True, 0xFF, 0xFF, False))
        self.assertEqual((r['held'], r['levels_before'], r['levels_after']), (None, None, None))
        self.assertEqual(ft.writes(), [])

    def test_a_driven_adapter_reads_as_bit_mode(self):
        for start, held in ((0, []), (1, ['forced_boot'])):
            bench, ft = bench_with(start_levels=start)
            status, r = run(['--serial', SERIAL, 'status'], bench)
            self.assertEqual((r['bitbang'], r['held']), (True, held))
            self.assertIsNotNone(r['levels_before'])

    def test_the_bench_sequence_status_release_status(self):
        bench, ft = bench_with(undriven=True)
        _, first = run(['--serial', SERIAL, 'status'], bench)
        status, rel = run(['--serial', SERIAL, 'release'], bench)
        _, second = run(['--serial', SERIAL, 'status'], bench)
        self.assertEqual((first['pins_before'], first['held']), (0xFF, None))
        self.assertEqual((status, rel['ok'], rel['pins_before'], rel['bitbang'], rel['pins_after']),
                         (0, True, 0xFF, False, 0xF0))
        self.assertEqual((second['pins_before'], second['bitbang'], second['held']), (0xF0, True, []))

    def test_no_action_is_refused_as_a_held_forced_boot(self):
        for argv, timeline in ((['vol-down-pulse'], [0, 0b1000, 0]), (['power-cycle'], [0, 0b0100, 0]),
                               (['raw-pulse', '--cbus', '1', '--ms', '100', '--unverified'], [0, 0b0010, 0]),
                               (['forced-boot', 'hold'], [1]), (['release'], [0])):
            bench, ft = bench_with(undriven=True)
            status, r = run(['--serial', SERIAL] + argv, bench)
            self.assertEqual((status, r['ok'], r['bitbang']), (0, True, False), argv)
            self.assertIsNone(r['levels_before'], argv)
            self.assertEqual([lv for _, lv in ft.timeline], timeline, argv)

    def test_only_0xff_reads_as_undriven(self):
        for start in range(0xF):
            bench, ft = bench_with(start_levels=start)
            status, r = run(['--serial', SERIAL, 'status'], bench)
            self.assertTrue(r['bitbang'], hex(start))
        bench, ft = bench_with(start_levels=0b1101)
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual((status, r['error']), (2, 'forced-boot-held'), 'a driven CBUS0 is still refused')


class NamedActionTest(unittest.TestCase):
    def test_vol_down_pulse_asserts_cbus3_alone_for_the_default_200_ms_and_releases(self):
        bench, ft = bench_with()
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual(status, 0)
        self.assertEqual([lv for _, lv in ft.timeline], [0, 0b1000, 0])
        self.assertEqual(ft.asserted_for(3), [0.2])
        self.assertEqual(bench.slept, [bughopper.SETTLE_S, 0.2])
        self.assertEqual((r['ok'], r['released'], r['held'], r['levels_after']['vol_down']), (True, True, [], False))
        self.assertEqual(r['pulse'], {'cbus': 3, 'line': 'vol_down', 'requested_ms': 200})
        self.assertEqual(r['asserted_ms'], 200.0)

    def test_vol_down_pulse_length_is_bounded(self):
        for ms, ok in (('49', False), ('50', True), ('500', True), ('501', False), ('0', False), ('x', False)):
            bench, ft = bench_with()
            if ok:
                status, r = run(['--serial', SERIAL, 'vol-down-pulse', '--ms', ms], bench)
                self.assertEqual(ft.asserted_for(3), [int(ms) / 1000], ms)
            else:
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out:
                    with self.assertRaises(SystemExit) as e:
                        bughopper.main(['--serial', SERIAL, 'vol-down-pulse', '--ms', ms], bench)
                self.assertEqual((e.exception.code, out.getvalue()), (2, ''), ms)
                self.assertEqual(ft.requests, [], ms)

    def test_power_cycle_asserts_cbus2_alone_for_1500_ms_and_releases(self):
        bench, ft = bench_with()
        status, r = run(['--serial', SERIAL, 'power-cycle'], bench)
        self.assertEqual(status, 0)
        self.assertEqual([lv for _, lv in ft.timeline], [0, 0b0100, 0])
        self.assertEqual(ft.asserted_for(2), [1.5])
        self.assertEqual((r['held'], r['flashing_mode'], r['pulse']['line']), ([], False, 'power_switch_disable'))

    def test_power_cycle_is_refused_while_forced_boot_is_held(self):
        bench, ft = bench_with(start_levels=1)
        status, r = run(['--serial', SERIAL, 'power-cycle'], bench)
        self.assertEqual((status, r['error']), (2, 'forced-boot-held'))
        self.assertIn('flashing mode', r['detail'])
        self.assertEqual(ft.writes(), [])

    def test_power_cycle_into_flashing_mode_holds_cbus0_throughout_and_leaves_it_held(self):
        bench, ft = bench_with()
        status, r = run(['--serial', SERIAL, 'power-cycle', '--into-flashing-mode'], bench)
        self.assertEqual(status, 0)
        self.assertEqual([lv for _, lv in ft.timeline], [0b0001, 0b0101, 0b0001])
        self.assertEqual(ft.asserted_for(2), [1.5])
        self.assertEqual((r['held'], r['flashing_mode'], r['released']), (['forced_boot'], True, True))
        self.assertTrue(r['levels_after']['forced_boot'])

    def test_power_cycle_into_flashing_mode_runs_with_forced_boot_already_held(self):
        bench, ft = bench_with(start_levels=1)
        status, r = run(['--serial', SERIAL, 'power-cycle', '--into-flashing-mode'], bench)
        self.assertEqual((status, [lv for _, lv in ft.timeline]), (0, [1, 5, 1]))

    def test_forced_boot_hold_and_release(self):
        bench, ft = bench_with()
        status, r = run(['--serial', SERIAL, 'forced-boot', 'hold'], bench)
        self.assertEqual((status, r['action'], r['held'], ft.levels), (0, 'forced-boot hold', ['forced_boot'], 1))
        status, r = run(['--serial', SERIAL, 'forced-boot', 'release'], bench)
        self.assertEqual((status, r['held'], ft.levels), (0, [], 0))
        self.assertEqual(bench.slept, [])

    def test_release_releases_everything_a_held_forced_boot_included(self):
        bench, ft = bench_with(start_levels=0b1101)
        status, r = run(['--serial', SERIAL, 'release'], bench)
        self.assertEqual((status, ft.levels, r['held'], r['pins_before']), (0, 0, [], 0xFD))

    def test_a_pulse_is_refused_while_forced_boot_is_held(self):
        for argv in (['vol-down-pulse'], ['raw-pulse', '--cbus', '1', '--ms', '100', '--unverified']):
            bench, ft = bench_with(start_levels=1)
            status, r = run(['--serial', SERIAL] + argv, bench)
            self.assertEqual((status, r['error']), (2, 'forced-boot-held'), argv)
            self.assertEqual(ft.writes(), [], argv)

    def test_a_pulse_releases_an_output_left_asserted_other_than_cbus0_first(self):
        bench, ft = bench_with(start_levels=0b0100)
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual([lv for _, lv in ft.timeline], [0, 0b1000, 0])

    def test_no_named_action_touches_cbus1(self):
        for argv in (['release'], ['forced-boot', 'hold'], ['forced-boot', 'release'], ['power-cycle'],
                     ['power-cycle', '--into-flashing-mode'], ['vol-down-pulse', '--ms', '500']):
            bench, ft = bench_with()
            run(['--serial', SERIAL] + argv, bench)
            self.assertFalse(ft.ever(1), argv)

    def test_every_action_but_a_hold_ends_with_all_outputs_released(self):
        for argv in (['release'], ['forced-boot', 'release'], ['power-cycle'], ['vol-down-pulse'],
                     ['raw-pulse', '--cbus', '0', '--ms', '1', '--unverified']):
            bench, ft = bench_with()
            status, r = run(['--serial', SERIAL] + argv, bench)
            self.assertEqual((status, ft.timeline[-1][1], r['held']), (0, 0, []), argv)


class RawPulseTest(unittest.TestCase):
    def test_cbus1_only_behind_the_unverified_flag(self):
        bench, ft = bench_with()
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit):
                bughopper.main(['--serial', SERIAL, 'raw-pulse', '--cbus', '1', '--ms', '500'], bench)
        self.assertEqual((out.getvalue(), ft.requests), ('', []))
        self.assertIn('--unverified', err.getvalue())
        status, r = run(['--serial', SERIAL, 'raw-pulse', '--cbus', '1', '--ms', '500', '--unverified'], bench)
        self.assertEqual((status, ft.asserted_for(1), r['pulse']['line']), (0, [0.5], 'cbus1_unverified'))

    def test_the_raw_index_and_length_are_bounded(self):
        for argv in (['--cbus', '4', '--ms', '10'], ['--cbus', '-1', '--ms', '10'], ['--cbus', '1', '--ms', '0'],
                     ['--cbus', '1', '--ms', '15001']):
            bench, ft = bench_with()
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(SystemExit):
                    bughopper.main(['--serial', SERIAL, 'raw-pulse', '--unverified'] + argv, bench)
            self.assertEqual((out.getvalue(), ft.requests), ('', []), argv)

    def test_cbus1_is_named_nowhere_in_the_help_but_as_unverified(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
            bughopper.parse(['--help'])
        actions = out.getvalue().split('positional arguments')[1]
        self.assertNotIn('cbus1', actions.lower().replace('raw-pulse', ''))
        self.assertIn('UNVERIFIED', out.getvalue())


class RefusalTest(unittest.TestCase):
    def test_no_adapter_with_the_serial_is_refused_and_no_other_device_is_sent_anything(self):
        bench = FakeBench(unreadable=['ValueError: The device has no langid'])
        other = FakeFt230x(bench)
        bench.adapters = [('DP0OTHER', other)]
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual((status, r['error'], r['serial']), (2, 'adapter-not-found', SERIAL))
        self.assertEqual(r['unreadable'], ['ValueError: The device has no langid'])
        self.assertEqual(other.requests, [])

    def test_two_adapters_with_one_serial_are_refused(self):
        bench = FakeBench()
        a, b = FakeFt230x(bench), FakeFt230x(bench)
        bench.adapters = [(SERIAL, a), (SERIAL, b)]
        status, r = run(['--serial', SERIAL, 'power-cycle'], bench)
        self.assertEqual((status, r['error'], r['count']), (2, 'adapter-ambiguous', 2))
        self.assertEqual((a.requests, b.requests), ([], []))

    def test_an_eeprom_not_in_io_mode_refuses_every_write(self):
        for cbus in range(4):
            eeprom = bytearray(recorded_eeprom())
            eeprom[0x1A + cbus] = 0x00
            for argv in (['release'], ['vol-down-pulse'], ['forced-boot', 'hold'], ['power-cycle']):
                bench, ft = bench_with(eeprom=eeprom)
                status, r = run(['--serial', SERIAL] + argv, bench)
                self.assertEqual((status, r['error']), (2, 'cbus-not-io-mode'), (cbus, argv))
                self.assertEqual(r['eeprom_cbus'][cbus], 'TRISTATE')
                self.assertEqual(ft.writes(), [], (cbus, argv))

    def test_an_adapter_that_cannot_be_read_is_refused_before_any_write(self):
        bench, ft = bench_with()

        def broken(*_):
            raise bughopper.AdapterError('USBError: [Errno 13] Access denied (fake)')
        ft.inp = broken
        status, r = run(['--serial', SERIAL, 'power-cycle'], bench)
        self.assertEqual((status, r['error']), (2, 'adapter-unreadable'))
        self.assertEqual(ft.writes(), [])

    def test_the_serial_is_an_option_or_the_environment_and_never_a_path(self):
        bench, ft = bench_with()
        with mock.patch.dict(os.environ, {'BUGHOPPER_SERIAL': SERIAL}):
            status, r = run(['status'], bench)
        self.assertEqual((status, bench.asked), (0, [SERIAL]))
        for argv, env in ((['status'], {}), (['--serial', '/dev/cu.usbserial-DP040T7C', 'status'], {}),
                          (['--serial', '', 'status'], {}), (['status'], {'BUGHOPPER_SERIAL': 'a b'})):
            with mock.patch.dict(os.environ, env, clear=True), self.assertRaises(SystemExit) as e, \
                    contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out:
                bughopper.main(argv, FakeBench(adapters=[]))
            self.assertEqual((e.exception.code, out.getvalue()), (2, ''), argv)

    def test_the_bench_serial_is_in_no_constant(self):
        self.assertNotIn('DP040T7C', TOOL.read_text().replace(bughopper.__doc__, ''))


class FailureTest(unittest.TestCase):
    def test_a_release_that_fails_is_reported_as_not_released(self):
        bench, ft = bench_with(fail_at={3})  # the third write is the release
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual((status, r['ok'], r['failure'], r['released']), (1, False, 'usb-error', False))
        self.assertTrue(ft.levels >> 3 & 1, 'the fake was left asserted: the result must say so')

    def test_a_usb_error_while_asserting_is_followed_by_a_release(self):
        bench, ft = bench_with(fail_at={2})
        status, r = run(['--serial', SERIAL, 'power-cycle'], bench)
        self.assertEqual((status, r['failure'], r['released'], ft.levels), (1, 'usb-error', True, 0))
        self.assertEqual(len(ft.writes()), 3)

    def test_ctrl_c_during_a_pulse_releases_and_says_so(self):
        bench, ft = bench_with()
        bench.on_sleep = raising_at(2, KeyboardInterrupt())
        status, r = run(['--serial', SERIAL, 'power-cycle'], bench)
        self.assertEqual((status, r['failure'], r['detail'], r['released']), (1, 'interrupted', 'SIGINT', True))
        self.assertEqual([lv for _, lv in ft.timeline], [0, 0b0100, 0])

    def test_sigterm_during_a_pulse_releases_and_says_so(self):
        bench, ft = bench_with()
        bench.on_sleep = lambda n: n == 2 and os.kill(os.getpid(), signal.SIGTERM)
        before = signal.getsignal(signal.SIGTERM)
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual((status, r['failure'], r['detail'], ft.levels), (1, 'interrupted', 'SIGTERM', 0))
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_a_hold_interrupted_is_still_held_and_says_why(self):
        bench, ft = bench_with()
        bench.on_sleep = raising_at(2, KeyboardInterrupt())
        status, r = run(['--serial', SERIAL, 'power-cycle', '--into-flashing-mode'], bench)
        self.assertEqual((status, r['failure'], ft.levels, r['held']), (1, 'interrupted', 1, ['forced_boot']))

    def test_a_read_back_that_differs_from_what_was_driven_fails(self):
        bench, ft = bench_with(readback=0b1000)
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual((status, r['ok'], r['failure']), (1, False, 'readback-mismatch'))
        self.assertEqual(ft.levels, 0)

    def test_a_defect_is_one_json_object_after_the_outputs_are_released(self):
        bench, ft = bench_with()
        bench.on_sleep = raising_at(2, ZeroDivisionError('a defect'))
        status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bench)
        self.assertEqual((status, r['error']), (2, 'internal-error'))
        self.assertEqual(ft.levels, 0)


class PyusbTest(unittest.TestCase):
    """The real Bench and adapter against a stand-in `usb.core`: the requests as the scratch tools sent them."""

    def stand_in(self, devices, find_raises=None):
        calls = []

        class Device:
            def __init__(self, serial, unreadable=False):
                self.serial, self.unreadable = serial, unreadable

            @property
            def serial_number(self):
                if self.unreadable:
                    raise ValueError('The device has no langid')
                return self.serial

            def ctrl_transfer(self, *args, **kwargs):
                calls.append((self.serial, args, kwargs))
                return bytes([0xF0]) if args[1] == 0x0C else recorded_eeprom()[2 * args[3]:2 * args[3] + 2]

        def find(**kwargs):
            calls.append(('find', kwargs))
            if find_raises:
                raise find_raises
            return iter([Device(*d) for d in devices])
        core = types.ModuleType('usb.core')
        core.find = find
        usb = types.ModuleType('usb')
        usb.core = core
        return {'usb': usb, 'usb.core': core}, calls

    def test_the_transfers_are_the_ones_the_scratch_tools_sent(self):
        modules, calls = self.stand_in([(SERIAL,), ('DP0OTHER',), ('X', True)])
        with mock.patch.dict(sys.modules, modules), mock.patch.object(bughopper.time, 'sleep'):
            status, r = run(['--serial', SERIAL, 'vol-down-pulse'], bughopper.Bench())
        self.assertEqual(status, 0)
        self.assertEqual(calls[0], ('find', {'find_all': True, 'idVendor': 0x0403, 'idProduct': 0x6015}))
        sent = [c for c in calls[1:]]
        self.assertTrue(all(c[0] == SERIAL for c in sent), 'no other device is sent anything')
        args = [c[1] for c in sent]
        self.assertEqual(args[:3], [(0xC0, 0x90, 0, 0x0D, 2), (0xC0, 0x90, 0, 0x0E, 2), (0xC0, 0x0C, 0, 1, 1)])
        self.assertEqual([a for a in args if a[0] == 0x40], [(0x40, 0x0B, 0x20F0, 1, None), (0x40, 0x0B, 0x20F8, 1, None),
                                                             (0x40, 0x0B, 0x20F0, 1, None)])
        self.assertTrue(all(c[2] == {'timeout': 1000} for c in sent))

    def test_without_pyusb_the_module_loads_and_an_action_is_refused(self):
        with mock.patch.dict(sys.modules, {'usb': None, 'usb.core': None}):
            status, r = run(['--serial', SERIAL, 'status'], bughopper.Bench())
        self.assertEqual((status, r['error']), (2, 'pyusb-unavailable'))

    def test_no_usb_backend_is_refused(self):
        modules, calls = self.stand_in([], find_raises=RuntimeError('No backend available'))
        with mock.patch.dict(sys.modules, modules):
            status, r = run(['--serial', SERIAL, 'status'], bughopper.Bench())
        self.assertEqual((status, r['error']), (2, 'usb-unavailable'))
        self.assertIn('No backend available', r['detail'])

    def test_a_short_read_is_an_adapter_error(self):
        class Short:
            def ctrl_transfer(self, *args, **kwargs):
                return b''
        with self.assertRaises(bughopper.AdapterError):
            bughopper.PyusbAdapter(Short()).inp(0x0C, 0, 1, 1)


if __name__ == '__main__':
    unittest.main()
