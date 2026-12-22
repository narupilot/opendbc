import unittest
from types import SimpleNamespace

from opendbc.car.hyundai.hyundaicanfd import LeadDistanceFilter


class TestLeadDistance(unittest.TestCase):
  def test_precision(self):
    for dm in range(1, 2046):
      f = LeadDistanceFilter()
      self.assertEqual(f.update(0, SimpleNamespace(status=True, dRel=dm / 10, vRel=0), True), dm / 10)

  def test_filter(self):
    f = LeadDistanceFilter()
    lead = SimpleNamespace(status=True, dRel=15.9, vRel=0, radarTrackId=1)
    self.assertEqual(f.update(0, lead, True), 15.9)
    lead.dRel = 16.1
    self.assertTrue(15.9 < f.update(20_000_000, lead, True) < 16.1)
    lead.radarTrackId = 2
    self.assertEqual(f.update(40_000_000, lead, True), 16.1)
    lead.dRel = 17.2
    self.assertEqual(f.update(500_000_000, lead, True), 17.2)
    lead.status = False
    self.assertIsNone(f.update(520_000_000, lead, True))
    lead.status = True
    lead.dRel = 16.9
    self.assertEqual(f.update(540_000_000, lead, True), 16.9)
    self.assertIsNone(f.update(550_000_000, lead, False))

  def test_invalid(self):
    for d in (0, -1, 204.6, 205, float("nan"), float("inf")):
      self.assertIsNone(LeadDistanceFilter().update(0, SimpleNamespace(status=True, dRel=d, vRel=0), True))
