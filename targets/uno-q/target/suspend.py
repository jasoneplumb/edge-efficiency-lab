#!/usr/bin/env python3
"""Run as root on UNO Q. Does not silently fall back from deep to s2idle."""
import argparse, json, os, time
from pathlib import Path
P=Path('/sys/power')
def read(p):
    try: return Path(p).read_text().strip()
    except OSError: return None

def snapshot():
    stats={}
    for p in (P/'suspend_stats').glob('*'):
        if p.is_file(): stats[p.name]=read(p)
    return {'boot_id':read('/proc/sys/kernel/random/boot_id'),
            'boottime_ns':time.clock_gettime_ns(time.CLOCK_BOOTTIME),
            'monotonic_ns':time.monotonic_ns(), 'suspend_stats':stats,
            'mem_sleep':read(P/'mem_sleep'), 'state':read(P/'state')}

def main():
    p=argparse.ArgumentParser(); p.add_argument('mode',choices=['deep','s2idle','idle']); p.add_argument('--idle-seconds',type=float,default=20); a=p.parse_args()
    if os.geteuid()!=0: raise SystemExit('Run via sudo')
    if a.mode!='idle':
        modes=(read(P/'mem_sleep') or '').replace('[','').replace(']','').split()
        if a.mode not in modes or 'mem' not in (read(P/'state') or '').split(): raise SystemExit('Unsupported mode; no fallback')
        (P/'mem_sleep').write_text(a.mode+'\n')
        if '['+a.mode+']' not in (read(P/'mem_sleep') or ''): raise SystemExit('Mode selection failed')
    before=snapshot(); print(json.dumps({'phase':'before',**before}),flush=True)
    os.sync()
    if a.mode=='idle': time.sleep(a.idle_seconds)
    else: (P/'state').write_text('mem\n')
    after=snapshot()
    elapsed=(after['boottime_ns']-before['boottime_ns'])-(after['monotonic_ns']-before['monotonic_ns'])
    print(json.dumps({'phase':'after',**after,'estimated_suspended_s':elapsed/1e9,'same_boot':after['boot_id']==before['boot_id']}),flush=True)
if __name__=='__main__': main()
