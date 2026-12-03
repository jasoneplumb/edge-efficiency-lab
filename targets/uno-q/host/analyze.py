#!/usr/bin/env python3
"""Integrate user-selected, explicitly marked windows. Never bridge lost samples.
A window with no sample in it is reported for continuity alone: no energy, never zero joules (issue #31).

One JSON object on stdout: the verdict, exit status 0 whether or not `valid_energy`,
or a refusal, which has an `error` field and no verdict's field, exit status 2 (issue #24).
"""
import argparse,json,statistics,math,sys

OPERATOR=('quit','stdin_closed','interrupted')
CONSTANTS=('shunt_ohm','shunt_lsb_v','bus_lsb_v','offset_v','gain')  # what a start record carries to turn a sample's codes into values (D66)

class Refusal(Exception):
    """An analysis that is not made. `why` is what main() prints: `error` names the rule, the rest is what broke it."""
    def __init__(self,error,**why): super().__init__(error); self.why={'error':error,**why}

def errors(records,start,end,kinds=('acq_error','parse_error','start')):
    """Count error records in the window. One without t_us (the host's parse_error) lies between its timed neighbours in file order."""
    def hit(lo,hi): return (lo<=end and start<=hi) if lo<=hi else (lo<=end or start<=hi)  # lo>hi: the recorder's clock restarted
    bad=held=0; lo=-math.inf
    for r in records:
        err=r.get('type') in kinds
        if 't_us' in r:
            bad+=held*hit(lo,r['t_us'])+(err and start<=r['t_us']<=end); held=0; lo=r['t_us']
        elif err: held+=1
    return bad+held*hit(lo,math.inf)

def ending(records,end):
    """How the capture ended, by the trace's last record: capture.py's reason, or None for a trace cut short before one was written.
    Unless the operator ended it, records were lost after the last timed one in file order, and a window that reaches that one pays."""
    last=records[-1] if records else {}
    why=last.get('reason') if last.get('type')=='capture_end' else None
    lo=([-math.inf]+[r['t_us'] for r in records if 't_us' in r])[-1]
    return why,why not in OPERATOR and lo<=end

def cut_line(records):
    """Where the line the operator's ending cut is, or None: capture.py's parse_error marked `cut`, directly before an operator's capture_end.
    It is the start of what the ending left unread, which costs no window anything, so it is not counted as an error record (issue #39)."""
    i=len(records)-2
    if i>=0 and ending(records,0)[0] in OPERATOR and records[i].get('type')=='parse_error' and records[i].get('cut') is True: return i

def valued(records,start,end):
    """The records, each sample with `v`, `i` and `p`, and how they were had (D66). A sample that carries `p` (a recorder
    before D66) is used as it is. One with only its raw codes is converted with the constants of the last start record
    before it in file order: a restarted recorder may have restarted with others. A sample in the window with no such
    start record is refused, never converted with constants from elsewhere."""
    out=[]; consts=None; how=set()
    for r in records:
        if r.get('type')=='start': consts=r if all(k in r for k in CONSTANTS) else None
        if r.get('type')!='sample' or 'p' in r:
            if r.get('type')=='sample' and start<=r['t_us']<=end: how.add('recorder')
            out.append(r); continue
        if consts is None:
            if start<=r['t_us']<=end: raise Refusal('sample-constants-missing',t_us=r['t_us'],seq=r.get('seq'))
            out.append(r); continue
        v=r['raw_b']*consts['bus_lsb_v']; i=(r['raw_s']*consts['shunt_lsb_v']-consts['offset_v'])/consts['shunt_ohm']*consts['gain']
        out.append(dict(r,v=v,i=i,p=v*i))
        if start<=r['t_us']<=end: how.add('raw_codes')
    return out,('+'.join(sorted(how)) or None)

