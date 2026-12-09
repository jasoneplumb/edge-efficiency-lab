# MicroPython for a Raspberry Pi Pico 2 (RP2350), a Pico W (RP2040; issue #118) or an Adafruit Feather RP2040 (issue #125). USB CDC, NDJSON.
# Pins and I2C bus come from the BOARD_PINS table below; an unknown board stops before any record.
# The directory keeps the name pico2/. The start record names the board that ran this, from os.uname().
# 100 Hz triggered INA228 acquisitions; all timestamps on Pico clock.
# SENSOR = False is the no-sensor mode: no I2C, no sample records; pins, marks and commands as usual (issue #31).
from machine import Pin, I2C
import time, sys, select, json, os, gc

SENSOR = True # False only by this edit, for a fixture with no INA228. A sensor that does not answer stays an error.
ADDR = 0x40
PERIOD_US = 10000
# The garbage is collected here, between slots, so that MicroPython's own collection does not land inside a conversion
# (#155). Not every slot: the stall in the #141 traces is about 5.7 ms and a slot has about 1 ms to spare. Those stalls
# recur about every 235 to 281 slots, so 100 leaves room. That the stall is a collection is not shown on the board.
GC_EVERY = 100
SHUNT_OHM = 0.015  # NOMINAL, from the module's R015 marking (issue #119); replace with the measured value after #7
SHUNT_LSB_V = 0.0000003125  # ADCRANGE = 0 (CONFIG 0x0000): +-163.84 mV full scale, 312.5 nV per shunt LSB. Datasheet value, a candidate
BUS_LSB_V = 0.0001953125  # VBUS, 195.3125 uV per LSB. Datasheet value, a candidate
SHUNT_OVER = 524000  # |raw_s| at or above this is flagged saturated: 20-bit full scale is -524288..524287, either sign
OFFSET_V = 0.0  # replace after zero-current calibration
GAIN = 1.0
CALIBRATION = None  # the name of the calibration record (#7) the constants above come from; None marks every window uncalibrated (issue #154)
UNAME = os.uname()
# Pins per board (issue #125), keyed by os.uname().machine, which MicroPython's rp2 port builds as
# MICROPY_HW_BOARD_NAME + " with " + MICROPY_HW_MCU_NAME. The strings are read from MicroPython's source,
# CANDIDATES until each is read on its board; a board whose string is not here is refused, never given another's pins.
# Read on its board: the Feather's, under MicroPython v1.29.0 on 2026-12-03 (issue #125). The Pico family's are not.
# 'i2c' is (bus, SDA, SCL); the rest are GPIO numbers. Pico family: header pins. Feather: its STEMMA QT bus and D4-D10.
PICO_PINS = dict(pin_map='pico', i2c=(0, 4, 5), arm=14, external=15, heartbeat=16, wake=17, boot=18)
FEATHER_PINS = dict(pin_map='feather-rp2040', i2c=(1, 2, 3), arm=6, external=7, heartbeat=8, wake=9, boot=10)
BOARD_PINS = {
    'Raspberry Pi Pico with RP2040': PICO_PINS,
    'Raspberry Pi Pico2 with RP2350': PICO_PINS,
    'Raspberry Pi Pico W with RP2040': PICO_PINS,
    'Adafruit Feather RP2040 with RP2040': FEATHER_PINS,
}
if UNAME.machine not in BOARD_PINS:  # before any pin is claimed and before any record
    raise RuntimeError(json.dumps(dict(refused='unknown_board', board=UNAME.machine, known=sorted(BOARD_PINS))))
PINS = BOARD_PINS[UNAME.machine]
_bus, _sda, _scl = PINS['i2c']
I2C_BUS = I2C(_bus, sda=Pin(_sda), scl=Pin(_scl), freq=400000) if SENSOR else None
arm = Pin(PINS['arm'], Pin.OUT, value=0)  # Q2 gate, sinks UNO D4
external = Pin(PINS['external'], Pin.OUT, value=0)  # Q1 gate, external mode only
# Internal pull-downs as well as the external 100k (D68, #137): an input nothing drives reads low and is not an edge
# hundreds of times a second, which cost the 10 ms period. On an RP2350 (Pico 2) erratum E9 may defeat them (a candidate).
inputs = {k: Pin(PINS[k], Pin.IN, Pin.PULL_DOWN) for k in ('heartbeat', 'wake', 'boot')}

