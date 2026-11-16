#!/usr/bin/env python3
"""Run as root on UNO Q. Does not silently fall back from deep to s2idle.

A refusal is one JSON object with an `error` field on stdout, and no suspend is asked for: exit status 2.
A suspend that was asked for and that the kernel refused is one too, after the before-record: exit status 1 (issue #24).
"""
import argparse, json, os, time
from pathlib import Path
P=Path('/sys/power')
def read(p):
    try: return Path(p).read_text().strip()
    except OSError: return None

def write(p,s):  # one write(2), unbuffered: a buffered write the kernel refuses is written again when the file is closed (issue #52)
    fd=os.open(p,os.O_WRONLY)
    try: os.write(fd,s.encode())
    finally: os.close(fd)

def refuse(error,status=2,**why):
    print(json.dumps({'error':error,**why}),flush=True); raise SystemExit(status)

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
    if os.geteuid()!=0: refuse('not-root',mode=a.mode)
    if a.mode!='idle':
        found=read(P/'mem_sleep'); state=read(P/'state'); modes=(found or '').replace('[','').replace(']','').split()
        if a.mode not in modes or 'mem' not in (state or '').split(): refuse('mode-not-offered',mode=a.mode,mem_sleep=found,state=state)  # no fallback
        write(P/'mem_sleep',a.mode+'\n'); found=read(P/'mem_sleep')
        if '['+a.mode+']' not in (found or ''): refuse('mode-not-selected',mode=a.mode,mem_sleep=found)
    before=snapshot(); print(json.dumps({'phase':'before',**before}),flush=True)
    os.sync()
    if a.mode=='idle': time.sleep(a.idle_seconds)
    else:
        try: write(P/'state','mem\n')
        except OSError as e: refuse('suspend-failed',1,mode=a.mode,detail='%s: %s'%(type(e).__name__,e))
    after=snapshot()
    elapsed=(after['boottime_ns']-before['boottime_ns'])-(after['monotonic_ns']-before['monotonic_ns'])
    print(json.dumps({'phase':'after',**after,'estimated_suspended_s':elapsed/1e9,'same_boot':after['boot_id']==before['boot_id']}),flush=True)
if __name__=='__main__': main()
