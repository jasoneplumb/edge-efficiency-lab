#!/usr/bin/env python3
"""Reduce a long recorder trace to the compact record committed beside this file (#156).

    python3 reduce.py TRACE OUTDIR

TRACE is a whole sensor.ndjson as host/capture.py wrote it; it is read twice, as a stream, and not changed.
Two files are written into OUTDIR:

  excerpt.ndjson  verbatim lines of the trace, in file order: every record that is not a sample, the first FIRST
                  and last LAST records, and the CONTEXT samples either side of every acq_error. Not a trace to
                  analyze: the samples between are left out.
  counts.json     what was counted over the whole trace, with its SHA-256 and size.

No power, current or voltage is computed. One run for both of #156's traces; Python 3.9, standard library only.
"""
import collections
import hashlib
import json
import math
import os
import sys

FIRST, LAST, CONTEXT = 8, 20, 2
PERIOD_US = 10000
WINDOWS_S = (10, 60, 300, 600)
LONG_US = 6000  # a sample this long from trigger to its record: the recorder's own conversion deadline


def spread(values):
    """Order statistics of a list of numbers, by the nearest rank."""
    if not values:
        return None
    v = sorted(values)
    at = lambda q: v[min(len(v) - 1, max(0, math.ceil(q * len(v)) - 1))]
    return {'n': len(v), 'min': v[0], 'p01': at(.01), 'median': at(.5), 'mean': round(sum(v) / len(v), 1),
            'p99': at(.99), 'p999': at(.999), 'max': v[-1]}


def poisson_cdf(k, mean):
    return math.fsum(math.exp(i * math.log(mean) - mean - math.lgamma(i + 1)) for i in range(k + 1))


def poisson_interval(k, alpha=.05):
    """The exact (Garwood) interval for a Poisson mean given a count of k > 0, by bisection."""
    def solve(count, target):
        lo, hi = 1e-9, 2.0 * count + 20
        for _ in range(100):
            mid = (lo + hi) / 2
            if poisson_cdf(count, mid) > target:
                lo = mid
            else:
                hi = mid
        return lo
    return solve(k - 1, 1 - alpha / 2), solve(k, alpha / 2)


