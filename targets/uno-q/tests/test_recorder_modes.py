"""The recorder's two modes, run under CPython against stand-ins (issue #31).

`firmware/pico2/main.py` is MicroPython for a Pico 2. It imports `machine`
and calls `time.ticks_us`, neither of which a host has. Here its source is
executed by CPython with stand-ins for `machine`, `time`, `select` and
`sys.stdin`: a fake clock that only moves when the script reads it or sleeps,
fake pins a script of timed actions sets, and a fake I2C bus.

**This is not the recorder running.** No MicroPython, no Pico 2, no INA228,
no wiring. It shows which records the script's own logic emits for the levels
and bytes it is handed, and that it stops when the fake bus does not answer.
It shows nothing about timing on the board, what a real bus raises with no
sensor on it, or USB. Every voltage and current below is arithmetic on
made-up register values, not a measurement.

The no-sensor mode is the committed file with its one `SENSOR = True` line
changed to `SENSOR = False`, which is the edit an operator makes.
"""
import contextlib
import io
import json
import pathlib
import re
import sys
import types
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
MAIN = HERE.parent / 'firmware' / 'pico2' / 'main.py'
sys.path.insert(0, str(HERE.parent / 'host'))
from analyze import mark, report, valued

ON, OFF = '\nSENSOR = True ', '\nSENSOR = False '
ARM, EXTERNAL, HEARTBEAT, WAKE, BOOT = 14, 15, 16, 17, 18
FEATHER = dict(arm=6, external=7, heartbeat=8, wake=9, boot=10, bus=1, sda=2, scl=3)
# os.uname().machine as MicroPython's rp2 port builds it (MICROPY_HW_BOARD_NAME + " with " + MICROPY_HW_MCU_NAME),
# read from MicroPython's source on 2026-12-02. CANDIDATES until each is read on its board.
PICO_MACHINES = ('Raspberry Pi Pico with RP2040', 'Raspberry Pi Pico2 with RP2350', 'Raspberry Pi Pico W with RP2040')
FEATHER_MACHINE = 'Adafruit Feather RP2040 with RP2040'
# The pin-map fields of a start record on the Pico family's pins (issue #125).
PICO_START = dict(pin_map='pico', pins=dict(arm=14, external=15, heartbeat=16, wake=17, boot=18), i2c=dict(bus=0, sda=4, scl=5))
# MicroPython's tick counter wraps. 2**30 is the period the fake uses: a candidate, not read from a Pico 2.
# Every run starts half a second before the wrap, so any run longer than that crosses it.
PERIOD = 1 << 30
MS = 1000


class Done(BaseException):
    """The fake clock reached the end of the run. Not an Exception, so the script's own handlers let it through."""


