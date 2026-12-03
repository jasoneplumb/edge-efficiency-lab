#!/usr/bin/env python3
"""Summarise a recorder trace's sample timing as one JSON object (issues #8, #31): the records by type, the start
record, the sample count between two marks, the achieved sample period and its spread, the recorder's own missed
and error counters, and the conversion time. Reads a .ndjson or .ndjson.gz trace. Runs on Python 3.9."""
import collections, gzip, json, statistics, sys

def records(path):
    op = gzip.open if path.endswith('.gz') else open
    with op(path, 'rt') as f:
        return [json.loads(l) for l in f]

def pct(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))]

def main(path, first_mark, last_mark):
    r = records(path)
    types = collections.Counter(x['type'] + ('/' + x['name'] if x['type'] == 'event' else '') for x in r)
    marks = {x['name']: x['t_us'] for x in r if x['type'] == 'mark'}
    lo, hi = marks[first_mark], marks[last_mark]
    s = [x for x in r if x['type'] == 'sample' and lo <= x['t_us'] <= hi]
    dt = [b['t_us'] - a['t_us'] for a, b in zip(s, s[1:])]
    conv = [x['t_us'] - x['conversion_start_us'] for x in s]
    out = {
        'trace': path, 'types': dict(types),
        'start': next((dict((k, v) for k, v in x.items() if k != 'host_monotonic_ns') for x in r if x['type'] == 'start'), None),
        'window_s': (hi - lo) / 1e6, 'samples': len(s), 'expected_at_10ms': int((hi - lo) / 10000),
        'seq_span': s[-1]['seq'] - s[0]['seq'] + 1 if s else 0,
        'missed_in_window': s[-1]['missed'] - s[0]['missed'] if s else 0,
        'errors_in_window': s[-1]['errors'] - s[0]['errors'] if s else 0,
        'acq_errors': sum(1 for x in r if x['type'] == 'acq_error'),
        'period_us': {'mean': statistics.mean(dt), 'median': statistics.median(dt), 'stdev': statistics.pstdev(dt),
                      'min': min(dt), 'p05': pct(dt, .05), 'p95': pct(dt, .95), 'max': max(dt)} if dt else None,
        'sample_to_conversion_end_us': {'median': statistics.median(conv), 'max': max(conv)} if conv else None,
        'shunt_raw': {'min': min(x['raw_s'] for x in s), 'max': max(x['raw_s'] for x in s),
                      'mean': statistics.mean(x['raw_s'] for x in s)} if s else None,
        'raw_b': {'min': min(x['raw_b'] for x in s), 'max': max(x['raw_b'] for x in s)} if s else None,
        'saturated': sum(1 for x in s if x.get('saturated')),
    }
    print(json.dumps(out, indent=1))

if __name__ == '__main__':
    main(*sys.argv[1:4])