def reduce(path, outdir):
    digest = hashlib.sha256()
    size = lines = 0
    kinds = collections.Counter()
    keep = set()
    tail = collections.deque(maxlen=LAST)
    before = collections.deque(maxlen=CONTEXT)
    after = 0
    errors = []
    other = []
    first = last = prev = None
    conv, rec_period, start_period, host_gap, error_period = [], [], [], [], []
    long_seqs = []
    seq_expected = 0
    seq_faults = counter_faults = saturated = missed_max = 0
    host_prev = None
    with open(path, 'rb') as f:
        for n, raw in enumerate(f):
            digest.update(raw)
            size += len(raw)
            lines += 1
            r = json.loads(raw)
            kind = r['type']
            kinds[kind] += 1
            tail.append(n)
            if n < FIRST:
                keep.add(n)
            host = r['host_monotonic_ns']
            if host_prev is not None and kind != 'capture_end':
                host_gap.append((host - host_prev) // 1000)
            host_prev = host
            if kind in ('sample', 'acq_error'):  # each takes one slot of seq, with `missed` slots before it
                if kind == 'sample':
                    skipped = r['missed'] - missed_max
                    missed_max = r['missed']
                    seq_expected += skipped
                    counter_faults += r['errors'] != len(errors)
                seq_faults += r['seq'] != seq_expected
                seq_expected = r['seq'] + 1
            if kind == 'sample':
                if after:
                    keep.add(n)
                    after -= 1
                before.append(n)
                saturated += r['saturated']
                length = r['t_us'] - r['conversion_start_us']
                conv.append(length)
                if length > LONG_US:
                    long_seqs.append(r['seq'])
                if first is None:
                    first = r
                if prev is not None:
                    if r['seq'] == prev['seq'] + 1:
                        rec_period.append(r['t_us'] - prev['t_us'])
                        start_period.append(r['conversion_start_us'] - prev['conversion_start_us'])
                    else:
                        error_period.append(r['conversion_start_us'] - prev['conversion_start_us'])
                prev = last = r
            else:
                keep.add(n)
                other.append(r)
                if kind == 'acq_error':
                    errors.append(r)
                    keep.update(before)
                    after = CONTEXT
    keep.update(tail)
    with open(path, 'rb') as f, open(os.path.join(outdir, 'excerpt.ndjson'), 'wb') as out:
        for n, raw in enumerate(f):
            if n in keep:
                out.write(raw)

    start = [r for r in other if r['type'] == 'start']
    end = other[-1] if other and other[-1]['type'] == 'capture_end' else None
    t0, t1 = first['conversion_start_us'], last['t_us']
    span_s = (t1 - t0) / 1e6
    slots = last['seq'] - first['seq'] + 1
    k = len(errors)
    rate = {'errors': k, 'span_s': round(span_s, 3), 'per_slot': k / slots}
    if k:
        lo, hi = poisson_interval(k)
        rate.update(per_hour=round(k / span_s * 3600, 2),
                    per_hour_95=[round(lo / span_s * 3600, 2), round(hi / span_s * 3600, 2)],
                    mean_s_between=round(span_s / k, 1))
    times = [e['t_us'] for e in errors]
    gaps_s = [round((b - a) / 1e6, 3) for a, b in zip(times, times[1:])]
    if len(gaps_s) > 1:
        mean = sum(gaps_s) / len(gaps_s)
        sd = math.sqrt(sum((g - mean) ** 2 for g in gaps_s) / (len(gaps_s) - 1))
        rate['between_s'] = spread(gaps_s)
        rate['between_cv'] = round(sd / mean, 3)  # 1 for a Poisson process, 0 for a regular one
    windows = {}
    for w in WINDOWS_S:  # consecutive whole windows from the first conversion
        count = int(span_s // w)
        hit = collections.Counter((t - t0) // (w * 10 ** 6) for t in times)
        clean = sum(1 for i in range(count) if not hit[i])
        windows[str(w)] = {'windows': count, 'without_error': clean,
                           'expected_if_poisson': round(count * math.exp(-k / span_s * w), 1)}
    by_polls = collections.defaultdict(list)
    for e in errors:
        by_polls[e.get('polls')].append(e.get('waited_us'))
    fields = ('error', 'diag_before', 'diag', 'diag_after', 'adc_config', 'adc_config_written')
    counts = {
        'trace': {'name': os.path.basename(path), 'bytes': size, 'sha256': digest.hexdigest(), 'lines': lines},
        'records': dict(sorted(kinds.items())),
        'start_records': len(start),
        'end': end,
        'marks': {r['name']: r['t_us'] for r in other if r['type'] == 'mark'},
        'first_sample': {'seq': first['seq'], 'conversion_start_us': t0},
        'last_sample': {'seq': last['seq'], 't_us': t1},
        'slots': slots,
        'samples': kinds['sample'],
        'missed': missed_max,
        'saturated_samples': saturated,
        'seq_faults': seq_faults,
        'error_counter_faults': counter_faults,
        'slots_expected_from_clock': int(span_s * 1e6 // PERIOD_US) + 1,
        'record_period_us': spread(rec_period),
        'conversion_start_period_us': spread(start_period),
        'conversion_start_across_an_error_us': spread(error_period),
        'record_periods_over_us': {str(t): sum(1 for p in rec_period if p > t) for t in (11000, 15000, 20000, 25000)},
        'trigger_to_record_us': spread(conv),
        'samples_over_long_us': {'long_us': LONG_US, 'n': len(long_seqs),
                                 'slots_between': spread([b - a for a, b in zip(long_seqs, long_seqs[1:])])},
        'host_gap_between_records_us': spread(host_gap),
        # From the start record to the last sample: how far the host's monotonic clock and the board's clock parted.
        'host_less_board_s': round((last['host_monotonic_ns'] - start[-1]['host_monotonic_ns']) / 1e9
                                   - (t1 - start[-1]['t_us']) / 1e6, 3),
        'end_after_last_sample_host_s': round((end['host_monotonic_ns'] - last['host_monotonic_ns']) / 1e9, 3) if end else None,
        'timeout_rate': rate,
        'error_free_windows_s': windows,
        'waited_us': spread([e['waited_us'] for e in errors]),
        'waited_us_by_polls': {str(p): spread(v) for p, v in sorted(by_polls.items())},
        'error_field_values': {x: dict(collections.Counter(str(e.get(x)) for e in errors)) for x in fields},
        'errors_per_hour_of_board_clock': dict(sorted(collections.Counter(
            str((t - t0) // 3600000000) for t in times).items(), key=lambda kv: int(kv[0]))),
    }
    with open(os.path.join(outdir, 'counts.json'), 'w') as out:
        json.dump(counts, out, indent=1)
        out.write('\n')
    return counts


if __name__ == '__main__':
    print(json.dumps(reduce(sys.argv[1], sys.argv[2])))
