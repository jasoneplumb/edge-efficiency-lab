"""How far down the board went: the RPM's sleep counters, cpuidle's and the power domains' (issue #153).

trial.py reads these just before a suspend and just after it. Read only: nothing here writes or loads anything.

A value that could not be read is `{"absent": "<why>"}` wherever it would have stood, never 0 and never left
out. debugfs needs root, and /sys/kernel/debug/qcom_stats exists only with the qcom_stats driver in the kernel.

What the counters mean is the kernel's, read from its source and not shown on a board (docs/VALIDATION.md, #153):

- `vmin` and `vlow` are the names the RPM's own memory gives its two records, so every file found in the
  directory is read, and those two are reported whether they are there or not.
- `Accumulated Duration` is kept as the number printed; its unit is not converted.
- A suspend-to-idle entry is counted in a state's `s2idle/usage` and `s2idle/time` (microseconds), which only
  a state with an s2idle entry has. `usage` and `time` count the other entries, the awake time around the
  suspend included, so their rise alone does not say what the CPU did while suspended.
"""
import os
import re

NAMED = ('vmin', 'vlow')  # reported even when the directory does not list them
FIELDS = {'count': 'Count', 'accumulated_duration': 'Accumulated Duration'}
COUNTERS = {'usage': 'usage', 'time': 'time', 's2idle_usage': 's2idle/usage', 's2idle_time': 's2idle/time'}


def absent(why):
    return {'absent': why}


def is_absent(value):
    return isinstance(value, dict) and 'absent' in value


def _why(error):
    return '%s: %s' % (type(error).__name__, getattr(error, 'strerror', None) or error)


def _text(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError) as e:
        return absent(_why(e))


def _number(text, what):
    if is_absent(text):
        return text
    try:
        return int(text)
    except ValueError:
        return absent('%s is not a number: %r' % (what, text))


def _listing(path, pattern):
    """The names in a directory that match, in numeric order, or why it could not be listed."""
    try:
        names = os.listdir(str(path))
    except OSError as e:
        return absent(_why(e))
    found = [n for n in names if re.fullmatch(pattern, n)]
    return sorted(found, key=lambda n: (len(n), n))


def _rpm_record(path):
    """One qcom_stats file: its text as read, and the two fields the trial compares."""
    text = _text(path)
    if is_absent(text):
        return text
    lines = dict(line.split(':', 1) for line in text.splitlines() if ':' in line)
    record = {'text': text}
    for key, label in FIELDS.items():
        record[key] = _number(lines[label].strip(), label) if label in lines else absent('no %r line' % label)
    return record


def _qcom_stats(sys_root):
    directory = sys_root / 'kernel' / 'debug' / 'qcom_stats'
    listed = _listing(directory, r'.+')
    out = {'module_in_sys': os.path.isdir(str(sys_root / 'module' / 'qcom_stats')), 'files': {}}
    if is_absent(listed):
        out['directory'] = listed
        listed = []
    for name in sorted(set(listed) | set(NAMED)):
        out['files'][name] = _rpm_record(directory / name)
    return out


def _cpuidle_state(directory):
    state = {'name': _text(directory / 'name')}
    for key, rel in COUNTERS.items():
        state[key] = _number(_text(directory / rel), rel)
    return state


def _cpuidle(sys_root):
    root = sys_root / 'devices' / 'system' / 'cpu'
    cpus = _listing(root, r'cpu[0-9]+')
    if is_absent(cpus):
        return cpus
    if not cpus:
        return absent('no cpu directory')
    out = {}
    for cpu in cpus:
        directory = root / cpu / 'cpuidle'
        states = _listing(directory, r'state[0-9]+')
        if is_absent(states):
            out[cpu] = states
        elif not states:
            out[cpu] = absent('no idle state')
        else:
            out[cpu] = {s: _cpuidle_state(directory / s) for s in states}
    return out


def read(sys_root):
    """One reading of all of it. Never raises for a file or directory that is missing or refused."""
    return {'qcom_stats': _qcom_stats(sys_root), 'cpuidle': _cpuidle(sys_root),
            'pm_genpd_summary': _text(sys_root / 'kernel' / 'debug' / 'pm_genpd' / 'pm_genpd_summary')}


def _rise(before, after):
    """after - before, or why there is no difference. A counter that went down gives the negative number."""
    for phase, value in (('before', before), ('after', after)):
        if value is None:
            return absent('%s: not read' % phase)
        if is_absent(value):
            return absent('%s: %s' % (phase, value['absent']))
    return after - before


def _field(tree, *keys):
    """tree[k1][k2]..., the first absence met on the way, or None where a key is missing."""
    for key in keys:
        if tree is None or is_absent(tree):
            return tree
        tree = tree.get(key)
    return tree


def rose(before, after):
    """What moved between two readings: each RPM record's two fields, and each CPU's idle states' counters.

    For the verdict. Either reading may be None (never made). It judges nothing.
    """
    def keys(*path):
        found = set()
        for reading in (before, after):
            tree = _field(reading, *path)
            if tree is not None and not is_absent(tree):
                found.update(tree)
        return sorted(found, key=lambda n: (len(n), n))

    def delta(*path):
        return _rise(_field(before, *path), _field(after, *path))

    rpm = {name: {key: delta('qcom_stats', 'files', name, key) for key in FIELDS}
           for name in sorted(set(NAMED) | set(keys('qcom_stats', 'files')))}
    cpuidle = {}
    for cpu in keys('cpuidle'):
        states = keys('cpuidle', cpu)
        if not states:
            first = _field(before, 'cpuidle', cpu)
            cpuidle[cpu] = first if is_absent(first) else _field(after, 'cpuidle', cpu)
            continue
        cpuidle[cpu] = {}
        for state in states:
            names = [_field(r, 'cpuidle', cpu, state, 'name') for r in (after, before)]
            entry = {'name': next((n for n in names if isinstance(n, str)), names[0])}
            entry.update({key: delta('cpuidle', cpu, state, key) for key in COUNTERS})
            cpuidle[cpu][state] = entry
    if not cpuidle:
        why = next((t for t in (_field(r, 'cpuidle') for r in (before, after)) if is_absent(t)), None)
        cpuidle = why or absent('not read')
    return {'qcom_stats': rpm, 'cpuidle': cpuidle}