def rd(reg, n):
    b = I2C_BUS.readfrom_mem(ADDR, reg, n)
    v = 0
    for x in b: v = (v << 8) | x
    return v

def wr(reg, v):
    I2C_BUS.writeto_mem(ADDR, reg, bytes((v >> 8, v & 255)))

def signed20(v):
    v >>= 4
    return v - (1 << 20) if v & (1 << 19) else v

last_tick = time.ticks_us()
clock = 0

class ConversionTimeout(Exception):
    pass  # args: DIAG_ALRT before the trigger, at the last poll, the poll count, the time waited (#141), the last look (#155)

def now():
    global last_tick, clock
    t = time.ticks_us()
    clock += time.ticks_diff(t, last_tick)
    last_tick = t
    return clock

# The sample record, formatted by hand: it is emitted 100 times a second and json.dumps costs about 1 ms more (#8).
SAMPLE = ('{"type": "sample", "t_us": %d, "seq": %d, "raw_s": %d, "raw_b": %d, "missed": %d, "errors": %d, '
          '"saturated": %s, "conversion_start_us": %d}')
LATE = ', "late_us": %d, "polls": %d}'  # replaces the closing brace of a sample whose flag was found past the deadline
GC_RECORD = '{"type": "gc", "t_us": %d, "seq": %d, "dur_us": %d, "free_before": %d, "free_after": %d}'

def emit(kind, **kwargs):
    kwargs['type'] = kind
    kwargs['t_us'] = now()
    print(json.dumps(kwargs))

if SENSOR:
    if rd(0x3e, 2) != 0x5449 or (rd(0x3f, 2) >> 4) != 0x228:
        raise RuntimeError('INA228 identity mismatch; inspect address and breakout')
    wr(0x00, 0x8000)
    time.sleep_ms(5)
    wr(0x00, 0x0000)  # wide shunt range, ADCRANGE = 0 (issue #119)
    # Single-shot bus+shunt, 1052 us each, 1x average. TI table 7-6.
    ADC = (3 << 12) | (5 << 9) | (5 << 6)
    wr(0x01, 0x0000)
    if rd(0x00, 2) != 0x0000: raise RuntimeError('CONFIG readback failed')
# Disconnected observation pins read low: the external 100k pulldowns and the internal ones above (D68).
prev = {k:p.value() for k,p in inputs.items()}
seq = 0
missed = 0
errors = 0
poll = select.poll(); poll.register(sys.stdin, select.POLLIN)
line = ''
arm_off = None
wake_at = None
wake_off = None
BOARD = dict(board=UNAME.machine, micropython=UNAME.version, pin_map=PINS['pin_map'],
             pins={k: PINS[k] for k in ('arm', 'external', 'heartbeat', 'wake', 'boot')},
             i2c=dict(zip(('bus', 'sda', 'scl'), PINS['i2c'])))  # every trace names the recorder and the pins it used
