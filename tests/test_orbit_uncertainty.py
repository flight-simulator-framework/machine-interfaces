import unittest
import numpy as np
from machine_interfaces.Backend.State import State


class OrbitUncertaintyTests(unittest.TestCase):
    def orbit(self, x, y=None):
        x=np.asarray(x, dtype=float)
        return State(bpms=dict(names=['B'+str(i) for i in range(x.shape[1])],
            x=x, y=x if y is None else np.asarray(y, dtype=float),
            tmit=np.ones_like(x))).get_orbit()

    def test_effective_counts_and_unbiased_sem(self):
        o=self.orbit([[1,2,3],[2,np.nan,np.nan],[3,4,np.nan],[4,6,np.nan]])
        np.testing.assert_array_equal(o['nvalid_x'], [4,3,1])
        np.testing.assert_allclose(o['semx'][:2], [np.std([1,2,3,4],ddof=1)/2,
                                                  np.std([2,4,6],ddof=1)/np.sqrt(3)])
        self.assertTrue(np.isnan(o['semx'][2]))

    def test_plane_specific_counts(self):
        o=self.orbit([[1],[2],[3]], [[1],[np.nan],[3]])
        self.assertEqual(o['nvalid_x'][0],3)
        self.assertEqual(o['nvalid_y'][0],2)
        self.assertAlmostEqual(o['semy'][0],1.)

    def test_bpm_count_does_not_change_uncertainty(self):
        one=self.orbit([[1],[2],[3]])
        many=self.orbit([[1]*22,[2]*22,[3]*22])
        np.testing.assert_allclose(many['semx'],one['semx'][0])

    def test_outlier_does_not_count(self):
        o=self.orbit([[1],[2],[3],[1000]])
        self.assertEqual(o['nvalid_x'][0],3)
        self.assertAlmostEqual(o['semx'][0],1/np.sqrt(3))

if __name__=='__main__':unittest.main()
