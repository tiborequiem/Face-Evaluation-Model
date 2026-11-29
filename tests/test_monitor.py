import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
import cv2
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from head_pose import MODEL_POINTS, POSE_INDICES, camera_matrix, estimate_head_pose, angle_difference
from calibration import StartupCalibration, DistractionDetector

class MonitorTests(unittest.TestCase):
    def test_pose(self):
        for vector in ([0.,0.,0.], [0.,.5,0.], [.3,0.,0.]):
            r = np.array(vector)
            pixels, _ = cv2.projectPoints(MODEL_POINTS, r, np.array([0.,0.,500.]), camera_matrix(640,480), np.zeros(4))
            landmarks = [None]*468
            for i, (x,y) in zip(POSE_INDICES, pixels.reshape(-1,2)):
                landmarks[i] = SimpleNamespace(x=x/640,y=y/480)
            result = estimate_head_pose(landmarks,640,480)
            self.assertIsNotNone(result)
            expected = cv2.RQDecomp3x3(cv2.Rodrigues(r)[0])[0]
            np.testing.assert_allclose(result[0],expected,atol=.001)
    def test_calibration(self):
        c = StartupCalibration()
        for i in range(51): c.update(i/10,.32,(5,10,2))
        self.assertTrue(c.ready)
        self.assertAlmostEqual(c.ear_threshold,.24)
        self.assertEqual(c.relative_angles((5,40,2)),(0,30,0))
    def test_interruption(self):
        c = StartupCalibration()
        c.update(0,.3,(0,0,0)); c.update(3,.3,None)
        self.assertIsNone(c.start)
        c.update(5,.3,(0,0,0)); self.assertFalse(c.ready)
    def test_motion(self):
        c = StartupCalibration()
        for i in range(51): c.update(i/10,.3,(0,i,0))
        self.assertFalse(c.ready)
    def test_distraction(self):
        d = DistractionDetector()
        self.assertFalse(d.update(0,(0,30,0)))
        self.assertFalse(d.update(.9,(0,30,0)))
        self.assertTrue(d.update(1,(0,30,0)))
        self.assertFalse(d.update(1.1,None))
        self.assertFalse(d.update(2,(30,0,0)))
        self.assertTrue(d.update(3,(30,0,0)))
        self.assertFalse(d.update(4,(0,0,0)))
    def test_wrap(self):
        self.assertEqual(angle_difference(-179,179),2)

if __name__ == '__main__': unittest.main()
