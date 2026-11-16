"""target/mcuprobe.py against a fake OpenOCD (issue #55).

FakeOpenOcd stands in for the one function through which the probe runs
OpenOCD. It keeps a 768 KB SRAM image, writes it out for `dump_image`, and
answers a line of `mrw` reads with a `PROBE` line, moving its clock 2 ms per
word read so that a live block's tick word moves between the first and last
read, as it did on the board on 2026-11-16. Nothing here is the STM32, its
debug port or the board's OpenOCD; the command lines are the ones the
scratch `probe.sh` ran there (`targets/uno-q/trials/continuity-2026-11-16T191835Z/`).
"""
import contextlib
import importlib.util
import io
import json
import pathlib
import re
import struct
import sys
import unittest
from unittest import mock

TARGET = pathlib.Path(__file__).resolve().parents[1] / 'target'
spec = importlib.util.spec_from_file_location('mcuprobe_under_test', TARGET / 'mcuprobe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

BASE = probe.SRAM_BASE


class FakeOpenOcd:
    def __init__(self, fmt='0x%08x', ms_per_read=2):
        self.sram = bytearray(probe.SRAM_SIZE)
        self.live = []
        self.now, self.ms_per_read, self.fmt = 10000, ms_per_read, fmt
        self.calls, self.fail, self.dump_size, self.output = [], None, None, None

    def put(self, addr, words, live=True):
        struct.pack_into('<6I', self.sram, addr - BASE, *words)
        if live:
            self.live.append(addr)

    def word(self, addr):
        return struct.unpack_from('<I', self.sram, addr - BASE)[0]

    def advance(self):
        self.now += self.ms_per_read
        for b in self.live:
            struct.pack_into('<I', self.sram, b - BASE + 12, self.now & 0xFFFFFFFF)
            struct.pack_into('<I', self.sram, b - BASE + 16, (self.word(b + 16) + 1) & 0xFFFFFFFF)

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        if self.fail:
            return self.fail
        cmd = argv[argv.index('-c') + 1]
        if 'dump_image' in cmd:
            path = re.search(r'dump_image (\S+) ', cmd).group(1)
            pathlib.Path(path).write_bytes(bytes(self.sram[:self.dump_size or len(self.sram)]))
            return 0, 'Info : dumped\n'
        if self.output is not None:
            return 0, self.output
        values = []
        for a in re.findall(r'\[mrw (0x[0-9a-f]+)\]', cmd):
            self.advance()
            values.append(self.fmt % self.word(int(a, 16)))
        return 0, 'Info : clock speed 1000 kHz\nPROBE %s\n' % ' '.join(values)


def block(variant=1, millis=0, loops=0, fired=0, magic=probe.MAGIC, layout=probe.LAYOUT):
    return [magic, layout, variant, millis, loops, fired]


class Clock:
    def __init__(self):
        self.t = 0

    def __call__(self):
        self.t += 1000
        return self.t


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.ocd = FakeOpenOcd()
        self.probe = probe.DebugProbe('openocd -f board.cfg', run=self.ocd, clock=Clock())

    def test_a_live_block_reads_good(self):
        self.ocd.put(BASE + 0x1000, block(variant=2, fired=4))
        r = self.probe.read(BASE + 0x1000)
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['source'], 'debug')
        self.assertEqual(r['addr'], '0x20001000')
        self.assertEqual(r['millis'], [10002, 10014])  # the tick read first and last, six reads apart
        self.assertEqual((r['variant'], r['fired']), (2, 4))
        self.assertEqual(r['boottime_ns'], [1000, 2000])
        self.assertNotIn('error', r)

    def test_the_tick_word_is_read_first_and_last(self):
        self.ocd.put(BASE + 0x1000, block())
        self.probe.read(BASE + 0x1000)
        argv, timeout = self.ocd.calls[-1]
        self.assertEqual(argv[:3], ['openocd', '-f', 'board.cfg'])
        addrs = re.findall(r'\[mrw (0x[0-9a-f]+)\]', argv[-1])
        self.assertEqual(addrs, ['0x2000100c', '0x20001000', '0x20001004', '0x20001008', '0x20001010',
                                 '0x20001014', '0x2000100c'])
        self.assertNotIn('halt', argv[-1])
        self.assertNotIn('reset', argv[-1])
        self.assertEqual(timeout, probe.READ_TIMEOUT_S)

    def test_decimal_words_are_read_too(self):
        self.ocd.fmt = '%d'
        self.ocd.put(BASE + 0x40, block())
        self.assertTrue(self.probe.read(BASE + 0x40)['ok'])

    def test_each_bad_reading_is_named(self):
        cases = {
            'magic-mismatch': dict(words=block(magic=0xEE1C0DE4)),
            'layout-mismatch': dict(words=block(layout=0x5EED0001)),
            'variant-unknown': dict(words=block(variant=3)),
            'bracket-backwards': dict(words=block(millis=500), live=False, output='PROBE 600 %d %d 1 0 0 599'
                                      % (probe.MAGIC, probe.LAYOUT)),
            'bracket-too-wide': dict(words=block(), ms_per_read=200),
            'no-reading': dict(words=block(), output='Error: target not examined yet\n'),
        }
        for failure, case in cases.items():
            with self.subTest(failure=failure):
                self.setUp()
                self.ocd.ms_per_read = case.get('ms_per_read', 2)
                self.ocd.output = case.get('output')
                self.ocd.put(BASE + 0x80, case['words'], live=case.get('live', True))
                r = self.probe.read(BASE + 0x80)
                self.assertFalse(r['ok'])
                self.assertEqual(r['failure'], failure)
                self.assertTrue(r['detail'])

    def test_a_probe_line_that_cannot_be_read_is_no_reading(self):
        for line in ('PROBE 1 2 3', 'PROBE 1 2 3 4 5 6 x', 'PROBE'):
            with self.subTest(line=line):
                self.ocd.output = line + '\n'
                self.assertEqual(self.probe.read(BASE)['failure'], 'no-reading')

    def test_openocd_failing_is_named_and_does_not_raise(self):
        for fail in ((1, 'Error: unable to open gpiochip'), (None, 'timed out after 30 s')):
            with self.subTest(fail=fail):
                self.ocd.fail = fail
                r = self.probe.read(BASE)
                self.assertEqual((r['ok'], r['failure']), (False, 'openocd-failed'))
                self.assertIn(fail[1], r['detail'])
                self.assertEqual(len(r['boottime_ns']), 2)

    def test_scan_finds_aligned_blocks_only(self):
        self.ocd.put(BASE + 0x100, block())
        self.ocd.put(BASE + 0xBFFE8, block())
        pattern = struct.pack('<2I', probe.MAGIC, probe.LAYOUT)
        self.ocd.sram[0x202:0x20a] = pattern  # not on a word boundary
        self.ocd.sram[0x300:0x304] = pattern[:4]  # the magic alone
        self.assertEqual(self.probe.scan(), [BASE + 0x100, BASE + 0xBFFE8])
        cmd = self.ocd.calls[-1][0][-1]
        self.assertIn('targets stm32u5.ap0; dump_image ', cmd)
        self.assertTrue(cmd.endswith(' 0x20000000 0xc0000; shutdown'))
        self.assertEqual(self.ocd.calls[-1][1], probe.SCAN_TIMEOUT_S)

    def test_scan_failures(self):
        self.ocd.dump_size = 1024
        with self.assertRaises(probe.ProbeFailure) as e:
            self.probe.scan()
        self.assertEqual(e.exception.failure, 'openocd-failed')
        self.ocd.fail = (1, 'Error: no device found')
        with self.assertRaises(probe.ProbeFailure) as e:
            self.probe.scan()
        self.assertEqual(e.exception.failure, 'openocd-failed')

    def test_scan_with_no_dump_written(self):
        self.probe.run = lambda argv, timeout: (0, '')
        with self.assertRaises(probe.ProbeFailure) as e:
            self.probe.scan()
        self.assertEqual(e.exception.failure, 'openocd-failed')

    def test_locate_keeps_the_copy_whose_clock_moves(self):
        self.ocd.put(BASE + 0x100, block(), live=False)  # an initial copy nothing updates
        self.ocd.put(BASE + 0x2000, block(variant=2))
        self.assertEqual(self.probe.locate(), BASE + 0x2000)

    def test_locate_with_nothing_live(self):
        self.ocd.put(BASE + 0x100, block(), live=False)
        with self.assertRaises(probe.ProbeFailure) as e:
            self.probe.locate()
        self.assertEqual(e.exception.failure, 'probe-not-found')
        with self.assertRaises(probe.ProbeFailure) as e:
            probe.DebugProbe('openocd', run=FakeOpenOcd(), clock=Clock()).locate()
        self.assertEqual(e.exception.failure, 'probe-not-found')

    def test_locate_with_two_live_blocks_refuses_to_choose(self):
        self.ocd.put(BASE + 0x100, block())
        self.ocd.put(BASE + 0x2000, block())
        with self.assertRaises(probe.ProbeFailure) as e:
            self.probe.locate()
        self.assertEqual(e.exception.failure, 'probe-ambiguous')

    def test_the_command_line(self):
        ocd = FakeOpenOcd()
        ocd.put(BASE + 0x100, block())
        with mock.patch.object(probe, 'run_command', ocd), mock.patch.object(probe, 'boottime_ns', Clock()):
            for argv, status, key in ((['locate'], 0, 'addr'), (['read', '0x20000100'], 0, 'millis'),
                                      (['scan'], 0, 'candidates'), (['read', '0x20000200'], 1, 'failure')):
                with self.subTest(argv=argv):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        self.assertEqual(probe.main(['--openocd', 'openocd -f x.cfg'] + argv), status)
                    out = json.loads(buf.getvalue())
                    self.assertIn(key, out)
            ocd.fail = (1, 'no adapter')
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(probe.main(['locate']), 1)
            self.assertEqual(json.loads(buf.getvalue())['failure'], 'openocd-failed')
        self.assertEqual(ocd.calls[-1][0][0], '/opt/openocd/bin/openocd')


class RunCommandTest(unittest.TestCase):
    def test_exit_status_and_both_streams(self):
        status, out = probe.run_command([sys.executable, '-c', 'import sys; print("a"); '
                                         'sys.stderr.write("PROBE 1\\n"); sys.exit(3)'], 10)
        self.assertEqual(status, 3)
        self.assertIn('a', out)
        self.assertIn('PROBE 1', out)

    def test_a_missing_program_and_a_timeout(self):
        self.assertIsNone(probe.run_command(['/nonexistent/openocd'], 5)[0])
        status, out = probe.run_command([sys.executable, '-c', 'import time; time.sleep(30)'], 0.5)
        self.assertIsNone(status)
        self.assertIn('timed out', out)


if __name__ == '__main__':
    unittest.main()
