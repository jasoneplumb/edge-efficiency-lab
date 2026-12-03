import json, time
F = ('{"type": "sample", "t_us": %d, "seq": %d, "v": %s, "i": %s, "p": %s, "raw_s": %d, "raw_b": %d, '
     '"missed": %d, "errors": %d, "saturated": %s, "conversion_start_us": %d}')
rec = dict(seq=12345, v=5.0123046875, i=-0.123456789, p=-0.61876543, raw_s=-1234, raw_b=25661, missed=2400,
           errors=0, saturated=False, conversion_start_us=123456789, type='sample', t_us=123460000)
def hand(r):
    return F % (r['t_us'], r['seq'], repr(r['v']), repr(r['i']), repr(r['p']), r['raw_s'], r['raw_b'], r['missed'],
                r['errors'], 'true' if r['saturated'] else 'false', r['conversion_start_us'])
N = 300
t0 = time.ticks_us()
for _ in range(N): a = json.dumps(rec)
t_dumps = time.ticks_diff(time.ticks_us(), t0) / N
t0 = time.ticks_us()
for _ in range(N): b = hand(rec)
t_hand = time.ticks_diff(time.ticks_us(), t0) / N
t0 = time.ticks_us()
for _ in range(N): print(hand(rec))
t_hand_print = time.ticks_diff(time.ticks_us(), t0) / N
same = json.loads(a) == json.loads(b)
rec['saturated'] = True
same_true = json.loads(json.dumps(rec)) == json.loads(hand(rec))
print('SUMMARY', json.dumps(dict(n=N, dumps_us=t_dumps, hand_us=t_hand, hand_and_print_us=t_hand_print,
                                 parsed_equal=same, parsed_equal_saturated=same_true, hand=b)))
