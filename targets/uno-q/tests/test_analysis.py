import unittest,sys,pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'host'))
from analyze import report
class Tests(unittest.TestCase):
    def data(self): return [dict(type='sample',t_us=i*10000,seq=i,p=.5,v=5,i=.1) for i in range(101)]
    def test_energy(self):
        r=report(self.data(),0,1000000);self.assertAlmostEqual(r['energy_j_covered_only'],.5);self.assertTrue(r['valid_energy'])
    def test_gap(self):
        d=self.data();del d[20];r=report(d,0,1000000);self.assertFalse(r['valid_energy']);self.assertAlmostEqual(r['energy_j_covered_only'],.49)
    def test_events(self):
        d=self.data()+[dict(type='event',name='wake',level=1,t_us=500000),dict(type='event',name='boot',level=1,t_us=400000)]
        r=report(d,0,1000000);self.assertEqual(r['boot_rising_edges'],1);self.assertEqual(r['wake_to_end_s'],.5)
if __name__=='__main__':unittest.main()
