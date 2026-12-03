import json, time
FI = ('{"type": "sample", "t_us": %d, "seq": %d, "raw_s": %d, "raw_b": %d, '
      '"missed": %d, "errors": %d, "saturated": %s, "conversion_start_us": %d}')
N = 300
def bench(f):
    t0 = time.ticks_us()
    for _ in range(N): f()
    return time.ticks_diff(time.ticks_us(), t0) / N
ints = dict(seq=12345, raw_s=-1234, raw_b=25661, missed=2400, errors=0, saturated=False,
            conversion_start_us=123456789, type='sample', t_us=123460000)
r = dict(
    ints_dumps_us=bench(lambda: json.dumps(ints)),
    ints_hand_us=bench(lambda: FI % (123460000, 12345, -1234, 25661, 2400, 0, 'false', 123456789)),
    one_float_repr_us=bench(lambda: repr(-0.12345679)),
    one_int_str_us=bench(lambda: str(-1234)),
    float_mul_us=bench(lambda: -1234 * 0.0000003125 / 0.015),
)
t0 = time.ticks_us()
for _ in range(N): print(FI % (123460000, 12345, -1234, 25661, 2400, 0, 'false', 123456789))
r['ints_hand_and_print_us'] = time.ticks_diff(time.ticks_us(), t0) / N
r['n'] = N
print('SUMMARY', json.dumps(r))