class Bench:
    """What main.py imports, and a clock in microseconds that moves only when the script reads it or sleeps."""

    def __init__(self, ina, stop_us, actions=(), levels=None, selector_a=True, raw_shunt=None, machine=None,
                 faults=None, adc_unreadable=False, gc_us=0):
        self.gc_us = gc_us  # what a collection costs on the fake clock: made up
        self.collections = []  # per gc.collect(): was a conversion triggered and not yet read out
        self.converting = False
        self.stall = None  # (us, fail): the next DIAG_ALRT read finds nothing, then the recorder loses `us`
        self.diag_broken = False
        self.machine = self.MACHINE if machine is None else machine
        self.i2c_args = []
        self.external_pin, self.wake_pin = (FEATHER['external'], FEATHER['wake']) if 'Feather' in self.machine else (EXTERNAL, WAKE)
        self.raw_shunt = self.RAW_SHUNT if raw_shunt is None else raw_shunt
        self.config_writes = []
        self.t = 0
        self.stop_us = stop_us
        self.actions = sorted(actions, key=lambda a: a[0])
        self.levels = levels or {}
        self.selector_a = selector_a  # position A: GP17 observes the node GP15 drives
        self.pins = {}
        self.buses = 0
        self.bus_calls = []
        self.typed = ''
        self.ina = ina
        self.config = 0
        self.ready = False
        self.adc_config = 0
        self.triggers = 0
        # trigger ordinal (0-based) -> 'deaf' (taken, never ready), 'lost' (not taken), ('stall', us) (the conversion
        # finishes while the recorder loses `us` after its first poll) or ('stall_broken', us) (and DIAG_ALRT then fails once)
        self.faults = faults or {}
        self.adc_unreadable = adc_unreadable  # a read of ADC_CONFIG raises, as a failed I2C transfer would
        self.diag_reads = []  # every DIAG_ALRT value the fake answered, in order
        bench = self

        class Pin:
            IN, OUT, PULL_DOWN = 'in', 'out', 'pull_down'

            def __init__(self, n, mode=None, pull=None, value=None):
                self.n, self.mode, self.pull, self.history = n, mode, pull, []
                self.level = bench.levels.get(n, 0) if value is None else value
                bench.pins[n] = self

            def value(self, v=None):
                if v is None:
                    return self.level
                self.level = v
                self.history.append((bench.t, v))
                if self.n == bench.external_pin and bench.selector_a:
                    bench.pins[bench.wake_pin].level = v

        class I2C:
            def __init__(self, *args, **kwargs):
                bench.buses += 1
                bench.i2c_args.append((args, kwargs))

            def readfrom_mem(self, addr, reg, n):
                bench.bus_calls.append(('r', addr, reg))
                return bench.read(reg).to_bytes(n, 'big')

            def writeto_mem(self, addr, reg, data):
                bench.bus_calls.append(('w', addr, reg))
                bench.write(reg, int.from_bytes(data, 'big'))

        class Poll:
            def register(self, *args):
                pass

            def poll(self, timeout):
                return [(0, 1)] if bench.typed else []

        self.modules = dict(
            machine=types.SimpleNamespace(Pin=Pin, I2C=I2C),
            time=types.SimpleNamespace(ticks_us=self.ticks_us, sleep_us=self.advance,
                                       sleep_ms=lambda ms: self.advance(ms * MS),
                                       ticks_diff=lambda a, b: ((a - b + PERIOD // 2) % PERIOD) - PERIOD // 2),
            select=types.SimpleNamespace(poll=Poll, POLLIN=1),
            # os.uname() as MicroPython answers it: made-up strings in the shape of the port's, not read from a board.
            os=types.SimpleNamespace(uname=lambda: types.SimpleNamespace(machine=self.machine, version=self.VERSION)),
            # Not MicroPython's collector: it costs what the test says and its free memory is made up.
            gc=types.SimpleNamespace(collect=self.collect,
                                     mem_free=lambda: self.FREE_AFTER if self.collections else self.FREE_BEFORE))
        self.stdin = types.SimpleNamespace(read=self.read_char)

    def advance(self, us):
        self.t += us
        while self.actions and self.actions[0][0] <= self.t:
            self.actions.pop(0)[1](self)
        if self.t >= self.stop_us:
            raise Done

    FREE_BEFORE, FREE_AFTER = 40000, 150000  # made up

    def collect(self):
        self.collections.append(self.converting)
        self.advance(self.gc_us)

    def ticks_us(self):
        self.advance(7)  # reading the clock costs time, so a loop that never sleeps still ends
        return (PERIOD - 500 * MS + self.t) % PERIOD

    def read_char(self, n):
        c, self.typed = self.typed[:n], self.typed[n:]
        return c

    # The fake INA228. 'present' answers as SLYS021A describes the registers main.py uses; 'other' answers
    # every read with zero; 'absent' raises on every transfer, which is the fake's guess at a bus with no device.
    # 'stuck' is a device whose CONFIG reads back the narrow range's 0x0010 whatever was written.
    RAW_SHUNT, RAW_BUS = 32000, 25600  # made up: 10 mV across the shunt (wide range, 312.5 nV) and 5 V on the bus
    MACHINE = 'Raspberry Pi Pico W with RP2040'  # a candidate string, from MicroPython's source (see PICO_MACHINES)
    VERSION = 'v0.0.0-fake on 2026-01-01'

    def read(self, reg):
        if self.ina == 'absent':
            raise OSError(5)
        if self.ina == 'other':
            return 0
        if reg == 0x05:
            self.converting = False
        if reg == 0x0b:
            if self.diag_broken:
                self.diag_broken = False
                raise OSError(5)
            # Bit 1 is CNVRF, cleared by the read (S4 7.3.4). Bits 15-2 carry a made-up tag, the read's ordinal, so a
            # test can tell which read a recorded value came from; main.py tests bit 1 only.
            ready, self.ready = self.ready, False
            value = ((len(self.diag_reads) + 1) << 2) & 0xFFFC | (2 if ready else 0)
            self.diag_reads.append(value)
            if self.stall:
                (us, broken), self.stall = self.stall, None
                self.advance(us)
                self.ready, self.diag_broken = True, broken
            return value
        if reg == 0x01:
            if self.adc_unreadable:
                raise OSError(5)
            return self.adc_config
        if reg == 0x00 and self.ina == 'stuck':
            return 0x0010
        return {0x3e: 0x5449, 0x3f: 0x2281, 0x00: self.config, 0x04: (self.raw_shunt & 0xFFFFF) << 4,
                0x05: self.RAW_BUS << 4}[reg]

    def write(self, reg, value):
        if self.ina == 'absent':
            raise OSError(5)
        if reg == 0x00:
            self.config_writes.append(value)
            self.config = 0 if value & 0x8000 else value
        elif reg == 0x01 and value >> 12:
            fault = self.faults.get(self.triggers)
            self.triggers += 1
            self.converting = True
            if fault != 'lost':
                self.adc_config = value
            if fault is None:
                self.ready = True
            elif isinstance(fault, tuple):
                self.ready = False  # not finished at the first poll
                self.stall = (fault[1], fault[0] == 'stall_broken')
        elif reg == 0x01:
            self.adc_config = value


def level(pin, v):
    return lambda bench: setattr(bench.pins[pin], 'level', v)


def typed(text):
    def act(bench):
        bench.typed += text
    return act


def run(sensor, ina, stop_ms, actions=(), **kwargs):
    """Execute main.py's source until the fake clock reaches stop_ms. Returns (bench, records, what it raised or None)."""
    source = MAIN.read_text(encoding='utf-8')
    assert source.count(ON) == 1, 'main.py must select its mode on one line'
    if not sensor:
        source = source.replace(ON, OFF)
    bench = Bench(ina, stop_ms * MS, [(t * MS, act) for t, act in actions], **kwargs)
    out, raised = io.StringIO(), None
    with mock.patch.dict(sys.modules, bench.modules), mock.patch.object(sys, 'stdin', bench.stdin), \
            contextlib.redirect_stdout(out):
        try:
            exec(compile(source, str(MAIN), 'exec'), {'__name__': '__main__'})
        except Done:
            pass
        except Exception as e:
            raised = e
    return bench, [json.loads(line) for line in out.getvalue().splitlines()], raised


def of(records, kind, **match):
    return [r for r in records if r['type'] == kind and all(r.get(k) == v for k, v in match.items())]


class Committed(unittest.TestCase):
    def test_the_file_as_committed_expects_its_sensor(self):
        lines = MAIN.read_text(encoding='utf-8').splitlines()
        # Nothing but one line assigns the mode: no path turns a failed probe into no-sensor mode.
        assigned = [line for line in lines if re.search(r'\bSENSOR\s*=[^=]|global\s+SENSOR', line.split('#')[0])]
        self.assertEqual(len(assigned), 1, assigned)
        self.assertTrue(assigned[0].startswith('SENSOR = True '), assigned)


class NoSensor(unittest.TestCase):
    """SENSOR = False: records on the recorder's clock, and nothing of the sensor."""

    def assert_near(self, got_us, want_ms, tol_us=2000):
        self.assertLess(abs(got_us - want_ms * MS), tol_us, (got_us, want_ms))

    def test_start_says_the_sensor_is_absent_and_carries_no_calibration(self):
        for ina in ('absent', 'other', 'present'):  # what is on the bus makes no difference: the bus is not used
            bench, records, raised = run(False, ina, 600, levels={HEARTBEAT: 1})
            self.assertIsNone(raised)
            self.assertEqual(records[0]['type'], 'start')
            self.assertEqual({k: v for k, v in records[0].items() if k != 't_us'},
                             dict(type='start', sensor=False, levels=dict(heartbeat=1, wake=0, boot=0),
                                  board=Bench.MACHINE, micropython=Bench.VERSION, **PICO_START), ina)
            self.assertEqual(len(of(records, 'start')), 1)

    def test_no_sample_and_no_acquisition_error_is_emitted(self):
        _, records, raised = run(False, 'absent', 1500)
        self.assertIsNone(raised)
        self.assertEqual({r['type'] for r in records}, {'start'})

    def test_the_bus_is_not_opened_and_its_pins_are_not_claimed(self):
        bench, _, _ = run(False, 'present', 600)
        self.assertEqual((bench.buses, bench.bus_calls), (0, []))
        self.assertEqual(sorted(bench.pins), [ARM, EXTERNAL, HEARTBEAT, WAKE, BOOT])

    def test_edges_on_the_three_observed_pins_are_events_on_the_recorders_clock(self):
        actions = [(100, level(BOOT, 1)), (250, level(HEARTBEAT, 1)), (500, level(HEARTBEAT, 0)),
                   (600, level(WAKE, 1)), (800, level(WAKE, 0)), (1100, level(BOOT, 0))]
        _, records, raised = run(False, 'absent', 1300, actions, selector_a=False)
        self.assertIsNone(raised)
        events = of(records, 'event')
        self.assertEqual([(e['name'], e['level']) for e in events],
                         [('boot', 1), ('heartbeat', 1), ('heartbeat', 0), ('wake', 1), ('wake', 0), ('boot', 0)])
        for e, (want_ms, _) in zip(events, actions):
            self.assert_near(e['t_us'], want_ms)

    def test_the_clock_runs_on_through_a_wrap_of_the_tick_counter(self):
        # The fake's counter wraps 500 ms into every run.
        actions = [(t, level(HEARTBEAT, n % 2 == 0)) for n, t in enumerate(range(250, 1500, 250))]
        _, records, _ = run(False, 'absent', 1600, actions)
        times = [r['t_us'] for r in records]
        self.assertEqual(times, sorted(times))
        for e, (want_ms, _) in zip(of(records, 'event'), actions):
            self.assert_near(e['t_us'], want_ms)
        self.assertEqual(len(of(records, 'event')), 5)

    def test_mark_is_recorded(self):
        _, records, _ = run(False, 'absent', 900, [(300, typed('MARK request\n')), (600, typed('MARK end\r\n'))])
        marks = of(records, 'mark')
        self.assertEqual([m['name'] for m in marks], ['request', 'end'])
        self.assert_near(marks[0]['t_us'], 300)
        self.assert_near(marks[1]['t_us'], 600)

    def test_arm_pico_drives_one_wake_pulse_and_it_is_observed(self):
        bench, records, raised = run(False, 'absent', 2000, [(300, typed('ARM_PICO 1000\n'))])
        self.assertIsNone(raised)
        self.assertEqual([(m['name'], m['delay_ms']) for m in of(records, 'mark')], [('ARM_PICO', 1000)])
        (up, one), (down, zero) = bench.pins[EXTERNAL].history
        self.assertEqual((one, zero), (1, 0))
        self.assert_near(up, 1300)
        self.assert_near(down - up, 200)
        self.assertEqual([e['level'] for e in of(records, 'event', name='external_assert')], [1, 0])
        # Selector A in the fake: GP17 sees what GP15 drives.
        wake = of(records, 'event', name='wake')
        self.assertEqual([e['level'] for e in wake], [1, 0])
        self.assert_near(wake[0]['t_us'], 1300)
        self.assertEqual(bench.pins[ARM].history, [])

    def test_arm_mcu_pulses_the_arm_line_and_does_not_drive_the_wake_line(self):
        bench, records, _ = run(False, 'absent', 900, [(300, typed('ARM_MCU\n'))])
        self.assertEqual([m['name'] for m in of(records, 'mark')], ['ARM_MCU'])
        (up, one), (down, zero) = bench.pins[ARM].history
        self.assertEqual((one, zero), (1, 0))
        self.assert_near(up, 300)
        self.assert_near(down - up, 200)
        self.assertEqual(bench.pins[EXTERNAL].history, [])

    def test_a_command_it_will_not_take_is_a_command_error(self):
        _, records, _ = run(False, 'absent', 900, [(200, typed('ARM_PICO 1000\n')), (300, typed('ARM_MCU\n')),
                                                  (400, typed('ARM_PICO 5\n')), (500, typed('SAMPLE\n'))])
        self.assertEqual([m['name'] for m in of(records, 'mark')], ['ARM_PICO'])
        errors = of(records, 'command_error')
        self.assertEqual([e.get('command', e.get('error')) for e in errors], ['ARM_MCU', 'ARM_PICO 5', 'SAMPLE'])

    def test_its_trace_gets_a_continuity_verdict_and_no_energy(self):
        """The records the script emits under the stand-ins, through the analyzer. Heartbeat every 250 ms, as the sketch's HEART_MS."""
        actions = [(t, level(HEARTBEAT, n % 2 == 0)) for n, t in enumerate(range(250, 3000, 250))]
        actions += [(300, typed('MARK request\n')), (400, typed('ARM_PICO 1000\n')), (2600, typed('MARK end\n'))]
        _, records, raised = run(False, 'absent', 2900, actions)
        self.assertIsNone(raised)
        r = report(records, mark(records, 'request'), mark(records, 'end'))
        self.assertEqual((r['energy_measured'], r['valid_energy'], r['samples']), (False, False, 0))
        self.assertIsNone(r['energy_j_covered_only'])
        self.assertIsNone(r['mean_w_covered'])
        self.assertTrue(r['valid_continuity'])
        self.assertEqual((r['heartbeat_edges'], r['boot_rising_edges'], r['wake_rising_edges']), (9, 0, 1))
        self.assertAlmostEqual(r['max_heartbeat_gap_s'], .25, places=2)
        self.assertAlmostEqual(r['wake_to_end_s'], 1.2, places=2)


class SensorExpected(unittest.TestCase):
    """SENSOR = True, the file as committed: a sensor that does not answer is an error, and no record is emitted."""

    def assert_refused_to_start(self, ina, error, text):
        bench, records, raised = run(True, ina, 1500, [(300, typed('MARK a\n')), (400, level(HEARTBEAT, 1))])
        self.assertIsInstance(raised, error)
        self.assertIn(text, str(raised))
        self.assertEqual(records, [])  # no start, so nothing claims a mode; and no event or mark from a fallback
        self.assertEqual(bench.buses, 1)
        self.assertLess(bench.t, 100 * MS)  # it stopped; it did not run on
        self.assertEqual((bench.pins[ARM].history, bench.pins[EXTERNAL].history), ([], []))

    def test_a_bus_nothing_answers_on_stops_the_recorder(self):
        self.assert_refused_to_start('absent', OSError, '5')

    def test_a_device_that_is_not_an_ina228_stops_the_recorder(self):
        self.assert_refused_to_start('other', RuntimeError, 'INA228 identity mismatch')

    def test_a_config_that_reads_back_as_the_narrow_range_stops_the_recorder(self):
        self.assert_refused_to_start('stuck', RuntimeError, 'CONFIG readback failed')

    def test_a_shunt_code_at_full_scale_either_sign_is_flagged_saturated(self):
        # 20-bit codes run -524288..524287. The flag is on the code, so it does not depend on the range.
        for code, flagged in ((524287, True), (-524288, True), (524000, True), (-524000, True),
                              (523999, False), (-523999, False), (0, False)):
            _, records, raised = run(True, 'present', 200, raw_shunt=code)
            self.assertIsNone(raised)
            got = of(records, 'sample')
            self.assertTrue(got, code)
            self.assertEqual({(s['raw_s'], s['saturated']) for s in got}, {(code, flagged)}, code)

    def test_with_the_fake_sensor_it_samples_and_says_the_sensor_is_present(self):
        actions = [(250, level(HEARTBEAT, 1)), (300, typed('MARK a\n'))]
        bench, records, raised = run(True, 'present', 1000, actions)
        self.assertIsNone(raised)
        start = records[0]
        self.assertEqual({k: v for k, v in start.items() if k != 't_us'},
                         dict(type='start', sensor=True, shunt_ohm=.015, shunt_lsb_v=0.0000003125, bus_lsb_v=0.0001953125,
                              period_us=10000,
                              offset_v=0.0, gain=1.0, calibration=None, levels=dict(heartbeat=0, wake=0, boot=0),
                              board=Bench.MACHINE, micropython=Bench.VERSION, **PICO_START))
        self.assertEqual(bench.config_writes, [0x8000, 0x0000])  # reset, then the wide range (issue #119)
        samples = of(records, 'sample')
        self.assertTrue(95 <= len(samples) <= 101, len(samples))
        self.assertEqual([s['seq'] for s in samples], list(range(len(samples))))
        self.assertEqual({(s['missed'], s['errors'], s['saturated'], s['raw_s'], s['raw_b']) for s in samples},
                         {(0, 0, False, Bench.RAW_SHUNT, Bench.RAW_BUS)})
        # Raw codes only (D66): no value the recorder would have to turn from a float into text.
        self.assertEqual({tuple(sorted(s)) for s in samples},
                         {('conversion_start_us', 'errors', 'missed', 'raw_b', 'raw_s', 'saturated', 'seq', 't_us', 'type')})
        # The analyzer turns them into values with the start record's constants. Arithmetic on made-up codes, not a measurement.
        values = valued(records, 0, 10 ** 9)[0]
        first = next(r for r in values if r['type'] == 'sample')
        self.assertAlmostEqual(first['v'], 5.0)
        self.assertAlmostEqual(first['i'], 0.01 / 0.015)
        self.assertAlmostEqual(first['p'], 5.0 * 0.01 / 0.015)
        self.assertEqual(of(records, 'acq_error'), [])
        self.assertEqual([(e['name'], e['level']) for e in of(records, 'event')], [('heartbeat', 1)])
        self.assertEqual([m['name'] for m in of(records, 'mark')], ['a'])
        self.assertEqual(sorted(bench.pins), [4, 5, ARM, EXTERNAL, HEARTBEAT, WAKE, BOOT])


class ConversionTimeout(unittest.TestCase):
    """Issue #141: a conversion whose ready flag never comes is an acq_error that says what the sensor read.

    The fake decides which trigger fails and how; nothing here says why a real INA228 on a Feather times out.
    """

    ADC = 0x3B40  # main.py's triggered bus and shunt, 1052 us each (VALIDATION.md, table 7-6)

    def timeout(self, **kwargs):
        bench, records, raised = run(True, 'present', 200, **kwargs)
        self.assertIsNone(raised)
        errors = of(records, 'acq_error')
        self.assertEqual(len(errors), 1, errors)
        return bench, records, errors[0]

    def test_a_trigger_taken_and_never_ready_records_each_diag_read_and_the_config(self):
        bench, records, e = self.timeout(faults={3: 'deaf'})
        self.assertEqual((e['error'], e['seq'], e['adc_config_written'], e['adc_config']),
                         ('conversion timeout', 3, self.ADC, self.ADC))
        # Which reads they were, by the fake's tags: the one before the trigger, the last poll, and one after.
        reads = bench.diag_reads
        i = reads.index(e['diag_before'])
        self.assertEqual(reads[i + e['polls']], e['diag'])
        self.assertEqual(reads[i + e['polls'] + 1], e['diag_after'])
        self.assertEqual([r & 2 for r in reads[i + 1:i + e['polls'] + 2]], [0] * (e['polls'] + 1))
        self.assertGreater(e['waited_us'], 6000)
        self.assertLess(e['waited_us'], 6500)
        self.assertGreaterEqual(e['polls'], 50)  # 6 ms of 100 us polls
        # Counted and not bridged: the slot is lost, the next samples carry the error count, the sequence goes on.
        samples = of(records, 'sample')
        self.assertNotIn(3, [s['seq'] for s in samples])
        self.assertEqual({s['errors'] for s in samples if s['seq'] > 3}, {1})
        self.assertEqual({s['errors'] for s in samples if s['seq'] < 3}, {0})

    def test_a_first_trigger_write_that_did_not_take_reads_back_as_the_shutdown_config(self):
        # Only the first: every trigger writes the same word, so a later lost write reads back as its predecessor's
        # (the next test). The readback does show a device that reset, whose ADC_CONFIG would be its reset value.
        _, _, e = self.timeout(faults={0: 'lost'})
        self.assertEqual((e['seq'], e['adc_config_written'], e['adc_config']), (0, self.ADC, 0x0000))

    def test_a_later_trigger_write_that_did_not_take_is_not_told_apart_by_the_readback(self):
        _, _, e = self.timeout(faults={2: 'lost'})
        self.assertEqual((e['seq'], e['adc_config']), (2, self.ADC))

    def test_a_read_after_the_timeout_that_fails_is_null_and_the_record_is_still_the_timeouts(self):
        _, _, e = self.timeout(faults={1: 'deaf'}, adc_unreadable=True)
        self.assertEqual((e['error'], e['seq'], e['adc_config']), ('conversion timeout', 1, None))
        self.assertIsInstance(e['diag_after'], int)

    def test_any_other_failure_keeps_its_message_and_gets_no_diag_fields(self):
        _, records, raised = run(True, 'present', 200, actions=[(100, lambda b: setattr(b, 'ina', 'absent'))])
        self.assertIsNone(raised)
        errors = of(records, 'acq_error')
        self.assertTrue(errors)
        self.assertEqual({tuple(sorted(e)) for e in errors}, {('error', 'seq', 't_us', 'type')})


class LateRead(unittest.TestCase):
    """Issue #155: past the deadline the flag is looked at once more, and a conversion found ready then is a sample.

    The fake's stall is put where the test wants it. Nothing here says the Feather stalls, or why.
    """

    STALL = 6100  # made up: just past the deadline, as the fake's polls cost almost nothing

    def test_a_conversion_ready_on_the_last_look_is_a_sample_that_says_how_late(self):
        bench, records, raised = run(True, 'present', 200, faults={3: ('stall', self.STALL)})
        self.assertIsNone(raised)
        self.assertEqual(of(records, 'acq_error'), [])
        samples = of(records, 'sample')
        self.assertEqual([s['seq'] for s in samples], list(range(len(samples))))
        late = [s for s in samples if 'late_us' in s]
        self.assertEqual([(s['seq'], s['polls'], s['errors'], s['raw_s'], s['raw_b']) for s in late],
                         [(3, 1, 0, Bench.RAW_SHUNT, Bench.RAW_BUS)])
        self.assertTrue(100 <= late[0]['late_us'] < 200, late[0])
        # The trigger's reads of DIAG_ALRT: the one poll, and one more look. The read before them cleared the flag.
        i = bench.diag_reads.index([r for r in bench.diag_reads if r & 2][3])
        self.assertEqual([r & 2 for r in bench.diag_reads[i - 2:i + 1]], [0, 0, 2])

    def test_late_us_is_the_time_past_the_deadline(self):
        _, records, _ = run(True, 'present', 200, faults={3: ('stall', 9000)})
        (late,) = [s for s in of(records, 'sample') if 'late_us' in s]
        self.assertTrue(3000 <= late['late_us'] < 3100, late)
        self.assertTrue(9000 <= late['t_us'] - late['conversion_start_us'] < 9100, late)

    def test_a_conversion_found_by_a_poll_has_no_late_field(self):
        _, records, _ = run(True, 'present', 200, faults={3: ('stall', 3000)})
        self.assertEqual([s for s in of(records, 'sample') if 'late_us' in s or 'polls' in s], [])
        self.assertEqual(of(records, 'acq_error'), [])

    def test_a_last_look_that_fails_leaves_the_timeout_with_a_null(self):
        _, records, raised = run(True, 'present', 200, faults={3: ('stall_broken', 9000)})
        self.assertIsNone(raised)
        (e,) = of(records, 'acq_error')
        self.assertEqual((e['error'], e['seq'], e['diag_after'], e['adc_config']), ('conversion timeout', 3, None, 0x3B40))
        self.assertNotIn(3, [s['seq'] for s in of(records, 'sample')])

    def test_the_analyzer_counts_a_late_sample_in_the_window_and_it_voids_nothing(self):
        actions = [(300, typed('MARK a\n')), (900, typed('MARK b\n'))]
        # Triggers 5 and 95 are outside the window, 50 inside it.
        faults = {n: ('stall', self.STALL) for n in (5, 50, 95)}
        _, records, raised = run(True, 'present', 1200, actions, faults=faults)
        self.assertIsNone(raised)
        self.assertEqual(sum('late_us' in s for s in of(records, 'sample')), 3)
        r = report(records, mark(records, 'a'), mark(records, 'b'))
        self.assertEqual((r['late_samples'], r['error_records'], r['gap_intervals'], r['valid_energy']), (1, 0, 0, True))


class Collection(unittest.TestCase):
    """Issue #155: the recorder collects its own garbage between slots, and says what it cost.

    The collector is a stand-in. How long MicroPython's takes, and whether it was the stall, are not shown here.
    """

    def run_for(self, ms, gc_us, **kwargs):
        bench, records, raised = run(True, 'present', ms, gc_us=gc_us, **kwargs)
        self.assertIsNone(raised)
        return bench, records

    def gaps(self, samples):
        return [b['conversion_start_us'] - a['conversion_start_us'] for a, b in zip(samples, samples[1:])]

    def test_once_every_100_slots_and_never_inside_a_conversion(self):
        bench, records = self.run_for(3500, 5700)
        got = of(records, 'gc')
        self.assertEqual([g['seq'] for g in got], [100, 200, 300])
        self.assertEqual(bench.collections, [False] * 3)
        for g in got:
            self.assertTrue(5700 <= g['dur_us'] < 5800, g)
            self.assertEqual(g['free_after'], Bench.FREE_AFTER)
        self.assertEqual((got[0]['free_before'], got[0]['free_after']), (Bench.FREE_BEFORE, Bench.FREE_AFTER))
        # Between the last sample of the hundred and the trigger of the next slot.
        samples = {s['seq']: s for s in of(records, 'sample')}
        self.assertTrue(samples[99]['t_us'] < got[0]['t_us'] < samples[100]['conversion_start_us'])

    def test_a_collection_shorter_than_the_wait_leaves_every_trigger_on_the_10_ms_grid(self):
        _, records = self.run_for(2500, 5700)
        samples = of(records, 'sample')
        self.assertEqual({s['missed'] for s in samples}, {0})
        self.assertTrue(all(abs(g - 10000) < 300 for g in self.gaps(samples)), sorted(set(self.gaps(samples)))[-3:])

    def test_one_that_overruns_delays_one_trigger_and_the_grid_does_not_move(self):
        _, records = self.run_for(2500, 14000)
        samples = of(records, 'sample')
        self.assertEqual([s['seq'] for s in samples], list(range(len(samples))))
        self.assertEqual({s['missed'] for s in samples}, {0})
        first = samples[0]['conversion_start_us']
        off = {s['seq'] for s in samples if abs(s['conversion_start_us'] - first - s['seq'] * 10000) > 300}
        self.assertEqual(off, {100, 200})

    def test_slots_a_collection_costs_are_counted_as_missed(self):
        _, records = self.run_for(1800, 35000)
        samples = of(records, 'sample')
        self.assertEqual((samples[-1]['missed'], samples[-1]['seq'] - len(samples) + 1), (2, 2))

    def test_slots_are_counted_by_sequence_number_so_missed_ones_count_too(self):
        _, records = self.run_for(3500, 35000)
        self.assertEqual([g['seq'] for g in of(records, 'gc')], [100, 200, 300])

    def test_the_no_sensor_mode_collects_nothing(self):
        bench, records, raised = run(False, 'absent', 1500)
        self.assertIsNone(raised)
        self.assertEqual((bench.collections, of(records, 'gc')), ([], []))


class PullDowns(unittest.TestCase):
    """The three observed inputs ask for the board's internal pull-downs, and the two outputs do not (D68, #137)."""

    def assert_pulls(self, bench, inputs, outputs):
        self.assertEqual({n: bench.pins[n].pull for n in inputs}, {n: 'pull_down' for n in inputs})
        self.assertEqual({n: bench.pins[n].pull for n in outputs}, {n: None for n in outputs})

    def test_with_the_sensor(self):
        bench, _, raised = run(True, 'present', 50)
        self.assertIsNone(raised)
        self.assert_pulls(bench, (HEARTBEAT, WAKE, BOOT), (ARM, EXTERNAL))

    def test_with_no_sensor(self):
        bench, _, raised = run(False, 'absent', 50)
        self.assertIsNone(raised)
        self.assert_pulls(bench, (HEARTBEAT, WAKE, BOOT), (ARM, EXTERNAL))


class PerBoard(unittest.TestCase):
    """Pins and I2C bus come from the board's identity (issue #125); an unknown board is refused before any record."""

    def test_the_pico_family_keeps_the_pico_pins_and_i2c0(self):
        for machine in PICO_MACHINES:
            bench, records, raised = run(True, 'present', 300, machine=machine)
            self.assertIsNone(raised, machine)
            self.assertEqual(sorted(bench.pins), sorted([4, 5, ARM, EXTERNAL, HEARTBEAT, WAKE, BOOT]), machine)
            args, kwargs = bench.i2c_args[0]
            self.assertEqual((args, kwargs['freq']), ((0,), 400000), machine)
            self.assertEqual((kwargs['sda'].n, kwargs['scl'].n), (4, 5), machine)
            start = records[0]
            self.assertEqual((start['board'], start['pin_map']), (machine, 'pico'))
            self.assertEqual(start['pins'], dict(arm=ARM, external=EXTERNAL, heartbeat=HEARTBEAT, wake=WAKE, boot=BOOT))
            self.assertEqual(start['i2c'], dict(bus=0, sda=4, scl=5))

    def test_the_feather_gets_i2c1_on_gp2_gp3_and_its_own_gpio(self):
        f = FEATHER
        bench, records, raised = run(True, 'present', 300, machine=FEATHER_MACHINE)
        self.assertIsNone(raised)
        args, kwargs = bench.i2c_args[0]
        self.assertEqual((args, kwargs['freq'], kwargs['sda'].n, kwargs['scl'].n), ((1,), 400000, 2, 3))
        self.assertEqual(sorted(bench.pins), sorted([2, 3, f['arm'], f['external'], f['heartbeat'], f['wake'], f['boot']]))
        self.assertEqual((bench.pins[f['arm']].mode, bench.pins[f['external']].mode), ('out', 'out'))
        self.assertEqual({bench.pins[f[k]].mode for k in ('heartbeat', 'wake', 'boot')}, {'in'})
        start = records[0]
        self.assertEqual((start['board'], start['pin_map']), (FEATHER_MACHINE, 'feather-rp2040'))
        self.assertEqual(start['pins'], {k: f[k] for k in ('arm', 'external', 'heartbeat', 'wake', 'boot')})
        self.assertEqual(start['i2c'], dict(bus=1, sda=2, scl=3))
        self.assertGreater(len(of(records, 'sample')), 0)

    def test_the_feather_in_no_sensor_mode_opens_no_bus_and_its_commands_drive_its_pins(self):
        f = FEATHER
        actions = [(100, level(f['heartbeat'], 1)), (200, typed('ARM_MCU\n')), (900, typed('ARM_PICO 1000\n'))]
        bench, records, raised = run(False, 'absent', 2500, actions, machine=FEATHER_MACHINE)
        self.assertIsNone(raised)
        self.assertEqual(bench.buses, 0)
        self.assertEqual(sorted(bench.pins), sorted([f['arm'], f['external'], f['heartbeat'], f['wake'], f['boot']]))
        self.assertEqual([lv for _, lv in bench.pins[f['arm']].history], [1, 0])
        self.assertEqual([lv for _, lv in bench.pins[f['external']].history], [1, 0])
        self.assertEqual([(e['name'], e['level']) for e in of(records, 'event', name='heartbeat')], [('heartbeat', 1)])
        self.assertEqual([e['level'] for e in of(records, 'event', name='wake')], [1, 0])  # the fake's selector A
        self.assertEqual(records[0]['pin_map'], 'feather-rp2040')

    def test_an_unknown_board_stops_before_any_record_and_claims_no_pin(self):
        for machine in ('Raspberry Pi Pico2 W with RP2350', 'Adafruit Feather RP2040 with RP2040 ', 'Fake Board', ''):
            for sensor in (True, False):
                bench, records, raised = run(sensor, 'present', 300, machine=machine)
                self.assertIsInstance(raised, RuntimeError, machine)
                refusal = json.loads(str(raised))
                self.assertEqual((refusal['refused'], refusal['board']), ('unknown_board', machine))
                self.assertIn('Adafruit Feather RP2040 with RP2040', refusal['known'])
                self.assertEqual((records, bench.pins, bench.buses), ([], {}, 0), machine)

    def test_the_known_strings_are_the_table_main_py_has(self):
        text = MAIN.read_text(encoding='utf-8')
        for machine in PICO_MACHINES + (FEATHER_MACHINE,):
            self.assertEqual(text.count("'%s':" % machine), 1, machine)


if __name__ == '__main__':
    unittest.main()
