#!/usr/bin/env python3
"""The UNO Q's Linux-side configuration as one JSON file, and a restore of the runtime settings in it.

Run on the target (issue #15). Take the snapshot before anything is written to
the board, and copy the file off it:

    python3 snapshot.py snapshot --out /home/arduino/eel-backup/linux-snapshot.json
    python3 snapshot.py restore --from linux-snapshot.json --dry-run
    sudo python3 snapshot.py restore --from linux-snapshot.json

`snapshot` writes nothing to /sys and refuses to overwrite a file. `restore`
puts back the two kinds of runtime setting the experiment changes, the
/sys/power/mem_sleep selection and every power/wakeup attribute, and reports
for each what the snapshot recorded, what it found, what it wrote and what it
read afterwards. `--dry-run` writes nothing and is the comparison against the
snapshot. A restore is refused when the unit or the boot image is not the one
the snapshot was taken on.

Each run prints one JSON object. Exit status 0: `ok` is true. 1: the snapshot
is incomplete (`missing` names what could not be read) or a setting does not
match. 2: refused, and nothing was written; `refused` names the rule.

Not in a snapshot, and not put back by a restore: the microcontroller's flash
and startup mode, the eMMC image, user data, accounts and passwords, and
anything that survives a reboot. Those are separate steps in issue #15.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SCHEMA = 'uno-q-linux-snapshot/1'
WAKEUP_VALUES = ('enabled', 'disabled')


class Target:
    """Everything the script touches, so tests can stand in a fake tree."""

    def __init__(self, sys_root='/sys', proc_root='/proc', etc_root='/etc'):
        self.sys = Path(sys_root)
        self.proc = Path(proc_root)
        self.etc = Path(etc_root)
        self.dt = self.sys / 'firmware' / 'devicetree' / 'base'

    def read(self, path):
        try:
            return Path(path).read_text(errors='replace').strip()
        except OSError:
            return None

    def read_strings(self, path):
        """A device-tree string property: NUL-terminated strings, as a list. None if unreadable."""
        try:
            raw = Path(path).read_bytes()
        except OSError:
            return None
        return [s for s in raw.decode('utf-8', 'replace').split('\0') if s]

    def write(self, path, text):
        """One write(2), unbuffered: a buffered write the kernel refuses is made again on close (#52, #54)."""
        fd = os.open(path, os.O_WRONLY)
        try:
            os.write(fd, text.encode())
        finally:
            os.close(fd)

    def euid(self):
        return os.geteuid()

    def now_utc(self):
        return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())

    def dts(self):
        """The live device tree as dts source, and why not if it could not be produced."""
        try:
            r = subprocess.run(['dtc', '-I', 'fs', '-O', 'dts', '-s', str(self.dt)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            return None, '%s: %s' % (type(e).__name__, e)
        if r.returncode != 0:
            return None, 'dtc exited %d: %s' % (r.returncode, r.stderr.decode('utf-8', 'replace').strip())
        return r.stdout.decode('utf-8', 'replace'), None


def selected(mem_sleep):
    """'s2idle [deep]' -> 'deep'; None when nothing is bracketed."""
    for word in (mem_sleep or '').split():
        if word.startswith('[') and word.endswith(']'):
            return word[1:-1]
    return None


def offered(mem_sleep):
    return (mem_sleep or '').replace('[', '').replace(']', '').split()


def first(strings):
    return strings[0] if strings else None


def files_in(target, directory):
    """name -> text for the plain files directly in a directory; {} if there is none."""
    try:
        paths = sorted(Path(directory).iterdir())
    except OSError:
        return {}
    return {p.name: target.read(p) for p in paths if p.is_file()}


def mem_total_kb(target):
    for line in (target.read(target.proc / 'meminfo') or '').splitlines():
        words = line.split()
        if len(words) >= 2 and words[0] == 'MemTotal:' and words[1].isdigit():
            return int(words[1])
    return None


def wakeup_attributes(target):
    """sysfs path, relative to /sys -> value, for every power/wakeup attribute under /sys/devices."""
    found = {}
    for dirpath, dirnames, filenames in os.walk(str(target.sys / 'devices')):  # symlinks are not followed
        dirnames.sort()
        if os.path.basename(dirpath) == 'power' and 'wakeup' in filenames:
            p = Path(dirpath) / 'wakeup'
            found[p.relative_to(target.sys).as_posix()] = target.read(p)
    return dict(sorted(found.items()))


def identify(target):
    """What a restore compares: which unit this is, and which image it booted."""
    return {
        'unit': {
            'soc_serial': target.read(target.sys / 'devices' / 'soc0' / 'serial_number') or None,
            'dt_serial': first(target.read_strings(target.dt / 'serial-number')),
        },
        'image': {
            'os_release': target.read(target.etc / 'os-release') or None,
            'proc_version': target.read(target.proc / 'version') or None,
            'cmdline': target.read(target.proc / 'cmdline') or None,
        },
    }


def take(target, also=()):
    """The snapshot, as a dict. Reads only."""
    snap = identify(target)
    power = target.sys / 'power'
    mem_sleep = target.read(power / 'mem_sleep')
    dts, dts_error = target.dts()
    snap['unit'].update(
        model=first(target.read_strings(target.dt / 'model')),
        compatible=target.read_strings(target.dt / 'compatible'),
        soc0=files_in(target, target.sys / 'devices' / 'soc0'),
        mem_total_kb=mem_total_kb(target),
    )
    snap.update(
        schema=SCHEMA,
        taken_utc=target.now_utc(),
        euid=target.euid(),
        # Where this board reports its boot firmware version is not known. These are the two
        # standard places; a board with neither has 'boot_firmware' in `missing`.
        boot_firmware={
            'dt_chosen_u_boot_version': first(target.read_strings(target.dt / 'chosen' / 'u-boot,version')),
            'dmi_bios_version': target.read(target.sys / 'class' / 'dmi' / 'id' / 'bios_version') or None,
        },
        power={
            'state': target.read(power / 'state'),
            'mem_sleep': mem_sleep,
            'mem_sleep_selected': selected(mem_sleep),
            'suspend_stats': files_in(target, power / 'suspend_stats'),
        },
        wakeup=wakeup_attributes(target),
        device_tree={
            'dts': dts,
            'sha256': hashlib.sha256(dts.encode()).hexdigest() if dts is not None else None,
            'error': dts_error,
        },
        extra_files={str(p): target.read(p) for p in also},
    )
    snap['missing'] = missing(snap)
    return snap


def missing(snap):
    """Names of what the issue asks for and this snapshot does not hold."""
    unit, image, power = snap['unit'], snap['image'], snap['power']
    held = [
        ('unit.soc_serial', unit['soc_serial']), ('unit.dt_serial', unit['dt_serial']),
        ('unit.model', unit['model']), ('unit.mem_total_kb', unit['mem_total_kb']),
        ('image.os_release', image['os_release']), ('image.proc_version', image['proc_version']),
        ('image.cmdline', image['cmdline']),
        ('boot_firmware', any(snap['boot_firmware'].values())),
        ('power.state', power['state']), ('power.mem_sleep_selected', power['mem_sleep_selected']),
        ('power.suspend_stats', power['suspend_stats']),
        ('wakeup', snap['wakeup']), ('device_tree.dts', snap['device_tree']['dts']),
    ]
    held += [('power.suspend_stats:' + name, text is not None) for name, text in power['suspend_stats'].items()]
    held += [('wakeup:' + path, value in WAKEUP_VALUES) for path, value in snap['wakeup'].items()]
    held += [('extra_files:' + path, text is not None) for path, text in snap['extra_files'].items()]
    return [name for name, value in held if not value]


def result(command, ok, refused=None, detail=None, **fields):
    out = {'command': command, 'ok': ok, 'refused': refused, 'detail': detail}
    out.update(fields)
    return out


def cmd_snapshot(args, target):
    out = Path(args.out)
    snap = take(target, args.also)
    if not snap['unit']['soc_serial']:
        # A snapshot that names no unit can never be matched to a board, so it could never be restored.
        return result('snapshot', False, 'unit-unreadable', 'no serial number under %s' % (target.sys / 'devices/soc0'))
    data = (json.dumps(snap, indent=1, sort_keys=True) + '\n').encode()
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(out, 'xb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        return result('snapshot', False, 'exists', '%s exists; a snapshot is never overwritten' % out)
    return result('snapshot', not snap['missing'], written=str(out), sha256=hashlib.sha256(data).hexdigest(),
                  unit={k: snap['unit'][k] for k in ('soc_serial', 'dt_serial')}, taken_utc=snap['taken_utc'],
                  mem_sleep=snap['power']['mem_sleep'], wakeup_attributes=len(snap['wakeup']),
                  missing=snap['missing'])


def load(path):
    """(snapshot, None), or (None, why it cannot be used)."""
    try:
        snap = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        return None, '%s: %s' % (type(e).__name__, e)
    if not isinstance(snap, dict) or snap.get('schema') != SCHEMA:
        return None, 'not a %s file' % SCHEMA
    for part in ('unit', 'image', 'power', 'wakeup'):
        if not isinstance(snap.get(part), dict):
            return None, 'no %r object' % part
    for rel in snap['wakeup']:
        # A restore writes to these as root. Only a power/wakeup attribute under /sys/devices is one.
        parts = Path(rel).parts
        if parts[:1] != ('devices',) or parts[-2:] != ('power', 'wakeup') or '..' in parts:
            return None, 'not a power/wakeup attribute under devices/: %r' % rel
    return snap, None


def compare(snap, board):
    """name -> what the snapshot holds, what the board reads, and whether they are shown to be the same.

    A value neither side has cannot be shown to be the same, except the device-tree
    serial, which a board may simply not have.
    """
    rows = {}
    for part, names in (('unit', ('soc_serial', 'dt_serial')), ('image', ('os_release', 'proc_version', 'cmdline'))):
        for name in names:
            was, now = snap[part].get(name), board[part][name]
            same = was == now and (was is not None or name == 'dt_serial')
            rows['%s.%s' % (part, name)] = {'snapshot': was, 'board': now, 'same': same}
    return rows


def put_back(target, write, setting, path, recorded, want, found, is_set, why_not):
    """One setting's row. `is_set(text)` says whether a value read from `path` is the recorded one."""
    row = {'setting': setting, 'recorded': recorded, 'found': found, 'wrote': None, 'after': found, 'error': None}
    if not is_set(found):
        row['error'] = why_not
        if why_not is None and write:
            try:
                target.write(path, want + '\n')
                row['wrote'] = want
            except OSError as e:
                row['error'] = '%s: %s' % (type(e).__name__, e)
            row['after'] = target.read(path)
    row['matches'] = is_set(row['after'])
    return row


def settings(snap, target, write):
    rows = []
    path = target.sys / 'power' / 'mem_sleep'
    recorded, found = snap['power'].get('mem_sleep'), target.read(path)
    want = selected(recorded)
    if want is None:
        why_not = 'the snapshot records no selection'
    elif want not in offered(found):
        why_not = '%r is not offered by this board now; nothing else is selected in its place' % want
    else:
        why_not = None
    rows.append(put_back(target, write, 'power/mem_sleep', path, recorded, want, found,
                         lambda text: want is not None and selected(text) == want, why_not))
    for rel, recorded in sorted(snap['wakeup'].items()):
        path = target.sys / rel
        found = target.read(path)
        if recorded not in WAKEUP_VALUES:
            why_not = 'the snapshot holds no value to put back'
        elif found is None:
            why_not = 'not readable on this board now'
        else:
            why_not = None
        rows.append(put_back(target, write, rel, path, recorded, recorded, found,
                             lambda text, recorded=recorded: recorded in WAKEUP_VALUES and text == recorded,
                             why_not))
    return rows


def cmd_restore(args, target):
    source = getattr(args, 'from')
    snap, why = load(source)
    if snap is None:
        return result('restore', False, 'snapshot-unreadable', why, snapshot=source)
    identity = compare(snap, identify(target))
    common = dict(snapshot=source, dry_run=args.dry_run, identity=identity)
    if identity['unit.soc_serial']['board'] is None:
        return result('restore', False, 'unit-unreadable', 'this board reports no serial number', **common)
    for refusal, names in (('unit-differs', ('unit.soc_serial', 'unit.dt_serial')),
                           ('boot-image-differs', ('image.os_release', 'image.proc_version'))):
        differing = [n for n in names if not identity[n]['same']]
        if differing:
            return result('restore', False, refusal, 'not shown to be the same: ' + ', '.join(differing), **common)
    if not args.dry_run and target.euid() != 0:
        return result('restore', False, 'not-root', 'writing /sys needs root; --dry-run does not', **common)
    rows = settings(snap, target, write=not args.dry_run)
    return result('restore', all(r['matches'] for r in rows), settings=rows,
                  written=sum(1 for r in rows if r['wrote'] is not None),
                  not_in_snapshot=sorted(set(wakeup_attributes(target)) - set(snap['wakeup'])), **common)


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest='command', required=True)
    s = sub.add_parser('snapshot', help='write the Linux-side configuration as one JSON file')
    s.add_argument('--out', required=True, help='file to write; must not exist')
    s.add_argument('--also', action='append', default=[], metavar='PATH',
                   help='also record this text file, for example the image version file; repeatable')
    s.set_defaults(run=cmd_snapshot)
    r = sub.add_parser('restore', help='put back the mem_sleep selection and the wakeup attributes')
    r.add_argument('--from', required=True, metavar='FILE', help='a snapshot this script wrote')
    r.add_argument('--dry-run', action='store_true', help='compare and report; write nothing')
    r.set_defaults(run=cmd_restore)
    return p.parse_args(argv)


def main(argv=None, target=None):
    args = parse(argv)
    try:
        out = args.run(args, target or Target())
    except Exception as e:  # anything the script itself trips on still ends in one JSON result
        out = result(args.command, False, detail='%s: %s' % (type(e).__name__, e))
    print(json.dumps(out), flush=True)
    return 2 if out['refused'] else 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