if SENSOR: emit('start', sensor=True, shunt_ohm=SHUNT_OHM, shunt_lsb_v=SHUNT_LSB_V, bus_lsb_v=BUS_LSB_V, period_us=PERIOD_US, offset_v=OFFSET_V, gain=GAIN, calibration=CALIBRATION, levels=prev, **BOARD)
else: emit('start', sensor=False, levels=prev, **BOARD)  # no calibration constant: nothing they describe is fitted
next_sample = now()
collected_seq = 0
while True:
    t = now()
    if arm_off is not None and t >= arm_off:
        arm.value(0); arm_off = None
    if wake_at is not None and t >= wake_at:
        external.value(1); wake_at = None; wake_off = t + 200000
        emit('event', name='external_assert', level=1)
    if wake_off is not None and t >= wake_off:
        external.value(0); wake_off = None
        emit('event', name='external_assert', level=0)
    for k,p in inputs.items():
        v = p.value()
        if v != prev[k]:
            prev[k] = v
            emit('event', name=k, level=v)
    # Nonblocking character-at-a-time input; commands terminated by newline.
    for _ in range(96):
        if not poll.poll(0): break
        c = sys.stdin.read(1)
        if not c: break
        if c == '\n':
            parts = line.strip().split(); line = ''
            if not parts: continue
            try:
                if parts[0] == 'MARK' and len(parts) == 2:
                    emit('mark', name=parts[1])
                elif parts == ['ARM_MCU'] and arm_off is None and wake_at is None and wake_off is None:
                    arm.value(1); arm_off = now()+200000
                    emit('mark', name='ARM_MCU')
                elif parts[0] == 'ARM_PICO' and len(parts) == 2 and arm_off is None and wake_at is None and wake_off is None:
                    delay = int(parts[1])
                    if not 1000 <= delay <= 120000: raise ValueError('delay out of range')
                    wake_at = now()+delay*1000
                    emit('mark', name='ARM_PICO', delay_ms=delay)
                else: emit('command_error', command=' '.join(parts))
            except Exception as e: emit('command_error', error=str(e))
        elif c != '\r':
            line = (line+c) if len(line)<128 else ''
    if not SENSOR:
        time.sleep_us(250); continue  # nothing to acquire: the pins and the input are polled again
    t = now()
    if t < next_sample:
        time.sleep_us(min(250, next_sample-t)); continue
    skipped = (t-next_sample)//PERIOD_US
    if skipped:
        seq += skipped; missed += skipped
    next_sample += (skipped+1)*PERIOD_US
    try:
        # Read DIAG first to clear stale conversion-ready indication.
        diag_before = rd(0x0b, 2)
        wr(0x01, ADC)
        start = now(); polls = 0; late_us = None
        while True:
            diag = rd(0x0b, 2); polls += 1
            if diag & 2: break
            waited = now()-start
            if waited > 6000:
                # One more look before calling it a timeout (#155): the recorder's own stall between that poll and
                # this line is not a late conversion. A look that fails is a null, and the timeout stands.
                try: diag_after = rd(0x0b, 2)
                except Exception: diag_after = None
                if diag_after is None or not diag_after & 2:
                    raise ConversionTimeout(diag_before, diag, polls, waited, diag_after)
                late_us = now()-start-6000
                break
            time.sleep_us(100)
        # Single-shot registers stay fixed until next trigger.
        raw_s = signed20(rd(0x04, 3)); raw_b = rd(0x05, 3) >> 4
        # Raw codes only (D66): one float turned into text costs about 2.2 ms on an RP2040, three of them most of the
        # 10 ms period (#8). The host computes volts, amperes and watts from these codes and the start record's constants.
        out = SAMPLE % (now(), seq, raw_s, raw_b, missed, errors, 'true' if abs(raw_s) >= SHUNT_OVER else 'false', start)
        if late_us is not None: out = out[:-1] + LATE % (late_us, polls)
        print(out)
    except ConversionTimeout as e:
        # What the sensor says when the flag was not there even on the last look (#141, #155): adc_config shows a
        # device that reset (its reset value) or a first trigger not taken, not a later one, which reads back as the
        # identical word before it. One more read, on this path only; a failed one is null.
        errors += 1; diag_before, diag, polls, waited, diag_after = e.args
        try: adc_config = rd(0x01, 2)
        except Exception: adc_config = None
        emit('acq_error', seq=seq, error='conversion timeout', diag_before=diag_before, diag=diag, polls=polls,
             waited_us=waited, diag_after=diag_after, adc_config_written=ADC, adc_config=adc_config)
    except Exception as e:
        errors += 1; emit('acq_error', seq=seq, error=str(e))
    seq += 1
    if seq - collected_seq >= GC_EVERY:
        # The slot's work is done and the next trigger is not yet due. Free memory on both sides and the duration are
        # what a bench run needs to tell a collection from another cause of the stall (#155); their cost is unmeasured.
        collected_seq = seq
        free_before = gc.mem_free()
        began = now(); gc.collect(); took = now()-began
        print(GC_RECORD % (now(), seq, took, free_before, gc.mem_free()))
