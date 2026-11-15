"""Issue #3: capture.py's parse_error has no t_us, so the analyzer places it between its timed neighbours in file order."""
import unittest,sys,pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'host'))
from analyze import report
class Tests(unittest.TestCase):
    def long(self): return [dict(type='sample',t_us=i*10000,seq=i,p=.5,v=5,i=.1) for i in range(301)]
    def bad(self,k,w=(1000000,2000000),**kw):
        d=self.long();d.insert(k,dict(dict(type='parse_error',raw='x',host_monotonic_ns=1),**kw));return report(d,*w)
    def test_parse_error_outside_window(self):
        for k in (0,10,99,202,301):
            r=self.bad(k);self.assertEqual(r['error_records'],0,k);self.assertTrue(r['valid_energy'],k)
    def test_parse_error_inside_window(self):
        for k in (101,150,200):
            r=self.bad(k);self.assertEqual(r['error_records'],1,k);self.assertFalse(r['valid_energy'],k)
    def test_parse_error_bracket_touches_window_edge(self):
        for k in (100,201):
            r=self.bad(k);self.assertEqual(r['error_records'],1,k);self.assertFalse(r['valid_energy'],k)
    def test_parse_error_with_no_neighbour_on_one_side(self):
        self.assertEqual(self.bad(0,(0,1000000))['error_records'],1);self.assertEqual(self.bad(301,(2000000,3000000))['error_records'],1)
    def test_parse_errors_are_each_counted(self):
        d=self.long();d[150:150]=[dict(type='parse_error')]*3;self.assertEqual(report(d,1000000,2000000)['error_records'],3)
    def test_parse_error_across_a_recorder_restart(self):
        # The clock restarts after the lost line: it may lie late on the old clock or early on the new one.
        d=self.long()+[dict(type='parse_error')]+[dict(type='sample',t_us=i*10000,seq=i,p=.5,v=5,i=.1) for i in range(5)]
        self.assertEqual(report(d[100:],2500000,3000000)['error_records'],1)
        self.assertEqual(report(d[100:],1500000,2000000)['error_records'],0)
    def test_timed_error_records_still_count_by_t_us(self):
        for t in ('start','acq_error'):
            self.assertEqual(self.bad(10,type=t,t_us=1500000)['error_records'],1,t);self.assertEqual(self.bad(150,type=t,t_us=2500000)['error_records'],0,t)
if __name__=='__main__':unittest.main()
