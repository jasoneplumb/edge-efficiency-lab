#!/usr/bin/env python3
"""Summarise the conversion-time sweep (issue #8): for each trace ctN.ndjson, between MARK s and MARK e, the samples,
the achieved period, the time from trigger to conversion end, the time from conversion end to the next trigger, and
the shunt code's spread at no load. One JSON object per line. Runs on Python 3.9."""
import json, statistics, sys

CT_US = {0: 50, 1: 84, 2: 150, 3: 280, 4: 540, 5: 1052}  # INA228 datasheet, VBUSCT and VSHCT codes; candidates

def pct(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))]

for path in sys.argv[1:]:
    ct = int(path.rsplit('ct', 1)[1].split('.')[0])
    r = [json.loads(l) for l in open(path)]
    m = {x['name']: x['t_us'] for x in r if x['type'] == 'mark'}
    s = [x for x in r if x['type'] == 'sample' and m['s'] <= x['t_us'] <= m['e']]
    dt = [b['t_us'] - a['t_us'] for a, b in zip(s, s[1:])]
    conv = [x['t_us'] - x['conversion_start_us'] for x in s]
    rest = [b['conversion_start_us'] - a['t_us'] for a, b in zip(s, s[1:])]
    raw = [x['raw_s'] for x in s]
    print(json.dumps({
        'ct_code': ct, 'conversion_us_each_datasheet': CT_US[ct], 'window_s': round((m['e'] - m['s']) / 1e6, 3),
        'samples': len(s), 'rate_hz': round(len(s) / ((m['e'] - m['s']) / 1e6), 1),
        'period_us': {'median': statistics.median(dt), 'p05': pct(dt, .05), 'p95': pct(dt, .95), 'max': max(dt)},
        'trigger_to_end_us_median': statistics.median(conv), 'end_to_next_trigger_us_median': statistics.median(rest),
        'acq_errors': sum(1 for x in r if x['type'] == 'acq_error'), 'events': sum(1 for x in r if x['type'] == 'event'),
        'raw_s': {'mean': round(statistics.mean(raw), 2), 'stdev': round(statistics.pstdev(raw), 2),
                  'min': min(raw), 'max': max(raw)}}))