def report(records,start,end,whole=False):
    """whole: the records are a whole trace file, so its last record says how the capture ended."""
    if end<=start: raise Refusal('window-not-positive',start_us=start,end_us=end)
    records,values=valued(records,start,end)
    samples=[r for r in records if r.get('type')=='sample' and start<=r['t_us']<=end]
    if len(samples)==1: raise Refusal('too-few-samples',samples=1)
    measured=bool(samples)  # none: the recorder ran without its sensor, or took no sample here. Continuity only, and no energy field has a number.
    energy=covered=0.; gaps=0
    for a,b in zip(samples,samples[1:]):
        dt=(b['t_us']-a['t_us'])/1e6
        if b['seq']!=a['seq']+1 or not 0<dt<=.025 or a.get('saturated') or b.get('saturated'):
            gaps+=1; continue
        energy+=(a['p']+b['p'])*.5*dt; covered+=dt
    events=[r for r in records if r.get('type')=='event' and start<=r['t_us']<=end]
    hb=[r['t_us'] for r in events if r.get('name')=='heartbeat']
    wake=[r['t_us'] for r in events if r.get('name')=='wake' and r.get('level')==1]
    boots=[r['t_us'] for r in events if r.get('name')=='boot' and r.get('level')==1]
    duration=(end-start)/1e6
    why,lost=ending(records,end) if whole else (None,False)
    cut=cut_line(records) if whole else None
    kept=records if cut is None else records[:cut]+records[cut+1:]
    bad=errors(kept,start,end)
    unseen=errors(kept,start,end,('parse_error','start'))  # a lost line may have been an edge, and a restarted recorder was not watching
    valid=measured and covered/duration>=.98 and gaps==0 and bad==0 and not lost and not any(r.get('saturated') for r in samples)
    r={'duration_s':duration,'covered_s':covered,'coverage_fraction':covered/duration,
            'samples':len(samples),'saturated_samples':sum(1 for s in samples if s.get('saturated')),'gap_intervals':gaps,'error_records':bad,'valid_energy':valid,
            'energy_measured':measured,'sample_values':values,'valid_continuity':unseen==0 and not lost,
            'energy_j_covered_only':energy if measured else None,'mean_w_covered':energy/covered if covered else None,
            'median_w':statistics.median(r['p'] for r in samples) if measured else None,
            'min_v':min((r['v'] for r in samples),default=None),'max_i':max((r['i'] for r in samples),default=None),
            'heartbeat_edges':len(hb),'max_heartbeat_gap_s':max((b-a for a,b in zip([start]+hb,hb+[end])),default=0)/1e6,
            'boot_rising_edges':len(boots),'wake_rising_edges':len(wake),
            'wake_to_end_s':(end-wake[0])/1e6 if len(wake)==1 else None}
    if whole: r.update(capture_end=why,capture_cut_line=cut is not None,capture_lost_in_window=lost)
    return r

def mark(records,name):
    matches=[r['t_us'] for r in records if r.get('type')=='mark' and r.get('name')==name]
    if len(matches)!=1: raise Refusal('mark-repeated' if matches else 'mark-missing',mark=name,count=len(matches))
    return matches[0]

def said(e): return '%s: %s'%(type(e).__name__,e)

def load(path):
    """The trace's records. A line that is not a JSON object is not one capture.py wrote, and the trace is refused, not read around."""
    records=[]
    try:
        with open(path) as f:
            for n,l in enumerate(f,1):
                if not l.strip(): continue
                try:
                    r=json.loads(l)
                    if not isinstance(r,dict): raise ValueError('not a JSON object')
                except ValueError as e: raise Refusal('trace-malformed',line=n,detail=said(e))
                records.append(r)
    except (OSError,UnicodeDecodeError) as e: raise Refusal('trace-unreadable',detail=said(e))
    return records

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('trace');p.add_argument('--start',required=True);p.add_argument('--end',required=True);a=p.parse_args(argv)
    try: records=load(a.trace); out=report(records,mark(records,a.start),mark(records,a.end),whole=True)
    except Refusal as e: out=e.why
    except Exception as e: out={'error':'internal-error','detail':said(e)}  # a record without a field the analysis reads, or a defect here
    print(json.dumps(out,indent=2)); return 2 if 'error' in out else 0
if __name__=='__main__':sys.exit(main())
