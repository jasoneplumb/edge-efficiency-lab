# Run on the recorder board under MicroPython (issue #8): how long one sample record takes to build and to print.
# A record shaped like main.py's `sample`; 300 of each. Prints the sample lines, then one SUMMARY line.
import json, time
rec = dict(seq=12345, v=5.0123046875, i=0.123456789, p=0.61876543, raw_s=-1234, raw_b=25661, missed=2400,
           errors=0, saturated=False, conversion_start_us=123456789, type='sample', t_us=123460000)
N = 300
t0 = time.ticks_us()
for _ in range(N): s = json.dumps(rec)
t_dumps = time.ticks_diff(time.ticks_us(), t0) / N
t0 = time.ticks_us()
for _ in range(N): print(json.dumps(rec))
t_print = time.ticks_diff(time.ticks_us(), t0) / N
t0 = time.ticks_us()
for _ in range(N): time.ticks_us()
t_tick = time.ticks_diff(time.ticks_us(), t0) / N
print('SUMMARY', json.dumps(dict(n=N, dumps_us=t_dumps, dumps_and_print_us=t_print, ticks_us_call_us=t_tick, line_bytes=len(s) + 1)))
