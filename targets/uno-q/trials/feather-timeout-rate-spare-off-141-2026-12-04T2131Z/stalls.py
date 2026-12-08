#!/usr/bin/env python3
"""Whether the recorder's slow slots recur at a regular spacing (#156, the reading in #155).

    python3 stalls.py TRACE

One JSON object on stdout. A slot is slow when it is an acq_error (`error`), a sample more than LONG_US from its
trigger to its record (`long_sample`), or a sample triggered more than LATE_US after the sample before it
(`late_trigger`, only when neither of the others). The spacing is the count of slots between one slow slot and the
next; slow slots fewer than NEAR apart are one. The trace is read as a stream and not changed. Python 3.9.
"""
import collections
import json
import sys

LONG_US, LATE_US, NEAR = 6000, 14000, 5


def main(path):
    slow = []
    kinds = collections.Counter()
    prev = None
    with open(path, 'rb') as f:
        for raw in f:
            r = json.loads(raw)
            if r['type'] == 'acq_error':
                kind = 'error'
            elif r['type'] != 'sample':
                continue
            else:
                late = prev is not None and r['seq'] == prev['seq'] + 1 \
                    and r['conversion_start_us'] - prev['conversion_start_us'] > LATE_US
                kind = 'long_sample' if r['t_us'] - r['conversion_start_us'] > LONG_US else 'late_trigger' if late else None
                prev = r
            if kind and (not slow or r['seq'] - slow[-1] >= NEAR):
                slow.append(r['seq'])
                kinds[kind] += 1
            last = r['seq']
    gaps = [b - a for a, b in zip(slow, slow[1:])]
    ordered = sorted(gaps)
    median = ordered[len(ordered) // 2]
    near = collections.Counter()
    for g in gaps:
        n = round(g / median)
        near[str(n) if n >= 1 and abs(g - n * median) <= 0.05 * median else 'neither'] += 1
    print(json.dumps({'slow_slots': len(slow), 'by_kind': dict(sorted(kinds.items())), 'slots': last + 1,
                      'spacing_slots': {'min': ordered[0], 'p01': ordered[len(ordered) // 100], 'median': median,
                                        'p99': ordered[len(ordered) * 99 // 100], 'max': ordered[-1]},
                      'spacings_within_5_percent_of_n_medians': dict(sorted(near.items()))}))


if __name__ == '__main__':
    main(sys.argv[1])
