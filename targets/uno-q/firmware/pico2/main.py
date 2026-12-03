# MicroPython for a Raspberry Pi Pico 2 (RP2350) or a Pico W (RP2040; the board on the bench, issue #118). USB CDC, NDJSON.
# The directory keeps the name pico2/. The start record names the board that ran this, from os.uname().
# 100 Hz triggered INA228 acquisitions; all timestamps on Pico clock.
# SENSOR = False is the no-sensor mode: no I2C, no sample records; pins, marks and commands as usual (issue #31).
from machine import Pin, I2C
import time, sys, select, json, os

SENSOR = True  # False only by this edit, for a fixture with no INA228. A sensor that does not answer stays an error.
ADDR = 0x40
PERIOD_US = 10000
SHUNT_OHM = 0.015  # NOMINAL, from the module's R015 marking (issue #119); replace with the measured value after #7
SHUNT_LSB_V = 0.0000003125  # ADCRANGE = 0 (CONFIG 0x0000): +-163.84 mV full scale, 312.5 nV per shunt LSB. Datasheet value, a candidate
SHUNT_OVER = 524000  # |raw_s| at or above this is flagged saturated: 20-bit full scale is -524288..524287, either sign
OFFSET_V = 0.0  # replace after zero-current calibration
GAIN = 1.0
I2C_BUS = I2C(0, sda=Pin(4), scl=Pin(5), freq=400000) if SENSOR else None
arm = Pin(14, Pin.OUT, value=0)  # Q2 gate, sinks UNO D4
external = Pin(15, Pin.OUT, value=0)  # Q1 gate, external mode only
inputs = {'heartbeat': Pin(16, Pin.IN), 'wake': Pin(17, Pin.IN), 'boot': Pin(18, Pin.IN)}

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

def now():
    global last_tick, clock
    t = time.ticks_us()
    clock += time.ticks_diff(t, last_tick)
    last_tick = t
    return clock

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
# External 100k pulldowns on observation pins, so disconnected inputs are low.
prev = {k:p.value() for k,p in inputs.items()}
seq = 0
missed = 0
errors = 0
poll = select.poll(); poll.register(sys.stdin, select.POLLIN)
line = ''
arm_off = None
wake_at = None
wake_off = None
UNAME = os.uname()
BOARD = dict(board=UNAME.machine, micropython=UNAME.version)  # every trace names the recorder that wrote it
if SENSOR: emit('start', sensor=True, shunt_ohm=SHUNT_OHM, shunt_lsb_v=SHUNT_LSB_V, period_us=PERIOD_US, offset_v=OFFSET_V, gain=GAIN, levels=prev, **BOARD)
else: emit('start', sensor=False, levels=prev, **BOARD)  # no calibration constant: nothing they describe is fitted
next_sample = now()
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
        rd(0x0b, 2)
        wr(0x01, ADC)
        start = now()
        while not (rd(0x0b, 2) & 2):
            if now()-start > 6000: raise RuntimeError('conversion timeout')
            time.sleep_us(100)
        # Single-shot registers stay fixed until next trigger.
        raw_s = signed20(rd(0x04, 3)); raw_b = rd(0x05, 3) >> 4
        v = raw_b * 0.0001953125
        i = (raw_s * SHUNT_LSB_V - OFFSET_V) / SHUNT_OHM * GAIN
        emit('sample', seq=seq, v=v, i=i, p=v*i, raw_s=raw_s, raw_b=raw_b,
             missed=missed, errors=errors, saturated=abs(raw_s)>=SHUNT_OVER,
             conversion_start_us=start)
    except Exception as e:
        errors += 1; emit('acq_error', seq=seq, error=str(e))
    seq += 1
