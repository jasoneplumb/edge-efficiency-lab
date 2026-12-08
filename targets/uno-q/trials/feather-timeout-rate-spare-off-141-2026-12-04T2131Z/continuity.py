#!/usr/bin/env python3
"""host/analyze.py's verdict on a long trace, without its energy, power, voltage and current fields (#156).

    python3 continuity.py PATH/TO/analyze.py TRACE

One JSON object: what the analyzer's own command line answers for marks s to e (`marks`: a verdict or a refusal),
and its verdict from mark s to the last sample (`s_to_last_sample`). The traces are of a recorder at no load, whose
values are not a power figure and are left out. The whole trace is held in memory. Python 3.9.
"""
import importlib.util
import json
import sys

KEPT = ('error', 'mark', 'count', 'duration_s', 'covered_s', 'coverage_fraction', 'samples', 'saturated_samples',
        'gap_intervals', 'error_records', 'valid_energy', 'valid_continuity', 'capture_end', 'capture_cut_line',
        'capture_lost_in_window')


def main(analyzer, trace):
    spec = importlib.util.spec_from_file_location('analyze', analyzer)
    analyze = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(analyze)
    records = analyze.load(trace)
    kept = lambda r: {k: r[k] for k in KEPT if k in r}
    try:
        by_marks = analyze.report(records, analyze.mark(records, 's'), analyze.mark(records, 'e'), whole=True)
    except analyze.Refusal as e:
        by_marks = e.why
    last = next(r['t_us'] for r in reversed(records) if r.get('type') == 'sample')
    to_last = analyze.report(records, analyze.mark(records, 's'), last, whole=True)
    print(json.dumps({'marks': kept(by_marks), 's_to_last_sample': kept(to_last)}))


if __name__ == '__main__':
    main(*sys.argv[1:])
